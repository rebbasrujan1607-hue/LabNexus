"""Authenticated gateway boundary: synthetic requests and disposable PostgreSQL only."""
import concurrent.futures
import hashlib
import hmac
import json
import os
import secrets
import subprocess
import time
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import httpx
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from starlette.requests import Request

from app.config import Settings
from app.models import CloudRateBucket
from app.services import signed_gateway as sg
from app.services.cloud_deployment import trusted_cloud_transport
from test_cloud_deployment import hosted
from postgres_test_support import disposable_postgres

PUBLIC = "https://synthetic-gateway.synthetic-account.workers.dev"
UPSTREAM = "https://synthetic-pilot.onrender.com"
SECRET = secrets.token_hex(32)


def settings(**kwargs):
    values = dict(app_public_base_url=PUBLIC, cors_origins=PUBLIC,
                  cloud_signed_gateway_enabled=True, cloud_signed_gateway_upstream=UPSTREAM,
                  cloud_signed_gateway_secret=SECRET)
    return hosted(**(values | kwargs))


def frame(method="GET", path="/api/health", *, body=b"", headers=None, query="", **overrides):
    meta = dict(v=1, active=True, issued=int(time.time()), nonce=secrets.token_hex(16),
                public_origin=PUBLIC, upstream_origin=UPSTREAM, method=method,
                path=path, query=query, headers=headers or []) | overrides
    data = json.dumps(meta, separators=(",", ":")).encode()
    packet = len(data).to_bytes(4, "big") + data + body
    packet = seal(packet)
    return packet, sign(packet)


def seal(data):
    return sg._seal(bytes.fromhex(SECRET), b"request-aead", sg.DOMAIN + b"request", data)


def sign(data):
    return hmac.new(sg._key(bytes.fromhex(SECRET), b"request-mac"), sg.DOMAIN + data, hashlib.sha256).hexdigest()


def unpack_response(response, mac):
    if response.headers.get("x-labnexus-ingress-response") != "v1":
        return response
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/octet-stream"
    assert "set-cookie" not in response.headers
    plain = sg._open(bytes.fromhex(SECRET), b"response-aead",
                     sg.DOMAIN + b"response\0" + bytes.fromhex(mac), response.content)
    size = int.from_bytes(plain[:4], "big")
    meta = json.loads(plain[4:4 + size])
    return httpx.Response(meta["status"], content=plain[4+size:],
                          headers=[*meta["headers"], ("x-labnexus-ingress-response", "v1"),
                                   ("cache-control", "private, no-store")])


def send(client, packet, mac, **kwargs):
    return unpack_response(client.post(sg.GATEWAY_PATH, content=packet,
                       headers={"content-type": "application/octet-stream",
                                sg.MAC_HEADER.decode(): mac} | kwargs), mac)


@pytest.mark.parametrize("overrides", [
    {"cloud_signed_gateway_secret": None},
    {"cloud_signed_gateway_secret": "0" * 64},
    {"cloud_signed_gateway_secret": "short"},
    {"cloud_signed_gateway_secret": "a" * 64, "cloud_rate_limit_secret": "a" * 64},
    {"app_public_base_url": "https://other.example.invalid", "cors_origins": "https://other.example.invalid"},
    {"cloud_signed_gateway_upstream": "http://synthetic-pilot.onrender.com"},
    {"cloud_signed_gateway_upstream": "https://synthetic-pilot.onrender.com.evil.invalid"},
    {"cloud_signed_gateway_upstream": "https://synthetic-pilot.onrender.com/path"},
    {"cloud_signed_gateway_upstream": "https://user@synthetic-pilot.onrender.com"},
    {"cloud_signed_gateway_upstream": "https://127.0.0.1"},
    {"cloud_render_free_ingress": True},
    {"cloud_render_unverified_plan_diagnostic": True},
    {"cloud_connectivity_diagnostic": True},
    {"cloud_trusted_proxy_cidrs": "192.0.2.10/32"},
    {"cloud_isolated_test": True},
    {"cloud_signed_gateway_enabled": False},
    {"cloud_agent_enabled": True},
    {"cloud_student_enabled": True},
    {"app_mode": "local"},
    {"app_mode": "demo"},
])
def test_invalid_profiles_fail_closed_without_secret_leakage(overrides):
    with pytest.raises(ValueError) as exc:
        settings(**overrides)
    assert SECRET not in str(exc.value)


def test_cpu_and_provider_metadata_not_required(monkeypatch):
    for key in ("RENDER_CPU_COUNT", "RENDER", "RENDER_SERVICE_TYPE", "IS_PULL_REQUEST"):
        monkeypatch.delenv(key, raising=False)
    assert settings(cloud_hosted_enabled=True).is_hosted_cloud
    monkeypatch.setenv("RENDER_CPU_COUNT", "unexpected")
    assert settings(cloud_hosted_enabled=True).is_hosted_cloud


@pytest.mark.parametrize("change", [
    {"issued": 1}, {"issued": int(time.time()) + 10000}, {"issued": True},
    {"nonce": "bad"}, {"v": 2}, {"method": "CONNECT"}, {"path": "//evil.invalid"},
    {"path": "/%2e%2e/api/health"}, {"path": "/api%2fhealth"}, {"path": "/api/%00"},
    {"path": "/api/%zz"}, {"path": "/api/../health"}, {"path": sg.GATEWAY_PATH},
    {"path": "/api/health?x=1"}, {"query": "x=#bad"}, {"query": "x=%zz"},
    {"public_origin": "https://other.invalid"}, {"upstream_origin": "https://other.onrender.com"},
    {"headers": [["host", "evil.invalid"]]}, {"headers": [["x-forwarded-for", "127.0.0.1"]]},
    {"headers": [["origin", PUBLIC], ["origin", PUBLIC]]}, {"headers": [["origin", PUBLIC+",https://evil.invalid"]]},
    {"headers": [["cookie", "x=1; x=2"]]}, {"headers": [["authorization", "Bearer x,Bearer y"]]},
    {"headers": [["x-csrf-token", "x\r\ny"]]}, {"headers": [["content-encoding", "gzip"]]},
    {"headers": [["x-labnexus-student-access", "a,b"]]}, {"other": "unexpected"},
])
def test_signed_but_malformed_envelopes_rejected(change):
    packet, mac = frame(**change)
    with pytest.raises((ValueError, TypeError)):
        sg.decode_envelope(packet, mac.encode(), settings(cloud_hosted_enabled=True))


def test_tamper_and_wrong_key_fail_and_do_not_print_canary():
    canary = secrets.token_hex(24)
    packet, mac = frame("POST", "/api/staff/session", body=canary.encode(),
                        headers=[["origin", PUBLIC], ["content-type", "application/json"]])
    assert canary.encode() not in packet
    for data, signature in ((packet + b"x", mac), (packet, "a" * 64),
                            (packet[:2], mac)):
        with pytest.raises(ValueError) as exc:
            sg.decode_envelope(data, signature.encode(), settings(cloud_hosted_enabled=True))
        assert canary not in str(exc.value) and SECRET not in str(exc.value)
    with pytest.raises(ValueError):
        sg.decode_envelope(packet, mac.encode(), settings(cloud_hosted_enabled=True, cloud_signed_gateway_secret=secrets.token_hex(32)))


def test_duplicate_json_fields_even_with_valid_mac():
    meta = b'{"v":1,"v":1}'
    packet = seal(len(meta).to_bytes(4, "big") + meta)
    with pytest.raises(ValueError):
        sg.decode_envelope(packet, sign(packet).encode(), settings(cloud_hosted_enabled=True))


def test_exact_payload_and_percent_encoded_query():
    packet, mac = frame("PATCH", "/api/labs/%E2%82%AC", query="label=%F0%9F%8E%93&x=a+b",
                        body=b'{"name":"synthetic"}', headers=[["content-type","application/json"], ["origin",PUBLIC]])
    decoded = sg.decode_envelope(packet, mac.encode(), settings(cloud_hosted_enabled=True))
    assert decoded.path == "/api/labs/€" and decoded.raw_path == b"/api/labs/%E2%82%AC"
    assert decoded.query == b"label=%F0%9F%8E%93&x=a+b"
    assert decoded.body == b'{"name":"synthetic"}'


def test_scope_marker_cannot_be_spoofed_by_header_or_https():
    request = Request({"type":"http","method":"GET","path":"/api/health","scheme":"https",
                       "headers":[(b"host",urlsplit(PUBLIC).netloc.encode()), (b"x-labnexus-ingress-mac",b"a"*64)],
                       "client":("127.0.0.1",8), "labnexus.signed_gateway": True})
    assert not trusted_cloud_transport(request, settings(cloud_hosted_enabled=True))


@pytest.fixture
def gateway_app(monkeypatch):
    from app import main
    from app.routes import health, dependencies, staff, monitoring
    current = settings(cloud_hosted_enabled=True)
    monkeypatch.setattr(main, "get_settings", lambda: current)
    for module in (health, dependencies, staff, monitoring):
        monkeypatch.setattr(module, "get_settings", lambda: current)
    monkeypatch.setattr(main.app.state, "hosted_cloud_ready", True, raising=False)
    monkeypatch.setattr(health, "check_database_connection", lambda: True)
    consumed = set()
    def claim(_engine, issued, nonce):
        key = (issued, nonce)
        if key in consumed:
            return "replay"
        consumed.add(key)
        return "accepted"
    monkeypatch.setattr(main, "claim_gateway_nonce", claim)
    return main, current, consumed, TestClient(main.app, base_url=UPSTREAM)


def test_all_direct_requests_rejected_before_route_or_database(gateway_app):
    main, _, consumed, client = gateway_app
    for method, path in (("GET","/"), ("GET","/api/health"), ("GET","/api/dashboard"),
                         ("POST","/api/staff/session"), ("POST","/api/agent/report"), ("POST",sg.GATEWAY_PATH)):
        response = client.request(method, path, headers={"X-Forwarded-Proto":"https",
            "X-Forwarded-For":"127.0.0.1", "CF-Connecting-IP":"127.0.0.1", "Origin":PUBLIC,
            "X-LabNexus-Ingress-MAC":"a"*64})
        assert response.status_code == 403
        assert response.headers["cache-control"] == "private, no-store"
    assert not consumed


def test_valid_envelope_passes_existing_guard_and_replay_is_denied(gateway_app):
    _, _, consumed, client = gateway_app
    packet, mac = frame()
    response = send(client, packet, mac, **{"X-Forwarded-Proto":"http", "X-Forwarded-For":"127.0.0.1",
                                          "Origin":"https://evil.invalid", "Cookie":"fake=outer"})
    assert response.status_code == 200 and response.json()["runtime_mode"] == "cloud"
    assert response.headers["x-labnexus-ingress-response"] == "v1"
    assert response.headers["Cache-Control"] == "private, no-store"
    assert send(client, packet, mac).status_code == 403
    assert len(consumed) == 1


def test_signed_unauthorized_staff_and_invalid_origin_still_blocked(gateway_app):
    _, _, consumed, client = gateway_app
    assert send(client, *frame(path="/api/dashboard")).status_code == 401
    for headers in ([], [["origin","https://evil.invalid"]], [["origin",PUBLIC],["sec-fetch-site","cross-site"]]):
        assert send(client, *frame("POST","/api/staff/session",headers=headers,body=b"{}")).status_code == 403
    assert send(client, *frame("POST","/api/agent/report",headers=[["content-type","application/json"]],body=b"{}")).status_code == 403
    assert len(consumed) == 5


def test_gateway_invalid_mac_and_host_never_claim_nonce(gateway_app):
    _, _, consumed, client = gateway_app
    packet, mac = frame()
    assert send(client, packet, "a"*64).status_code == 403
    assert send(client, packet, mac, host="evil.invalid").status_code == 403
    assert send(client, packet, mac, **{"Content-Encoding":"gzip"}).status_code == 403
    assert not consumed


def test_inactive_authentic_gateway_handshake_never_claims(gateway_app, monkeypatch):
    main, current, consumed, client = gateway_app
    parked = current.model_copy(update={"cloud_hosted_enabled": False})
    monkeypatch.setattr(main, "get_settings", lambda: parked)
    # Even stale ready flag cannot activate.
    response = send(client, *frame(active=False))
    assert response.status_code == 503 and response.headers["x-labnexus-ingress-response"] == "v1"
    direct = client.get("/api/health")
    assert direct.status_code == 503 and "x-labnexus-ingress-response" not in direct.headers
    assert not consumed
    # A captured parked request is not valid once the origin is activated.
    packet, mac = frame("POST", "/api/staff/session", active=False, headers=[["origin",PUBLIC]], body=b"{}")
    monkeypatch.setattr(main, "get_settings", lambda: current)
    assert send(client, packet, mac).status_code == 403 and not consumed


def test_missing_readiness_or_store_failure_never_dispatches(gateway_app, monkeypatch):
    main, _, consumed, client = gateway_app
    main.app.state.hosted_cloud_ready = False  # gateway_app restores this dynamic attribute
    assert send(client, *frame()).status_code == 503 and not consumed
    main.app.state.hosted_cloud_ready = True
    def unavailable(*_args):
        raise RuntimeError("credential-canary-from-database")
    monkeypatch.setattr(main, "claim_gateway_nonce", unavailable)
    response = send(client, *frame())
    assert response.status_code == 503 and "credential-canary" not in response.text
    monkeypatch.setattr(main, "claim_gateway_nonce", lambda *_args: "rate_limited")
    response = send(client, *frame())
    assert response.status_code == 429 and response.headers["retry-after"] == "60"


def test_oversized_body_rejected_before_claim(gateway_app):
    _, _, consumed, client = gateway_app
    assert send(client, b"x"*(sg.MAX_FRAME+1), "a"*64).status_code == 403
    assert not consumed


def test_node_worker_matches_python_authenticated_frame(tmp_path):
    # Actual JS WebCrypto interop, no network and no real credentials.
    root = Path(__file__).resolve().parents[2]
    script = '''
import {signedRequest} from './cloud-gateway/worker.mjs';
const cfg = JSON.parse(process.env.SYNTHETIC_CONFIG)
const input = new Request(cfg.LABNEXUS_PUBLIC_ORIGIN+'/api/staff/session?x=a%2Bb', {
  method:'POST', body:'{"synthetic":true}', headers:{'Content-Type':'application/json',
  'Origin':cfg.LABNEXUS_PUBLIC_ORIGIN,'X-CSRF-Token':'synthetic','X-Forwarded-For':'127.0.0.1'}
})
const req = await signedRequest(input,cfg);
process.stdout.write(JSON.stringify({frame:Buffer.from(await req.arrayBuffer()).toString('hex'),mac:req.headers.get('x-labnexus-ingress-mac')}));
'''
    env = dict(os.environ, SYNTHETIC_CONFIG=json.dumps({
        "LABNEXUS_GATEWAY_ACTIVE":"true","LABNEXUS_PUBLIC_ORIGIN":PUBLIC,"LABNEXUS_UPSTREAM_ORIGIN":UPSTREAM,"LABNEXUS_GATEWAY_SECRET":SECRET}))
    result = subprocess.run(["node","--input-type=module","-e",script], cwd=root, env=env,
                            text=True, capture_output=True, check=True, timeout=12)
    output = json.loads(result.stdout)
    envelope = sg.decode_envelope(bytes.fromhex(output["frame"]), output["mac"].encode(), settings(cloud_hosted_enabled=True))
    assert envelope.body == b'{"synthetic":true}' and envelope.query == b"x=a%2Bb"
    assert (b"origin", PUBLIC.encode()) in envelope.headers
    assert all(name != b"x-forwarded-for" for name, _ in envelope.headers)


def test_real_postgres_concurrent_replay_and_global_limit(monkeypatch):
    """Actual disposable PostgreSQL, no live database or production migrations."""
    with disposable_postgres() as engine:
        CloudRateBucket.__table__.create(engine)
        with engine.connect() as conn:
            now = int(conn.scalar(text("SELECT floor(extract(epoch FROM clock_timestamp()))")))
        nonce = secrets.token_hex(16)
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            decisions = list(pool.map(lambda _: sg.claim_gateway_nonce(engine,now,nonce), range(6)))
        assert decisions.count("accepted") == 1 and decisions.count("replay") == 5
        # An independent process/engine uses the same durable state.
        from app.db_engine import build_engine
        other = build_engine(engine.url.render_as_string(hide_password=False))
        try:
            assert sg.claim_gateway_nonce(other, now, nonce) == "replay"
        finally:
            other.dispose()
        assert sg.claim_gateway_nonce(engine, now-500, secrets.token_hex(16)) == "expired"
        monkeypatch.setattr(sg, "GLOBAL_LIMIT", 1)
        assert sg.claim_gateway_nonce(engine, now, secrets.token_hex(16)) == "rate_limited"
        with engine.connect() as conn:
            rows = conn.execute(select(CloudRateBucket.__table__)).all()
            assert len(rows) == 2 and all(nonce not in repr(row) for row in rows)


def test_real_postgres_staff_csrf_agent_and_rate_limits(monkeypatch):
    from app import main
    from app.database import get_db
    from app.db_migrations.runner import initialize_engine
    from app.models import AgentCredential, Computer, Laboratory
    from app.routes import health, dependencies, staff, monitoring
    from app.services import monitoring as monitor_service, staff_access
    from app.services.cloud_access import CLOUD_COOKIE, hash_token, provision_initial_admin
    from sqlalchemy.orm import Session
    from http.cookies import SimpleCookie
    from cryptography.exceptions import InvalidTag

    password = secrets.token_urlsafe(32)
    agent_token = secrets.token_urlsafe(32)
    with disposable_postgres() as engine:
        initialize_engine(engine, hosted_cloud=True)
        with Session(engine, expire_on_commit=False) as db:
            provision_initial_admin(db, "synthetic-gateway-admin", password)
            lab = Laboratory(lab_code="SYN-GATE", name="Synthetic only", location="Test", is_demo=False)
            db.add(lab)
            db.flush()
            computer = Computer(lab_id=lab.id, pc_code="GATE-PC", is_demo=False)
            db.add(computer)
            db.flush()
            pc = computer.id
            db.add(AgentCredential(computer_id=pc, token_hash=hash_token(agent_token), runtime_mode="cloud"))
            db.commit()

        current = settings(cloud_hosted_enabled=True, cloud_agent_enabled=True)
        for module in (main, health, dependencies, staff, monitoring, monitor_service, staff_access):
            monkeypatch.setattr(module, "get_settings", lambda: current)
        monkeypatch.setattr(main, "engine", engine)
        monkeypatch.setattr(main.app.state, "hosted_cloud_ready", True, raising=False)

        def override_db():
            with Session(engine, expire_on_commit=False) as db:
                try:
                    yield db
                    db.commit()
                except Exception:
                    db.rollback()
                    raise

        monkeypatch.setitem(main.app.dependency_overrides, get_db, override_db)
        # No lifespan or production startup; readiness is deliberately injected.
        client = TestClient(main.app, base_url=UPSTREAM)
        browser = [["origin", PUBLIC], ["sec-fetch-site", "same-origin"],
                   ["content-type", "application/json"]]
        payload = json.dumps({"username": "synthetic-gateway-admin", "password": password}).encode()
        packet, mac = frame("POST", "/api/staff/session", body=payload, headers=browser)
        assert password.encode() not in packet
        raw = client.post(sg.GATEWAY_PATH, content=packet, headers={
            "content-type": "application/octet-stream", sg.MAC_HEADER.decode(): mac})
        assert raw.status_code == 200 and "set-cookie" not in raw.headers
        assert b"csrf_token" not in raw.content and b"synthetic-gateway-admin" not in raw.content
        with pytest.raises(InvalidTag):
            sg._open(bytes.fromhex(SECRET), b"response-aead", sg.DOMAIN + b"response\0" + b"x"*32, raw.content)
        login = unpack_response(raw, mac)
        assert login.status_code == 200, login.text
        cookie = SimpleCookie()
        cookie.load(login.headers["set-cookie"])
        token = cookie[CLOUD_COOKIE].value
        assert all(cookie[CLOUD_COOKIE][name] for name in ("secure", "httponly", "samesite"))
        assert cookie[CLOUD_COOKIE]["path"] == "/" and not cookie[CLOUD_COOKIE]["domain"]
        assert token.encode() not in raw.content
        authenticated = browser + [["cookie", f"{CLOUD_COOKIE}={token}"]]
        assert send(client, *frame(path="/api/staff/session", headers=authenticated)).status_code == 200
        assert send(client, *frame("POST", "/api/staff/session/rotate", headers=authenticated+
                                  [["x-csrf-token","wrong"]])).status_code == 403
        rotated = send(client, *frame("POST", "/api/staff/session/rotate", headers=authenticated+
                                      [["x-csrf-token",login.json()["csrf_token"]]]))
        assert rotated.status_code == 200, rotated.text
        cookie.load(rotated.headers["set-cookie"])
        assert cookie[CLOUD_COOKIE].value != token
        assert send(client, *frame(path="/api/staff/session", headers=authenticated)).status_code == 401
        new_headers = browser + [["cookie", f"{CLOUD_COOKIE}={cookie[CLOUD_COOKIE].value}"],
                                 ["x-csrf-token", rotated.json()["csrf_token"]]]
        assert send(client, *frame("DELETE", "/api/staff/session", headers=new_headers)).status_code == 200
        assert send(client, *frame(path="/api/staff/session", headers=new_headers)).status_code == 401
        assert send(client, packet, mac).status_code == 403

        for i in range(9):
            bad = json.dumps({"username": "synthetic-missing-account", "password": password}).encode()
            result = send(client, *frame("POST", "/api/staff/session", headers=browser, body=bad),
                          **{"X-Forwarded-For": f"192.0.2.{i+1}"})
            assert result.status_code == (401 if i < 8 else 429), result.text

        heartbeat = b'{"extended_monitoring_enabled":false,"application_icons_enabled":false,"hostname_reporting_enabled":false}'
        agent_headers = [["authorization", "Bearer " + agent_token], ["content-type", "application/json"]]
        pending, signature = frame("POST", "/api/agent/heartbeat", headers=agent_headers, body=heartbeat)
        assert agent_token.encode() not in pending
        response = send(client, pending, signature)
        assert response.status_code == 200 and response.json()["computer_id"] == pc, response.text
        assert send(client, pending, signature).status_code == 403
        assert send(client, *frame("POST", "/api/agent/heartbeat", headers=agent_headers+
                                  [["sec-fetch-site","same-origin"]], body=heartbeat)).status_code == 403
        assert send(client, *frame("POST", "/api/agent/heartbeat",
                                  headers=[["authorization","Bearer "+secrets.token_urlsafe(32)],
                                           ["content-type","application/json"]], body=heartbeat)).status_code == 401
        assert client.post("/api/agent/heartbeat", content=heartbeat,
                           headers=dict(agent_headers)).status_code == 403
        client.close()


def test_authenticated_file_response_is_encrypted_and_deep_links_work(gateway_app, monkeypatch, tmp_path):
    main, current, _, client = gateway_app
    (tmp_path / "index.html").write_text("<html>synthetic frontend</html>")
    (tmp_path / "asset.js").write_bytes(b"synthetic asset bytes")
    monkeypatch.setattr(main, "settings", current.model_copy(update={"frontend_dist_dir": str(tmp_path)}))
    for path, expected in (("/", b"synthetic frontend"), ("/labs", b"synthetic frontend"),
                           ("/asset.js", b"synthetic asset bytes")):
        packet, mac = frame(path=path)
        raw = client.post(sg.GATEWAY_PATH, content=packet,
                          headers={"content-type":"application/octet-stream", sg.MAC_HEADER.decode():mac})
        assert expected not in raw.content
        decoded = unpack_response(raw, mac)
        assert decoded.status_code == 200 and expected in decoded.content
    assert send(client, *frame(path="/api/not-real")).status_code == 404
    assert client.get("/asset.js").status_code == 403


def test_python_response_decrypts_in_worker():
    root = Path(__file__).resolve().parents[2]
    mac = sign(secrets.token_bytes(64))
    sealed = sg._response_frame(201, [(b"content-type",b"application/json"),
                       (b"x-labnexus-computer-id",b"42")], b'{"synthetic":true}',
                       settings(), mac.encode())
    script = '''
import {validatedResponse} from './cloud-gateway/worker.mjs';
const cfg = JSON.parse(process.env.SYNTHETIC_CONFIG)
const upstream = new Response(Buffer.from(cfg.frame,'hex'),{status:200,
  headers:{'X-LabNexus-Ingress-Response':'v1','Content-Type':'application/octet-stream'}})
const resp = await validatedResponse(upstream,'POST',cfg,cfg.mac)
process.stdout.write(JSON.stringify({status:resp.status,body:await resp.json(),computer:resp.headers.get('x-labnexus-computer-id')}))
'''
    env = dict(os.environ, SYNTHETIC_CONFIG=json.dumps({"LABNEXUS_GATEWAY_SECRET":SECRET,
                                                       "frame":sealed.hex(), "mac":mac}))
    result = subprocess.run(["node","--input-type=module","-e",script],cwd=root,env=env,
                            text=True,capture_output=True,check=True,timeout=12)
    assert json.loads(result.stdout) == {"status":201,"body":{"synthetic":True},"computer":"42"}


def test_demo_import_without_optional_gateway_crypto():
    """Vercel's root requirements intentionally do not include the new crypto package."""
    script = """
import builtins
original = builtins.__import__
def deny(name,*args,**kwargs):
    if name == 'cryptography' or name.startswith('cryptography.'):
        raise ImportError('Optional gateway dependency absent')
    return original(name,*args,**kwargs)
builtins.__import__ = deny
from app.services import signed_gateway
from app.services.cloud_deployment import trusted_cloud_transport
assert not signed_gateway.verified_gateway_scope({})
"""
    root = Path(__file__).resolve().parents[2]
    import sys
    result = subprocess.run([sys.executable, "-c", script], cwd=root, env=dict(os.environ,
                            PYTHONPATH=str(root/"backend")), capture_output=True, timeout=10)
    assert result.returncode == 0

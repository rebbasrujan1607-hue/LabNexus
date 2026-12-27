"""Cloud agent transport/retry tests: synthetic network faults and mock HTTP."""
from dataclasses import replace
from pathlib import Path
from uuid import UUID
import json
import ssl
import sys

import httpx
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from agent import cloud_failure_is_permanent, cloud_retry_delay
from client import LabNexusClient
from config import AgentConfig, load_config

ORIGIN="https://monitoring.example.test"
TOKEN="A"*43


def config(**changes):
    return replace(AgentConfig(server_url=ORIGIN,computer_code="TEST-1",agent_token=TOKEN,
                               credential_origin=ORIGIN,expected_computer_id=1,runtime_mode="cloud"),**changes)


@pytest.mark.parametrize("changes", [
    {"server_url":"http://127.0.0.1"}, {"server_url":"https://127.0.0.1"},
    {"server_url":"https://device.local"}, {"server_url":"https://192.168.0.10"},
    {"server_url":"https://monitoring.example.test/path"}, {"server_url":"https://user@monitoring.example.test"},
    {"cloud_test_ca_bundle":"test.pem"}, {"ca_bundle":"lan.pem"},
    {"credential_origin":"https://another.example.test"}, {"agent_token":"short"},
    {"application_icons_enabled":True}, {"report_hostname":"true"}])
def test_insecure_configuration(changes):
    with pytest.raises(ValueError):
        config(**changes)


def test_private_config_and_env_overrides(tmp_path,monkeypatch):
    tmp_path.chmod(0o700)
    path=tmp_path/"config.json"
    path.write_text(json.dumps({"server_url":ORIGIN,"computer_code":"TEST-1","agent_token":TOKEN,
                                "credential_origin":ORIGIN,"expected_computer_id":1,"runtime_mode":"cloud"}))
    path.chmod(0o644)
    with pytest.raises(ValueError):
        load_config(path)
    path.chmod(0o600)
    assert load_config(path).agent_token==TOKEN
    assert TOKEN not in repr(load_config(path))
    monkeypatch.setenv("LABNEXUS_SERVER_URL","https://attacker.example.test")
    with pytest.raises(ValueError):
        load_config(path)


def test_cloud_reachability_uses_backend_and_public_tls():
    c=config()
    assert c.network_test_host=="monitoring.example.test" and c.network_test_port==443
    client=LabNexusClient(c)
    assert client.verify.verify_mode==ssl.CERT_REQUIRED and client.verify.check_hostname
    assert client.verify.minimum_version >= ssl.TLSVersion.TLSv1_2
    with client._http_client() as http:
        assert http.trust_env is False and http.follow_redirects is False


def test_redirect_does_not_forward_token(monkeypatch):
    client=LabNexusClient(config())
    seen=[]
    def handler(request):
        seen.append(request)
        return httpx.Response(307,headers={"Location":"https://untrusted.example.test/collect"})
    monkeypatch.setattr(client,"_http_client",lambda: httpx.Client(transport=httpx.MockTransport(handler),follow_redirects=False))
    with pytest.raises(httpx.HTTPStatusError) as caught:
        client.send_heartbeat({"name":"Linux","version":"test","architecture":"test"})
    assert cloud_failure_is_permanent(caught.value)
    assert len(seen)==1 and seen[0].url.host=="monitoring.example.test"


def test_timeout_retry_reuses_report_and_reconnects(monkeypatch):
    client=LabNexusClient(config())
    seen=[]
    def handler(request):
        seen.append(json.loads(request.content))
        if len(seen)==1:
            raise httpx.ReadTimeout("simulated connection lost")
        return httpx.Response(200,json={"accepted":1})
    monkeypatch.setattr(client,"_http_client",lambda: httpx.Client(transport=httpx.MockTransport(handler),follow_redirects=False))
    with pytest.raises(httpx.ReadTimeout) as caught:
        client.send_diagnostics([{"check_name":"cpu_usage"}],extended_monitoring_enabled=False)
    assert not cloud_failure_is_permanent(caught.value)
    assert client.send_diagnostics([{"check_name":"ram_usage"}],extended_monitoring_enabled=False)["accepted"]==1
    assert seen[0]==seen[1] and UUID(seen[0]["report_id"]).version==4
    client.send_diagnostics([{"check_name":"ram_usage"}],extended_monitoring_enabled=False)
    assert seen[2]["report_id"] != seen[0]["report_id"]


@pytest.mark.parametrize("status,permanent",[(401,True),(403,True),(404,True),(422,True),(429,False),(500,False),(503,False)])
def test_retry_classification(status,permanent):
    request=httpx.Request("POST", ORIGIN)
    error=httpx.HTTPStatusError("synthetic failure",request=request,response=httpx.Response(status,request=request,headers={"Retry-After":"120"}))
    assert cloud_failure_is_permanent(error)==permanent
    if status==429:
        assert cloud_retry_delay(1,60,error)>=120
    assert 2<=cloud_retry_delay(1,60)<=2.5
    assert 240<=cloud_retry_delay(100,60)<=300


def test_tls_failure_is_permanent():
    error=httpx.ConnectError("simulated certificate verification failure")
    error.__cause__=ssl.SSLCertVerificationError("untrusted test cert")
    assert cloud_failure_is_permanent(error)


def test_windows_credential_storage_uses_dpapi_not_plaintext(monkeypatch):
    # Exercise the encryption/decryption boundary without asserting native
    # Windows DPAPI/ACL behavior on this Linux test host.
    from types import SimpleNamespace
    import credential_store
    monkeypatch.setattr(credential_store, "os", SimpleNamespace(name="nt"))
    calls = []
    def fake_dpapi(data, protect):
        calls.append(protect)
        return b"opaque-synthetic-blob" if protect else TOKEN.encode()
    monkeypatch.setattr(credential_store, "_dpapi", fake_dpapi)
    values = {}
    credential_store.save_cloud_token(values, TOKEN)
    assert "agent_token" not in values and TOKEN not in values["agent_token_protected"]
    credential_store.load_cloud_token(values)
    assert values["agent_token"] == TOKEN and calls == [True, False]
    with pytest.raises(ValueError):
        credential_store.load_cloud_token({"agent_token":TOKEN})


def test_main_automatically_reconnects_and_stops_on_revocation(monkeypatch):
    import agent
    c = config()
    calls, sleeps = [], []
    class FakeClient:
        def __init__(self, _config):
            pass
        def prepare_cloud_icons(self, *_args):
            pass
        def send_cloud_report(self, *_args):
            calls.append("report")
            if len(calls) == 1:
                raise httpx.ConnectError("synthetic temporary outage")
            if len(calls) == 3:
                request = httpx.Request("POST", ORIGIN)
                raise httpx.HTTPStatusError("synthetic revoked", request=request,
                                      response=httpx.Response(401, request=request))
            return {"accepted":1}
    monkeypatch.setattr(agent, "load_config", lambda *_: c)
    monkeypatch.setattr(agent, "LabNexusClient", FakeClient)
    monkeypatch.setattr(agent, "_acquire_instance_lock", lambda *_: True)
    monkeypatch.setattr(agent, "collect_diagnostics", lambda *_: ({"name":"Linux"}, []))
    monkeypatch.setattr(agent, "collect_advanced", lambda *_: None)
    monkeypatch.setattr(agent, "collect_application_icons", lambda *_: None)
    monkeypatch.setattr(agent.time, "sleep", sleeps.append)
    monkeypatch.setattr(sys, "argv", ["agent.py"])
    agent.main()
    assert calls == ["report", "report", "report"]
    assert len(sleeps)==2 and 2<=sleeps[0]<=2.5 and c.check_interval_seconds<=sleeps[1]<=c.check_interval_seconds*1.05


def test_duplicate_process_lock(tmp_path):
    import subprocess
    import os
    if os.name == "nt":
        pytest.skip("Native Windows lock verification is deferred")
    # First child holds the real lock; its own child must fail to acquire it.
    path = tmp_path / "config.json"
    path.write_text("{}")
    program = """
import subprocess, sys
from agent import _acquire_instance_lock
assert _acquire_instance_lock(sys.argv[1])
code = 'import sys; from agent import _acquire_instance_lock; sys.exit(int(_acquire_instance_lock(sys.argv[1])))'
subprocess.run([sys.executable, '-c', code, sys.argv[1]], check=True)
"""
    env = {**os.environ,"PYTHONPATH":str(Path(__file__).resolve().parents[1])}
    subprocess.run([sys.executable,"-c",program,str(path)],check=True,env=env,timeout=15)


def test_combined_delta_retry_and_resync(monkeypatch):
    import json
    from client import LabNexusClient
    c=LabNexusClient(config(extended_monitoring_enabled=True))
    calls=[]
    def handler(path, payload):
        calls.append(json.loads(json.dumps(payload)))
        if len(calls)==2:
            raise httpx.ReadTimeout("synthetic lost response")
        if len(calls)==4:
            request=httpx.Request("POST",ORIGIN)
            response=httpx.Response(409,request=request,json={"error":{"code":"inventory_refresh_required"}})
            raise httpx.HTTPStatusError("resync",request=request,response=response)
        return {"accepted":1,"inventory_digest":payload.get("inventory_digest")}
    monkeypatch.setattr(c,"_post",handler)
    os_info={"name":"Linux","version":"test","architecture":"test"}
    telemetry={"software":[{"name":"Test","category":"desktop","source":"installed","_application_id":"private"}]}
    c.send_cloud_report(os_info,[{}],telemetry)
    assert calls[0]["telemetry"]["software"]==[{"name":"Test","category":"desktop","source":"installed"}]
    with pytest.raises(httpx.ReadTimeout):
        c.send_cloud_report(os_info,[{}],telemetry)
    c.send_cloud_report(os_info,[{"new":"collection"}],telemetry)
    assert calls[1]==calls[2] and "software" not in calls[1]["telemetry"]
    c.send_cloud_report(os_info,[{}],telemetry)
    assert "software" not in calls[3]["telemetry"] and "software" in calls[4]["telemetry"]
    assert calls[3]["report_id"]!=calls[4]["report_id"]

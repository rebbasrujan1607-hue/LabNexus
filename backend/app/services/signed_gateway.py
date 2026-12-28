"""Authenticated application-layer ingress, independent of Render network topology.

Only the gateway can create a valid envelope. The original method, target,
selected headers and exact body are inside a MACed binary frame, not inferred
from proxy headers. The frame is consumed once in existing PostgreSQL rate state
before any active request is dispatched.
"""
import asyncio
import hashlib
import hmac
import json
import re
import time
from dataclasses import dataclass
from secrets import token_bytes
from urllib.parse import unquote_to_bytes, urlsplit

from sqlalchemy import delete, text
from sqlalchemy.dialects.postgresql import insert
from starlette.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from app.models import CloudRateBucket

GATEWAY_PATH = "/_labnexus_ingress/v1"
MAC_HEADER = b"x-labnexus-ingress-mac"
RESPONSE_HEADER = b"x-labnexus-ingress-response"
MAX_METADATA = 32768
MAX_BODY = 1024 * 1024
AEAD_OVERHEAD = 12 + 16  # AES-GCM 96-bit nonce and 128-bit tag.
MAX_FRAME = 4 + MAX_METADATA + MAX_BODY + AEAD_OVERHEAD
MAX_RESPONSE_BODY = 4 * 1024 * 1024
MAX_RESPONSE_FRAME = 4 + MAX_METADATA + MAX_RESPONSE_BODY + AEAD_OVERHEAD
FRESH_SECONDS = 120  # Includes Free instance wake-up. Durable replay protection.
GLOBAL_LIMIT = 600  # Shared pilot ingress budget per DB-clock minute.
DOMAIN = b"LabNexus signed ingress v1\0"
_GATEWAY_SCOPE_KEY = "labnexus.signed_gateway"
_VERIFIED = object()

METHODS = frozenset({"GET", "HEAD", "OPTIONS", "POST", "PATCH", "DELETE"})
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
HEADERS = frozenset({
    "accept", "content-type", "cookie", "authorization", "origin",
    "sec-fetch-site", "sec-fetch-mode", "sec-fetch-dest", "sec-fetch-user",
    "x-csrf-token", "x-labnexus-student-access", "if-none-match",
    "if-modified-since", "if-range", "range", "user-agent",
})
SINGLE_VALUES = HEADERS - {"accept", "if-none-match", "if-modified-since", "if-range", "user-agent"}
RESPONSE_HEADERS = frozenset({
    "content-type", "content-disposition", "content-language", "etag", "last-modified",
    "accept-ranges", "content-range", "retry-after", "allow", "vary", "www-authenticate",
    "content-security-policy", "x-content-type-options", "x-frame-options", "referrer-policy",
    "permissions-policy", "strict-transport-security", "set-cookie", "content-encoding",
    "x-labnexus-computer-id", "x-labnexus-server-url",
})
_FIELDS = {"v", "active", "issued", "nonce", "public_origin", "upstream_origin",
           "method", "path", "query", "headers"}


@dataclass(frozen=True)
class Envelope:
    issued: int
    nonce: str
    method: str
    path: str
    raw_path: bytes
    query: bytes
    headers: tuple
    body: bytes


def _strict_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON field")
        result[key] = value
    return result


def _ascii_target(value, *, path):
    if not isinstance(value, str) or len(value) > 4096 or not re.fullmatch(r"[\x21-\x7e]*", value):
        raise ValueError("invalid target")
    if "#" in value or "\\" in value or re.search(r"%(?![0-9a-fA-F]{2})", value):
        raise ValueError("ambiguous target")
    if not path:
        return value.encode("ascii")
    if not value.startswith("/") or value.startswith("//") or "?" in value or re.search(r"%2f|%5c", value, re.I):
        raise ValueError("ambiguous path")
    decoded = unquote_to_bytes(value).decode("utf-8", errors="strict")
    if (any(ord(ch) < 32 or ord(ch) == 127 for ch in decoded)
            or any(segment in {".", ".."} for segment in decoded.split("/"))
            or decoded == GATEWAY_PATH):
        raise ValueError("invalid internal path")
    return decoded, value.encode("ascii")


def _valid_headers(value):
    if not isinstance(value, list) or len(value) > len(HEADERS):
        raise ValueError("invalid headers")
    seen = set()
    result = []
    for pair in value:
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError("invalid header")
        name, content = pair
        if (not isinstance(name, str) or name not in HEADERS or name in seen
                or not isinstance(content, str) or len(content) > 8192
                or not re.fullmatch(r"[\x20-\x7e]*", content)
                or content != content.strip()):
            raise ValueError("invalid header")
        # Fetch Headers can coalesce duplicates. Never accept a coalesced
        # security-sensitive field. Valid accept/ETag lists remain supported.
        if name in SINGLE_VALUES and "," in content:
            raise ValueError("ambiguous header")
        if name == "cookie":
            names = [part.split("=", 1)[0].strip() for part in content.split(";")]
            if any(not item for item in names) or len(names) != len(set(names)):
                raise ValueError("ambiguous cookie")
        seen.add(name)
        result.append((name.encode("ascii"), content.encode("ascii")))
    return tuple(result)


def _key(secret, label):
    """Independent 256-bit keys from an independently random 256-bit master."""
    return hmac.new(secret, DOMAIN + label, hashlib.sha256).digest()


def _secret(settings):
    secret = bytes.fromhex(settings.cloud_signed_gateway_secret.get_secret_value())
    if len(secret) != 32:
        raise ValueError("invalid gateway key")
    return secret


def _seal(secret, label, aad, plaintext):
    # Vercel demo uses its smaller root requirements and never invokes this.
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    iv = token_bytes(12)
    return iv + AESGCM(_key(secret, label)).encrypt(iv, plaintext, aad)


def _open(secret, label, aad, ciphertext):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if len(ciphertext) < AEAD_OVERHEAD:
        raise ValueError("invalid ciphertext")
    return AESGCM(_key(secret, label)).decrypt(ciphertext[:12], ciphertext[12:], aad)


def _response_frame(status, headers, body, settings, request_mac):
    # Authenticated response status, selected headers and body; request MAC
    # binding prevents swapping a response from another/replayed request.
    if not 200 <= status <= 599 or len(body) > MAX_RESPONSE_BODY:
        raise ValueError("invalid response")
    selected = []
    for name, value in headers:
        name = name.decode("ascii").lower()
        if name in RESPONSE_HEADERS:
            selected.append([name, value.decode("latin-1")])
    metadata = json.dumps({"v": 1, "status": status, "headers": selected},
                          separators=(",", ":")).encode("utf-8")
    if not 1 <= len(metadata) <= MAX_METADATA:
        raise ValueError("invalid response metadata")
    plaintext = len(metadata).to_bytes(4, "big") + metadata + body
    return _seal(_secret(settings), b"response-aead", DOMAIN + b"response\0" + bytes.fromhex(request_mac.decode()), plaintext)


def decode_envelope(frame, mac, settings, *, now=None):
    """Authenticate exact bytes before parsing any metadata; no raw failures escape."""
    if len(frame) < 4 + AEAD_OVERHEAD or len(frame) > MAX_FRAME or not re.fullmatch(rb"[0-9a-f]{64}", mac):
        raise ValueError("invalid gateway frame")
    secret = _secret(settings)
    if not hmac.compare_digest(
        hmac.new(_key(secret, b"request-mac"), DOMAIN + frame, hashlib.sha256).hexdigest().encode("ascii"), mac
    ):
        raise ValueError("invalid gateway MAC")
    # The origin sees no staff cookie, agent secret, path or institutional body
    # until both the MAC and authenticated decryption succeed.
    try:
        frame = _open(secret, b"request-aead", DOMAIN + b"request", frame)
    except Exception:
        raise ValueError("invalid gateway ciphertext") from None
    size = int.from_bytes(frame[:4], "big")
    if not 1 <= size <= MAX_METADATA or 4 + size > len(frame):
        raise ValueError("invalid frame length")
    meta = json.loads(frame[4:4 + size].decode("utf-8", errors="strict"), object_pairs_hook=_strict_object)
    if not isinstance(meta, dict) or set(meta) != _FIELDS or type(meta["v"]) is not int or meta["v"] != 1:
        raise ValueError("invalid gateway metadata")
    # Parked envelopes cannot be replayed after activation, even if the key stays the same.
    if type(meta["active"]) is not bool or meta["active"] != settings.cloud_hosted_enabled:
        raise ValueError("gateway activation state mismatch")
    if meta["public_origin"] != settings.app_public_base_url or meta["upstream_origin"] != settings.cloud_signed_gateway_upstream:
        raise ValueError("wrong gateway audience")
    issued, nonce = meta["issued"], meta["nonce"]
    # Trust neither an arbitrary client clock nor any forwarding header.
    if type(issued) is not int or abs((int(time.time()) if now is None else now) - issued) > FRESH_SECONDS:
        raise ValueError("stale gateway")
    if not isinstance(nonce, str) or not re.fullmatch(r"[0-9a-f]{32}", nonce):
        raise ValueError("invalid nonce")
    method = meta["method"]
    if not isinstance(method, str) or method not in METHODS:
        raise ValueError("invalid method")
    path, raw_path = _ascii_target(meta["path"], path=True)
    query = _ascii_target(meta["query"], path=False)
    headers = _valid_headers(meta["headers"])
    body = frame[4 + size:]
    if len(body) > MAX_BODY or (method in SAFE_METHODS and body):
        raise ValueError("invalid body")
    return Envelope(issued, nonce, method, path, raw_path, query, headers, body)


def _digest(label):
    return hashlib.sha256(DOMAIN + label).hexdigest()


def claim_gateway_nonce(engine, issued, nonce):
    """Atomically enforce global budget and single use across workers/restarts.

    Reuses the existing cloud_rate_buckets table, with independent domain
    separated keys. Exact signed issuance minute is the nonce row's window;
    the existing 10-minute cleanup cannot remove a still-valid 120s nonce.
    Only a verified frame calls this function. No plaintext identities stored.
    """
    if engine.dialect.name != "postgresql":
        raise RuntimeError("Gateway replay store unavailable")
    with engine.begin() as conn:
        now = int(conn.scalar(text("SELECT floor(extract(epoch FROM clock_timestamp()))")))
        if abs(now - issued) > FRESH_SECONDS:
            return "expired"
        window = now // 60
        budget = insert(CloudRateBucket).values(key=_digest(b"global"), window_start=window, hits=1)
        budget = budget.on_conflict_do_update(
            index_elements=["key", "window_start"], set_={"hits": CloudRateBucket.hits + 1},
            where=CloudRateBucket.hits < GLOBAL_LIMIT,
        ).returning(CloudRateBucket.hits)
        if conn.scalar(budget) is None:
            return "rate_limited"
        claim = insert(CloudRateBucket).values(
            key=_digest(b"nonce\0" + bytes.fromhex(nonce)), window_start=issued // 60, hits=1,
        ).on_conflict_do_nothing(index_elements=["key", "window_start"]).returning(CloudRateBucket.hits)
        if conn.scalar(claim) is None:
            return "replay"
        conn.execute(delete(CloudRateBucket).where(CloudRateBucket.window_start < window - 10))
        return "accepted"


def verified_gateway_scope(scope):
    return scope.get(_GATEWAY_SCOPE_KEY) is _VERIFIED


class SignedGatewayMiddleware:
    """Outermost application ingress. No other route sees an unsigned request."""
    def __init__(self, app, *, settings_reader, nonce_claim):
        self.app = app
        self.settings_reader = settings_reader
        self.nonce_claim = nonce_claim

    async def __call__(self, scope, receive, send):
        if scope["type"] not in {"http", "websocket"}:
            return await self.app(scope, receive, send)
        settings = self.settings_reader()
        if not settings.cloud_signed_gateway_enabled:
            return await self.app(scope, receive, send)
        if scope["type"] == "websocket":
            return await send({"type": "websocket.close", "code": 1008})

        # Defensive checks even if Settings validation was bypassed.
        exclusive = (settings.is_hosted_cloud and not settings.cloud_render_free_ingress
                     and not settings.cloud_render_unverified_plan_diagnostic
                     and not settings.cloud_connectivity_diagnostic and not settings.cloud_trusted_proxy_cidrs)
        active = exclusive and settings.cloud_hosted_enabled and getattr(
            scope["app"].state, "hosted_cloud_ready", False
        )

        async def encrypted_response(status, headers, body, request_mac):
            try:
                data = _response_frame(status, headers, body, settings, request_mac)
            except Exception:
                return await reject(502)  # No authenticated response possible.
            await send({"type": "http.response.start", "status": 200, "headers": [
                (b"content-type", b"application/octet-stream"),
                (b"cache-control", b"private, no-store"), (b"pragma", b"no-cache"),
                (b"content-length", str(len(data)).encode()),
                (RESPONSE_HEADER, b"v1"),
            ]})
            await send({"type": "http.response.body", "body": data, "more_body": False})

        async def reject(status, *, verified=False):
            headers = {"Cache-Control": "private, no-store", "Pragma": "no-cache",
                       "Strict-Transport-Security": "max-age=31536000",
                       "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"}
            if status == 429:
                headers["Retry-After"] = "60"
            response = JSONResponse(
                {"error": {"code": "cloud_boundary", "message": "Cloud ingress unavailable."}},
                status_code=status, headers=headers,
            )
            if verified:
                return await encrypted_response(status, response.raw_headers, response.body, macs[0])
            await response(scope, receive, send)

        raw_headers = scope.get("headers", [])
        def values(name):
            return [value for key, value in raw_headers if key.lower() == name]

        macs = values(MAC_HEADER)
        lengths = values(b"content-length")
        expected_host = urlsplit(settings.cloud_signed_gateway_upstream).netloc.encode("ascii")
        transport_candidate = (
            exclusive and scope["method"] == "POST" and scope.get("raw_path") == GATEWAY_PATH.encode()
            and scope["path"] == GATEWAY_PATH and not scope.get("query_string")
            and values(b"host") == [expected_host]
            and values(b"content-type") == [b"application/octet-stream"]
            and not values(b"content-encoding")
            and len(macs) == 1 and re.fullmatch(rb"[0-9a-f]{64}", macs[0])
            and (not lengths or (len(lengths) == 1 and re.fullmatch(rb"[0-9]{1,8}", lengths[0])
                                 and int(lengths[0]) <= MAX_FRAME))
            and not (lengths and values(b"transfer-encoding"))
        )
        if not transport_candidate:
            return await reject(403 if active else 503)

        try:
            buffer = bytearray()
            async with asyncio.timeout(15):
                while True:
                    message = await receive()
                    if message["type"] != "http.request":
                        raise ValueError("interrupted frame")
                    chunk = message.get("body", b"")
                    if len(buffer) + len(chunk) > MAX_FRAME:
                        return await reject(413 if active else 503)
                    buffer.extend(chunk)
                    if not message.get("more_body", False):
                        break
            if lengths and int(lengths[0]) != len(buffer):
                raise ValueError("incomplete frame")
            envelope = decode_envelope(bytes(buffer), macs[0], settings)
        except Exception:
            # Never expose frame, MAC, secret, body, endpoint or exception.
            return await reject(403 if active else 503)

        # Inactive signed handshake: validate proof, but no replay write,
        # application route, database connection or activation. The response
        # marker lets the gateway distinguish a successful parked handshake.
        if not active:
            return await reject(503, verified=True)

        try:
            decision = await run_in_threadpool(self.nonce_claim, envelope.issued, envelope.nonce)
        except Exception:
            return await reject(503, verified=True)
        if decision != "accepted":
            return await reject(429 if decision == "rate_limited" else 403, verified=True)

        public_host = urlsplit(settings.app_public_base_url).netloc
        inner = dict(scope, method=envelope.method, path=envelope.path, raw_path=envelope.raw_path,
                     query_string=envelope.query, scheme="https", server=(public_host, 443),
                     root_path="", headers=[(b"host", public_host.encode("ascii")),
                         (b"content-length", str(len(envelope.body)).encode("ascii")), *envelope.headers])
        inner[_GATEWAY_SCOPE_KEY] = _VERIFIED
        inner["state"] = dict(scope.get("state", {}))
        # FileResponse must stream bytes through the encrypting wrapper, not
        # use an ASGI direct-path extension that bypasses our response bound.
        inner["extensions"] = {k: v for k, v in scope.get("extensions", {}).items()
                               if k != "http.response.pathsend"}
        sent_body = False

        async def inner_receive():
            nonlocal sent_body
            if not sent_body:
                sent_body = True
                return {"type": "http.request", "body": envelope.body, "more_body": False}
            return await receive()

        captured_status = None
        captured_headers = []
        captured_body = bytearray()
        overflow = False
        completed = False

        async def inner_send(message):
            nonlocal captured_status, captured_headers, overflow, completed
            if message["type"] == "http.response.start":
                captured_status = message["status"]
                captured_headers = message.get("headers", [])
            elif message["type"] == "http.response.body":
                chunk = message.get("body", b"")
                if len(captured_body) + len(chunk) > MAX_RESPONSE_BODY:
                    overflow = True
                elif not overflow:
                    captured_body.extend(chunk)
                completed = not message.get("more_body", False)
            else:
                overflow = True

        try:
            await self.app(inner, inner_receive, inner_send)
        except Exception:
            # A mutation might already have committed; no response replay,
            # no automatic retry, and no raw exception or partial body.
            return await reject(502, verified=True)
        if overflow or not completed or captured_status is None:
            return await reject(502, verified=True)
        return await encrypted_response(captured_status, captured_headers, bytes(captured_body), macs[0])

"""Exercise the full demo in a separate process and database, with a mock provider."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap


def test_isolated_full_application():
    root = Path(__file__).resolve().parents[2]
    program = textwrap.dedent("""
        import asyncio, json, os
        from pathlib import Path
        import httpx
        from app.full_demo import create_full_demo
        from app.services.password_hash import hash_password
        directory = Path(os.environ["TEST_DEMO_DIRECTORY"])
        os.environ["GROQ_DEVELOPER_ELIGIBILITY_CONFIRMED"] = "false"
        try:
            create_full_demo(directory, "test-hash")
            raise AssertionError("Missing eligibility must be rejected")
        except RuntimeError:
            pass
        os.environ["GROQ_DEVELOPER_ELIGIBILITY_CONFIRMED"] = "true"
        marker = directory / "existing-file"
        marker.write_text("test")
        try:
            create_full_demo(directory, "test-hash")
            raise AssertionError("Nonempty directories must be rejected")
        except RuntimeError:
            pass
        marker.unlink()
        app = create_full_demo(Path(os.environ["TEST_DEMO_DIRECTORY"]), hash_password("test-demo-password"))
        calls = []
        def provider(request):
            calls.append(json.loads(request.content))
            if len(calls) == 2:
                return httpx.Response(503)
            return httpx.Response(200, json={"model": "openai/gpt-oss-120b", "choices": [
                {"finish_reason": "stop", "message": {"content": "## Answer\\n\\nA mocked answer."}}]})
        app.state.full_demo_groq_transport = httpx.MockTransport(provider)
        async def run():
            async with app.router.lifespan_context(app):
                transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 1234))
                async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:18000",
                        headers={"Origin": "http://127.0.0.1:5174"}) as c:
                    assert (await c.get("/api/health")).status_code == 200
                    labs = (await c.get("/api/complaints/labs")).json()
                    assert len(labs) == 3
                    pcs = (await c.get(f"/api/complaints/labs/{labs[0]['id']}/computers")).json()
                    complaint = await c.post("/api/complaints", json={"lab_id": labs[0]["id"],
                        "computer_id": pcs[0]["id"], "category": "hardware", "description": "Sample mouse does not respond"})
                    assert complaint.status_code == 201, complaint.text
                    assert (await c.get("/api/dashboard")).status_code == 401
                    login = await c.post("/api/staff/session", json={"username": "faculty", "password": "test-demo-password"})
                    assert login.status_code == 200, login.text
                    ref = login.json()["consent_session_id"]
                    assert (await c.get("/api/dashboard")).json()["total_computers"] == 60
                    assert (await c.get("/api/voice/status")).json()["isolated_full_demo"]
                    assert (await c.get("/api/staff/accounts")).status_code == 403
                    assert (await c.post(f"/api/complaints/{complaint.json()['id']}/solve")).status_code == 403
                    assert (await c.get("/api/monitoring/status")).status_code == 403
                    assert (await c.post("/api/agent/heartbeat", json={})).status_code == 403
                    assert (await c.get("/api/computers/1/history")).status_code == 200
                    payload = {"text": "Explain cloud computing.", "external_ai_consent": True, "consent_session_id": ref}
                    assert (await c.post("/api/voice/interpret", json={"text": "Hello"})).status_code == 200
                    assert (await c.post("/api/voice/interpret", json={**payload, "consent_session_id": "0" * 64})).status_code == 401
                    assert (await c.post("/api/voice/interpret", json=payload, headers={"Origin": "https://example.test"})).status_code == 403
                    result = (await c.post("/api/voice/interpret", json=payload)).json()
                    assert result["source"] == "live_ai" and result["guidance"]["answer_source"] == "groq"
                    assert result["guidance"]["assistant_answer"] == "## Answer\\n\\nA mocked answer."
                    assert calls[0]["messages"][1]["content"] == payload["text"]
                    fallback = (await c.post("/api/voice/interpret", json=payload)).json()
                    assert fallback["source"] == "local_rules"
                    assert len(calls) == 2
                    assert (await c.delete("/api/staff/session")).status_code == 200
                    assert (await c.post("/api/voice/interpret", json=payload)).status_code == 401
                    admin = await c.post("/api/staff/session", json={"username": "admin", "password": "test-demo-password"})
                    assert admin.status_code == 200
                    assert (await c.post("/api/staff/labs", json={"lab_code": "NEW", "name": "Sample lab", "location": "Demo"})).status_code == 201
                    from app.database import SessionLocal
                    from app.models import Laboratory, Computer
                    from sqlalchemy import select, func
                    with SessionLocal() as db:
                        assert db.scalar(select(func.count()).select_from(Laboratory).where(Laboratory.is_demo.is_(False))) == 0
                        assert db.scalar(select(func.count()).select_from(Computer).where(Computer.is_demo.is_(False))) == 0
                remote = httpx.ASGITransport(app=app, client=("192.168.1.5", 1234))
                async with httpx.AsyncClient(transport=remote, base_url="http://127.0.0.1:18000") as c:
                    assert (await c.get("/api/health")).status_code == 403
        asyncio.run(run())
    """)
    with tempfile.TemporaryDirectory(prefix="labnexus-test-full-") as directory:
        env = {key: os.environ[key] for key in ("PATH", "HOME", "TMPDIR") if key in os.environ}
        env.update({"PYTHONPATH": str(root / "backend"), "TEST_DEMO_DIRECTORY": directory,
                    "APP_ENV": "test", "DEMO_MODE": "true", "PUBLIC_DEMO_ENABLED": "false",
                    "PREVIEW_AUTH_ENABLED": "false", "MONITORING_LAN_ENABLED": "false",
                    "LOCAL_TRUSTED_PROXY": "", "AI_PROVIDER": "disabled", "AI_TROUBLESHOOTING_ENABLED": "false",
                    "GROQ_API_KEY": "mock-only", "GROQ_MODEL": "openai/gpt-oss-120b",
                    "GROQ_TROUBLESHOOTING_ENABLED": "false", "GROQ_INSTITUTIONAL_APPROVAL_CONFIRMED": "false",
                    "GROQ_DEVELOPER_DEMO_ENABLED": "true", "GROQ_DEVELOPER_ELIGIBILITY_CONFIRMED": "true",
                    "GROQ_FREE_TIER_CONFIRMED": "true"})
        result = subprocess.run([sys.executable, "-c", program], env=env, cwd=root,
                                capture_output=True, text=True, timeout=120)
        assert result.returncode == 0, result.stderr[-4000:]

"""Standalone localhost-only developer app. Never included in the shared app."""
from collections import deque
from datetime import timedelta
from ipaddress import ip_address
from pathlib import Path
import os
import secrets
import tempfile
import time
from threading import Lock

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.database import create_database_engine, initialize_database
from app.models import StaffAccount, StaffSession
from app.models.base import utc_now
from app.schemas.voice import VoiceInterpretRequest, VoiceInterpretation
from app.services.developer_demo import DeveloperOpenGroqTroubleshooter, developer_configured
from app.services.staff_access import check_password, consent_session_metadata, token_hash, validate_groq_consent_session
from app.services.voice_interpretation import interpret_utterance

COOKIE = "labnexus_developer_demo"
ORIGIN = "http://127.0.0.1:5174"
HOSTS = {"127.0.0.1:18000", "127.0.0.1:5174"}


class Login(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=256)


def create_developer_app(settings, directory: Path, password_hash: str, *, transport=None):
    """Create only against a fresh private temporary directory, never the shared DB."""
    if not developer_configured(settings):
        raise RuntimeError("Developer demonstration is not explicitly authorized.")
    directory = Path(directory)
    if (directory.is_symlink() or not directory.is_dir()
            or not directory.resolve().is_relative_to(Path(tempfile.gettempdir()).resolve())
            or directory.stat().st_uid != os.getuid() or directory.stat().st_mode & 0o077
            or any(directory.iterdir()) or not password_hash):
        raise RuntimeError("A fresh private temporary directory and password hash are required.")
    from contextlib import asynccontextmanager

    engine = create_database_engine(f"sqlite:///{directory.resolve() / 'demo.sqlite'}")
    sessions = sessionmaker(bind=engine, expire_on_commit=False)

    @asynccontextmanager
    async def lifespan(_app):
        try:
            initialize_database(engine, demo_mode=True)
            with sessions.begin() as db:
                db.add(StaffAccount(username="developer", password_hash=password_hash, role="admin"))
            yield
        finally:
            engine.dispose()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    attempts = deque()
    attempt_lock = Lock()

    @app.middleware("http")
    async def local_boundary(request: Request, call_next):
        try:
            loopback = bool(request.client and ip_address(request.client.host).is_loopback)
        except ValueError:
            loopback = False
        if (not developer_configured(settings) or not loopback
                or request.headers.get("host") not in HOSTS
                or (request.method not in {"GET", "HEAD"} and request.headers.get("origin") != ORIGIN)):
            return JSONResponse({"detail": "Local developer access required."}, status_code=403,
                                headers={"Cache-Control": "no-store"})
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    def db_session():
        with sessions.begin() as db:
            yield db

    def developer(request: Request, db=Depends(db_session)):
        token = request.cookies.get(COOKIE, "")
        if not token or len(token) > 128:
            raise HTTPException(401, "Developer sign-in required.")
        account = db.scalar(select(StaffAccount).join(StaffSession, StaffSession.staff_id == StaffAccount.id)
                            .where(StaffSession.token_hash == token_hash(token),
                                   StaffSession.expires_at > utc_now(), StaffAccount.active.is_(True),
                                   StaffAccount.username == "developer"))
        if account is None:
            raise HTTPException(401, "Developer sign-in required.")
        return account

    @app.get("/api/developer-demo/status")
    def status():
        return {"available": True}

    @app.post("/api/staff/session")
    def login(payload: Login, response: Response, db=Depends(db_session)):
        with attempt_lock:
            now = time.monotonic()
            while attempts and attempts[0] <= now - 60:
                attempts.popleft()
            if len(attempts) >= 10:
                raise HTTPException(429, "Too many sign-in attempts. Try again later.")
            attempts.append(now)
        account = db.scalar(select(StaffAccount).where(StaffAccount.username == "developer"))
        if payload.username != "developer" or not account or not check_password(payload.password, account.password_hash):
            raise HTTPException(401, "Invalid developer credentials.")
        token = secrets.token_urlsafe(32)
        db.add(StaffSession(token_hash=token_hash(token), staff_id=account.id,
                            expires_at=utc_now() + timedelta(hours=1)))
        response.set_cookie(COOKIE, token, httponly=True, samesite="strict", path="/api", max_age=3600)
        return {"username": "developer", "role": "admin", **consent_session_metadata(db, token)}

    @app.get("/api/staff/session")
    def session(request: Request, account=Depends(developer), db=Depends(db_session)):
        return {"username": account.username, "role": "admin",
                **consent_session_metadata(db, request.cookies.get(COOKIE, ""))}

    @app.delete("/api/staff/session")
    def logout(request: Request, response: Response, account=Depends(developer), db=Depends(db_session)):
        row = db.get(StaffSession, token_hash(request.cookies.get(COOKIE, "")))
        if row and row.staff_id == account.id:
            db.delete(row)
        response.delete_cookie(COOKIE, path="/api", httponly=True, samesite="strict")
        return {"ok": True}

    @app.post("/api/voice/interpret", response_model=VoiceInterpretation)
    async def interpret(payload: VoiceInterpretRequest, request: Request, _account=Depends(developer), db=Depends(db_session)):
        if payload.computer_id or payload.laboratory_id or payload.fault_id or payload.context:
            raise HTTPException(400, "Use synthetic questions without record references.")
        if payload.external_ai_consent:
            validate_groq_consent_session(db, request.cookies.get(COOKIE, ""), payload.consent_session_id)
        return await interpret_utterance(
            db, payload, settings, allow_real=False,
            developer_groq_provider=DeveloperOpenGroqTroubleshooter(settings, transport))

    return app

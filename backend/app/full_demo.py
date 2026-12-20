"""Isolated full application runner. Never import the shared database before setup."""
from contextlib import asynccontextmanager
from ipaddress import ip_address
import os
from pathlib import Path
import sys
import tempfile

from app.config import Settings, get_settings
from app.services.developer_demo import developer_configured


def create_full_demo(directory: Path, password_hash: str):
    directory = Path(directory)
    if ("app.database" in sys.modules or directory.is_symlink() or not directory.is_dir()
            or not directory.resolve().is_relative_to(Path(tempfile.gettempdir()).resolve())
            or directory.stat().st_uid != os.getuid() or directory.stat().st_mode & 0o077
            or any(directory.iterdir()) or not password_hash):
        raise RuntimeError("A fresh private temporary directory and password hash are required.")
    if not developer_configured(Settings()):
        raise RuntimeError("Developer demonstration is not explicitly authorized.")

    # Set the database before importing any module that creates an engine.
    os.environ["DATABASE_URL"] = f"sqlite:///{directory.resolve() / 'full-demo.sqlite'}"
    os.environ["APP_PUBLIC_BASE_URL"] = "http://127.0.0.1:5174"
    os.environ["CORS_ORIGINS"] = "http://127.0.0.1:5174"
    os.environ["MONITORING_OPERATOR_TOKEN"] = ""
    get_settings.cache_clear()
    from app.main import app
    from app.database import SessionLocal
    from app.models import Laboratory, StaffAccount, StaffLab
    from sqlalchemy import select

    original_lifespan = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(application):
        async with original_lifespan(application):
            with SessionLocal.begin() as db:
                labs = list(db.scalars(select(Laboratory).where(Laboratory.is_demo.is_(True))))
                for username, role in (("admin", "admin"), ("faculty", "faculty"),
                                       ("lab-assistant", "lab_assistant")):
                    staff = StaffAccount(username=username, password_hash=password_hash, role=role)
                    db.add(staff)
                    db.flush()
                    if role != "admin":
                        db.add_all(StaffLab(staff_id=staff.id, lab_id=lab.id) for lab in labs)
            yield

    app.router.lifespan_context = lifespan
    app.state.isolated_full_demo = True

    @app.middleware("http")
    async def full_demo_boundary(request, call_next):
        try:
            local = bool(request.client and ip_address(request.client.host).is_loopback)
        except ValueError:
            local = False
        if (not local or request.headers.get("host") not in {"127.0.0.1:18000", "127.0.0.1:5174"}
                or (request.method not in {"GET", "HEAD", "OPTIONS"} and request.headers.get("origin") != "http://127.0.0.1:5174")
                or request.url.path.startswith(("/api/agent/", "/api/monitoring/"))):
            from fastapi.responses import JSONResponse
            return JSONResponse({"detail": "This operation is unavailable in the isolated demonstration."},
                                status_code=403, headers={"Cache-Control": "no-store"})
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    return app


if __name__ == "__main__":
    import uvicorn

    directory = os.environ.get("LABNEXUS_FULL_DEMO_DIRECTORY", "")
    if not directory:
        raise SystemExit("A private demonstration directory is required.")
    password_hash = sys.stdin.readline().strip()
    application = create_full_demo(Path(directory), password_hash)
    uvicorn.run(application, host="127.0.0.1", port=18000, proxy_headers=False, access_log=False)

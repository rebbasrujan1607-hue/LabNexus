"""Vercel FastAPI entrypoint for the LabNexus monorepo."""

from pathlib import Path
import sys

BACKEND_DIRECTORY = Path(__file__).resolve().parent / "backend"
if str(BACKEND_DIRECTORY) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIRECTORY))

from app.main import app  # noqa: E402

__all__ = ["app"]

#!/usr/bin/env python3
"""Start an isolated local developer demo after explicit configuration and sign-in."""
from getpass import getpass
from pathlib import Path
import os
import argparse
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import build_opener, ProxyHandler

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full-app", action="store_true", help="Open the isolated full LabNexus application")
    args = parser.parse_args()
    from app.config import Settings
    from app.services.developer_demo import developer_configured

    try:
        settings = (Settings(monitoring_lan_enabled=False, local_trusted_proxy=None)
                    if args.full_app else Settings())
    except ValueError:
        print("Backend configuration is invalid; no values were displayed.", file=sys.stderr)
        return 1
    if args.full_app:
        # This process is an explicit opt-in; never invent eligibility or free-tier confirmations.
        settings = settings.model_copy(update={"groq_developer_demo_enabled": True,
            "monitoring_lan_enabled": False, "local_trusted_proxy": None})
    if not developer_configured(settings):
        print("Developer demo is not explicitly authorized. See the developer demo guide.", file=sys.stderr)
        return 1
    for port in (18000, 5174):
        with socket.socket() as sock:
            try:
                sock.bind(("127.0.0.1", port))
            except OSError:
                print(f"Port {port} is unavailable. Stop the conflicting service or try later.", file=sys.stderr)
                return 1
    vite = ROOT / "frontend/node_modules/.bin/vite"
    if not vite.is_file() or not sys.stdin.isatty():
        print("Install frontend dependencies and run from an interactive terminal.", file=sys.stderr)
        return 1
    password = getpass("Choose a temporary developer sign-in password (12+ characters): ")
    if not 12 <= len(password) <= 256 or password != getpass("Confirm password: "):
        print("Passwords must match and contain 12–256 characters.", file=sys.stderr)
        return 1
    from app.services.password_hash import hash_password
    password_hash = hash_password(password)
    del password
    if args.full_app:
        return run_full_app(vite, password_hash)

    from app.developer_demo import create_developer_app
    import uvicorn

    with tempfile.TemporaryDirectory(prefix="labnexus-developer-") as directory:
        app = create_developer_app(settings, Path(directory), password_hash)
        # The frontend process does not need backend credentials or settings.
        env = {name: os.environ[name] for name in
               ("PATH", "HOME", "TMPDIR", "LANG", "LC_ALL", "TERM") if name in os.environ}
        frontend = subprocess.Popen(
            [str(vite), "--config", "vite.developer-demo.config.js"],
            cwd=ROOT / "frontend", env=env,
        )
        try:
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline and frontend.poll() is None:
                try:
                    with socket.create_connection(("127.0.0.1", 5174), timeout=0.5):
                        break
                except OSError:
                    time.sleep(0.2)
            else:
                print("The isolated frontend did not start.", file=sys.stderr)
                return 1
            print("Open http://127.0.0.1:5174/developer-demo.html and sign in as developer.")
            uvicorn.run(app, host="127.0.0.1", port=18000, proxy_headers=False, access_log=False)
        finally:
            if frontend.poll() is None:
                frontend.terminate()
                try:
                    frontend.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    frontend.kill()
                    frontend.wait()
    return 0


def run_full_app(vite, password_hash):
    """Run only owned child processes; all data lives in a fresh private directory."""
    with tempfile.TemporaryDirectory(prefix="labnexus-full-demo-") as directory:
        env = os.environ.copy()
        env.update({"LABNEXUS_FULL_DEMO_DIRECTORY": directory,
                    "GROQ_DEVELOPER_DEMO_ENABLED": "true",
                    "MONITORING_LAN_ENABLED": "false", "LOCAL_TRUSTED_PROXY": "",
                    "PYTHONPATH": str(ROOT / "backend")})
        backend = subprocess.Popen([sys.executable, "-m", "app.full_demo"], cwd=ROOT,
                                   env=env, stdin=subprocess.PIPE, text=True)
        frontend = None
        try:
            backend.stdin.write(password_hash + "\n")
            backend.stdin.close()
            opener = build_opener(ProxyHandler({}))
            deadline = time.monotonic() + 180
            while time.monotonic() < deadline and backend.poll() is None:
                try:
                    with opener.open("http://127.0.0.1:18000/api/health", timeout=2) as response:
                        if response.status == 200:
                            break
                except OSError:
                    pass
                time.sleep(0.3)
            else:
                print("The isolated backend did not become ready.", file=sys.stderr)
                return 1
            frontend_env = {name: os.environ[name] for name in
                ("PATH", "HOME", "TMPDIR", "LANG", "LC_ALL", "TERM") if name in os.environ}
            frontend = subprocess.Popen([str(vite), "--config", "vite.developer-demo.config.js"],
                cwd=ROOT / "frontend", env=frontend_env)
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline and frontend.poll() is None:
                try:
                    with opener.open("http://127.0.0.1:5174/", timeout=2) as response:
                        if response.status == 200:
                            break
                except OSError:
                    pass
                time.sleep(0.2)
            else:
                print("The isolated frontend did not become ready.", file=sys.stderr)
                return 1
            print("Open http://127.0.0.1:5174/ and sign in as admin, faculty, or lab-assistant.")
            print("Use the temporary password you chose. Ctrl+C stops this isolated demo.", flush=True)
            while backend.poll() is None and frontend.poll() is None:
                time.sleep(0.5)
            return 1
        except KeyboardInterrupt:
            return 0
        finally:
            for child in (frontend, backend):
                if child is not None and child.poll() is None:
                    child.terminate()
                    try:
                        child.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        child.wait()


if __name__ == "__main__":
    sys.exit(main())

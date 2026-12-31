"""Internal liveness only. No credentials, forwarded headers, proxies or redirects."""
import http.client
import json
import os
import sys


def expected(status, data, active):
    if not active:
        return status == 503 and data == {"error": {
            "code": "cloud_boundary", "message": "Hosted Cloud Mode is inactive."}}
    return (status == 200 and data.get("status") == "healthy"
            and data.get("application") == "LabNexus"
            and data.get("runtime_mode") == "cloud"
            and data.get("database") == "connected")


def check():
    active = os.environ.get("CLOUD_HOSTED_ENABLED", "false").lower() in {"1","yes","true","on"}
    conn = http.client.HTTPConnection("127.0.0.1", int(os.getenv("PORT", "10000")), timeout=3)
    try:
        headers = {}
        if active and os.getenv("CLOUD_RENDER_DIRECT_PILOT","").lower() in {"1","true","yes","on"}:
            headers["Host"] = "labnexus-cloud-pilot.onrender.com"
        conn.request("GET", "/api/health", headers=headers)
        response = conn.getresponse()
        data = response.read(4097)
        if len(data) > 4096 or response.getheader("Content-Type","").split(";")[0] != "application/json":
            return False
        return expected(response.status, json.loads(data), active)
    except (ValueError, AttributeError, OSError, http.client.HTTPException):
        return False
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(0 if check() else 1)

#!/usr/bin/env python3
"""Developer fixtures for the shared troubleshooting action registry."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.services.troubleshooting_registry import *  # Re-export for developer checks.


FIXTURES = {
    "python_path": {"actions": [{"action_id": "REOPEN_TERMINAL", "on_failure": None},
        {"action_id": "PY_VERSION", "on_failure": "PY_ENV_REVIEW"},
        {"action_id": "PY_ENV_REVIEW", "on_failure": None}]},
    "mysql_service": {"actions": [{"action_id": "MYSQL_SERVICE_STATUS", "on_failure": "MYSQL_SERVICE_REVIEW"},
        {"action_id": "MYSQL_SERVICE_REVIEW", "on_failure": None}]},
    "jupyter_start": {"actions": [{"action_id": "JUPYTER_ERROR", "on_failure": "JUPYTER_PY_VERSION"},
        {"action_id": "JUPYTER_PY_VERSION", "on_failure": "JUPYTER_REVIEW"},
        {"action_id": "JUPYTER_REVIEW", "on_failure": None}]},
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--example", choices=FIXTURES, required=True)
    args = parser.parse_args()
    result, metadata = resolve(json.dumps(FIXTURES[args.example]),
                               operating_system="windows", scenario=args.example)
    print(json.dumps({"response": result.model_dump(), "metadata": metadata}, indent=2))


if __name__ == "__main__":
    main()

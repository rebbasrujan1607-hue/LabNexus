"""Explicit local provisioning command for an isolated monitoring pilot agent."""

import argparse
import secrets
from hashlib import sha256

from sqlalchemy import select

from app.database import SessionLocal, initialize_database
from app.models import AgentCredential, Computer, Laboratory


def provision(computer_code: str, lab_code: str, lab_name: str) -> tuple[str, str]:
    initialize_database(demo_mode=False)
    token = secrets.token_urlsafe(32)
    with SessionLocal.begin() as db:
        lab = db.scalar(select(Laboratory).where(Laboratory.lab_code == lab_code, Laboratory.is_demo.is_(False)))
        if lab is None:
            lab = Laboratory(lab_code=lab_code, name=lab_name, location="Local authorized monitoring pilot", description="Real device pilot; not a sample laboratory.", is_demo=False)
            db.add(lab)
            db.flush()
        computer = db.scalar(select(Computer).where(Computer.lab_id == lab.id, Computer.pc_code == computer_code))
        if computer is None:
            computer = Computer(lab_id=lab.id, pc_code=computer_code, status="unchecked", is_demo=False)
            db.add(computer)
            db.flush()
        if computer.is_demo:
            raise ValueError("Refusing to provision an agent for a demonstration computer.")
        existing = db.scalar(select(AgentCredential).where(AgentCredential.computer_id == computer.id))
        if existing is not None:
            raise ValueError("This computer already has an agent credential. Deactivate/revoke it before reprovisioning.")
        db.add(AgentCredential(computer_id=computer.id, token_hash=sha256(token.encode()).hexdigest(), is_active=True))
    return computer_code, token


def main() -> None:
    parser = argparse.ArgumentParser(description="Register a real computer in the local LabNexus monitoring pilot.")
    parser.add_argument("--computer-code", default="DEV-MAC-01")
    parser.add_argument("--lab-code", default="LOCAL-PILOT")
    parser.add_argument("--lab-name", default="Local Monitoring Pilot")
    args = parser.parse_args()
    code, token = provision(args.computer_code, args.lab_code, args.lab_name)
    print(f"Registered {code} with a per-computer credential.")
    print("Store this token in the agent's local secret environment. It is shown only once:")
    print(token)


if __name__ == "__main__":
    main()

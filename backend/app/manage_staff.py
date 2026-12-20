"""Provision the first local administrator interactively. Never put passwords in argv."""
import argparse
from getpass import getpass
import re

from sqlalchemy import select

from app.config import get_settings
from app.database import SessionLocal, initialize_database
from app.models import StaffAccount
from app.services.staff_access import hash_password


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("username")
    args = parser.parse_args()
    if get_settings().app_env.lower() not in {"development", "dev", "test"}:
        parser.error("Local development installation required.")
    if not re.fullmatch(r"[a-zA-Z0-9_.-]{3,80}", args.username):
        parser.error("Use 3–80 letters, digits, dots, underscores or hyphens.")
    password = getpass("New administrator password (12+ characters): ")
    if not 12 <= len(password) <= 256 or password != getpass("Confirm password: "):
        parser.error("Passwords must match and contain 12–256 characters.")
    initialize_database()
    with SessionLocal.begin() as db:
        if db.scalar(select(StaffAccount.id).where(StaffAccount.username == args.username)):
            parser.error("Account already exists; no changes made.")
        db.add(StaffAccount(username=args.username, password_hash=hash_password(password), role="admin"))
    print("Administrator created.")


if __name__ == "__main__":
    main()

"""Explicitly reset one deterministic local demo account and revoke its sessions."""

import argparse
import getpass
import os
import re
import sys

from sqlalchemy import func, text, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.database import get_engine
from app.models import LoginSession, Membership, User
from app.passwords import hash_password
from app.settings import load_settings
from scripts.seed_demo import ident


def reset_password(db: Session, login: str, password: str) -> None:
    match = re.fullmatch(
        r"(north|south)\.(operator[1-4]|reviewer[1-2]|auditor1)@example\.invalid",
        login,
    )
    if not match or not 16 <= len(password) <= 1024:
        raise ValueError("Invalid demo account or password length")
    region, key = match.groups()
    user = db.get(User, ident("user", region, key))
    membership = db.get(Membership, ident("membership", region, key))
    if (
        user is None
        or user.login != login
        or membership is None
        or membership.user_id != user.id
        or membership.tenant_id != ident("tenant", region, "root")
    ):
        raise ValueError("Demo account does not match the expected identity")
    user.password_hash = hash_password(password)
    db.execute(
        update(LoginSession)
        .where(LoginSession.user_id == user.id, LoginSession.revoked_at.is_(None))
        .values(revoked_at=func.now())
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("login", help="Synthetic demo login to reset")
    args = parser.parse_args()
    load_settings()
    if os.getenv("APP_ENV", "development") != "development":
        raise SystemExit("Reset requires APP_ENV=development")
    try:
        with Session(get_engine()) as db, db.begin():
            target = db.execute(text(
                "SELECT current_database(), inet_server_addr()::text, inet_server_port()"
            )).one()
            if target != ("intentlock_dev", "127.0.0.1/32", 5433):
                raise ValueError("Reset requires local intentlock_dev on port 5433")
            password = getpass.getpass("New password (at least 16 characters): ")
            if password != getpass.getpass("Confirm password: "):
                raise ValueError("Passwords did not match")
            reset_password(db, args.login, password)
        print("Demo password changed; existing sessions for this account were revoked.")
    except (SQLAlchemyError, ValueError):
        print("Reset failed; no changes committed.", file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()

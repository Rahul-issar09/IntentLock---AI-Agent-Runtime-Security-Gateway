"""Create a fictional local account in an existing tenant, without logging secrets."""

import getpass
import sys

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.database import get_engine
from app.models import Membership, Tenant, User
from app.passwords import hash_password


def main():
    tenant_slug = input("Existing synthetic tenant slug: ").strip()
    login = input("Fictional login ending in @example.invalid: ").strip()
    team = input("Synthetic team name: ").strip()
    if (
        not login.endswith("@example.invalid")
        or not tenant_slug
        or not team
        or len(login) > 200
        or len(team) > 80
    ):
        raise SystemExit("Invalid synthetic account details")
    password = getpass.getpass("New synthetic password: ")
    if len(password) < 12 or len(password) > 1024:
        raise SystemExit("Password must be 12–1024 characters")
    try:
        with Session(get_engine()) as db, db.begin():
            tenant = db.scalar(select(Tenant).where(Tenant.slug == tenant_slug))
            if (
                tenant is None
                or db.scalar(select(User.id).where(User.login == login)) is not None
            ):
                raise SystemExit("Tenant unavailable or login already exists")
            user = User(login=login, password_hash=hash_password(password))
            db.add(user)
            db.flush()
            db.add(Membership(tenant_id=tenant.id, user_id=user.id, team=team))
        print("Synthetic account created")
    except SQLAlchemyError:
        print("Account creation failed", file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()

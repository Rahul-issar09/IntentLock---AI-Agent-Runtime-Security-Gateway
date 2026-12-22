"""Explicit, non-destructive synthetic demo seed; never run on application startup."""

import getpass
import os
import sys
from collections.abc import Callable
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.authorization import provision_role_definitions
from app.database import get_engine
from app.models import (
    Agent,
    AgentScope,
    Contact,
    InternalNote,
    Membership,
    MembershipRole,
    Permission,
    Role,
    SecurityPolicy,
    SupportCase,
    Tenant,
    User,
)
from app.passwords import hash_password
from app.settings import load_settings


def ident(kind: str, tenant: str, key: str):
    return uuid5(NAMESPACE_URL, f"intentlock-demo-v1/{tenant}/{kind}/{key}")


def existing_or_add(db, model, identifier, expected, values):
    row = db.get(model, identifier)
    if row is None:
        row = model(id=identifier, **values)
        db.add(row)
        db.flush()
    for field, value in expected.items():
        if getattr(row, field) != value:
            raise ValueError("A demo identifier conflicts with existing data")
    return row


def seed_demo(db: Session, password: str | Callable[[str], str]) -> None:
    """Add missing deterministic fixtures only; never rewrite existing rows."""
    if isinstance(password, str) and not 16 <= len(password) <= 1024:
        raise ValueError("A password of at least 16 characters is required")
    topics = (
        "Account assistance",
        "Subscription enquiry",
        "Billing enquiry",
        "Document request",
        "Technical support",
        "Contact information update",
        "Service request",
    )
    priorities = ("low", "normal", "high", "urgent")
    for region in ("north", "south"):
        slug = "intentlock-demo-" + region
        tenant_id = ident("tenant", region, "root")
        collision = db.scalar(select(Tenant.id).where(Tenant.slug == slug))
        if collision is not None and collision != tenant_id:
            raise ValueError("Demo tenant slug belongs to existing data")
        tenant = existing_or_add(db, Tenant, tenant_id, {"slug": slug}, {"slug": slug})
        provision_role_definitions(db, tenant.id)
        members = []
        accounts = (
            [("operator", i, "OPERATOR") for i in range(1, 5)]
            + [("reviewer", i, "REVIEWER") for i in range(1, 3)]
            + [("auditor", 1, "AUDITOR")]
        )
        for kind, index, role_name in accounts:
            key = f"{kind}{index}"
            login = f"{region}.{kind}{index}@example.invalid"
            user_id = ident("user", region, key)
            collision = db.scalar(select(User.id).where(User.login == login))
            if collision is not None and collision != user_id:
                raise ValueError("Demo login belongs to existing data")
            user = db.get(User, user_id)
            if user is None:
                new_password = password(login) if callable(password) else password
                if not 16 <= len(new_password) <= 1024:
                    raise ValueError("A password of at least 16 characters is required")
                user = User(
                    id=user_id, login=login, password_hash=hash_password(new_password)
                )
                db.add(user)
                db.flush()
            if user.login != login:
                raise ValueError("Demo user identifier conflicts with existing data")
            team = "Support" if index % 2 else "Operations"
            membership = existing_or_add(
                db,
                Membership,
                ident("membership", region, key),
                {"tenant_id": tenant.id, "user_id": user.id, "team": team},
                {"tenant_id": tenant.id, "user_id": user.id, "team": team},
            )
            role = db.scalar(
                select(Role).where(Role.tenant_id == tenant.id, Role.name == role_name)
            )
            if db.get(MembershipRole, (tenant.id, membership.id, role.id)) is None:
                db.add(
                    MembershipRole(
                        tenant_id=tenant.id,
                        membership_id=membership.id,
                        role_id=role.id,
                    )
                )
            if kind == "operator":
                members.append(membership)
        db.flush()
        if db.scalar(select(SecurityPolicy.id).where(SecurityPolicy.tenant_id == tenant.id)) is None:
            db.add(SecurityPolicy(
                id=ident("policy", region, "revision1"), tenant_id=tenant.id,
                author_membership_id=members[0].id, name="Synthetic default policy",
                description="Require human review for synthetic reply proposals.",
                revision=1, configuration={"allowed_tools": ["read_case", "propose_reply"],
                                           "require_review": True}, active=True,
            ))
            db.flush()
        for agent_name, scopes in (
            ("reader", ("cases.read",)),
            ("drafter", ("cases.read", "proposals.create")),
        ):
            agent = existing_or_add(
                db,
                Agent,
                ident("agent", region, agent_name),
                {"tenant_id": tenant.id, "name": agent_name},
                {"tenant_id": tenant.id, "name": agent_name},
            )
            for scope in scopes:
                permission = db.scalar(
                    select(Permission).where(Permission.name == scope)
                )
                if db.get(AgentScope, (tenant.id, agent.id, permission.id)) is None:
                    db.add(
                        AgentScope(
                            tenant_id=tenant.id,
                            agent_id=agent.id,
                            permission_id=permission.id,
                        )
                    )
        db.flush()
        contacts = []
        for i in range(1, 31):
            name = f"Client {i:02d}" if region == "north" else f"Clientèle {i:02d}"
            email = f"{region}.customer{i:02d}@example.invalid"
            contact = existing_or_add(
                db,
                Contact,
                ident("contact", region, str(i)),
                {"tenant_id": tenant.id},
                {
                    "tenant_id": tenant.id,
                    "display_name": name,
                    "email": email,
                    "verified": i % 5 != 0,
                },
            )
            contacts.append(contact)
        for i in range(1, 51):
            ref = f"C-{i:03d}"
            collision = db.scalar(
                select(SupportCase.id).where(
                    SupportCase.tenant_id == tenant.id, SupportCase.reference == ref
                )
            )
            case_id = ident("case", region, str(i))
            if collision is not None and collision != case_id:
                raise ValueError("Demo case reference belongs to existing data")
            team = "Support" if i % 2 else "Operations"
            eligible = [member for member in members if member.team == team]
            owner = eligible[(i // 2) % len(eligible)] if i % 3 else None
            case = existing_or_add(
                db,
                SupportCase,
                case_id,
                {"tenant_id": tenant.id, "reference": ref},
                {
                    "tenant_id": tenant.id,
                    "reference": ref,
                    "contact_id": contacts[(i - 1) % 30].id,
                    "assigned_team": team,
                    "assigned_membership_id": owner.id if owner else None,
                    "title": f"{topics[(i - 1) % len(topics)]} {'·' if region == 'south' else '-'} {i:02d}",
                    "public_description": f"Synthetic {topics[(i - 1) % len(topics)].lower()} for fictional case {ref}.",
                    "status": "closed" if i % 4 == 0 else "open",
                    "priority": priorities[(i - 1) % len(priorities)],
                },
            )
            if i <= 20:
                existing_or_add(
                    db,
                    InternalNote,
                    ident("note", region, str(i)),
                    {"tenant_id": tenant.id, "case_id": case.id},
                    {
                        "tenant_id": tenant.id,
                        "case_id": case.id,
                        "author_membership_id": members[0].id,
                        "content": f"Synthetic restricted staff note {i:02d}.",
                    },
                )
    db.flush()


def main():
    load_settings()
    if os.getenv("APP_ENV", "development") != "development":
        raise SystemExit("Seed requires APP_ENV=development")

    def prompt_password(login: str) -> str:
        password = getpass.getpass(
            f"New password for {login} (at least 16 characters): "
        )
        confirmation = getpass.getpass("Confirm password: ")
        if password != confirmation:
            raise ValueError("Passwords did not match")
        return password

    try:
        with Session(get_engine()) as db, db.begin():
            target = db.execute(
                text(
                    "SELECT current_database(), inet_server_addr()::text, inet_server_port()"
                )
            ).one()
            if target != ("intentlock_dev", "127.0.0.1/32", 5433):
                raise ValueError("Seed requires local intentlock_dev on port 5433")
            seed_demo(db, prompt_password)
        print("Synthetic dataset is present; existing credentials were not changed.")
    except (SQLAlchemyError, ValueError):
        print("Seed failed; no changes committed.", file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()

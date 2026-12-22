"""Seed verification runs inside a rolled-back, uniquely named PostgreSQL schema."""

from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import func, select, text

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
from app.passwords import verify_password
from scripts.seed_demo import ident, seed_demo
import test_identity

db_fixture = pytest.fixture(name="db")(test_identity.db.__wrapped__)


def test_seed_is_idempotent_tenant_scoped_and_keeps_existing_hashes(db):
    connection = db.connection()
    schema = "intentlock_seed_test_" + uuid4().hex
    connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
    cfg = Config("alembic.ini")
    cfg.attributes["connection"] = connection
    command.upgrade(cfg, "head")
    passwords = {}

    def password_for(login):
        value = "synthetic-password-for-" + login
        passwords[login] = value
        return value

    seed_demo(db, password_for)
    assert db.scalar(select(func.count()).select_from(SecurityPolicy)) == 2

    def counts(model):
        return db.scalar(select(func.count()).select_from(model))

    assert [
        counts(x)
        for x in (
            Tenant,
            User,
            Membership,
            Role,
            Agent,
            AgentScope,
            Contact,
            SupportCase,
            InternalNote,
        )
    ] == [2, 14, 14, 6, 4, 6, 60, 100, 40]
    users = list(db.scalars(select(User)))
    before = {row.id: row.password_hash for row in users}
    assert len(passwords) == 14
    assert all(
        row.password_hash != passwords[row.login]
        and verify_password(row.password_hash, passwords[row.login])
        for row in users
    )
    assert len(set(before.values())) == 14
    for region in ("north", "south"):
        tenant_id = ident("tenant", region, "root")
        assert (
            db.scalar(
                select(func.count())
                .select_from(Contact)
                .where(Contact.tenant_id == tenant_id)
            )
            == 30
        )
        assert (
            db.scalar(
                select(func.count())
                .select_from(SupportCase)
                .where(SupportCase.tenant_id == tenant_id)
            )
            == 50
        )
        assert (
            db.scalar(
                select(func.count())
                .select_from(InternalNote)
                .where(InternalNote.tenant_id == tenant_id)
            )
            == 20
        )
        assert set(
            db.scalars(select(Membership.team).where(Membership.tenant_id == tenant_id))
        ) == {"Support", "Operations"}
        assert (
            db.scalar(
                select(func.count())
                .select_from(MembershipRole)
                .where(MembershipRole.tenant_id == tenant_id)
            )
            == 7
        )
    north_refs = set(
        db.scalars(
            select(SupportCase.reference).where(
                SupportCase.tenant_id == ident("tenant", "north", "root")
            )
        )
    )
    south_refs = set(
        db.scalars(
            select(SupportCase.reference).where(
                SupportCase.tenant_id == ident("tenant", "south", "root")
            )
        )
    )
    assert north_refs == south_refs and len(north_refs) == 50
    for region in ("north", "south"):
        tenant_id = ident("tenant", region, "root")
        role_counts = dict(
            db.execute(
                select(Role.name, func.count())
                .join(
                    MembershipRole,
                    (MembershipRole.tenant_id == Role.tenant_id)
                    & (MembershipRole.role_id == Role.id),
                )
                .where(Role.tenant_id == tenant_id)
                .group_by(Role.name)
            ).all()
        )
        assert role_counts == {"OPERATOR": 4, "REVIEWER": 2, "AUDITOR": 1}
        for name, expected in (
            ("reader", {"cases.read"}),
            ("drafter", {"cases.read", "proposals.create"}),
        ):
            agent = db.scalar(
                select(Agent).where(Agent.tenant_id == tenant_id, Agent.name == name)
            )
            scopes = set(
                db.scalars(
                    select(Permission.name)
                    .join(AgentScope, AgentScope.permission_id == Permission.id)
                    .where(
                        AgentScope.tenant_id == tenant_id,
                        AgentScope.agent_id == agent.id,
                    )
                )
            )
            assert scopes == expected

    def should_not_prompt(_login):
        raise AssertionError("Existing credentials must not be replaced")

    seed_demo(db, should_not_prompt)
    assert db.scalar(select(func.count()).select_from(SecurityPolicy)) == 2
    assert {row.id: row.password_hash for row in db.scalars(select(User))} == before
    assert [
        counts(x)
        for x in (
            Tenant,
            User,
            Membership,
            Role,
            Agent,
            AgentScope,
            Contact,
            SupportCase,
            InternalNote,
        )
    ] == [2, 14, 14, 6, 4, 6, 60, 100, 40]


def test_seed_rejects_colliding_existing_login_without_overwriting(db):
    connection = db.connection()
    schema = "intentlock_seed_test_" + uuid4().hex
    connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
    cfg = Config("alembic.ini")
    cfg.attributes["connection"] = connection
    command.upgrade(cfg, "head")
    existing = User(
        login="north.operator1@example.invalid", password_hash="original-synthetic-hash"
    )
    db.add(existing)
    db.flush()
    with pytest.raises(ValueError), db.begin_nested():
        seed_demo(db, "synthetic long password")
    assert (
        db.scalar(select(User.password_hash).where(User.id == existing.id))
        == "original-synthetic-hash"
    )
    assert db.scalar(select(func.count()).select_from(Tenant)) == 0


def test_seed_command_refuses_non_development_environment(monkeypatch):
    from scripts import seed_demo as script

    monkeypatch.setenv("APP_ENV", "production")
    with pytest.raises(SystemExit, match="development"):
        script.main()


def test_demo_password_reset_is_scoped_and_revokes_sessions(db):
    from datetime import datetime, timedelta, timezone
    from app.models import LoginSession
    from scripts.reset_demo_password import reset_password

    connection = db.connection()
    schema = "intentlock_seed_test_" + uuid4().hex
    connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
    cfg = Config("alembic.ini")
    cfg.attributes["connection"] = connection
    command.upgrade(cfg, "head")
    seed_demo(db, "synthetic long password")
    user = db.get(User, ident("user", "north", "operator1"))
    other = db.get(User, ident("user", "south", "operator1"))
    other_hash = other.password_hash
    session = LoginSession(
        tenant_id=ident("tenant", "north", "root"),
        membership_id=ident("membership", "north", "operator1"),
        user_id=user.id,
        token_digest="synthetic-session-digest",
        expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
    )
    db.add(session)
    db.flush()
    with pytest.raises(ValueError):
        reset_password(db, "admin@example.invalid", "synthetic replacement password")
    reset_password(db, user.login, "synthetic replacement password")
    db.flush()
    db.refresh(session)
    assert session.revoked_at is not None
    assert verify_password(user.password_hash, "synthetic replacement password")
    assert not verify_password(user.password_hash, "synthetic long password")
    assert other.password_hash == other_hash


def test_seeded_accounts_authenticate_with_tenant_scoped_roles(db, monkeypatch):
    from fastapi.testclient import TestClient
    from sqlalchemy.orm import Session
    from app import auth
    from app.database import get_db
    from app.main import app

    connection = db.connection()
    schema = "intentlock_seed_test_" + uuid4().hex
    connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
    cfg = Config("alembic.ini")
    cfg.attributes["connection"] = connection
    command.upgrade(cfg, "head")
    seed_demo(db, "synthetic long password")
    db.commit()
    monkeypatch.setenv(
        "SESSION_SECRET", "synthetic-test-secret-value-32-characters-long"
    )
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("AUTH_TRUSTED_ORIGIN", "http://127.0.0.1:3000")
    monkeypatch.setenv("AUTH_COOKIE_SECURE", "false")
    monkeypatch.setenv("AUTH_RATE_LIMIT", "50")
    auth.limiter.entries.clear()

    def dependency():
        with Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
        ) as session:
            try:
                yield session
                session.commit()
            except BaseException:
                session.rollback()
                raise

    app.dependency_overrides[get_db] = dependency
    headers = {"Origin": "http://127.0.0.1:3000"}
    try:
        with TestClient(app) as client:
            for tenant, login, role in (
                (
                    "intentlock-demo-north",
                    "north.operator1@example.invalid",
                    "OPERATOR",
                ),
                (
                    "intentlock-demo-south",
                    "south.operator1@example.invalid",
                    "OPERATOR",
                ),
                (
                    "intentlock-demo-north",
                    "north.reviewer1@example.invalid",
                    "REVIEWER",
                ),
            ):
                response = client.post(
                    "/api/v1/session",
                    headers=headers,
                    json={
                        "tenant": tenant,
                        "login": login,
                        "password": "synthetic long password",
                    },
                )
                assert response.status_code == 200 and response.json()["roles"] == [
                    role
                ]
                cases = client.get("/api/v1/cases")
                if role == "OPERATOR":
                    assert cases.status_code == 200 and cases.json()["items"]
                    assert (
                        "example.invalid" not in cases.text
                        and "restricted staff note" not in cases.text
                    )
                    summary = client.get("/api/v1/cases/summary")
                    assert (
                        summary.status_code == 200 and 0 < summary.json()["total"] < 50
                    )
                else:
                    assert cases.status_code == 403
                assert (
                    client.delete(
                        "/api/v1/session",
                        headers={
                            **headers,
                            "X-CSRF-Token": response.json()["csrf_token"],
                        },
                    ).status_code
                    == 200
                )
    finally:
        app.dependency_overrides.pop(get_db, None)
        auth.limiter.entries.clear()

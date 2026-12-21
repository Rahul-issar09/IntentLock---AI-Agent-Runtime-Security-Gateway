import os
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app import auth
from app.database import get_db
from app.main import app
from app.models import AuditEvent, LoginSession, Membership, Tenant, User
from app.passwords import hash_password

ORIGIN = "http://127.0.0.1:3000"


@pytest.fixture
def auth_env(monkeypatch):
    url = os.environ.get("INTENTLOCK_TEST_DATABASE_URL", "")
    if not url:
        pytest.skip("INTENTLOCK_TEST_DATABASE_URL not configured")
    if (
        not url.startswith("postgresql+psycopg://")
        or not urlsplit(url).path.lstrip("/").endswith("_test")
        or url == os.environ.get("DATABASE_URL")
    ):
        pytest.fail("A distinct PostgreSQL test database is required")
    monkeypatch.setenv(
        "SESSION_SECRET", "synthetic-test-secret-value-32-characters-long"
    )
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("AUTH_TRUSTED_ORIGIN", ORIGIN)
    monkeypatch.setenv("AUTH_COOKIE_SECURE", "false")
    monkeypatch.setenv("AUTH_RATE_LIMIT", "50")
    auth.limiter.entries.clear()
    engine = create_engine(url)
    with engine.connect() as connection:
        transaction = connection.begin()

        def dependency():
            with Session(
                bind=connection,
                join_transaction_mode="create_savepoint",
                expire_on_commit=False,
            ) as db:
                try:
                    yield db
                    db.commit()
                except BaseException:
                    db.rollback()
                    raise

        app.dependency_overrides[get_db] = dependency
        tag = uuid4().hex
        with Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
        ) as db:
            tenant = Tenant(slug="auth-" + tag)
            user = User(
                login="operator-" + tag,
                password_hash=hash_password("synthetic password"),
            )
            db.add_all([tenant, user])
            db.flush()
            member = Membership(tenant_id=tenant.id, user_id=user.id, team="support")
            db.add(member)
            db.commit()
            ids = {
                "tenant": tenant.slug,
                "login": user.login,
                "user_id": user.id,
                "membership_id": member.id,
            }
        with TestClient(app) as client:
            yield client, connection, ids
        app.dependency_overrides.pop(get_db, None)
        transaction.rollback()
    engine.dispose()
    auth.limiter.entries.clear()


def login(client, ids, password="synthetic password", origin=ORIGIN):
    return client.post(
        "/api/v1/session",
        headers={"origin": origin},
        json={"login": ids["login"], "password": password, "tenant": ids["tenant"]},
    )


def test_login_session_digest_rotation_and_logout(auth_env):
    client, connection, ids = auth_env
    result = login(client, ids)
    assert result.status_code == 200
    token = client.cookies[auth.COOKIE]
    cookie = result.headers["set-cookie"].lower()
    assert (
        "httponly" in cookie and "samesite=strict" in cookie and "secure" not in cookie
    )
    with Session(bind=connection) as db:
        saved = db.scalar(
            select(LoginSession).where(LoginSession.user_id == ids["user_id"])
        )
        assert saved.token_digest == auth.digest(token) and saved.token_digest != token
        assert saved.membership_id == ids["membership_id"]
    current = client.get("/api/v1/session")
    assert current.status_code == 200 and current.json()["tenant"] == ids["tenant"]
    assert (
        client.delete(
            "/api/v1/session", headers={"origin": ORIGIN, "x-csrf-token": "incorrect"}
        ).status_code
        == 403
    )
    previous = token
    result = login(client, ids)
    assert result.status_code == 200 and client.cookies[auth.COOKIE] != previous
    old = TestClient(app)
    old.cookies.set(auth.COOKIE, previous)
    assert old.get("/api/v1/session").status_code == 401
    csrf = result.json()["csrf_token"]
    assert (
        client.delete(
            "/api/v1/session", headers={"origin": ORIGIN, "x-csrf-token": csrf}
        ).status_code
        == 200
    )
    assert client.get("/api/v1/session").status_code == 401
    with Session(bind=connection) as db:
        reasons = set(
            db.scalars(
                select(AuditEvent.reason_code).where(
                    AuditEvent.actor_membership_id == ids["membership_id"]
                )
            )
        )
        assert {
            "AUTH_SUCCESS",
            "SESSION_CREATED",
            "SESSION_REVOKED",
            "LOGOUT",
        }.issubset(reasons)
        for event in db.scalars(
            select(AuditEvent).where(
                AuditEvent.actor_membership_id == ids["membership_id"]
            )
        ):
            assert "synthetic password" not in str(
                event.safe_metadata
            ) and previous not in str(event.safe_metadata)


def test_generic_failures_origins_and_validation(auth_env):
    client, _, ids = auth_env
    assert login(client, ids, "incorrect").status_code == 401
    unknown = {**ids, "login": "unknown-" + uuid4().hex}
    assert login(client, unknown).json() == {"detail": "Invalid credentials"}
    assert login(client, ids, origin="https://untrusted.invalid").status_code == 403
    assert login(client, {**ids, "tenant": "other"}).status_code == 401
    result = client.post(
        "/api/v1/session",
        headers={"origin": ORIGIN},
        json={
            "login": ids["login"],
            "password": "PRIVATE_TEST_42",
            "tenant": ids["tenant"],
            "role": "admin",
        },
    )
    assert result.status_code == 422 and "PRIVATE_TEST_42" not in result.text


def test_expired_revoked_and_inactive(auth_env):
    client, connection, ids = auth_env
    assert login(client, ids).status_code == 200
    token = client.cookies[auth.COOKIE]
    with Session(bind=connection, join_transaction_mode="create_savepoint") as db:
        session = db.scalar(
            select(LoginSession).where(LoginSession.token_digest == auth.digest(token))
        )
        session.created_at = datetime.now(timezone.utc) - timedelta(hours=2)
        session.expires_at = datetime.now(timezone.utc) - timedelta(hours=1)
        db.commit()
    assert client.get("/api/v1/session").status_code == 401
    with Session(bind=connection) as db:
        assert (
            db.scalar(
                select(LoginSession).where(
                    LoginSession.token_digest == auth.digest(token)
                )
            ).revoked_at
            is not None
        )
        assert "SESSION_EXPIRED" in set(
            db.scalars(
                select(AuditEvent.reason_code).where(
                    AuditEvent.actor_membership_id == ids["membership_id"]
                )
            )
        )
    assert login(client, ids).status_code == 200
    with Session(bind=connection, join_transaction_mode="create_savepoint") as db:
        member = db.get(Membership, ids["membership_id"])
        member.active = False
        db.commit()
    assert client.get("/api/v1/session").status_code == 401
    assert login(client, ids).status_code == 401
    with Session(bind=connection, join_transaction_mode="create_savepoint") as db:
        member = db.get(Membership, ids["membership_id"])
        member.active = True
        user = db.get(User, ids["user_id"])
        user.active = False
        db.commit()
    assert login(client, ids).status_code == 401


def test_rate_limit_and_recovery(auth_env, monkeypatch):
    client, _, ids = auth_env
    monkeypatch.setenv("AUTH_RATE_LIMIT", "2")
    monkeypatch.setenv("AUTH_RATE_WINDOW_SECONDS", "1")
    clock = [100.0]
    monkeypatch.setattr(auth.limiter, "clock", lambda: clock[0])
    assert login(client, ids, "wrong").status_code == 401
    assert login(client, ids, "wrong").status_code == 401
    response = login(client, ids)
    assert response.status_code == 429 and int(response.headers["retry-after"]) > 0
    clock[0] += 2
    assert login(client, ids).status_code == 200


def test_audit_failure_rolls_back_session(auth_env, monkeypatch):
    client, connection, ids = auth_env
    real = auth.audit

    def broken(db, member, reason, decision):
        if reason == "SESSION_CREATED":
            raise SQLAlchemyError("synthetic failure")
        return real(db, member, reason, decision)

    monkeypatch.setattr(auth, "audit", broken)
    assert login(client, ids).status_code == 503
    with Session(bind=connection) as db:
        assert not list(
            db.scalars(
                select(LoginSession).where(LoginSession.user_id == ids["user_id"])
            )
        )


def test_secure_cookie_and_sensitive_log_exclusion(auth_env, monkeypatch, caplog):
    client, _, ids = auth_env
    monkeypatch.setenv("AUTH_COOKIE_SECURE", "true")
    assert login(client, ids, "PRIVATE_TEST_42").status_code == 401
    assert "PRIVATE_TEST_42" not in caplog.text
    result = login(client, ids)
    assert result.status_code == 200
    assert "; secure" in result.headers["set-cookie"].lower()


def test_login_uses_requested_existing_membership(auth_env):
    client, connection, ids = auth_env
    with Session(bind=connection, join_transaction_mode="create_savepoint") as db:
        tenant = Tenant(slug="alternate-" + uuid4().hex)
        db.add(tenant)
        db.flush()
        member = Membership(tenant_id=tenant.id, user_id=ids["user_id"], team="other")
        db.add(member)
        db.flush()
        tenant_slug = tenant.slug
        member_id = member.id
        db.commit()
    result = login(client, {**ids, "tenant": tenant_slug})
    assert result.status_code == 200
    assert result.json()["membership_id"] == str(member_id)
    assert result.json()["tenant"] == tenant_slug


def test_https_requires_secure_cookie(auth_env, monkeypatch):
    client, _, ids = auth_env
    monkeypatch.setenv("AUTH_TRUSTED_ORIGIN", "https://example.invalid")
    monkeypatch.setenv("AUTH_COOKIE_SECURE", "false")
    assert login(client, ids, origin="https://example.invalid").status_code == 503

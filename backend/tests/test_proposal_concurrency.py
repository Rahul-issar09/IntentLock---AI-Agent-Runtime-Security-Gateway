"""Two independent PostgreSQL sessions retry the same proposal concurrently."""

import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from urllib.parse import urlsplit
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session
from starlette.requests import Request
from starlette.responses import Response

from app import auth
from app.authorization import Principal, case_scope, grants
from app.draft_schemas import ProposalRequest
from app.models import ActionProposal, Membership, ProposalSnapshot, SupportCase
from app.proposals import create_proposal
from scripts.seed_demo import ident, seed_demo


def test_concurrent_identical_proposal_retries_create_one_snapshot(monkeypatch):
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
    monkeypatch.setenv("AUTH_TRUSTED_ORIGIN", "http://127.0.0.1:3000")
    schema = "intentlock_proposal_test_" + uuid4().hex
    engine = create_engine(url, pool_size=3)
    created = False
    try:
        with engine.begin() as connection:
            connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        created = True
        with engine.begin() as connection:
            connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
            cfg = Config("alembic.ini")
            cfg.attributes["connection"] = connection
            command.upgrade(cfg, "head")
            with Session(
                bind=connection, join_transaction_mode="create_savepoint"
            ) as db:
                seed_demo(db, "synthetic long password")
                member = db.get(Membership, ident("membership", "north", "operator1"))
                roles, permissions = grants(db, member)
                principal = Principal(
                    member.user_id,
                    member.tenant_id,
                    member.id,
                    member.team,
                    member.version,
                    roles,
                    permissions,
                )
                case_id = db.scalar(
                    select(SupportCase.id).where(*case_scope(principal)).limit(1)
                )
                assert case_id is not None
                db.commit()
        gate = Barrier(2, timeout=20)
        token = "synthetic-session-token"
        headers = [
            (b"origin", b"http://127.0.0.1:3000"),
            (b"cookie", f"{auth.COOKIE}={token}".encode()),
            (b"x-csrf-token", auth.csrf(token).encode()),
            (b"idempotency-key", b"same-synthetic-request"),
        ]

        def attempt():
            with Session(engine, expire_on_commit=False) as db:
                db.execute(text(f'SET LOCAL search_path TO "{schema}"'))
                request = Request(
                    {
                        "type": "http",
                        "method": "POST",
                        "path": "/api/v1/proposals",
                        "headers": headers,
                        "query_string": b"",
                    }
                )
                gate.wait()
                return create_proposal(
                    ProposalRequest(case_id=case_id, draft="Bonjour ☕"),
                    request,
                    Response(),
                    principal,
                    db,
                )

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(attempt) for _ in range(2)]
            results = [future.result(timeout=30) for future in futures]
        assert results[0] == results[1]
        with engine.begin() as connection:
            connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
            assert (
                connection.scalar(select(func.count()).select_from(ActionProposal)) == 1
            )
            assert (
                connection.scalar(select(func.count()).select_from(ProposalSnapshot))
                == 1
            )
    finally:
        if created:
            with engine.begin() as connection:
                connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        engine.dispose()

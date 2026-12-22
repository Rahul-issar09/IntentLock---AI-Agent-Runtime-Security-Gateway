"""Concurrent review requests use separate PostgreSQL connections and a disposable schema."""

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier
from urllib.parse import urlsplit
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi import HTTPException
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session
from starlette.requests import Request
from starlette.responses import Response

from app import auth
from app.authorization import Principal, case_scope, grants
from app.models import (
    ActionProposal,
    Agent,
    Contact,
    LoginSession,
    Membership,
    ProposalReview,
    ProposalSnapshot,
    SecurityPolicy,
    SupportCase,
)
from app.review_schemas import ReviewDecisionInput
from app.reviews import decide_review
from scripts.seed_demo import ident, seed_demo


@pytest.mark.parametrize("same_reviewer", [True, False])
def test_concurrent_review_requests_never_create_two_reviews(
    monkeypatch, same_reviewer
):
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
    schema = "intentlock_review_test_" + uuid4().hex
    engine = create_engine(url, pool_size=3)
    created = False
    try:
        with engine.begin() as connection:
            connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        created = True
        with engine.begin() as connection:
            connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
            config = Config("alembic.ini")
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
            with Session(
                bind=connection,
                join_transaction_mode="create_savepoint",
                expire_on_commit=False,
            ) as db:
                seed_demo(db, "synthetic long password")
                member = db.get(Membership, ident("membership", "north", "operator1"))
                roles, permissions = grants(db, member)
                actor = Principal(
                    member.user_id,
                    member.tenant_id,
                    member.id,
                    member.team,
                    member.version,
                    roles,
                    permissions,
                )
                case = db.scalar(
                    select(SupportCase)
                    .join(Contact, Contact.id == SupportCase.contact_id)
                    .where(
                        *case_scope(actor),
                        SupportCase.status == "open",
                        Contact.verified.is_(True),
                    )
                    .limit(1)
                )
                contact = db.get(Contact, case.contact_id)
                agent = db.get(Agent, ident("agent", "north", "drafter"))
                policy = db.get(SecurityPolicy, ident("policy", "north", "revision1"))
                proposal = ActionProposal(
                    tenant_id=actor.tenant_id,
                    actor_user_id=actor.user_id,
                    membership_id=member.id,
                    agent_id=agent.id,
                    case_id=case.id,
                    contact_id=contact.id,
                    policy_id=policy.id,
                    tool="propose_reply",
                    request_key=uuid4().hex,
                    request_fingerprint="synthetic",
                )
                db.add(proposal)
                db.flush()
                db.add(
                    ProposalSnapshot(
                        tenant_id=actor.tenant_id,
                        proposal_id=proposal.id,
                        tool="propose_reply",
                        operation="propose_reply",
                        draft="Synthetic ☕",
                        destination=contact.email,
                        contact_version=contact.version,
                        case_version=case.version,
                        membership_version=member.version,
                        agent_version=agent.version,
                        policy_revision=policy.revision,
                    )
                )
                principals = []
                for number in (1, 1 if same_reviewer else 2):
                    reviewer = db.get(
                        Membership, ident("membership", "north", f"reviewer{number}")
                    )
                    roles, permissions = grants(db, reviewer)
                    principal = Principal(
                        reviewer.user_id,
                        reviewer.tenant_id,
                        reviewer.id,
                        reviewer.team,
                        reviewer.version,
                        roles,
                        permissions,
                    )
                    token = f"synthetic-review-token-{number}"
                    if not any(existing[1] == token for existing in principals):
                        db.add(
                            LoginSession(
                                tenant_id=reviewer.tenant_id,
                                user_id=reviewer.user_id,
                                membership_id=reviewer.id,
                                token_digest=auth.digest(token),
                                expires_at=datetime.now(timezone.utc)
                                + timedelta(hours=1),
                            )
                        )
                    principals.append((principal, token))
                proposal_id = proposal.id
                db.commit()
        gate = Barrier(2, timeout=20)

        def attempt(principal, token):
            headers = [
                (b"origin", b"http://127.0.0.1:3000"),
                (b"cookie", f"{auth.COOKIE}={token}".encode()),
                (b"x-csrf-token", auth.csrf(token).encode()),
                (b"idempotency-key", b"concurrent-review"),
            ]
            request = Request(
                {
                    "type": "http",
                    "method": "POST",
                    "path": "/decision",
                    "headers": headers,
                    "query_string": b"",
                }
            )
            with Session(engine, expire_on_commit=False) as db:
                db.execute(text(f'SET LOCAL search_path TO "{schema}"'))
                gate.wait()
                try:
                    return decide_review(
                        proposal_id,
                        ReviewDecisionInput(decision="approve", expected_version=1),
                        request,
                        Response(),
                        principal,
                        db,
                    ).status
                except HTTPException as exc:
                    return exc.status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = [
                future.result(timeout=30)
                for future in [pool.submit(attempt, *entry) for entry in principals]
            ]
        assert outcomes.count("APPROVED") == (2 if same_reviewer else 1)
        if not same_reviewer:
            assert outcomes.count(409) == 1
        with engine.begin() as connection:
            connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
            assert (
                connection.scalar(select(func.count()).select_from(ProposalReview)) == 1
            )
            assert (
                connection.scalar(
                    select(ActionProposal.status).where(
                        ActionProposal.id == proposal_id
                    )
                )
                == "APPROVED"
            )
    finally:
        if created:
            with engine.begin() as connection:
                connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        engine.dispose()

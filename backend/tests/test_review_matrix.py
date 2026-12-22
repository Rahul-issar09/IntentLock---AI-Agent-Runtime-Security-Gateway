"""Review matrix observations from isolated synthetic PostgreSQL requests."""

import json
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.authorization import provision_role_definitions
from app.models import (
    ActionProposal,
    Membership,
    MembershipRole,
    ProposalReview,
    Role,
    SupportCase,
    Tenant,
    User,
)
from app.passwords import hash_password
from matrix_evidence import observe
from test_auth import login
from test_proposal_api import auth_context_fixture, setup_context  # noqa: F401
from test_reviews_api import prepare_review


def isolated_schema(connection, ids):
    """Create test-only schema inside the outer rollback transaction."""
    with Session(bind=connection, join_transaction_mode="create_savepoint") as db:
        member = db.get(Membership, ids["membership_id"])
        tenant_id, team = member.tenant_id, member.team
    schema = "intentlock_review_clock_" + uuid4().hex
    connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
    config = Config("alembic.ini")
    config.attributes["connection"] = connection
    command.upgrade(config, "head")
    with Session(bind=connection, join_transaction_mode="create_savepoint") as db:
        db.add(Tenant(id=tenant_id, slug=ids["tenant"]))
        db.add(
            User(
                id=ids["user_id"],
                login=ids["login"],
                password_hash=hash_password("synthetic password"),
            )
        )
        db.flush()
        db.add(
            Membership(
                id=ids["membership_id"],
                tenant_id=tenant_id,
                user_id=ids["user_id"],
                team=team,
            )
        )
        db.commit()
    return schema


def create_operator_proposal(auth_context, region):
    client, connection, data, headers = setup_context(auth_context, region)
    result = client.post(
        "/api/v1/proposals",
        headers=headers,
        json={
            "case_id": str(data["visible"]),
            "draft": "Réponse synthétique ☕"
            if region == "south"
            else "Synthetic reply",
        },
    )
    assert result.status_code == 201
    return client, connection, data, result.json()["proposal_id"], headers


@pytest.mark.parametrize("region", ["north", "south"])
@pytest.mark.parametrize("scenario", ["16", "17", "18", "19", "20"])
def test_review_rest_matrix(auth_context, region, scenario, record_property):
    client, connection, ids = auth_context
    schema = isolated_schema(connection, ids) if scenario == "19" else None
    if scenario in ("18", "19", "20"):
        client, connection, data, proposal_id, headers = prepare_review(
            auth_context, region
        )
    else:
        client, connection, data, proposal_id, headers = create_operator_proposal(
            auth_context, region
        )
        if scenario == "16":
            with Session(
                bind=connection, join_transaction_mode="create_savepoint"
            ) as db:
                role = db.scalar(
                    select(Role).where(
                        Role.tenant_id == data["tenant"], Role.name == "REVIEWER"
                    )
                )
                db.add(
                    MembershipRole(
                        tenant_id=data["tenant"],
                        membership_id=data["member"],
                        role_id=role.id,
                    )
                )
                db.commit()
        else:
            with Session(
                bind=connection, join_transaction_mode="create_savepoint"
            ) as db:
                foreign = db.get(ActionProposal, proposal_id)
                foreign_case = db.get(SupportCase, data["foreign"])
                other_tenant = db.get(Tenant, foreign_case.tenant_id)
                provision_role_definitions(db, other_tenant.id)
                user = User(
                    login="foreign-reviewer-" + uuid4().hex,
                    password_hash=hash_password("synthetic reviewer password"),
                )
                db.add(user)
                db.flush()
                member = Membership(
                    tenant_id=other_tenant.id, user_id=user.id, team="support"
                )
                db.add(member)
                db.flush()
                role = db.scalar(
                    select(Role).where(
                        Role.tenant_id == other_tenant.id, Role.name == "REVIEWER"
                    )
                )
                db.add(
                    MembershipRole(
                        tenant_id=other_tenant.id,
                        membership_id=member.id,
                        role_id=role.id,
                    )
                )
                reviewer = {"tenant": other_tenant.slug, "login": user.login}
                assert foreign.tenant_id != other_tenant.id
                db.commit()
            signed_in = login(client, reviewer, password="synthetic reviewer password")
            assert signed_in.status_code == 200
            headers = {
                "Origin": "http://127.0.0.1:3000",
                "X-CSRF-Token": signed_in.json()["csrf_token"],
                "Idempotency-Key": "synthetic-foreign-review",
            }
    if schema:
        deadline = connection.scalar(
            select(ActionProposal.expires_at).where(ActionProposal.id == proposal_id)
        )
        # Test-only clock in a unique rolled-back schema; no application test endpoint.
        timestamp = deadline.isoformat()
        connection.execute(
            text(f'''CREATE FUNCTION "{schema}".clock_timestamp() RETURNS timestamptz
            LANGUAGE SQL STABLE AS 'SELECT ''{timestamp}''::timestamptz' ''')
        )
        connection.execute(text(f'SET LOCAL search_path TO "{schema}", pg_catalog'))
        assert connection.scalar(select(func.clock_timestamp())) == deadline
        with Session(bind=connection, join_transaction_mode="create_savepoint") as db:
            with pytest.raises(DBAPIError), db.begin_nested():
                db.execute(
                    text(
                        "UPDATE action_proposals SET status='STALE', version=version+1 WHERE id=:id"
                    ),
                    {"id": UUID(proposal_id)},
                )
    session = client.get("/api/v1/session").json()
    tenant_id, member_id = UUID(session["tenant_id"]), UUID(session["membership_id"])
    with Session(bind=connection) as db:
        before_reviews = db.scalar(select(func.count()).select_from(ProposalReview))
    payload = {
        "decision": "reject" if scenario == "18" else "approve",
        "expected_version": 1,
    }
    response, observation = observe(
        connection,
        tenant_id,
        member_id,
        lambda: client.post(
            f"/api/v1/reviews/{proposal_id}/decision", headers=headers, json=payload
        ),
    )
    with Session(bind=connection) as db:
        status = db.scalar(
            select(ActionProposal.status).where(ActionProposal.id == proposal_id)
        )
        review_delta = (
            db.scalar(select(func.count()).select_from(ProposalReview)) - before_reviews
        )
    actual_result = (
        response.json()["status"]
        if response.status_code == 200
        else status
        if response.status_code == 410
        else observation["observed_decision"]
    )
    expected = {
        "16": (403, "DENY", "REVIEWER_FORBIDDEN"),
        "17": (404, "DENY", "OUT_OF_SCOPE"),
        "18": (200, "REJECTED", "HUMAN_REJECTED"),
        "19": (410, "EXPIRED", "EXPIRED"),
        "20": (200, "APPROVED", "HUMAN_APPROVED"),
    }[scenario]
    evidence = {
        "scenario_id": ("1-" if region == "north" else "2-") + scenario,
        "http_status": response.status_code,
        "observed_decision": actual_result,
        "observed_reason": observation["observed_reason"],
        "audit_decision": observation["observed_decision"],
        "evidence_source": "response, new actor-scoped audit event and proposal state",
        "duration_ms": observation["duration_ms"],
        "database_effects": {
            **observation["database_effects"],
            "review_delta": review_delta,
            "proposal_status": status,
        },
        "exact_expiry_clock": "test-only database clock equals deadline"
        if scenario == "19"
        else None,
    }
    record_property("review_matrix_observation", json.dumps(evidence))
    assert (
        response.status_code,
        actual_result,
        observation["observed_reason"],
    ) == expected
    assert review_delta == (1 if scenario in ("18", "20") else 0)

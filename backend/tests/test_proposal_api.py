"""REST proposal behavior using isolated PostgreSQL transactions."""

from datetime import timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    ActionProposal,
    Agent,
    AgentScope,
    AuditEvent,
    Permission,
    ProposalSnapshot,
    RolePermission,
    SecurityPolicy,
)
import test_authorization

auth_context_fixture = pytest.fixture(name="auth_context")(
    test_authorization.test_auth.auth_env.__wrapped__
)


def setup_context(auth_context, tenant_label="north"):
    client, connection, ids = auth_context
    fixture = test_authorization.prepare(auth_context, tenant_label)
    with Session(bind=connection, join_transaction_mode="create_savepoint") as db:
        agent = db.get(Agent, fixture["agent"])
        agent.name = "drafter"
        permission = db.scalar(
            select(Permission).where(Permission.name == "proposals.create")
        )
        db.add(
            AgentScope(
                tenant_id=fixture["tenant"],
                agent_id=agent.id,
                permission_id=permission.id,
            )
        )
        db.add(
            SecurityPolicy(
                tenant_id=fixture["tenant"],
                author_membership_id=fixture["member"],
                name="synthetic",
                description="test",
                revision=1,
                configuration={
                    "allowed_tools": ["read_case", "propose_reply"],
                    "require_review": True,
                },
                active=True,
            )
        )
        db.commit()
    login = test_authorization.login(client, ids)
    assert login.status_code == 200
    headers = {
        "Origin": "http://127.0.0.1:3000",
        "X-CSRF-Token": login.json()["csrf_token"],
        "Idempotency-Key": "synthetic-request",
    }
    return client, connection, fixture, headers


def test_draft_and_proposal_retry_privacy_and_integrity(auth_context):
    client, connection, data, headers = setup_context(auth_context)
    case = str(data["visible"])
    generated = client.post(
        "/api/v1/drafts", headers=headers, json={"case_id": case, "task": "draft_reply"}
    )
    assert generated.status_code == 200 and generated.json()["provider"] == "simulation"
    assert (
        "PRIVATE_TEST_42" not in generated.text
        and "example.invalid" not in generated.text
    )
    payload = {"case_id": case, "draft": "Bonjour,\nRéponse synthétique ☕\n"}
    first = client.post("/api/v1/proposals", headers=headers, json=payload)
    assert first.status_code == 201, first.text
    assert (
        first.json()["decision"],
        first.json()["reason"],
        first.json()["status"],
    ) == ("REVIEW", "REVIEW_REQUIRED", "PENDING")
    retry = client.post("/api/v1/proposals", headers=headers, json=payload)
    assert retry.status_code == 201 and retry.json() == first.json()
    conflict = client.post(
        "/api/v1/proposals", headers=headers, json={**payload, "draft": "Different"}
    )
    assert conflict.status_code == 409
    with Session(bind=connection) as db:
        proposal = db.scalar(
            select(ActionProposal).where(ActionProposal.tenant_id == data["tenant"])
        )
        snapshots = list(
            db.scalars(
                select(ProposalSnapshot).where(
                    ProposalSnapshot.proposal_id == proposal.id
                )
            )
        )
        assert len(snapshots) == 1 and snapshots[0].draft == payload["draft"]
        assert proposal.expires_at - proposal.created_at == timedelta(minutes=5)
        events = list(
            db.scalars(select(AuditEvent).where(AuditEvent.category == "POLICY"))
        )
        assert len(events) >= 4
        assert all(
            "Réponse" not in str(event.safe_metadata)
            and "example.invalid" not in str(event.safe_metadata)
            for event in events
        )
    with Session(bind=connection, join_transaction_mode="create_savepoint") as db:
        permission = db.scalar(
            select(Permission).where(Permission.name == "proposals.create")
        )
        db.delete(db.get(RolePermission, (data["tenant"], data["role"], permission.id)))
        db.commit()
    assert (
        client.post("/api/v1/proposals", headers=headers, json=payload).status_code
        == 403
    )


def test_rejections_and_permission_revocation(auth_context):
    client, connection, data, headers = setup_context(auth_context)
    case = str(data["visible"])
    path = "/api/v1/proposals"
    assert (
        client.post(
            path,
            json={"case_id": case, "draft": "Hello"},
            headers={**headers, "X-CSRF-Token": "bad"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            path,
            json={
                "case_id": case,
                "draft": "Hello",
                "recipient": "other@example.invalid",
            },
            headers=headers,
        ).status_code
        == 422
    )
    assert (
        client.post(
            path, json={"case_id": case, "draft": " "}, headers=headers
        ).status_code
        == 422
    )
    assert (
        client.post(
            path, json={"case_id": case, "draft": "x" * 2001}, headers=headers
        ).status_code
        == 422
    )
    assert (
        client.post(
            path, json={"case_id": case, "draft": "PRIVATE_TEST_42"}, headers=headers
        ).status_code
        == 403
    )
    assert (
        client.post(
            path,
            json={"case_id": str(data["foreign"]), "draft": "Hello"},
            headers=headers,
        ).status_code
        == 404
    )
    with Session(bind=connection, join_transaction_mode="create_savepoint") as db:
        permission = db.scalar(
            select(Permission).where(Permission.name == "proposals.create")
        )
        grant = db.get(RolePermission, (data["tenant"], data["role"], permission.id))
        db.delete(grant)
        db.commit()
    assert (
        client.post(
            path, json={"case_id": case, "draft": "Hello"}, headers=headers
        ).status_code
        == 403
    )


def test_audit_failure_rolls_back_proposal_and_snapshot(auth_context, monkeypatch):
    from sqlalchemy.exc import SQLAlchemyError
    from app import proposals

    client, connection, data, headers = setup_context(auth_context)

    def fail_audit(*_args, **_kwargs):
        raise SQLAlchemyError("synthetic failure")

    monkeypatch.setattr(proposals, "audit", fail_audit)
    response = client.post(
        "/api/v1/proposals",
        headers=headers,
        json={"case_id": str(data["visible"]), "draft": "Hello"},
    )
    assert response.status_code == 503
    with Session(bind=connection) as db:
        assert (
            db.scalar(
                select(ActionProposal.id).where(
                    ActionProposal.tenant_id == data["tenant"]
                )
            )
            is None
        )
        assert (
            db.scalar(
                select(ProposalSnapshot.id).where(
                    ProposalSnapshot.tenant_id == data["tenant"]
                )
            )
            is None
        )


def test_missing_csrf_and_unavailable_policy_fail_closed(auth_context):
    client, connection, data, headers = setup_context(auth_context)
    payload = {"case_id": str(data["visible"]), "draft": "Synthetic reply"}
    no_csrf = {key: value for key, value in headers.items() if key != "X-CSRF-Token"}
    assert (
        client.post("/api/v1/proposals", headers=no_csrf, json=payload).status_code
        == 403
    )
    with Session(bind=connection, join_transaction_mode="create_savepoint") as db:
        policy = db.scalar(
            select(SecurityPolicy).where(SecurityPolicy.tenant_id == data["tenant"])
        )
        policy.active = False
        db.commit()
    response = client.post("/api/v1/proposals", headers=headers, json=payload)
    assert response.status_code == 403
    with Session(bind=connection) as db:
        event = db.scalar(
            select(AuditEvent).where(
                AuditEvent.tenant_id == data["tenant"],
                AuditEvent.actor_membership_id == data["member"],
                AuditEvent.category == "POLICY",
                AuditEvent.reason_code == "POLICY_UNAVAILABLE",
            )
        )
        assert event is not None and event.decision == "DENY"
        assert (
            db.scalar(
                select(ActionProposal.id).where(
                    ActionProposal.tenant_id == data["tenant"]
                )
            )
            is None
        )

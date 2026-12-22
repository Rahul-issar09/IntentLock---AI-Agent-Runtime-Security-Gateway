"""PostgreSQL-backed reviewer authorization and decision flows."""

from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    ActionProposal,
    AuditEvent,
    Membership,
    MembershipRole,
    ProposalReview,
    Role,
    User,
)
from app.passwords import hash_password
from test_proposal_api import auth_context_fixture, setup_context  # noqa: F401
from test_auth import login


def prepare_review(auth_context, region="north"):
    client, connection, data, operator_headers = setup_context(auth_context, region)
    created = client.post(
        "/api/v1/proposals",
        headers=operator_headers,
        json={"case_id": str(data["visible"]), "draft": "Bonjour ☕\nSynthetic reply"},
    )
    assert created.status_code == 201
    proposal_id = created.json()["proposal_id"]
    reviewer_login = "reviewer-" + uuid4().hex
    with Session(bind=connection, join_transaction_mode="create_savepoint") as db:
        user = User(
            login=reviewer_login,
            password_hash=hash_password("synthetic reviewer password"),
        )
        db.add(user)
        db.flush()
        member = Membership(tenant_id=data["tenant"], user_id=user.id, team="support")
        db.add(member)
        db.flush()
        role = db.scalar(
            select(Role).where(
                Role.tenant_id == data["tenant"], Role.name == "REVIEWER"
            )
        )
        db.add(
            MembershipRole(
                tenant_id=data["tenant"], membership_id=member.id, role_id=role.id
            )
        )
        db.commit()
    reviewer = {"tenant": auth_context[2]["tenant"], "login": reviewer_login}
    signed_in = login(client, reviewer, password="synthetic reviewer password")
    assert signed_in.status_code == 200
    headers = {
        "Origin": "http://127.0.0.1:3000",
        "X-CSRF-Token": signed_in.json()["csrf_token"],
        "Idempotency-Key": "synthetic-review-key",
    }
    return client, connection, data, proposal_id, headers


@pytest.mark.parametrize(
    "choice,status,reason",
    [
        ("approve", "APPROVED", "HUMAN_APPROVED"),
        ("reject", "REJECTED", "HUMAN_REJECTED"),
    ],
)
def test_independent_reviewer_queue_detail_decision_and_retry(
    auth_context, choice, status, reason
):
    client, connection, data, proposal_id, headers = prepare_review(auth_context)
    queue = client.get("/api/v1/reviews?limit=1")
    assert queue.status_code == 200 and queue.json()["pending_count"] == 1
    assert queue.json()["items"][0]["proposal_id"] == proposal_id
    detail = client.get(f"/api/v1/reviews/{proposal_id}")
    assert detail.status_code == 200
    assert detail.json()["draft"] == "Bonjour ☕\nSynthetic reply"
    assert detail.json()["destination"] == "customer@example.invalid"
    assert "PRIVATE_TEST_42" not in detail.text and "password_hash" not in detail.text
    path = f"/api/v1/reviews/{proposal_id}/decision"
    payload = {"decision": choice, "expected_version": 1}
    assert (
        client.post(
            path,
            json=payload,
            headers={k: v for k, v in headers.items() if k != "X-CSRF-Token"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            path, json={**payload, "draft": "Changed"}, headers=headers
        ).status_code
        == 422
    )
    assert (
        client.post(
            path,
            json={**payload, "recipient": "other@example.invalid"},
            headers=headers,
        ).status_code
        == 422
    )
    result = client.post(path, json=payload, headers=headers)
    assert result.status_code == 200, result.text
    assert result.json()["status"] == status and result.json()["version"] == 2
    retry = client.post(path, json=payload, headers=headers)
    assert retry.status_code == 200 and retry.json() == result.json()
    assert (
        client.post(
            path,
            json={
                **payload,
                "decision": "reject" if choice == "approve" else "approve",
            },
            headers=headers,
        ).status_code
        == 409
    )
    with Session(bind=connection) as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(ProposalReview)
                .where(ProposalReview.tenant_id == data["tenant"])
            )
            == 1
        )
        assert (
            db.scalar(
                select(ActionProposal.status).where(ActionProposal.id == proposal_id)
            )
            == status
        )
        events = list(
            db.scalars(
                select(AuditEvent).where(
                    AuditEvent.tenant_id == data["tenant"],
                    AuditEvent.reason_code == reason,
                )
            )
        )
        assert events and all(
            "example.invalid" not in str(event.safe_metadata)
            and "Bonjour" not in str(event.safe_metadata)
            for event in events
        )


def test_self_review_denied_even_if_user_has_reviewer_role(auth_context):
    client, connection, data, headers = setup_context(auth_context)
    created = client.post(
        "/api/v1/proposals",
        headers=headers,
        json={"case_id": str(data["visible"]), "draft": "Synthetic reply"},
    )
    proposal_id = created.json()["proposal_id"]
    with Session(bind=connection, join_transaction_mode="create_savepoint") as db:
        role = db.scalar(
            select(Role).where(
                Role.tenant_id == data["tenant"], Role.name == "REVIEWER"
            )
        )
        db.add(
            MembershipRole(
                tenant_id=data["tenant"], membership_id=data["member"], role_id=role.id
            )
        )
        db.commit()
    assert client.get("/api/v1/reviews").json()["pending_count"] == 0
    assert client.get(f"/api/v1/reviews/{proposal_id}").status_code == 403
    for decision in ("approve", "reject"):
        assert (
            client.post(
                f"/api/v1/reviews/{proposal_id}/decision",
                headers=headers,
                json={"decision": decision, "expected_version": 1},
            ).status_code
            == 403
        )
    with Session(bind=connection) as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(ProposalReview)
                .where(ProposalReview.tenant_id == data["tenant"])
            )
            == 0
        )
        assert (
            db.scalar(
                select(ActionProposal.status).where(ActionProposal.id == proposal_id)
            )
            == "PENDING"
        )


def test_operator_and_auditor_cannot_access_queue(auth_context):
    client, connection, data, _ = setup_context(auth_context)
    assert client.get("/api/v1/reviews").status_code == 403
    with Session(bind=connection, join_transaction_mode="create_savepoint") as db:
        role = db.scalar(
            select(Role).where(Role.tenant_id == data["tenant"], Role.name == "AUDITOR")
        )
        db.add(
            MembershipRole(
                tenant_id=data["tenant"], membership_id=data["member"], role_id=role.id
            )
        )
        db.commit()
    assert client.get("/api/v1/reviews").status_code == 403


def test_stale_version_and_invalid_csrf_are_rejected(auth_context):
    client, connection, data, proposal_id, headers = prepare_review(auth_context)
    path = f"/api/v1/reviews/{proposal_id}/decision"
    assert (
        client.post(
            path,
            headers={**headers, "X-CSRF-Token": "invalid"},
            json={"decision": "approve", "expected_version": 1},
        ).status_code
        == 403
    )
    with Session(bind=connection) as db:
        event = db.scalar(
            select(AuditEvent).where(
                AuditEvent.tenant_id == data["tenant"],
                AuditEvent.reason_code == "AUTH_FAILED",
                AuditEvent.category == "APPROVAL",
            )
        )
        assert (
            event is not None and event.decision == "DENY" and event.proposal_id is None
        )
    assert (
        client.post(
            path, headers=headers, json={"decision": "approve", "expected_version": 2}
        ).status_code
        == 409
    )
    assert client.get(f"/api/v1/reviews/{proposal_id}").json()["status"] == "PENDING"


def test_audit_failure_rolls_back_review_and_transition(auth_context, monkeypatch):
    from sqlalchemy.exc import SQLAlchemyError
    from app import reviews

    client, connection, data, proposal_id, headers = prepare_review(auth_context)

    def fail_audit(*_args, **_kwargs):
        raise SQLAlchemyError("synthetic audit failure")

    monkeypatch.setattr(reviews, "audit", fail_audit)
    response = client.post(
        f"/api/v1/reviews/{proposal_id}/decision",
        headers=headers,
        json={"decision": "approve", "expected_version": 1},
    )
    assert response.status_code == 503
    with Session(bind=connection) as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(ProposalReview)
                .where(ProposalReview.tenant_id == data["tenant"])
            )
            == 0
        )
        assert (
            db.scalar(
                select(ActionProposal.status).where(ActionProposal.id == proposal_id)
            )
            == "PENDING"
        )


def test_expiration_boundary_is_inclusive():
    from datetime import datetime, timedelta, timezone
    from app.reviews import is_expired

    deadline = datetime.now(timezone.utc)
    assert not is_expired(deadline - timedelta(microseconds=1), deadline)
    assert is_expired(deadline, deadline)
    assert is_expired(deadline + timedelta(microseconds=1), deadline)


def test_revoked_reviewer_cannot_read_or_decide(auth_context):
    client, connection, data, proposal_id, headers = prepare_review(auth_context)
    session = client.get("/api/v1/session").json()
    with Session(bind=connection, join_transaction_mode="create_savepoint") as db:
        member = db.get(Membership, UUID(session["membership_id"]))
        member.active = False
        db.commit()
    assert client.get("/api/v1/reviews").status_code == 401
    assert (
        client.post(
            f"/api/v1/reviews/{proposal_id}/decision",
            headers=headers,
            json={"decision": "approve", "expected_version": 1},
        ).status_code
        == 401
    )
    with Session(bind=connection) as db:
        assert (
            db.scalar(
                select(ActionProposal.status).where(ActionProposal.id == proposal_id)
            )
            == "PENDING"
        )
        assert (
            db.scalar(
                select(func.count())
                .select_from(ProposalReview)
                .where(ProposalReview.tenant_id == data["tenant"])
            )
            == 0
        )


def test_review_queue_pagination_is_tenant_scoped(auth_context):
    import test_security_foundation as security

    client, connection, data, first_id, _ = prepare_review(auth_context)
    reviewer_login = client.get("/api/v1/session").json()["login"]
    operator = login(client, auth_context[2])
    assert operator.status_code == 200
    headers = {
        "Origin": "http://127.0.0.1:3000",
        "X-CSRF-Token": operator.json()["csrf_token"],
        "Idempotency-Key": "second-proposal",
    }
    second = client.post(
        "/api/v1/proposals",
        headers=headers,
        json={"case_id": str(data["visible"]), "draft": "Another synthetic reply"},
    )
    assert second.status_code == 201
    with Session(bind=connection, join_transaction_mode="create_savepoint") as db:
        foreign_context = security.seed_context(db)
        foreign = security.proposal_for(foreign_context)
        db.add(foreign)
        db.flush()
        db.add(security.snapshot_for(foreign_context, foreign))
        db.commit()
    reviewer = login(
        client,
        {"tenant": auth_context[2]["tenant"], "login": reviewer_login},
        password="synthetic reviewer password",
    )
    assert reviewer.status_code == 200
    first = client.get("/api/v1/reviews?limit=1").json()
    assert (
        first["pending_count"] == 2
        and len(first["items"]) == 1
        and first["next_cursor"]
    )
    last = client.get(f"/api/v1/reviews?limit=1&cursor={first['next_cursor']}").json()
    assert (
        last["pending_count"] == 2
        and len(last["items"]) == 1
        and last["next_cursor"] is None
    )
    assert {first["items"][0]["proposal_id"], last["items"][0]["proposal_id"]} == {
        first_id,
        second.json()["proposal_id"],
    }


def test_changed_contact_marks_proposal_stale_without_review(auth_context):
    from app.models import Contact

    client, connection, data, proposal_id, headers = prepare_review(auth_context)
    with Session(bind=connection, join_transaction_mode="create_savepoint") as db:
        proposal = db.get(ActionProposal, UUID(proposal_id))
        contact = db.get(Contact, proposal.contact_id)
        contact.verified = False
        db.commit()
    result = client.post(
        f"/api/v1/reviews/{proposal_id}/decision",
        headers=headers,
        json={"decision": "approve", "expected_version": 1},
    )
    assert result.status_code == 409
    with Session(bind=connection) as db:
        assert (
            db.scalar(
                select(ActionProposal.status).where(ActionProposal.id == proposal_id)
            )
            == "STALE"
        )
        assert (
            db.scalar(
                select(func.count())
                .select_from(ProposalReview)
                .where(ProposalReview.tenant_id == data["tenant"])
            )
            == 0
        )
        assert (
            db.scalar(
                select(AuditEvent.reason_code).where(
                    AuditEvent.tenant_id == data["tenant"],
                    AuditEvent.reason_code == "CONTACT_CHANGED",
                )
            )
            == "CONTACT_CHANGED"
        )


def test_revoked_approval_permission_is_rechecked(auth_context):
    from app.models import Permission, RolePermission

    client, connection, data, proposal_id, headers = prepare_review(auth_context)
    with Session(bind=connection, join_transaction_mode="create_savepoint") as db:
        role = db.scalar(
            select(Role).where(
                Role.tenant_id == data["tenant"], Role.name == "REVIEWER"
            )
        )
        permission = db.scalar(
            select(Permission).where(Permission.name == "reviews.approve")
        )
        db.delete(db.get(RolePermission, (data["tenant"], role.id, permission.id)))
        db.commit()
    assert client.get(f"/api/v1/reviews/{proposal_id}").status_code == 200
    response = client.post(
        f"/api/v1/reviews/{proposal_id}/decision",
        headers=headers,
        json={"decision": "approve", "expected_version": 1},
    )
    assert response.status_code == 403
    with Session(bind=connection) as db:
        assert (
            db.scalar(
                select(ActionProposal.status).where(ActionProposal.id == proposal_id)
            )
            == "PENDING"
        )
        assert (
            db.scalar(
                select(func.count())
                .select_from(ProposalReview)
                .where(ProposalReview.tenant_id == data["tenant"])
            )
            == 0
        )

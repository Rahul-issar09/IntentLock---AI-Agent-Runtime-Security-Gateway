"""PostgreSQL enforces tenant, independence and review immutability."""

from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.models import Membership, ProposalReview, User
import test_security_foundation as security

db_fixture = pytest.fixture(name="db")(security.db.__wrapped__)
context_fixture = pytest.fixture(name="context")(security.context.__wrapped__)


def test_review_record_and_transition_are_atomic_and_immutable(db, context):
    tenant, user, member, *_ = context
    proposal = security.proposal_for(context)
    db.add(proposal)
    db.flush()
    db.add(security.snapshot_for(context, proposal))
    reviewer = User(login="reviewer-" + uuid4().hex, password_hash="synthetic")
    db.add(reviewer)
    db.flush()
    reviewer_member = Membership(
        tenant_id=tenant.id, user_id=reviewer.id, team="support"
    )
    db.add(reviewer_member)
    db.flush()

    def review(user_id, member_id, tenant_id=tenant.id, key=None):
        return ProposalReview(
            tenant_id=tenant_id,
            proposal_id=proposal.id,
            reviewer_user_id=user_id,
            reviewer_membership_id=member_id,
            reviewer_membership_version=1,
            proposal_version=1,
            decision="APPROVE",
            request_key=key or uuid4().hex,
            request_fingerprint="synthetic",
        )

    with pytest.raises(DBAPIError), db.begin_nested():
        db.add(review(user.id, member.id))
        db.flush()
    with pytest.raises(DBAPIError), db.begin_nested():
        db.add(review(reviewer.id, reviewer_member.id, tenant_id=uuid4()))
        db.flush()
    row = review(reviewer.id, reviewer_member.id)
    db.add(row)
    db.flush()
    proposal.status = "APPROVED"
    proposal.version = 2
    db.flush()
    db.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
    with pytest.raises(DBAPIError), db.begin_nested():
        db.execute(
            text("UPDATE proposal_reviews SET decision='REJECT' WHERE id=:id"),
            {"id": row.id},
        )
    with pytest.raises(DBAPIError), db.begin_nested():
        db.execute(text("DELETE FROM proposal_reviews WHERE id=:id"), {"id": row.id})
    with pytest.raises(DBAPIError), db.begin_nested():
        db.execute(
            text(
                "UPDATE action_proposals SET status='REJECTED', version=3 WHERE id=:id"
            ),
            {"id": proposal.id},
        )

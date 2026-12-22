"""PostgreSQL enforces tenant, independence and review immutability."""

from datetime import datetime, timezone
from uuid import uuid4

import pytest
from sqlalchemy import func, select, text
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
    forged_time = datetime(2000, 1, 1, tzinfo=timezone.utc)
    row.decided_at = forged_time
    before_time = db.scalar(select(func.clock_timestamp()))
    db.add(row)
    db.flush()
    db.refresh(row)
    after_time = db.scalar(select(func.clock_timestamp()))
    assert before_time <= row.decided_at <= after_time and row.decided_at != forged_time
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


@pytest.mark.parametrize("legacy_name", [False, True])
def test_review_migrations_preserve_tenants_and_match_metadata(db, legacy_name):
    from alembic import command
    from alembic.autogenerate import compare_metadata
    from alembic.config import Config
    from alembic.migration import MigrationContext
    from sqlalchemy import inspect
    from app.models import Base

    connection = db.connection()
    schema = "intentlock_review_migration_" + uuid4().hex
    connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
    config = Config("alembic.ini")
    config.attributes["connection"] = connection
    command.upgrade(config, "0007_proposal_reviews")
    tenant_id = uuid4()
    connection.execute(
        text("INSERT INTO tenants (id,slug) VALUES (:id,'synthetic-preserved')"),
        {"id": tenant_id},
    )
    if legacy_name:
        connection.execute(
            text(
                "ALTER TABLE tenants RENAME CONSTRAINT uq_tenants_slug TO tenants_slug_key"
            )
        )
    command.upgrade(config, "head")
    assert (
        connection.scalar(
            text("SELECT slug FROM tenants WHERE id=:id"), {"id": tenant_id}
        )
        == "synthetic-preserved"
    )
    assert [
        item["name"] for item in inspect(connection).get_unique_constraints("tenants")
    ] == ["uq_tenants_slug"]
    assert not compare_metadata(MigrationContext.configure(connection), Base.metadata)
    assert inspect(connection).has_table("proposal_reviews", schema=schema)
    with pytest.raises(DBAPIError), db.begin_nested():
        connection.execute(text(f'TRUNCATE "{schema}".proposal_reviews'))

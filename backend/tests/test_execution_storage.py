"""Revalidation migration preserves old snapshots and binds new assignment context."""

from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.models import ProposalSnapshot
import test_security_foundation as security

db_fixture = pytest.fixture(name="db")(security.db.__wrapped__)
context_fixture = pytest.fixture(name="context")(security.context.__wrapped__)


def test_new_snapshot_assignment_is_bound_by_database(db, context):
    proposal = security.proposal_for(context)
    db.add(proposal)
    db.flush()
    snapshot = security.snapshot_for(context, proposal)
    snapshot.case_assigned_team = "forged"
    snapshot.case_assigned_membership_id = uuid4()
    db.add(snapshot)
    db.flush()
    db.refresh(snapshot)
    assert snapshot.case_assigned_team == context[5].assigned_team
    assert snapshot.case_assigned_membership_id == context[5].assigned_membership_id
    with pytest.raises(DBAPIError), db.begin_nested():
        db.execute(
            text(
                "UPDATE proposal_snapshots SET case_assigned_team='other' WHERE id=:id"
            ),
            {"id": snapshot.id},
        )


def test_legacy_snapshot_is_preserved_without_fabricating_old_assignment(db):
    connection = db.connection()
    schema = "intentlock_execution_upgrade_" + uuid4().hex
    connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
    config = Config("alembic.ini")
    config.attributes["connection"] = connection
    command.upgrade(config, "0009_review_expiry_guard")
    with Session(
        bind=connection,
        join_transaction_mode="create_savepoint",
        expire_on_commit=False,
    ) as seed:
        context = security.seed_context(seed)
        proposal = security.proposal_for(context)
        seed.add(proposal)
        seed.flush()
        snapshot_id = uuid4()
        seed.execute(
            text("""INSERT INTO proposal_snapshots
          (id,tenant_id,proposal_id,tool,operation,draft,destination,contact_version,case_version,
           membership_version,agent_version,policy_revision)
          VALUES (:id,:tenant,:proposal,'propose_reply','propose_reply','Synthetic','synthetic@example.invalid',1,1,1,1,1)"""),
            {"id": snapshot_id, "tenant": context[0].id, "proposal": proposal.id},
        )
        seed.commit()
    command.upgrade(config, "head")
    with Session(bind=connection, join_transaction_mode="create_savepoint") as check:
        snapshot = check.get(ProposalSnapshot, snapshot_id)
        assert snapshot.draft == "Synthetic"
        assert (
            snapshot.case_assigned_team is None
            and snapshot.case_assigned_membership_id is None
        )

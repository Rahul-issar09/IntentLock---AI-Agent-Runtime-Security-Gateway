"""Internal matrix observations; these are not REST dispatch executions."""

import json
from datetime import timedelta

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.execution_revalidation import revalidate_and_continue
from app.models import (
    ActionProposal,
    AuditEvent,
    Contact,
    Membership,
    MembershipRole,
    SecurityPolicy,
    SupportCase,
)
import test_execution_concurrency as concurrency
from test_execution_revalidation import identity

execution_fixture = pytest.fixture(name="isolated_execution")(
    concurrency.isolated_execution.__wrapped__
)

CASES = [
    (22, "STALE", "CONTACT_CHANGED"),
    (23, "STALE", "POLICY_CHANGED"),
    (24, "DENY", "REVIEWER_FORBIDDEN"),
    (25, "DENY", "MEMBERSHIP_INACTIVE"),
    (26, "STALE", "CASE_CHANGED"),
    (27, "EXPIRED", "EXPIRED"),
    (28, "ERROR", "POLICY_UNAVAILABLE"),
]


@pytest.mark.parametrize(
    "isolated_execution", [False, True], indirect=True, ids=["ascii", "unicode"]
)
@pytest.mark.parametrize("number,decision,reason", CASES)
def test_internal_execution_scenario(
    isolated_execution, number, decision, reason, record_property
):
    engine, schema, data = isolated_execution
    with Session(engine) as db, db.begin():
        if number == 22:
            # A version change alone, without replacing the address.
            db.get(Contact, data["contact"]).display_name = "Changed synthetic name"
        elif number in (23, 28):
            db.get(SecurityPolicy, data["policy"]).active = False
            db.flush()
            if number == 23:
                db.add(
                    SecurityPolicy(
                        tenant_id=data["tenant"],
                        author_membership_id=data["requester"],
                        name="synthetic revision",
                        description="synthetic",
                        revision=2,
                        active=True,
                        configuration={
                            "allowed_tools": ["read_case", "propose_reply"],
                            "require_review": True,
                        },
                    )
                )
        elif number == 24:
            db.delete(
                db.get(
                    MembershipRole,
                    (data["tenant"], data["reviewer"], data["reviewer_role"]),
                )
            )
        elif number == 25:
            db.get(Membership, data["requester"]).active = False
        elif number == 26:
            db.get(SupportCase, data["case"]).assigned_team = "other synthetic team"
        elif number == 27:
            deadline = db.scalar(
                select(ActionProposal.expires_at).where(
                    ActionProposal.id == data["proposal"]
                )
            )
            db.execute(
                text(f'UPDATE "{schema}".test_clock SET instant=:instant'),
                {"instant": deadline + timedelta(microseconds=1)},
            )
    with engine.connect() as connection:
        if number == 27:
            connection.execute(text(f'SET search_path TO pg_catalog,"{schema}"'))
            connection.execute(text(f'SET search_path TO "{schema}",pg_catalog'))
            connection.commit()
        with Session(connection) as db:
            result = revalidate_and_continue(
                db,
                identity(data),
                data["proposal"],
                lambda *_: pytest.fail("unexpected continuation"),
            )
            with db.begin():
                event = db.scalar(
                    select(AuditEvent).where(
                        AuditEvent.tenant_id == data["tenant"],
                        AuditEvent.category == "EXECUTION",
                    )
                )
                status = db.scalar(
                    select(ActionProposal.status).where(
                        ActionProposal.id == data["proposal"]
                    )
                )
                observed = {
                    "decision": result.decision,
                    "reason": result.reason,
                    "audit_decision": event.decision,
                    "audit_reason": event.reason_code,
                    "proposal_status": status,
                }
    record_property("observation", json.dumps(observed))
    assert (result.decision, result.reason) == (decision, reason)
    audit_decision = "DENY" if decision in ("DENY", "STALE", "EXPIRED") else decision
    assert (observed["audit_decision"], observed["audit_reason"]) == (
        audit_decision,
        reason,
    )

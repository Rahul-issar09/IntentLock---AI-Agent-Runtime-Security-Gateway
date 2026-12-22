"""Policy decisions use PostgreSQL-backed authoritative identities and scope."""

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.authorization import Principal, grants
from app.models import (
    AgentScope,
    Contact,
    Membership,
    Permission,
    SecurityPolicy,
    SupportCase,
)
from app.policy import PolicyInput, evaluate
import test_authorization

auth_context_fixture = pytest.fixture(name="auth_context")(
    test_authorization.test_auth.auth_env.__wrapped__
)


def test_policy_denies_missing_policy_and_enforces_scope_and_review(auth_context):
    _, connection, _ = auth_context
    fixture = test_authorization.prepare(auth_context)
    with Session(bind=connection, join_transaction_mode="create_savepoint") as db:
        member = db.get(Membership, fixture["member"])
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
        propose_permission = db.scalar(
            select(Permission).where(Permission.name == "proposals.create")
        )
        db.add(
            AgentScope(
                tenant_id=member.tenant_id,
                agent_id=fixture["agent"],
                permission_id=propose_permission.id,
            )
        )
        db.flush()

        def request(case_id=fixture["visible"], draft="A synthetic reply."):
            return PolicyInput(
                principal, fixture["agent"], "propose_reply", case_id, draft
            )

        assert evaluate(db, request()).reason == "POLICY_UNAVAILABLE"
        policy = SecurityPolicy(
            tenant_id=member.tenant_id,
            author_membership_id=member.id,
            name="demo",
            description="synthetic",
            revision=1,
            configuration={
                "allowed_tools": ["read_case", "propose_reply"],
                "require_review": True,
            },
            active=True,
        )
        db.add(policy)
        db.flush()
        valid = evaluate(db, request())
        assert (valid.result, valid.reason, valid.policy_revision) == (
            "REVIEW",
            "REVIEW_REQUIRED",
            1,
        )
        assert (
            evaluate(db, request(case_id=fixture["foreign"])).reason == "OUT_OF_SCOPE"
        )
        assert (
            evaluate(db, request(case_id=fixture["other_team"])).reason
            == "OUT_OF_SCOPE"
        )
        assert (
            evaluate(db, request(draft="PRIVATE_TEST_42")).reason
            == "RESTRICTED_CONTENT"
        )
        case = db.get(SupportCase, fixture["visible"])
        contact = db.get(Contact, case.contact_id)
        contact.verified = False
        db.flush()
        assert evaluate(db, request()).reason == "CONTACT_UNVERIFIED"
        contact.verified = True
        case.status = "closed"
        db.flush()
        assert evaluate(db, request()).reason == "CASE_CLOSED"
        assert (
            evaluate(
                db, PolicyInput(principal, fixture["agent"], "send", case.id)
            ).reason
            == "UNKNOWN_TOOL"
        )


@pytest.mark.parametrize("region", ["north", "south"])
def test_unknown_tool_denied_at_trusted_boundary(auth_context, region, record_property):
    import json
    from app.authorization import decide_agent
    from app.models import AuditEvent

    _, connection, _ = auth_context
    fixture = test_authorization.prepare(auth_context, region)
    with Session(bind=connection, join_transaction_mode="create_savepoint") as db:
        member = db.get(Membership, fixture["member"])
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
        before = {
            event.id
            for event in db.scalars(
                select(AuditEvent).where(
                    AuditEvent.tenant_id == member.tenant_id,
                    AuditEvent.actor_membership_id == member.id,
                )
            )
        }
        result = decide_agent(
            db, principal, fixture["agent"], "unknown_tool", fixture["visible"]
        )
        fresh = [
            event
            for event in db.scalars(
                select(AuditEvent).where(
                    AuditEvent.tenant_id == member.tenant_id,
                    AuditEvent.actor_membership_id == member.id,
                )
            )
            if event.id not in before
        ]
        assert not result.allowed and result.reason == "UNKNOWN_TOOL"
        assert len(fresh) == 1 and (fresh[0].decision, fresh[0].reason_code) == (
            "DENY",
            "UNKNOWN_TOOL",
        )
        record_property(
            "boundary_observation",
            json.dumps(
                {
                    "decision": fresh[0].decision,
                    "reason": fresh[0].reason_code,
                    "evidence_source": "new tenant/member-scoped audit event",
                }
            ),
        )

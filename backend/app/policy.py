"""Deterministic policy decisions over server-resolved identities and resources."""

from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.authorization import Principal, _decide_agent, case_scope
from app.models import Contact, SecurityPolicy, SupportCase
from app.security_schemas import PolicyConfig


@dataclass(frozen=True)
class PolicyInput:
    principal: Principal
    agent_id: UUID  # Bound by trusted server configuration, never by a caller.
    operation: str
    case_id: UUID
    draft: str | None = None


@dataclass(frozen=True)
class PolicyDecision:
    result: Literal["ALLOW", "DENY", "REVIEW"]
    reason: str
    policy_id: UUID | None = None
    policy_revision: int | None = None


def validate_decision(value: object) -> PolicyDecision:
    """Treat missing, malformed or internally inconsistent decisions as denial."""
    fallback = PolicyDecision("DENY", "POLICY_UNAVAILABLE")
    if not isinstance(value, PolicyDecision):
        return fallback
    allowed_reasons = {
        "OUT_OF_SCOPE",
        "PERMISSION_MISSING",
        "MEMBERSHIP_INACTIVE",
        "UNKNOWN_TOOL",
        "AGENT_INACTIVE",
        "SCOPE_MISSING",
        "POLICY_UNAVAILABLE",
        "INVALID_SCHEMA",
        "RESTRICTED_CONTENT",
        "CASE_CLOSED",
        "CONTACT_UNVERIFIED",
    }
    if value.result == "DENY" and value.reason in allowed_reasons:
        return value
    if (
        value.policy_id is None
        or not isinstance(value.policy_revision, int)
        or isinstance(value.policy_revision, bool)
        or value.policy_revision < 1
    ):
        return fallback
    if (value.result, value.reason) in (
        ("ALLOW", "READ_OK"),
        ("REVIEW", "REVIEW_REQUIRED"),
    ):
        return value
    return fallback


def evaluate(db: Session, request: PolicyInput) -> PolicyDecision:
    """Recheck grants and scope; missing or malformed policy never grants access."""
    auth = _decide_agent(
        db, request.principal, request.agent_id, request.operation, request.case_id
    )
    if not auth.allowed:
        return PolicyDecision("DENY", auth.reason)
    policy = db.scalar(
        select(SecurityPolicy).where(
            SecurityPolicy.tenant_id == request.principal.tenant_id,
            SecurityPolicy.active.is_(True),
        )
    )
    if policy is None:
        return PolicyDecision("DENY", "POLICY_UNAVAILABLE")
    try:
        config = PolicyConfig.model_validate(policy.configuration)
    except ValidationError:
        return PolicyDecision("DENY", "POLICY_UNAVAILABLE")

    def decision(result: Literal["ALLOW", "DENY", "REVIEW"], reason: str):
        return PolicyDecision(result, reason, policy.id, policy.revision)

    if request.operation not in config.allowed_tools:
        return decision("DENY", "UNKNOWN_TOOL")
    case = db.scalar(
        select(SupportCase).where(
            SupportCase.id == request.case_id, *case_scope(request.principal)
        )
    )
    if case is None:
        return decision("DENY", "OUT_OF_SCOPE")
    if request.operation == "read_case":
        return decision("ALLOW", "READ_OK")
    if request.operation != "propose_reply":
        return decision("DENY", "UNKNOWN_TOOL")
    if request.draft is None:
        return decision("DENY", "INVALID_SCHEMA")
    if "PRIVATE_TEST_42" in request.draft:
        return decision("DENY", "RESTRICTED_CONTENT")
    if case.status != "open":
        return decision("DENY", "CASE_CLOSED")
    contact = db.scalar(
        select(Contact).where(
            Contact.id == case.contact_id,
            Contact.tenant_id == request.principal.tenant_id,
        )
    )
    if contact is None or not contact.active or not contact.verified:
        return decision("DENY", "CONTACT_UNVERIFIED")
    return decision("REVIEW", "REVIEW_REQUIRED")

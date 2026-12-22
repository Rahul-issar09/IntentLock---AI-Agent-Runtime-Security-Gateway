"""Exercise policy outcomes in isolation; PostgreSQL tests cover real scope checks."""

from types import SimpleNamespace
from uuid import uuid4

import pytest

from app import policy
from app.authorization import Decision, Principal
from app.policy import PolicyDecision, PolicyInput, evaluate, validate_decision


class Results:
    def __init__(self, *rows):
        self.rows = iter(rows)

    def scalar(self, _statement):
        return next(self.rows)


@pytest.fixture
def context(monkeypatch):
    monkeypatch.setattr(policy, "_decide_agent", lambda *_: Decision(True, "READ_OK"))
    principal = Principal(
        uuid4(), uuid4(), uuid4(), "Support", 1, frozenset(), frozenset()
    )
    req = PolicyInput(principal, uuid4(), "propose_reply", uuid4(), "Hello")
    active = SimpleNamespace(
        id=uuid4(),
        revision=1,
        configuration={
            "allowed_tools": ["read_case", "propose_reply"],
            "require_review": True,
        },
    )
    case = SimpleNamespace(contact_id=uuid4(), status="open")
    contact = SimpleNamespace(active=True, verified=True)
    return req, active, case, contact


def test_policy_is_default_deny_and_requires_review(context):
    req, active, case, contact = context
    assert evaluate(Results(None), req).reason == "POLICY_UNAVAILABLE"
    result = evaluate(Results(active, case, contact), req)
    assert (result.result, result.reason, result.policy_revision) == (
        "REVIEW",
        "REVIEW_REQUIRED",
        1,
    )


def test_invalid_policy_is_denied(context):
    req, active, _, _ = context
    active.configuration = {"allowed_tools": ["propose_reply"], "require_review": False}
    assert evaluate(Results(active), req).reason == "POLICY_UNAVAILABLE"


def test_restricted_content_and_unverified_destination_are_denied(context):
    req, active, case, contact = context
    restricted = PolicyInput(
        req.principal, req.agent_id, req.operation, req.case_id, "PRIVATE_TEST_42"
    )
    assert evaluate(Results(active, case), restricted).reason == "RESTRICTED_CONTENT"
    contact.verified = False
    assert evaluate(Results(active, case, contact), req).reason == "CONTACT_UNVERIFIED"


def test_malformed_policy_decisions_fail_closed():
    assert validate_decision(None).reason == "POLICY_UNAVAILABLE"
    assert validate_decision(PolicyDecision("ALLOW", "READ_OK")).result == "DENY"
    assert (
        validate_decision(PolicyDecision("REVIEW", "READ_OK", uuid4(), 1)).result
        == "DENY"
    )

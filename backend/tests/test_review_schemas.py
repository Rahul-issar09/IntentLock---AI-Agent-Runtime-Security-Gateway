"""Review decisions cannot replace the reviewed snapshot or impersonate a reviewer."""

import pytest
from pydantic import ValidationError

from app.review_schemas import ReviewDecisionInput


def test_review_decisions_accept_only_documented_choices_and_integer_versions():
    assert (
        ReviewDecisionInput(decision="approve", expected_version=1).decision
        == "approve"
    )
    assert (
        ReviewDecisionInput(decision="reject", expected_version=2).decision == "reject"
    )
    for data in (
        {"decision": "approve", "expected_version": True},
        {"decision": "approve", "expected_version": "1"},
        {"decision": "approve", "expected_version": 0},
        {"decision": "send", "expected_version": 1},
    ):
        with pytest.raises(ValidationError):
            ReviewDecisionInput.model_validate(data)


@pytest.mark.parametrize(
    "field", ["draft", "recipient", "tenant", "requester", "reviewer", "agent_id"]
)
def test_review_decision_rejects_replacement_or_identity_fields(field):
    with pytest.raises(ValidationError):
        ReviewDecisionInput.model_validate(
            {"decision": "approve", "expected_version": 1, field: "synthetic"}
        )

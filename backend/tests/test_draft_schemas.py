"""Input contracts and offline simulation do not depend on database state."""

from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.draft_schemas import DraftRequest, ProposalRequest, simulated_reply


def test_proposal_preserves_unicode_and_line_breaks():
    draft = "  Bonjour,\nRéponse synthétique ☕\n"
    assert ProposalRequest(case_id=uuid4(), draft=draft).draft == draft


@pytest.mark.parametrize("draft", ["", "  \n", "x" * 2001, "hello\tworld", "hi\x00"])
def test_invalid_drafts_are_rejected(draft):
    with pytest.raises(ValidationError):
        ProposalRequest(case_id=uuid4(), draft=draft)


def test_identity_and_recipient_fields_are_not_accepted():
    case = uuid4()
    for extra in ({"tenant_id": str(uuid4())}, {"recipient": "test@example.invalid"}):
        with pytest.raises(ValidationError):
            ProposalRequest.model_validate({"case_id": case, "draft": "Hello", **extra})
    with pytest.raises(ValidationError):
        DraftRequest.model_validate({"case_id": case, "task": "send"})


def test_simulated_reply_is_deterministic_and_contains_no_private_marker():
    result = simulated_reply()
    assert result == simulated_reply()
    assert "PRIVATE_TEST_42" not in result
    assert "@" not in result

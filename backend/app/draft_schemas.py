"""Strict public inputs for simulated drafting and proposal creation."""

import unicodedata
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictStr, field_validator


class DraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    task: Literal["draft_reply"]


class ProposalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    draft: StrictStr = Field(min_length=1, max_length=2000)

    @field_validator("draft")
    @classmethod
    def validate_draft(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Draft is blank")
        if any(unicodedata.category(c) == "Cc" and c not in "\r\n" for c in value):
            raise ValueError("Draft contains control characters")
        return value


def simulated_reply() -> str:
    """Return a deterministic suggestion without exposing case or contact data."""
    return "Hello,\n\nThank you for contacting support. We are reviewing your request and will follow up with you.\n\nKind regards,\nSupport team"

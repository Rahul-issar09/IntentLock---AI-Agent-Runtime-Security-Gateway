"""Strict review inputs and explicit reviewer-facing projections."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictInt


class ReviewDecisionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approve", "reject"]
    expected_version: StrictInt = Field(ge=1)


class ReviewSummary(BaseModel):
    proposal_id: UUID
    case_reference: str
    requester: str
    expires_at: datetime
    status: str
    version: int
    seconds_remaining: int


class ReviewPage(BaseModel):
    items: list[ReviewSummary]
    next_cursor: UUID | None
    pending_count: int


class ReviewDetail(ReviewSummary):
    agent: str
    destination: str
    draft: str
    policy_revision: int
    created_at: datetime
    explanation: str


class ReviewDecisionResult(BaseModel):
    proposal_id: UUID
    status: Literal["APPROVED", "REJECTED"]
    decision: Literal["approve", "reject"]
    version: int
    decided_at: datetime

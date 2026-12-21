"""Strict allowlists; storage schemas do not grant permissions."""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class PolicyConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    allowed_tools: list[Literal["read_case", "propose_reply"]] = Field(max_length=2)
    require_review: Literal[True] = True


class AuditMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    channel: Literal["REST", "MCP", "SYSTEM"] | None = None
    operation: Literal["read_case", "propose_reply", "login", "logout", "review", "dispatch"] | None = None

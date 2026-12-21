"""Explicit projections; callers must authorize access before constructing them."""
from uuid import UUID
from pydantic import BaseModel, ConfigDict


class PublicCase(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    reference: str
    title: str
    public_description: str
    status: str
    priority: str
    version: int


class RestrictedNote(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    case_id: UUID
    author_membership_id: UUID
    content: str

"""Review authorization is resolved from current server-side identity and grants."""

from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from app.authorization import Principal


@dataclass(frozen=True)
class ReviewTarget:
    tenant_id: UUID
    requester_user_id: UUID


def reviewer_denial(
    principal: Principal,
    target: ReviewTarget | None,
    action: Literal["read", "approve", "reject"],
    *,
    active: bool,
) -> str | None:
    """None means authorized; values are internal audit reasons, not public details."""
    if not active:
        return "MEMBERSHIP_INACTIVE"
    if target is None or target.tenant_id != principal.tenant_id:
        return "OUT_OF_SCOPE"
    permission = {
        "read": "reviews.read",
        "approve": "reviews.approve",
        "reject": "reviews.reject",
    }.get(action)
    if (
        "REVIEWER" not in principal.roles
        or permission is None
        or permission not in principal.permissions
        or target.requester_user_id == principal.user_id
    ):
        return "REVIEWER_FORBIDDEN"
    return None

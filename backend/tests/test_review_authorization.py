"""Separation of duties is based on the user, including multi-role users."""

from uuid import uuid4

from app.authorization import Principal
from app.review_authorization import ReviewTarget, reviewer_denial


def test_review_authorization_requires_independent_active_reviewer_and_permission():
    tenant, user = uuid4(), uuid4()
    principal = Principal(
        user,
        tenant,
        uuid4(),
        "Support",
        1,
        frozenset({"REVIEWER", "OPERATOR"}),
        frozenset({"reviews.read", "reviews.approve", "reviews.reject"}),
    )
    independent = ReviewTarget(tenant, uuid4())
    assert reviewer_denial(principal, independent, "approve", active=True) is None
    assert (
        reviewer_denial(principal, ReviewTarget(tenant, user), "approve", active=True)
        == "REVIEWER_FORBIDDEN"
    )
    assert (
        reviewer_denial(principal, ReviewTarget(tenant, user), "reject", active=True)
        == "REVIEWER_FORBIDDEN"
    )
    assert (
        reviewer_denial(principal, ReviewTarget(uuid4(), uuid4()), "read", active=True)
        == "OUT_OF_SCOPE"
    )
    assert (
        reviewer_denial(principal, independent, "approve", active=False)
        == "MEMBERSHIP_INACTIVE"
    )
    operator = Principal(
        user,
        tenant,
        uuid4(),
        "Support",
        1,
        frozenset({"OPERATOR"}),
        frozenset({"reviews.approve"}),
    )
    assert (
        reviewer_denial(operator, independent, "approve", active=True)
        == "REVIEWER_FORBIDDEN"
    )

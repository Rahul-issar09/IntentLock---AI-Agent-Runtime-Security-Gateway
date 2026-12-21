"""Extend redacted audit reason codes for authentication."""

from alembic import op

revision = "0005_auth_audit_reasons"
down_revision = "0004_security_foundation"
branch_labels = None
depends_on = None

OLD = "'READ_OK','READ_FILTERED','OUT_OF_SCOPE','REVIEW_REQUIRED','UNKNOWN_TOOL','SCOPE_MISSING','MEMBERSHIP_INACTIVE','INVALID_SCHEMA','RESTRICTED_CONTENT','CONTACT_UNVERIFIED','CASE_CLOSED','REVIEWER_FORBIDDEN','HUMAN_REJECTED','EXPIRED','HUMAN_APPROVED','COMMITTED','CONTACT_CHANGED','POLICY_CHANGED','CASE_CHANGED','POLICY_UNAVAILABLE','AUTH_FAILED','SYSTEM_ERROR'"
NEW = (
    OLD
    + ",'AUTH_SUCCESS','SESSION_CREATED','SESSION_EXPIRED','SESSION_REVOKED','LOGOUT','RATE_LIMITED'"
)


def upgrade():
    op.drop_constraint(
        op.f("ck_audit_events_reason_code_valid"), "audit_events", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_audit_events_reason_code_valid"),
        "audit_events",
        "reason_code IN (" + NEW + ")",
    )


def downgrade():
    # Existing authentication events would make this intentionally fail, preserving audit history.
    op.drop_constraint(
        op.f("ck_audit_events_reason_code_valid"), "audit_events", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_audit_events_reason_code_valid"),
        "audit_events",
        "reason_code IN (" + OLD + ")",
    )

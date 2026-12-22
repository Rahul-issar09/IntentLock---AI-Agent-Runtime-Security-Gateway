"""Extend immutable context and audit for transaction-bound revalidation."""

from alembic import op
import sqlalchemy as sa

revision = "0010_execution_revalidation"
down_revision = "0009_review_expiry_guard"
branch_labels = None
depends_on = None

OLD = "'READ_OK','READ_FILTERED','OUT_OF_SCOPE','REVIEW_REQUIRED','UNKNOWN_TOOL','SCOPE_MISSING','MEMBERSHIP_INACTIVE','INVALID_SCHEMA','RESTRICTED_CONTENT','CONTACT_UNVERIFIED','CASE_CLOSED','REVIEWER_FORBIDDEN','HUMAN_REJECTED','EXPIRED','HUMAN_APPROVED','COMMITTED','CONTACT_CHANGED','POLICY_CHANGED','CASE_CHANGED','POLICY_UNAVAILABLE','AUTH_FAILED','SYSTEM_ERROR','AUTH_SUCCESS','SESSION_CREATED','SESSION_EXPIRED','SESSION_REVOKED','LOGOUT','RATE_LIMITED','PERMISSION_MISSING','AGENT_INACTIVE','AGENT_SCOPE_MISSING'"
NEW = (
    OLD
    + ",'REVALIDATION_OK','DISPATCHER_FORBIDDEN','SNAPSHOT_INVALID','REQUESTER_FORBIDDEN','AGENT_CHANGED','NOT_APPROVED'"
)


def upgrade():
    op.add_column(
        "proposal_snapshots",
        sa.Column("case_assigned_team", sa.String(80), nullable=True),
    )
    op.add_column(
        "proposal_snapshots",
        sa.Column("case_assigned_membership_id", sa.Uuid(), nullable=True),
    )
    op.create_foreign_key(
        "fk_snapshot_assigned_membership",
        "proposal_snapshots",
        "memberships",
        ["tenant_id", "case_assigned_membership_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.execute("""
    CREATE FUNCTION intentlock_snapshot_bind_assignment() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      SELECT c.assigned_team, c.assigned_membership_id INTO NEW.case_assigned_team, NEW.case_assigned_membership_id
      FROM action_proposals p JOIN support_cases c ON c.tenant_id=p.tenant_id AND c.id=p.case_id
      WHERE p.tenant_id=NEW.tenant_id AND p.id=NEW.proposal_id FOR SHARE OF c;
      IF NOT FOUND THEN RAISE EXCEPTION 'snapshot assignment unavailable'; END IF;
      RETURN NEW;
    END; $$
    """)
    op.execute(
        "CREATE TRIGGER snapshot_bind_assignment BEFORE INSERT ON proposal_snapshots FOR EACH ROW EXECUTE FUNCTION intentlock_snapshot_bind_assignment()"
    )
    op.add_column(
        "audit_events", sa.Column("requester_membership_id", sa.Uuid(), nullable=True)
    )
    op.add_column(
        "audit_events", sa.Column("reviewer_membership_id", sa.Uuid(), nullable=True)
    )
    op.add_column(
        "audit_events", sa.Column("policy_revision", sa.Integer(), nullable=True)
    )
    op.create_foreign_key(
        "fk_audit_requester_membership",
        "audit_events",
        "memberships",
        ["tenant_id", "requester_membership_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_audit_reviewer_membership",
        "audit_events",
        "memberships",
        ["tenant_id", "reviewer_membership_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_check_constraint(
        op.f("ck_audit_events_policy_revision_positive"),
        "audit_events",
        "policy_revision IS NULL OR policy_revision > 0",
    )
    op.drop_constraint(
        op.f("ck_audit_events_reason_code_valid"), "audit_events", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_audit_events_reason_code_valid"),
        "audit_events",
        "reason_code IN (" + NEW + ")",
    )
    op.execute("""
    CREATE OR REPLACE FUNCTION intentlock_proposal_guard() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'PENDING' THEN RAISE EXCEPTION 'proposal must start pending'; END IF;
        NEW.created_at := clock_timestamp(); NEW.expires_at := NEW.created_at + interval '5 minutes';
      ELSE
        IF ROW(NEW.id,NEW.tenant_id,NEW.actor_user_id,NEW.membership_id,NEW.agent_id,NEW.case_id,NEW.contact_id,NEW.policy_id,NEW.tool,NEW.request_key,NEW.request_fingerprint,NEW.created_at,NEW.expires_at) IS DISTINCT FROM
           ROW(OLD.id,OLD.tenant_id,OLD.actor_user_id,OLD.membership_id,OLD.agent_id,OLD.case_id,OLD.contact_id,OLD.policy_id,OLD.tool,OLD.request_key,OLD.request_fingerprint,OLD.created_at,OLD.expires_at) THEN
          RAISE EXCEPTION 'proposal context is immutable';
        END IF;
        IF NEW.status IS DISTINCT FROM OLD.status THEN
          IF NOT ((OLD.status='PENDING' AND NEW.status IN ('APPROVED','REJECTED','EXPIRED','STALE')) OR
                  (OLD.status='APPROVED' AND NEW.status IN ('STALE','EXPIRED','DENIED'))) OR NEW.version <> OLD.version + 1 THEN
            RAISE EXCEPTION 'invalid proposal transition';
          END IF;
          IF NEW.status='EXPIRED' AND clock_timestamp() < OLD.expires_at THEN RAISE EXCEPTION 'proposal has not expired'; END IF;
          IF NEW.status IN ('APPROVED','REJECTED') AND clock_timestamp() >= OLD.expires_at THEN RAISE EXCEPTION 'proposal has expired'; END IF;
        ELSIF NEW.version <> OLD.version THEN
          RAISE EXCEPTION 'proposal version changed without transition';
        END IF;
      END IF;
      RETURN NEW;
    END; $$
    """)
    op.execute("""
    CREATE OR REPLACE FUNCTION intentlock_no_late_stale() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF OLD.status IN ('PENDING','APPROVED') AND NEW.status='STALE' AND clock_timestamp() >= OLD.expires_at THEN
        RAISE EXCEPTION 'proposal has expired';
      END IF;
      RETURN NEW;
    END; $$
    """)


def downgrade():
    op.execute("""
    DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM proposal_snapshots WHERE case_assigned_team IS NOT NULL OR case_assigned_membership_id IS NOT NULL)
         OR EXISTS (SELECT 1 FROM audit_events WHERE requester_membership_id IS NOT NULL OR reviewer_membership_id IS NOT NULL OR policy_revision IS NOT NULL OR reason_code IN ('REVALIDATION_OK','DISPATCHER_FORBIDDEN','SNAPSHOT_INVALID','REQUESTER_FORBIDDEN','AGENT_CHANGED','NOT_APPROVED')) THEN
        RAISE EXCEPTION 'Cannot remove stored execution evidence';
      END IF;
    END $$
    """)
    op.execute("DROP TRIGGER snapshot_bind_assignment ON proposal_snapshots")
    op.execute("DROP FUNCTION intentlock_snapshot_bind_assignment()")
    op.drop_constraint(
        "fk_snapshot_assigned_membership", "proposal_snapshots", type_="foreignkey"
    )
    op.drop_column("proposal_snapshots", "case_assigned_membership_id")
    op.drop_column("proposal_snapshots", "case_assigned_team")
    op.drop_constraint(
        "fk_audit_requester_membership", "audit_events", type_="foreignkey"
    )
    op.drop_constraint(
        "fk_audit_reviewer_membership", "audit_events", type_="foreignkey"
    )
    op.drop_constraint(
        op.f("ck_audit_events_policy_revision_positive"), "audit_events", type_="check"
    )
    op.drop_constraint(
        op.f("ck_audit_events_reason_code_valid"), "audit_events", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_audit_events_reason_code_valid"),
        "audit_events",
        "reason_code IN (" + OLD + ")",
    )
    op.drop_column("audit_events", "policy_revision")
    op.drop_column("audit_events", "reviewer_membership_id")
    op.drop_column("audit_events", "requester_membership_id")
    op.execute("""
    CREATE OR REPLACE FUNCTION intentlock_proposal_guard() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'PENDING' THEN RAISE EXCEPTION 'proposal must start pending'; END IF;
        NEW.created_at := clock_timestamp(); NEW.expires_at := NEW.created_at + interval '5 minutes';
      ELSE
        IF ROW(NEW.id,NEW.tenant_id,NEW.actor_user_id,NEW.membership_id,NEW.agent_id,NEW.case_id,NEW.contact_id,NEW.policy_id,NEW.tool,NEW.request_key,NEW.request_fingerprint,NEW.created_at,NEW.expires_at) IS DISTINCT FROM
           ROW(OLD.id,OLD.tenant_id,OLD.actor_user_id,OLD.membership_id,OLD.agent_id,OLD.case_id,OLD.contact_id,OLD.policy_id,OLD.tool,OLD.request_key,OLD.request_fingerprint,OLD.created_at,OLD.expires_at) THEN RAISE EXCEPTION 'proposal context is immutable'; END IF;
        IF NEW.status IS DISTINCT FROM OLD.status THEN
          IF OLD.status <> 'PENDING' OR NEW.status NOT IN ('APPROVED','REJECTED','EXPIRED','STALE') OR NEW.version <> OLD.version + 1 THEN RAISE EXCEPTION 'invalid proposal transition'; END IF;
          IF NEW.status='EXPIRED' AND clock_timestamp() < OLD.expires_at THEN RAISE EXCEPTION 'proposal has not expired'; END IF;
          IF NEW.status IN ('APPROVED','REJECTED') AND clock_timestamp() >= OLD.expires_at THEN RAISE EXCEPTION 'proposal has expired'; END IF;
        ELSIF NEW.version <> OLD.version THEN RAISE EXCEPTION 'proposal version changed without transition'; END IF;
      END IF;
      RETURN NEW;
    END; $$
    """)
    op.execute("""
    CREATE OR REPLACE FUNCTION intentlock_no_late_stale() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF OLD.status='PENDING' AND NEW.status='STALE' AND clock_timestamp() >= OLD.expires_at THEN RAISE EXCEPTION 'proposal has expired'; END IF;
      RETURN NEW;
    END; $$
    """)

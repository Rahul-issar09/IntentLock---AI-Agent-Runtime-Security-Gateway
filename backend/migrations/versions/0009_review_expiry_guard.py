"""Prevent a stale transition after the server-controlled review deadline."""

from alembic import op

revision = "0009_review_expiry_guard"
down_revision = "0008_tenant_constraint_name"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
    CREATE FUNCTION intentlock_no_late_stale() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF OLD.status = 'PENDING' AND NEW.status = 'STALE' AND clock_timestamp() >= OLD.expires_at THEN
        RAISE EXCEPTION 'proposal has expired';
      END IF;
      RETURN NEW;
    END; $$
    """)
    op.execute(
        "CREATE TRIGGER no_late_stale BEFORE UPDATE ON action_proposals FOR EACH ROW EXECUTE FUNCTION intentlock_no_late_stale()"
    )


def downgrade():
    op.execute("DROP TRIGGER no_late_stale ON action_proposals")
    op.execute("DROP FUNCTION intentlock_no_late_stale()")

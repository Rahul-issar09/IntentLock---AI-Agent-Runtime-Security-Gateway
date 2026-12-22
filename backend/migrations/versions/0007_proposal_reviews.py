"""Add immutable independent human reviews without changing existing data."""

from alembic import op
import sqlalchemy as sa

revision = "0007_proposal_reviews"
down_revision = "0006_authorization_reasons"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "proposal_reviews",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("proposal_id", sa.Uuid(), nullable=False),
        sa.Column("reviewer_user_id", sa.Uuid(), nullable=False),
        sa.Column("reviewer_membership_id", sa.Uuid(), nullable=False),
        sa.Column("reviewer_membership_version", sa.Integer(), nullable=False),
        sa.Column("proposal_version", sa.Integer(), nullable=False),
        sa.Column("decision", sa.String(16), nullable=False),
        sa.Column("request_key", sa.String(128), nullable=False),
        sa.Column("request_fingerprint", sa.String(128), nullable=False),
        sa.Column(
            "decided_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("clock_timestamp()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_proposal_reviews")),
        sa.UniqueConstraint(
            "tenant_id",
            "proposal_id",
            name=op.f("uq_proposal_reviews_tenant_id_proposal_id"),
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "reviewer_user_id",
            "request_key",
            name=op.f("uq_proposal_reviews_tenant_id_reviewer_user_id_request_key"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "proposal_id"],
            ["action_proposals.tenant_id", "action_proposals.id"],
            name=op.f("fk_proposal_reviews_tenant_id_action_proposals"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "reviewer_membership_id", "reviewer_user_id"],
            ["memberships.tenant_id", "memberships.id", "memberships.user_id"],
            name=op.f("fk_proposal_reviews_tenant_id_memberships"),
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "decision IN ('APPROVE', 'REJECT')",
            name=op.f("ck_proposal_reviews_decision_valid"),
        ),
        sa.CheckConstraint(
            "reviewer_membership_version > 0 AND proposal_version > 0",
            name=op.f("ck_proposal_reviews_versions_positive"),
        ),
    )
    op.create_index(
        "ix_proposal_reviews_tenant_reviewer",
        "proposal_reviews",
        ["tenant_id", "reviewer_membership_id"],
    )
    op.execute(
        "CREATE TRIGGER reviews_immutable BEFORE UPDATE OR DELETE ON proposal_reviews FOR EACH ROW EXECUTE FUNCTION intentlock_security_immutable()"
    )
    op.execute(
        "CREATE TRIGGER reviews_no_truncate BEFORE TRUNCATE ON proposal_reviews FOR EACH STATEMENT EXECUTE FUNCTION intentlock_security_immutable()"
    )
    op.execute("""
    CREATE FUNCTION intentlock_review_insert_guard() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE proposal_row record; member_row record;
    BEGIN
      SELECT actor_user_id, status, version, expires_at INTO proposal_row
        FROM action_proposals WHERE tenant_id=NEW.tenant_id AND id=NEW.proposal_id FOR UPDATE;
      SELECT active, version INTO member_row FROM memberships
        WHERE tenant_id=NEW.tenant_id AND id=NEW.reviewer_membership_id AND user_id=NEW.reviewer_user_id;
      NEW.decided_at := clock_timestamp();
      IF proposal_row IS NULL OR member_row IS NULL OR NOT member_row.active
         OR proposal_row.actor_user_id=NEW.reviewer_user_id
         OR proposal_row.status <> 'PENDING' OR proposal_row.version <> NEW.proposal_version
         OR member_row.version <> NEW.reviewer_membership_version
         OR NEW.decided_at >= proposal_row.expires_at THEN
        RAISE EXCEPTION 'invalid review context';
      END IF;
      RETURN NEW;
    END; $$
    """)
    op.execute(
        "CREATE TRIGGER review_insert_guard BEFORE INSERT ON proposal_reviews FOR EACH ROW EXECUTE FUNCTION intentlock_review_insert_guard()"
    )
    op.execute("""
    CREATE OR REPLACE FUNCTION intentlock_proposal_guard() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'PENDING' THEN RAISE EXCEPTION 'proposal must start pending'; END IF;
        NEW.created_at := clock_timestamp(); NEW.expires_at := NEW.created_at + interval '5 minutes';
      ELSE
        IF ROW(NEW.id, NEW.tenant_id, NEW.actor_user_id, NEW.membership_id, NEW.agent_id, NEW.case_id, NEW.contact_id, NEW.policy_id, NEW.tool, NEW.request_key, NEW.request_fingerprint, NEW.created_at, NEW.expires_at) IS DISTINCT FROM
           ROW(OLD.id, OLD.tenant_id, OLD.actor_user_id, OLD.membership_id, OLD.agent_id, OLD.case_id, OLD.contact_id, OLD.policy_id, OLD.tool, OLD.request_key, OLD.request_fingerprint, OLD.created_at, OLD.expires_at) THEN
          RAISE EXCEPTION 'proposal context is immutable';
        END IF;
        IF NEW.status IS DISTINCT FROM OLD.status THEN
          IF OLD.status <> 'PENDING' OR NEW.status NOT IN ('APPROVED','REJECTED','EXPIRED','STALE') OR NEW.version <> OLD.version + 1 THEN
            RAISE EXCEPTION 'invalid proposal transition';
          END IF;
          IF NEW.status = 'EXPIRED' AND clock_timestamp() < OLD.expires_at THEN RAISE EXCEPTION 'proposal has not expired'; END IF;
          IF NEW.status IN ('APPROVED','REJECTED') AND clock_timestamp() >= OLD.expires_at THEN RAISE EXCEPTION 'proposal has expired'; END IF;
        ELSIF NEW.version <> OLD.version THEN
          RAISE EXCEPTION 'proposal version changed without transition';
        END IF;
      END IF;
      RETURN NEW;
    END; $$
    """)
    op.execute("""
    CREATE FUNCTION intentlock_review_transition_check() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE t uuid; p uuid; proposal_row record; review_row record;
    BEGIN
      t := NEW.tenant_id;
      IF TG_TABLE_NAME = 'proposal_reviews' THEN p := NEW.proposal_id; ELSE p := NEW.id; END IF;
      SELECT status, version INTO proposal_row FROM action_proposals WHERE tenant_id=t AND id=p;
      SELECT decision, proposal_version INTO review_row FROM proposal_reviews WHERE tenant_id=t AND proposal_id=p;
      IF TG_TABLE_NAME = 'proposal_reviews' OR proposal_row.status IN ('APPROVED','REJECTED') THEN
        IF review_row IS NULL OR proposal_row.version <> review_row.proposal_version + 1
           OR (proposal_row.status = 'APPROVED' AND review_row.decision <> 'APPROVE')
           OR (proposal_row.status = 'REJECTED' AND review_row.decision <> 'REJECT')
           OR proposal_row.status NOT IN ('APPROVED','REJECTED') THEN
          RAISE EXCEPTION 'review and proposal transition mismatch';
        END IF;
      END IF;
      RETURN NULL;
    END; $$
    """)
    op.execute(
        "CREATE CONSTRAINT TRIGGER review_transition_check AFTER INSERT ON proposal_reviews DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION intentlock_review_transition_check()"
    )
    op.execute(
        "CREATE CONSTRAINT TRIGGER proposal_review_check AFTER UPDATE ON action_proposals DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION intentlock_review_transition_check()"
    )


def downgrade():
    op.execute(
        "DO $$ BEGIN IF EXISTS (SELECT 1 FROM proposal_reviews) THEN RAISE EXCEPTION 'Cannot remove existing review history'; END IF; END $$"
    )
    op.execute("DROP TRIGGER proposal_review_check ON action_proposals")
    op.execute("DROP TRIGGER review_transition_check ON proposal_reviews")
    op.execute("DROP FUNCTION intentlock_review_transition_check()")
    op.execute("DROP TRIGGER review_insert_guard ON proposal_reviews")
    op.execute("DROP FUNCTION intentlock_review_insert_guard()")
    op.execute("""
    CREATE OR REPLACE FUNCTION intentlock_proposal_guard() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'PENDING' THEN RAISE EXCEPTION 'proposal must start pending'; END IF;
        NEW.created_at := clock_timestamp(); NEW.expires_at := NEW.created_at + interval '5 minutes';
      ELSE
        IF ROW(NEW.id, NEW.tenant_id, NEW.actor_user_id, NEW.membership_id, NEW.agent_id, NEW.case_id, NEW.contact_id, NEW.policy_id, NEW.tool, NEW.request_key, NEW.request_fingerprint, NEW.created_at, NEW.expires_at) IS DISTINCT FROM
           ROW(OLD.id, OLD.tenant_id, OLD.actor_user_id, OLD.membership_id, OLD.agent_id, OLD.case_id, OLD.contact_id, OLD.policy_id, OLD.tool, OLD.request_key, OLD.request_fingerprint, OLD.created_at, OLD.expires_at) THEN
          RAISE EXCEPTION 'proposal context is immutable';
        END IF;
      END IF;
      RETURN NEW;
    END; $$
    """)
    op.drop_index("ix_proposal_reviews_tenant_reviewer", table_name="proposal_reviews")
    op.drop_table("proposal_reviews")

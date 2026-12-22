"""Normalize the legacy tenant-slug constraint name without touching tenant data."""

from alembic import op

revision = "0008_tenant_constraint_name"
down_revision = "0007_proposal_reviews"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
    DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = 'tenants'::regclass AND conname = 'tenants_slug_key') THEN
        IF EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = 'tenants'::regclass AND conname = 'uq_tenants_slug') THEN
          RAISE EXCEPTION 'Conflicting tenant slug constraint names';
        END IF;
        ALTER TABLE tenants RENAME CONSTRAINT tenants_slug_key TO uq_tenants_slug;
      END IF;
    END $$
    """)


def downgrade():
    # The earlier revision accepts either name; keep the harmless normalized name.
    pass

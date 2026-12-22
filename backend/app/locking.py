"""Shared lock ordering for tenant-scoped security writes."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Tenant


def lock_tenant(db: Session, tenant_id: UUID) -> bool:
    """Acquire the tenant gate before membership, proposal or resource locks."""
    return (
        db.scalar(
            select(Tenant.id)
            .where(Tenant.id == tenant_id)
            .with_for_update(read=True, key_share=True)
        )
        is not None
    )

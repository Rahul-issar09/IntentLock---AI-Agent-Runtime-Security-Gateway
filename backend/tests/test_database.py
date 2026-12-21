import os
from urllib.parse import urlsplit
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text

from app import database


def test_transaction_rolls_back_on_error(monkeypatch):
    url = os.environ.get("INTENTLOCK_TEST_DATABASE_URL", "")
    if not url:
        pytest.skip("INTENTLOCK_TEST_DATABASE_URL not configured")
    parsed = urlsplit(url)
    if not url.startswith("postgresql+psycopg://") or not parsed.path.lstrip("/").endswith("_test") or url == os.environ.get("DATABASE_URL"):
        pytest.fail("A distinct PostgreSQL database ending in _test is required")
    engine = create_engine(url)
    monkeypatch.setattr(database, "get_engine", lambda: engine)
    tenant_id = uuid4()
    slug = "test-rollback-" + tenant_id.hex
    try:
        sessions = database.get_db()
        session = next(sessions)
        session.execute(text("INSERT INTO tenants (id, slug) VALUES (:id, :slug)"), {"id": tenant_id, "slug": slug})
        with pytest.raises(RuntimeError, match="synthetic error"):
            sessions.throw(RuntimeError("synthetic error"))
        with engine.connect() as connection:
            assert connection.execute(text("SELECT count(*) FROM tenants WHERE id = :id"), {"id": tenant_id}).scalar_one() == 0
    finally:
        engine.dispose()

import os
import subprocess
import sys
from urllib.parse import urlsplit

import pytest
from sqlalchemy import create_engine, inspect


def test_postgres_migration(monkeypatch):
    url = os.environ.get("INTENTLOCK_TEST_DATABASE_URL", "")
    if not url:
        pytest.skip("INTENTLOCK_TEST_DATABASE_URL not configured")
    name = urlsplit(url).path.lstrip("/")
    if not url.startswith("postgresql+psycopg://") or not name.endswith("_test") or url == os.environ.get("DATABASE_URL"):
        pytest.fail("A distinct PostgreSQL database ending in _test is required")
    monkeypatch.setenv("DATABASE_URL", url)
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], check=True)
    engine = create_engine(url)
    try:
        assert "tenants" in inspect(engine).get_table_names()
        from app.main import database_ready
        assert database_ready()
        from app import main
        from unittest.mock import Mock
        monkeypatch.setattr(main.ScriptDirectory, "from_config", Mock(return_value=Mock(get_heads=lambda: ["future_revision"])))
        assert not database_ready()
    finally:
        engine.dispose()

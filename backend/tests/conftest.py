"""Prepare only the explicitly designated PostgreSQL test database."""
import os
import subprocess
import sys
from urllib.parse import urlsplit

import pytest


@pytest.fixture(scope="session", autouse=True)
def migrate_test_database():
    url = os.environ.get("INTENTLOCK_TEST_DATABASE_URL", "")
    if not url:
        return
    if not url.startswith("postgresql+psycopg://") or not urlsplit(url).path.lstrip("/").endswith("_test") or url == os.environ.get("DATABASE_URL"):
        pytest.fail("A distinct PostgreSQL database ending in _test is required")
    env = os.environ.copy()
    env["DATABASE_URL"] = url
    result = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], env=env, capture_output=True, text=True)
    if result.returncode:
        pytest.fail("Test database migration failed; details suppressed to protect credentials")

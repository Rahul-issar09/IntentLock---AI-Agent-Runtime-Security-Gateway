"""Database sessions for request-scoped transactions."""
import os
from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.settings import load_settings


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    load_settings()
    url = os.environ.get("DATABASE_URL", "")
    if not url.startswith("postgresql+psycopg://"):
        raise RuntimeError("PostgreSQL DATABASE_URL is required")
    return create_engine(url, pool_pre_ping=True, connect_args={"connect_timeout": 2})


def get_db() -> Iterator[Session]:
    """Commit successful work atomically; roll back on exceptions."""
    with Session(get_engine(), expire_on_commit=False) as session:
        try:
            yield session
            session.commit()
        except BaseException:
            session.rollback()
            raise

import os

from fastapi import FastAPI, Response
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError

from app.settings import load_settings

load_settings()

app = FastAPI(title="IntentLock", docs_url=None, redoc_url=None)


def database_ready() -> bool:
    url = os.environ.get("DATABASE_URL", "")
    if not url.startswith("postgresql+psycopg://"):
        return False
    engine = None
    try:
        engine = create_engine(url, connect_args={"connect_timeout": 2})
        with engine.connect() as connection:
            revision = connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one_or_none()
            tenant_table = connection.execute(text("SELECT to_regclass('public.tenants') IS NOT NULL")).scalar_one()
            return revision == "0001_tenants" and bool(tenant_table)
    except (SQLAlchemyError, ValueError, ImportError):
        return False
    finally:
        if engine is not None:
            engine.dispose()


@app.get("/api/v1/health/live")
def live():
    return {"status": "ok"}


@app.get("/api/v1/health/ready")
def ready(response: Response):
    if not database_ready():
        response.status_code = 503
        return {"status": "unavailable"}
    return {"status": "ready"}


@app.get("/api/v1/system/mode")
def mode():
    # No cloud adapter or external delivery exists in Phase 1.
    return {"provider": "simulation", "delivery": "mock_outbox_only"}

import os
from pathlib import Path

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from alembic.util import CommandError

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError

from app.auth import router as auth_router
from app.cases import router as cases_router
from app.proposals import router as proposals_router
from app.reviews import router as reviews_router
from app.settings import load_settings

load_settings()

app = FastAPI(title="IntentLock", docs_url=None, redoc_url=None)
app.include_router(auth_router)
app.include_router(cases_router)
app.include_router(proposals_router)
app.include_router(reviews_router)


@app.exception_handler(RequestValidationError)
def validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


def database_ready() -> bool:
    url = os.environ.get("DATABASE_URL", "")
    if not url.startswith("postgresql+psycopg://"):
        return False
    engine = None
    try:
        engine = create_engine(url, connect_args={"connect_timeout": 2})
        with engine.connect() as connection:
            config = Config()
            config.set_main_option(
                "script_location",
                str(Path(__file__).resolve().parent.parent / "migrations"),
            )
            heads = set(ScriptDirectory.from_config(config).get_heads())
            revision = set(MigrationContext.configure(connection).get_current_heads())
            tenant_table = connection.execute(
                text("SELECT to_regclass('public.tenants') IS NOT NULL")
            ).scalar_one()
            return bool(heads) and revision == heads and bool(tenant_table)
    except (SQLAlchemyError, ValueError, ImportError, CommandError, OSError):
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

import os

from alembic import context
from sqlalchemy import engine_from_config, pool

from app.models import Base
from app.settings import load_settings

load_settings()

config = context.config
url = os.environ.get("DATABASE_URL", "")
if not config.attributes.get("connection") and not url.startswith("postgresql+psycopg://"):
    raise RuntimeError("DATABASE_URL must be a PostgreSQL psycopg URL")
config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))

if context.is_offline_mode():
    context.configure(url=url, target_metadata=Base.metadata, literal_binds=True, dialect_opts={"paramstyle": "named"})
    with context.begin_transaction():
        context.run_migrations()
else:
    supplied_connection = config.attributes.get("connection")
    if supplied_connection is not None:
        context.configure(connection=supplied_connection, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()
    else:
        engine = engine_from_config(config.get_section(config.config_ini_section), prefix="sqlalchemy.", poolclass=pool.NullPool)
        with engine.connect() as connection:
            context.configure(connection=connection, target_metadata=Base.metadata)
            with context.begin_transaction():
                context.run_migrations()
        engine.dispose()

import os

from alembic import context
from sqlalchemy import engine_from_config, pool

from app.settings import load_settings

load_settings()

url = os.environ.get("DATABASE_URL", "")
if not url.startswith("postgresql+psycopg://"):
    raise RuntimeError("DATABASE_URL must be a PostgreSQL psycopg URL")
config = context.config
config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))

if context.is_offline_mode():
    context.configure(url=url, literal_binds=True, dialect_opts={"paramstyle": "named"})
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = engine_from_config(config.get_section(config.config_ini_section), prefix="sqlalchemy.", poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()

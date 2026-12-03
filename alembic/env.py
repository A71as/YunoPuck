"""Alembic environment for the app database. Target metadata is database.Base (the SQLAlchemy models).

URL: the caller's sqlalchemy.url if set (tests), otherwise database.DATABASE_URL (from DATABASE_URL in the
environment, with the same postgres:// fix-up the app uses)."""
from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine

import database

config = context.config
if config.config_file_name is not None and config.attributes.get("configure_logger", True):
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = database.Base.metadata


def _url() -> str:
    return config.get_main_option("sqlalchemy.url") or database.DATABASE_URL


def run_migrations_offline() -> None:
    context.configure(url=_url(), target_metadata=target_metadata, literal_binds=True, render_as_batch=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(_url())
    with engine.connect() as connection:
        # batch mode so later ALTERs also work on SQLite (local development)
        context.configure(connection=connection, target_metadata=target_metadata, render_as_batch=True)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()

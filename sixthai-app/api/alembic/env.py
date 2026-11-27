"""Alembic environment. Uses DATABASE_URL through app.config unless the caller set a URL."""
from __future__ import annotations

from sqlalchemy import engine_from_config, pool

from alembic import context
from app import models  # noqa: F401  registers the tables
from app.config import get_settings
from app.db import Base

config = context.config
if config.get_main_option("sqlalchemy.url") in (None, "", "sqlite:///./sixthai.db"):
    config.set_main_option("sqlalchemy.url", get_settings().db_url)
target_metadata = Base.metadata


def run_offline() -> None:
    context.configure(url=config.get_main_option("sqlalchemy.url"),
                      target_metadata=target_metadata, literal_binds=True,
                      render_as_batch=True)
    with context.begin_transaction():
        context.run_migrations()


def run_online() -> None:
    connectable = engine_from_config(config.get_section(config.config_ini_section, {}),
                                     prefix="sqlalchemy.", poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata,
                          render_as_batch=True)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_offline()
else:
    run_online()

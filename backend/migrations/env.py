
from logging.config import fileConfig
from pathlib import Path
import sys

from alembic import context


# --------------------------------------------------
# Project paths
# --------------------------------------------------

BACKEND_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = BACKEND_ROOT / "src"

if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))


# --------------------------------------------------
# Application imports
# --------------------------------------------------

from twiggy_genie.db.base import Base
from twiggy_genie.db.session import engine

import twiggy_genie.models  # Register all models with Base.metadata


# --------------------------------------------------
# Alembic configuration
# --------------------------------------------------

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)


# SQLAlchemy metadata used for autogeneration.
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Run migrations without an active database connection."""

    url = engine.url.render_as_string(
        hide_password=False
    )

    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations using the application's SQLAlchemy engine."""

    try:
        with engine.connect() as connection:

            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                compare_type=True,
                compare_server_default=True,
            )

            with context.begin_transaction():
                context.run_migrations()

    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()

from logging.config import fileConfig

import sys
from os.path import abspath, dirname

sys.path.insert(0, abspath(dirname(dirname(__file__))))
sys.path.insert(0, abspath(dirname(dirname(__file__)) + "/backend"))

from sqlalchemy import engine_from_config, create_engine
from sqlalchemy import pool

from alembic import context

from app.database import Base
from app.models import Team, Match, Competition

# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config

# Interpret the config file for Python logging.
# This line sets up loggers basically.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# add your model's MetaData object here
# for 'autogenerate' support
# from myapp import mymodel
# target_metadata = mymodel.Base.metadata
target_metadata = Base.metadata

# other values from the config, defined by the needs of env.py,
# can be acquired:
# my_important_option = config.get_main_option("my_important_option")
# ... etc.


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode.

    This configures the context with just a URL
    and not an Engine, though an Engine is acceptable
    here as well.  By skipping the Engine creation
    we don't even need a DBAPI to be available.

    Calls to context.execute() here emit the given string to the
    script output.

    """
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode.

    In this scenario we need to create an Engine
    and associate a connection with the context.

    """
    from app.config import get_settings

    # Environment variable first, then backend/.env (unless PYTHON_DOTENV_DISABLED).
    # Never fall back to the settings default (a local SQLite file): a forgotten
    # DATABASE_URL must fail, not migrate the wrong database and look successful.
    settings = get_settings()
    if not settings.is_set("database_url"):
        raise RuntimeError(
            "DATABASE_URL is not set: export it or put it in backend/.env."
        )
    url = settings.database_url

    connectable = create_engine(url, poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(
            connection=connection, target_metadata=target_metadata
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()

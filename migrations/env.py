"""Run schema revisions against the configured PostgreSQL database."""

import os

from alembic import context
from sqlalchemy import create_engine, pool

from documents.adapters.models import Base

database_url = os.environ["RADBARG_DATABASE_URL"]

if context.is_offline_mode():
    context.configure(
        url=database_url, target_metadata=Base.metadata, literal_binds=True
    )
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(database_url, poolclass=pool.NullPool)
    try:
        with engine.connect() as connection:
            context.configure(connection=connection, target_metadata=Base.metadata)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()

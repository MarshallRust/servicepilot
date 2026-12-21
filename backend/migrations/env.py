"""
How Alembic connects. It uses the same database and the same table definitions as the
app (db.py), so there's only one place that says what the tables look like.

render_as_batch is for SQLite, which can't change a column in place. Alembic copies the
table instead. Postgres doesn't need it but it doesn't hurt.
"""
import sys
from logging.config import fileConfig
from pathlib import Path

from alembic import context

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import envfile  # noqa: E402

envfile.load()
from db import Base, engine  # noqa: E402

config = context.config
shared = config.attributes.get("connection")     # set when the server runs migrations itself
if config.config_file_name and shared is None:
    fileConfig(config.config_file_name)          # only when run from the command line


def _run(conn):
    context.configure(connection=conn, target_metadata=Base.metadata, render_as_batch=True, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    raise SystemExit("Offline mode isn't set up. Run migrations against a real database")
if shared is not None:
    _run(shared)
else:
    with engine.connect() as conn:
        _run(conn)

"""
Copies everything from the old SQLite database into Postgres. Only needed once, and only
if something got saved before the switch.

    cd backend
    python -m tools.sqlite_to_postgres data/servicepilot.db

Postgres comes from SP_DATABASE_URL (or backend/.env), same as the server. It has to be
empty. It refuses to copy into one that already has organizations in it, so running it
twice can't make doubles. Passwords come along as they are (they're hashes), so everyone
signs in the same as before. Sessions come along too, so nobody gets signed out.
"""
import sys
from pathlib import Path

from sqlalchemy import create_engine, func, select, text

import envfile

envfile.load()
import db  # noqa: E402


def copy(sqlite_path, dst=None):
    dst = dst or db.engine
    if dst.dialect.name != "postgresql":
        raise SystemExit(f"SP_DATABASE_URL points at {dst.dialect.name}, not Postgres. Nothing copied")
    if not Path(sqlite_path).exists():
        raise SystemExit(f"There's no {sqlite_path}")
    src = create_engine(f"sqlite:///{sqlite_path}")
    db.migrate(dst)            # makes sure all the tables exist in Postgres first
    counts = {}
    with src.connect() as s, dst.begin() as d:
        if d.scalar(select(func.count()).select_from(db.Organization.__table__)):
            raise SystemExit("Postgres already has organizations in it. Nothing copied")
        # sorted_tables puts organizations before users, users before work orders, and so on,
        # so every foreign key points at something that's already there
        for table in db.Base.metadata.sorted_tables:
            rows = [dict(r) for r in s.execute(select(table)).mappings()]
            if rows:
                d.execute(table.insert(), rows)
            counts[table.name] = len(rows)
        # Postgres hands out ids from a counter. After copying rows with their old ids,
        # the counter has to start after the biggest one or the next insert collides
        for table in db.Base.metadata.sorted_tables:
            if "id" in table.c and table.c.id.primary_key:
                d.execute(text(f"SELECT setval(pg_get_serial_sequence('{table.name}', 'id'), "
                               f"COALESCE((SELECT MAX(id) FROM {table.name}), 1), "
                               f"(SELECT MAX(id) FROM {table.name}) IS NOT NULL)"))
    return counts


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python -m tools.sqlite_to_postgres data/servicepilot.db")
    for name, n in copy(sys.argv[1]).items():
        print(f"{name:24} {n}")
    print(f"Copied into {db.describe()}")

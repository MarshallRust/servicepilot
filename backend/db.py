"""
The database. Everything that used to live in each browser's localStorage lives here now,
split up by organization so one company never sees another's work orders.

It runs on Postgres. SP_DATABASE_URL says where, like
    postgresql+psycopg://servicepilot:PASSWORD@127.0.0.1:5433/servicepilot
On the Linux box that's in /etc/servicepilot.env, and on the Mac it's in backend/.env
(see deploy/ and the README). Without it, it falls back to a SQLite file at
backend/data/servicepilot.db, which is what the tests use because it's quick.

Every query goes through SQLAlchemy, which is also what keeps out SQL injection: values
always get sent separately from the SQL, never pasted into it.

The tables get created and changed by migrations in migrations/versions, not by this file.
After changing a table in here, make a migration for it:
    cd backend
    alembic revision --autogenerate -m "what changed"
then read what it wrote before committing it. The server runs any new ones when it starts.

Tables:
    organizations      one per company using the app (like a Jira site)
    users              people in an organization. role is service_desk or contractor
    invites            one-time links for a new person to set their password
    sessions           who's signed in. The cookie holds a random token, this holds its hash
    work_orders        the work orders, each one belongs to one organization
    work_order_assignees   which contractors are on which job (any number per job)
    work_order_seen    who has opened what, so the unseen dot is per person
    invoices           invoices, with the line items kept as JSON
    pdf_reads          each PDF the reader read, and the right answer once someone saves the
                       work order it filled in. Real test and training examples (reads.py)
"""
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import (Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint,
                        create_engine, event)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

log = logging.getLogger("servicepilot.db")

DATA_DIR = Path(__file__).parent / "data"
MIGRATIONS = Path(__file__).parent / "migrations"
BASELINE = "0001"           # the first migration, which matches what create_all used to make

# On the Linux box the service file sets SP_REQUIRE_DATABASE_URL=1. If /etc/servicepilot.env
# ever goes missing, the server refuses to start instead of quietly making a new empty
# SQLite database and looking like all the work orders vanished
if os.environ.get("SP_REQUIRE_DATABASE_URL") == "1" and not os.environ.get("SP_DATABASE_URL"):
    raise RuntimeError("SP_DATABASE_URL isn't set. Check /etc/servicepilot.env")
DATABASE_URL = os.environ.get("SP_DATABASE_URL") or f"sqlite:///{DATA_DIR / 'servicepilot.db'}"

ROLES = ("service_desk", "contractor")
STATUSES = ("new", "scheduled", "progress", "done")
PRIORITIES = ("low", "normal", "high", "urgent")


def now():
    """UTC, without the timezone attached, because SQLite drops it anyway."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class Organization(Base):
    __tablename__ = "organizations"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)        # always stored lowercase
    name: Mapped[str] = mapped_column(String(100))
    role: Mapped[str] = mapped_column(String(20))
    password_hash: Mapped[str | None] = mapped_column(String(200))      # None until they accept their invite
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_owner: Mapped[bool] = mapped_column(Boolean, default=False)      # whoever created the organization
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime)
    org: Mapped[Organization] = relationship()


class Invite(Base):
    __tablename__ = "invites"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    used_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class LoginSession(Base):
    __tablename__ = "sessions"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    csrf_token: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    user: Mapped[User] = relationship()


class WorkOrder(Base):
    __tablename__ = "work_orders"
    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    num: Mapped[str] = mapped_column(String(40))
    company: Mapped[str] = mapped_column(String(100), default="")
    customer: Mapped[str] = mapped_column(String(120))
    phone: Mapped[str] = mapped_column(String(40), default="")
    address: Mapped[str] = mapped_column(String(250), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    priority: Mapped[str] = mapped_column(String(10), default="normal")
    status: Mapped[str] = mapped_column(String(12), default="new")
    appointment_date: Mapped[str] = mapped_column(String(10), default="")    # YYYY-MM-DD or ""
    appointment_time: Mapped[str] = mapped_column(String(5), default="")     # HH:MM on a 24 hour clock, or "" for any time that day
    source: Mapped[str] = mapped_column(String(20), default="manual")         # manual, catalyst, keywords, model, import
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now)
    assignees: Mapped[list["Assignment"]] = relationship(cascade="all, delete-orphan", lazy="selectin")


class Assignment(Base):
    __tablename__ = "work_order_assignees"
    work_order_id: Mapped[int] = mapped_column(ForeignKey("work_orders.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    assigned_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    assigned_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Seen(Base):
    __tablename__ = "work_order_seen"
    work_order_id: Mapped[int] = mapped_column(ForeignKey("work_orders.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)


class Invoice(Base):
    __tablename__ = "invoices"
    __table_args__ = (UniqueConstraint("org_id", "num"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    num: Mapped[int] = mapped_column(Integer)
    work_order_id: Mapped[int | None] = mapped_column(ForeignKey("work_orders.id", ondelete="SET NULL"))
    data: Mapped[str] = mapped_column(Text)        # customer, dates, labor and items as JSON
    total: Mapped[float] = mapped_column(Float)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now)


class PdfRead(Base):
    """One PDF the reader read, and what it filled in. Once someone saves the work order,
    final_fields holds what they saved, which is the right answer. See reads.py."""
    __tablename__ = "pdf_reads"
    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    token: Mapped[str] = mapped_column(String(32), unique=True)      # what the browser gets, not the id
    uploaded_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    filename: Mapped[str] = mapped_column(String(120), default="")
    outcome: Mapped[str] = mapped_column(String(20))       # read, not_a_work_order, model_unavailable, failed
    method: Mapped[str] = mapped_column(String(20), default="")      # catalyst, keywords, model, or "" if it failed
    source: Mapped[str] = mapped_column(String(10), default="")      # text or ocr
    model: Mapped[str] = mapped_column(String(60), default="")       # which AI model, when it was used
    page_text: Mapped[str | None] = mapped_column(Text)   # the page as the model sees it. None for Catalyst's
    read_fields: Mapped[str] = mapped_column(Text, default="{}")     # JSON: what the reader filled in
    model_answer: Mapped[str | None] = mapped_column(Text)           # JSON: the model's own answer, before the checks
    split: Mapped[str] = mapped_column(String(5))          # test (about 1 in 5, never trained on) or train
    work_order_id: Mapped[int | None] = mapped_column(ForeignKey("work_orders.id", ondelete="CASCADE"), index=True)
    final_fields: Mapped[str | None] = mapped_column(Text)           # JSON: the work order as it was saved
    changed: Mapped[str] = mapped_column(String(120), default="")    # fields the person fixed, comma separated
    confirmed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime)
    edited_at: Mapped[datetime | None] = mapped_column(DateTime)     # last change after it was first saved


def make_engine(url=DATABASE_URL):
    if url.startswith("sqlite"):
        DATA_DIR.mkdir(exist_ok=True)
        engine = create_engine(url, connect_args={"check_same_thread": False})

        @event.listens_for(engine, "connect")
        def _sqlite_settings(conn, _):
            cur = conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")     # SQLite ignores foreign keys unless you ask
            cur.execute("PRAGMA journal_mode=WAL")    # lets reads happen while something's writing
            cur.close()
        return engine
    # pool_pre_ping checks a connection still works before using it, so restarting the
    # Postgres container doesn't leave the app holding dead connections
    return create_engine(url, pool_pre_ping=True, pool_size=5, max_overflow=5)


engine = make_engine()
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def describe(eng=None):
    """Where the database is, without the password, for the startup log."""
    return (eng or engine).url.render_as_string(hide_password=True)


def migrate(eng=None):
    """Brings the database up to date by running any migrations it hasn't had yet.
    The server calls this every time it starts, so deploying a change that adds a column
    is just git pull and restart."""
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import inspect

    eng = eng or engine
    cfg = Config(str(Path(__file__).parent / "alembic.ini"))
    cfg.set_main_option("script_location", str(MIGRATIONS))
    with eng.begin() as conn:
        cfg.attributes["connection"] = conn
        tables = set(inspect(conn).get_table_names())
        if "users" in tables and "alembic_version" not in tables:
            # Made by the old create_all before there were migrations. It's the same as the
            # first migration, so mark it as already having that one
            command.stamp(cfg, BASELINE)
        command.upgrade(cfg, "head")


def get_db():
    """FastAPI dependency: one database session per request. Each endpoint commits its own
    changes before it answers, so the data's saved before the browser hears back. Anything
    that isn't committed (because something failed partway) gets thrown away here."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.rollback()
        db.close()

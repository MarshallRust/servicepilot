"""
The database. Everything that used to live in each browser's localStorage lives here now,
split up by organization so one company never sees another's work orders.

It's SQLite by default, one file at backend/data/servicepilot.db, which is plenty for a
handful of people. To move to Postgres later, set SP_DATABASE_URL to something like
postgresql+psycopg://user:pass@localhost/servicepilot and pip install psycopg. Nothing
else changes, because every query goes through SQLAlchemy. That's also what keeps out
SQL injection: values always get sent separately from the SQL, never pasted into it.

Tables:
    organizations      one per company using the app (like a Jira site)
    users              people in an organization. role is service_desk or contractor
    invites            one-time links for a new person to set their password
    sessions           who's signed in. The cookie holds a random token, this holds its hash
    work_orders        the work orders, each one belongs to one organization
    work_order_assignees   which contractors are on which job (any number per job)
    work_order_seen    who has opened what, so the unseen dot is per person
    invoices           invoices, with the line items kept as JSON
"""
import os
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import (Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint,
                        create_engine, event)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

DATA_DIR = Path(__file__).parent / "data"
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
    return create_engine(url, pool_pre_ping=True)


engine = make_engine()
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def init_db(eng=None):
    Base.metadata.create_all(eng or engine)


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

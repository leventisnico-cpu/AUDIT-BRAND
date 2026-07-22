"""SQLAlchemy models + session for the agents OS (§5 of the build brief).

SQLite by default (operations/agents.db, gitignored runtime state); set
DATABASE_URL to a Postgres URL and nothing else changes. The engine is cached
per-URL so tests can point DATABASE_URL at a tmp file and call
reset_engine_cache() between cases.
"""

from __future__ import annotations

import os
from contextlib import contextmanager
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean, Column, DateTime, Float, Integer, String, Text, create_engine,
)
from sqlalchemy.orm import declarative_base, sessionmaker

from . import config

Base = declarative_base()


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)   # naive UTC, portable across DBs


PROSPECT_STATUSES = (
    "new", "queued", "sent", "followup1", "followup2",
    "replied", "booked", "won", "dead",
)


class Prospect(Base):
    __tablename__ = "prospects"
    dot_number = Column(String(20), primary_key=True)
    legal_name = Column(String(255), default="")
    dba = Column(String(255), default="")
    officer = Column(String(255), default="")
    email = Column(String(255), default="", index=True)
    phone = Column(String(50), default="")
    city = Column(String(120), default="")
    state = Column(String(10), default="")
    power_units = Column(Integer, default=0)
    drivers = Column(Integer, default=0)
    source = Column(String(50), default="fmcsa")
    added_at = Column(DateTime, default=utcnow)
    status = Column(String(20), default="new", index=True)
    do_not_contact = Column(Boolean, default=False)


class Message(Base):
    __tablename__ = "messages"
    id = Column(Integer, primary_key=True, autoincrement=True)
    prospect_id = Column(String(20), index=True)
    agent = Column(String(50), default="")
    direction = Column(String(5), default="out")      # out | in
    channel = Column(String(20), default="email")
    subject = Column(Text, default="")
    body = Column(Text, default="")
    gmail_id = Column(String(120), default="")
    sent_at = Column(DateTime, default=utcnow, index=True)
    opened = Column(Boolean, default=False)
    replied = Column(Boolean, default=False)
    # §7 idempotency: a re-run must never double-send. Every outbound carries a
    # deterministic key (e.g. "<dot>:touch1") checked before send.
    dedupe_key = Column(String(255), default="", index=True)


class Approval(Base):
    __tablename__ = "approvals"
    id = Column(Integer, primary_key=True, autoincrement=True)
    agent = Column(String(50), index=True)
    action_type = Column(String(100))                 # tool name in the registry
    payload_json = Column(Text, default="{}")
    rationale = Column(Text, default="")
    status = Column(String(20), default="pending", index=True)  # pending/approved/rejected/done
    created_at = Column(DateTime, default=utcnow)
    decided_at = Column(DateTime)
    decided_by = Column(String(120), default="")
    outcome = Column(Text, default="")
    dedupe_key = Column(String(255), default="", index=True)


class AuditLog(Base):
    __tablename__ = "audit_log"
    id = Column(Integer, primary_key=True, autoincrement=True)
    agent = Column(String(50), index=True)
    phase = Column(String(30), index=True)            # perceive/decide/act/llm/notify/run/execute
    summary = Column(Text, default="")
    model = Column(String(100), default="")
    tokens = Column(Integer, default=0)
    actions_json = Column(Text, default="")
    status = Column(String(20), default="ok")         # ok/skipped/error
    error = Column(Text, default="")
    created_at = Column(DateTime, default=utcnow, index=True)


class Client(Base):
    __tablename__ = "clients"
    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(255))
    contact_email = Column(String(255), default="")
    plan = Column(String(50), default="")
    mrr = Column(Float, default=0.0)
    started_at = Column(DateTime)
    last_audit_at = Column(DateTime)
    recovered_to_date = Column(Float, default=0.0)
    health_score = Column(Float, default=100.0)
    status = Column(String(20), default="active")


class SupportTicket(Base):
    __tablename__ = "support_tickets"
    id = Column(Integer, primary_key=True, autoincrement=True)
    from_email = Column(String(255), default="")
    subject = Column(Text, default="")
    body = Column(Text, default="")
    status = Column(String(20), default="open")
    priority = Column(String(20), default="normal")
    assigned_agent = Column(String(50), default="")
    resolution = Column(Text, default="")
    created_at = Column(DateTime, default=utcnow)


class Suppression(Base):
    """Unsubscribes + bounces + do-not-contact. Checked before every send."""
    __tablename__ = "suppression"
    email = Column(String(255), primary_key=True)
    reason = Column(String(255), default="")
    added_at = Column(DateTime, default=utcnow)


class Content(Base):
    __tablename__ = "content"
    id = Column(Integer, primary_key=True, autoincrement=True)
    channel = Column(String(50), default="")
    kind = Column(String(50), default="")
    title = Column(Text, default="")
    body = Column(Text, default="")
    asset_path = Column(String(500), default="")
    status = Column(String(20), default="draft")      # draft/approved/scheduled/posted
    scheduled_for = Column(DateTime)
    metrics_json = Column(Text, default="{}")


class MetricsDaily(Base):
    __tablename__ = "metrics_daily"
    date = Column(String(10), primary_key=True)       # ISO date
    emails_sent = Column(Integer, default=0)
    replies = Column(Integer, default=0)
    meetings = Column(Integer, default=0)
    mrr = Column(Float, default=0.0)
    new_clients = Column(Integer, default=0)
    churn = Column(Integer, default=0)
    tokens_spent = Column(Integer, default=0)
    cost_usd = Column(Float, default=0.0)


# --- Engine / session plumbing ----------------------------------------------

_engine = None
_engine_url = None
_Session = None


def get_engine(url: str = None):
    global _engine, _engine_url, _Session
    url = url or config.database_url()
    if _engine is None or url != _engine_url:
        kwargs = {"future": True}
        if url.startswith("sqlite:///") and url != "sqlite:///:memory:":
            path = url[len("sqlite:///"):]
            parent = os.path.dirname(path)
            if parent:
                os.makedirs(parent, exist_ok=True)
        if url.startswith("sqlite"):
            kwargs["connect_args"] = {"check_same_thread": False}
        _engine = create_engine(url, **kwargs)
        _engine_url = url
        _Session = sessionmaker(bind=_engine, expire_on_commit=False, future=True)
        Base.metadata.create_all(_engine)
    return _engine


def reset_engine_cache() -> None:
    """Drop the cached engine (tests switch DATABASE_URL between cases)."""
    global _engine, _engine_url, _Session
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _engine_url = None
    _Session = None


def init_db(url: str = None) -> None:
    get_engine(url)


@contextmanager
def session_scope():
    get_engine()
    session = _Session()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

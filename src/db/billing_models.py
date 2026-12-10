"""Minimal SQLAlchemy models for OddVault user accounts and Paystack webhook idempotency.

Stored separately from sports data (data/matches.db and data/snapshot.db) so personal data
never leaks into the public read-only snapshot.
"""

from datetime import datetime, timezone
import os
from typing import Optional

from sqlalchemy import Column, DateTime, Integer, String, Text, create_engine, inspect, text
from sqlalchemy.orm import declarative_base, sessionmaker

from src.core.billing_config import FREE_STARTER_TOKENS
from src.core.settings import reload_settings

BillingBase = declarative_base()


def utcnow_naive() -> datetime:
    """Return current UTC time cleanly without relying on deprecated datetime.utcnow."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class UserAccount(BillingBase):
    """Stores strictly minimal user account and subscription state."""

    __tablename__ = "users"

    id = Column(Integer, primary_key=True, autoincrement=True)
    email = Column(String(255), nullable=False, unique=True, index=True)
    auth_provider = Column(String(30), nullable=False, default="google")
    plan = Column(String(20), nullable=False, default="free")       # free | starter | pro | vault | premium
    status = Column(String(30), nullable=False, default="free")     # free | active | past_due | cancelled
    token_balance = Column(Integer, nullable=False, default=FREE_STARTER_TOKENS)
    tokens_used_total = Column(Integer, nullable=False, default=0)
    unlocked_matches_json = Column(Text, default="[]")
    terms_accepted_at = Column(DateTime)
    current_period_start = Column(DateTime)
    current_period_end = Column(DateTime)
    grace_until = Column(DateTime)
    paystack_customer_code = Column(String(80))
    paystack_subscription_code = Column(String(80))
    paystack_email_token = Column(String(120))
    last_tx_reference = Column(String(120))
    created_at = Column(DateTime, default=utcnow_naive)
    updated_at = Column(DateTime, default=utcnow_naive, onupdate=utcnow_naive)


class WebhookEventLog(BillingBase):
    """Idempotency log for verified payment webhooks (stores NO email or card info)."""

    __tablename__ = "webhook_events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    event_key = Column(String(180), nullable=False, unique=True, index=True)
    event_type = Column(String(80), nullable=False)
    status = Column(String(40), nullable=False, default="processed")
    processed_at = Column(DateTime, default=utcnow_naive)


def _normalize_db_url(db_url_or_path: Optional[str] = None) -> str:
    if not db_url_or_path:
        url = reload_settings().get_billing_database_url()
    elif "://" in db_url_or_path:
        url = db_url_or_path
    else:
        url = f"sqlite:///{os.path.abspath(db_url_or_path).replace(os.sep, '/')}"

    if url.startswith("sqlite:///"):
        fs_path = url[len("sqlite:///"):]
        parent = os.path.dirname(fs_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
    return url


def get_billing_engine(db_url_or_path: Optional[str] = None):
    url = _normalize_db_url(db_url_or_path)
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    return create_engine(url, echo=False, connect_args=connect_args)


def init_billing_db(db_url_or_path: Optional[str] = None):
    engine = get_billing_engine(db_url_or_path)
    BillingBase.metadata.create_all(engine)
    # Safe column migration for existing local billing.db files
    insp = inspect(engine)
    if insp.has_table("users"):
        existing_cols = {c["name"] for c in insp.get_columns("users")}
        alters = []
        if "token_balance" not in existing_cols:
            alters.append(f"ALTER TABLE users ADD COLUMN token_balance INTEGER NOT NULL DEFAULT {int(FREE_STARTER_TOKENS)}")
        if "tokens_used_total" not in existing_cols:
            alters.append("ALTER TABLE users ADD COLUMN tokens_used_total INTEGER NOT NULL DEFAULT 0")
        if "unlocked_matches_json" not in existing_cols:
            alters.append("ALTER TABLE users ADD COLUMN unlocked_matches_json TEXT DEFAULT '[]'")
        if alters:
            with engine.begin() as conn:
                for sql in alters:
                    conn.execute(text(sql))
    return engine


def get_billing_session(db_url_or_path: Optional[str] = None):
    engine = get_billing_engine(db_url_or_path)
    Session = sessionmaker(bind=engine)
    return Session()

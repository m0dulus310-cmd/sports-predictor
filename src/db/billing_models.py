"""Minimal SQLAlchemy models for OddVault user accounts and Paystack webhook idempotency.

Stored separately from sports data (data/matches.db and data/snapshot.db) so personal data
never leaks into the public read-only snapshot.
"""

from datetime import datetime, timezone
import os
from typing import Optional

from sqlalchemy import Column, DateTime, Integer, String, create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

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
    plan = Column(String(20), nullable=False, default="free")       # free | premium
    status = Column(String(30), nullable=False, default="free")     # free | active | past_due | cancelled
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
    return engine


def get_billing_session(db_url_or_path: Optional[str] = None):
    engine = get_billing_engine(db_url_or_path)
    Session = sessionmaker(bind=engine)
    return Session()

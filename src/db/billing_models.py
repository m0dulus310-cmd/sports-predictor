"""Minimal SQLAlchemy models for OddVault user accounts, append-only token ledger, and Paystack webhooks.

Stored separately from sports data (data/matches.db and data/snapshot.db) so personal data
never leaks into the public read-only snapshot.
"""

from datetime import datetime, timedelta, timezone
import os
from typing import Optional

from sqlalchemy import Column, DateTime, Integer, String, Text, UniqueConstraint, create_engine, inspect, text
from sqlalchemy.orm import declarative_base, sessionmaker

from src.core.billing_config import FREE_STARTER_TOKENS, TOKEN_REFILL_INTERVAL_DAYS
from src.core.settings import reload_settings

BillingBase = declarative_base()
_ENSURED_BILLING_PATHS = {}


def utcnow_naive() -> datetime:
    """Return current UTC time cleanly without relying on deprecated datetime.utcnow."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class UserAccount(BillingBase):
    """Stores strictly minimal user account and subscription state."""

    __tablename__ = "users"

    id = Column(Integer, primary_key=True, autoincrement=True)
    email = Column(String(255), nullable=False, unique=True, index=True)
    display_name = Column(String(120))
    auth_provider = Column(String(30), nullable=False, default="google")
    plan = Column(String(20), nullable=False, default="free")       # free | starter | pro | vault | premium
    status = Column(String(30), nullable=False, default="free")     # free | active | past_due | cancelled
    token_balance = Column(Integer, nullable=False, default=FREE_STARTER_TOKENS)
    tokens_used_total = Column(Integer, nullable=False, default=0)
    token_refill_at = Column(DateTime)
    unlocked_matches_json = Column(Text, default="[]")
    terms_accepted_at = Column(DateTime)
    policy_version = Column(String(40))
    marketing_consent_at = Column(DateTime)
    email_notifications = Column(Integer, nullable=False, default=0)
    reduce_motion_pref = Column(Integer, nullable=False, default=0)
    large_text_pref = Column(Integer, nullable=False, default=0)
    high_contrast_pref = Column(Integer, nullable=False, default=0)
    current_period_start = Column(DateTime)
    current_period_end = Column(DateTime)
    grace_until = Column(DateTime)
    paystack_customer_code = Column(String(80))
    paystack_subscription_code = Column(String(80))
    paystack_email_token = Column(String(120))
    last_tx_reference = Column(String(120))
    created_at = Column(DateTime, default=utcnow_naive)
    updated_at = Column(DateTime, default=utcnow_naive, onupdate=utcnow_naive)


class TokenLedger(BillingBase):
    """Append-only token ledger: every grant, monthly refill, pack purchase, spend, and refund is a row."""

    __tablename__ = "token_ledger"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_email = Column(String(255), nullable=False, index=True)
    entry_type = Column(String(40), nullable=False)  # grant_starter | monthly_refill | plan_upgrade | pack_purchase | spend | refund | plan_expiry
    amount = Column(Integer, nullable=False)          # +credits or -debits
    balance_after = Column(Integer, nullable=False)   # snapshot after applying row (never < 0)
    reason = Column(String(255), nullable=False)
    match_key = Column(String(200), index=True)
    idempotency_key = Column(String(220), unique=True, index=True)
    created_at = Column(DateTime, default=utcnow_naive, index=True)


class UnlockedPick(BillingBase):
    """Server record of analyses/picks unlocked by a user so re-viewing never charges twice."""

    __tablename__ = "unlocked_picks"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_email = Column(String(255), nullable=False, index=True)
    match_key = Column(String(200), nullable=False)
    sport = Column(String(40), nullable=False, default="Football")
    league = Column(String(80), default="")
    match_label = Column(String(200), nullable=False, default="")
    bet_type = Column(String(60), default="")
    pick_label = Column(String(160), default="")
    match_date = Column(String(20), default="")
    tokens_spent = Column(Integer, nullable=False, default=1)
    unlocked_at = Column(DateTime, default=utcnow_naive)

    __table_args__ = (
        UniqueConstraint("user_email", "match_key", name="uq_user_unlocked_match"),
    )


class WebhookEventLog(BillingBase):
    """Idempotency log for verified payment webhooks (stores NO email or card info)."""

    __tablename__ = "webhook_events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    event_key = Column(String(180), nullable=False, unique=True, index=True)
    event_type = Column(String(80), nullable=False)
    status = Column(String(40), nullable=False, default="processed")
    processed_at = Column(DateTime, default=utcnow_naive)


class ConsentRecord(BillingBase):
    """Audit log of explicit user consents (what, when, and which policy version)."""

    __tablename__ = "consent_records"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_email = Column(String(255), nullable=False, index=True)
    consent_type = Column(String(80), nullable=False, index=True)
    accepted = Column(Integer, nullable=False, default=1)  # 1=granted, 0=withdrawn
    policy_version = Column(String(40), nullable=False)
    source_form = Column(String(80), nullable=False, default="account")
    created_at = Column(DateTime, default=utcnow_naive, index=True)


class SupportFeedback(BillingBase):
    """Contact / bug report / data-rights request submitted via Contact & Feedback form."""

    __tablename__ = "support_feedback"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_email = Column(String(255), nullable=False, default="", index=True)
    category = Column(String(60), nullable=False, default="general")
    subject = Column(String(160), nullable=False)
    message = Column(Text, nullable=False)
    privacy_acknowledged = Column(Integer, nullable=False, default=1)
    policy_version = Column(String(40), nullable=False)
    created_at = Column(DateTime, default=utcnow_naive, index=True)


class ChatGroup(BillingBase):
    """Invite-only group chat room metadata (stored in billing.db, separate from public snapshot)."""

    __tablename__ = "chat_groups"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(120), nullable=False)
    description = Column(String(300), nullable=False, default="")
    icon = Column(String(16), nullable=False, default="💬")
    owner_id = Column(String(255), nullable=False, index=True)
    member_cap = Column(Integer, nullable=False, default=50)
    invite_code = Column(String(32), nullable=False, unique=True, index=True)
    invite_code_expiry = Column(DateTime)
    max_uses = Column(Integer)
    owner_approves = Column(Integer, nullable=False, default=0)
    paused = Column(Integer, nullable=False, default=0)
    closed = Column(Integer, nullable=False, default=0)
    announce_only = Column(Integer, nullable=False, default=0)
    pinned_message_id = Column(Integer)
    created_at = Column(DateTime, default=utcnow_naive, index=True)


class ChatMember(BillingBase):
    """Membership & role within an invite-only group chat."""

    __tablename__ = "chat_members"

    id = Column(Integer, primary_key=True, autoincrement=True)
    group_id = Column(Integer, nullable=False, index=True)
    user_id = Column(String(255), nullable=False, index=True)
    role = Column(String(20), nullable=False, default="member")  # owner | moderator | member | pending
    muted = Column(Integer, nullable=False, default=0)
    group_muted = Column(Integer, nullable=False, default=0)
    last_read_message_id = Column(Integer, nullable=False, default=0)
    joined_at = Column(DateTime, default=utcnow_naive)

    __table_args__ = (
        UniqueConstraint("group_id", "user_id", name="uq_chat_group_member"),
    )


class ChatBan(BillingBase):
    """Banned user records for a group chat."""

    __tablename__ = "chat_bans"

    id = Column(Integer, primary_key=True, autoincrement=True)
    group_id = Column(Integer, nullable=False, index=True)
    user_id = Column(String(255), nullable=False, index=True)
    banned_at = Column(DateTime, default=utcnow_naive)

    __table_args__ = (
        UniqueConstraint("group_id", "user_id", name="uq_chat_group_ban"),
    )


class ChatMessage(BillingBase):
    """Messages in an invite-only group chat (subject to 90-day retention & account purge)."""

    __tablename__ = "chat_messages"

    id = Column(Integer, primary_key=True, autoincrement=True)
    group_id = Column(Integer, nullable=False, index=True)
    sender_id = Column(String(255), nullable=False, index=True)
    text = Column(Text, nullable=False)
    created_at = Column(DateTime, default=utcnow_naive, index=True)
    deleted = Column(Integer, nullable=False, default=0)
    deleted_for_everyone = Column(Integer, nullable=False, default=0)
    deleted_by_users_json = Column(Text, nullable=False, default="[]")
    reported = Column(Integer, nullable=False, default=0)
    reply_to_id = Column(Integer, index=True)
    reactions_json = Column(Text, nullable=False, default="{}")
    message_kind = Column(String(20), nullable=False, default="text")  # text | system | match_share
    match_uid = Column(String(160))
    delivery_status = Column(String(20), nullable=False, default="delivered")


class ChatBlock(BillingBase):
    """Per-user block list so blocked users' messages are hidden."""

    __tablename__ = "chat_blocks"

    id = Column(Integer, primary_key=True, autoincrement=True)
    blocker_id = Column(String(255), nullable=False, index=True)
    blocked_id = Column(String(255), nullable=False, index=True)
    created_at = Column(DateTime, default=utcnow_naive)

    __table_args__ = (
        UniqueConstraint("blocker_id", "blocked_id", name="uq_chat_block"),
    )


class ChatGlobalState(BillingBase):
    """Global chat safety switches (e.g. pause_all_chat)."""

    __tablename__ = "chat_global_state"

    id = Column(Integer, primary_key=True, autoincrement=True)
    key = Column(String(60), nullable=False, unique=True)
    value = Column(String(60), nullable=False, default="0")
    updated_at = Column(DateTime, default=utcnow_naive)


class ChatConsent(BillingBase):
    """Explicit 18+ & community guidelines consent for group chat participation."""

    __tablename__ = "chat_consents"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String(255), nullable=False, unique=True, index=True)
    accepted_at = Column(DateTime, default=utcnow_naive)
    policy_version = Column(String(40), nullable=False)
    community_guidelines_version = Column(String(40), nullable=False)
    terms_version = Column(String(40), nullable=False)
    privacy_version = Column(String(40), nullable=False)
    adult = Column(Integer, nullable=False, default=1)
    community_guidelines = Column(Integer, nullable=False, default=1)
    terms = Column(Integer, nullable=False, default=1)
    privacy = Column(Integer, nullable=False, default=1)


class ChatAuditLog(BillingBase):
    """Audit trail for group chat moderation and membership events."""

    __tablename__ = "chat_audit_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    action = Column(String(60), nullable=False, index=True)
    details_json = Column(Text, nullable=False, default="{}")
    created_at = Column(DateTime, default=utcnow_naive, index=True)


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


def _sqlite_fs_path(url: str) -> Optional[str]:
    if url.startswith("sqlite:///"):
        return os.path.abspath(url[len("sqlite:///"):])
    return None


def get_billing_engine(db_url_or_path: Optional[str] = None):
    url = _normalize_db_url(db_url_or_path)
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    return create_engine(url, echo=False, connect_args=connect_args)


def _needs_billing_schema_check(url: str) -> bool:
    fs_p = _sqlite_fs_path(url)
    if not fs_p or not os.path.exists(fs_p):
        if fs_p:
            _ENSURED_BILLING_PATHS.pop(fs_p, None)
        return True
    try:
        st_info = os.stat(fs_p)
    except OSError:
        return True
    if st_info.st_size == 0:
        _ENSURED_BILLING_PATHS.pop(fs_p, None)
        return True
    return _ENSURED_BILLING_PATHS.get(fs_p) != st_info.st_ino


def _mark_billing_schema_ensured(url: str):
    fs_p = _sqlite_fs_path(url)
    if fs_p and os.path.exists(fs_p):
        try:
            _ENSURED_BILLING_PATHS[fs_p] = os.stat(fs_p).st_ino
        except OSError:
            pass


def init_billing_db(db_url_or_path: Optional[str] = None):
    url = _normalize_db_url(db_url_or_path)
    engine = get_billing_engine(db_url_or_path)
    BillingBase.metadata.create_all(engine)
    # Safe column & ledger backfill migration for existing local billing.db files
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
        if "display_name" not in existing_cols:
            alters.append("ALTER TABLE users ADD COLUMN display_name VARCHAR(120)")
        if "token_refill_at" not in existing_cols:
            alters.append("ALTER TABLE users ADD COLUMN token_refill_at DATETIME")
        if "policy_version" not in existing_cols:
            alters.append("ALTER TABLE users ADD COLUMN policy_version VARCHAR(40)")
        if "marketing_consent_at" not in existing_cols:
            alters.append("ALTER TABLE users ADD COLUMN marketing_consent_at DATETIME")
        if "email_notifications" not in existing_cols:
            alters.append("ALTER TABLE users ADD COLUMN email_notifications INTEGER NOT NULL DEFAULT 0")
        if "reduce_motion_pref" not in existing_cols:
            alters.append("ALTER TABLE users ADD COLUMN reduce_motion_pref INTEGER NOT NULL DEFAULT 0")
        if "large_text_pref" not in existing_cols:
            alters.append("ALTER TABLE users ADD COLUMN large_text_pref INTEGER NOT NULL DEFAULT 0")
        if "high_contrast_pref" not in existing_cols:
            alters.append("ALTER TABLE users ADD COLUMN high_contrast_pref INTEGER NOT NULL DEFAULT 0")
        if alters:
            with engine.begin() as conn:
                for sql in alters:
                    conn.execute(text(sql))

    chat_migrations = {
        "chat_groups": {
            "announce_only": "INTEGER NOT NULL DEFAULT 0",
            "pinned_message_id": "INTEGER",
        },
        "chat_members": {
            "group_muted": "INTEGER NOT NULL DEFAULT 0",
            "last_read_message_id": "INTEGER NOT NULL DEFAULT 0",
        },
        "chat_messages": {
            "deleted_for_everyone": "INTEGER NOT NULL DEFAULT 0",
            "deleted_by_users_json": "TEXT NOT NULL DEFAULT '[]'",
            "reply_to_id": "INTEGER",
            "reactions_json": "TEXT NOT NULL DEFAULT '{}'",
            "message_kind": "VARCHAR(20) NOT NULL DEFAULT 'text'",
            "match_uid": "VARCHAR(160)",
            "delivery_status": "VARCHAR(20) NOT NULL DEFAULT 'delivered'",
        },
    }
    for tbl, cols in chat_migrations.items():
        if insp.has_table(tbl):
            ex_cols = {c["name"] for c in insp.get_columns(tbl)}
            stmts = [
                f"ALTER TABLE {tbl} ADD COLUMN {col} {ctype}"
                for col, ctype in cols.items()
                if col not in ex_cols
            ]
            if stmts:
                with engine.begin() as conn:
                    for sql in stmts:
                        conn.execute(text(sql))

    # Backfill initial ledger row for any pre-existing user that has no ledger entries yet
    Session = sessionmaker(bind=engine)
    sess = Session()
    try:
        users = sess.query(UserAccount).all()
        now = utcnow_naive()
        changed = False
        for u in users:
            if u.token_refill_at is None:
                u.token_refill_at = now + timedelta(days=TOKEN_REFILL_INTERVAL_DAYS)
                changed = True
            has_ledger = sess.query(TokenLedger.id).filter(TokenLedger.user_email == u.email).first()
            if not has_ledger:
                bal = max(0, int(u.token_balance or 0))
                sess.add(TokenLedger(
                    user_email=u.email,
                    entry_type="grant_starter",
                    amount=bal,
                    balance_after=bal,
                    reason="Account starter token balance",
                    idempotency_key=f"starter:{u.email}",
                    created_at=u.created_at or now,
                ))
                changed = True
        if changed:
            sess.commit()
    finally:
        sess.close()

    _mark_billing_schema_ensured(url)
    return engine


def get_billing_session(db_url_or_path: Optional[str] = None):
    url = _normalize_db_url(db_url_or_path)
    if _needs_billing_schema_check(url):
        init_billing_db(db_url_or_path)
    engine = get_billing_engine(db_url_or_path)
    Session = sessionmaker(bind=engine)
    return Session()

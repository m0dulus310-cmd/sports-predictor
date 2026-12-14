"""Paystack Test-Mode billing, webhook verification, subscription lifecycle, and plan gating.

Strictly operates in TEST MODE ONLY while BILLING_TEST_MODE is True.
Card details are never handled by OddVault — Paystack's hosted checkout handles all cards.
Never trust browser redirect parameters to upgrade an account; only verified Paystack webhooks do.
"""

from datetime import datetime, timedelta
import hashlib
import hmac
import json
import os
import secrets
from typing import Callable, Dict, List, Optional

import requests
from sqlalchemy import func

from src.core.billing_config import (
    BILLING_PERIOD_DAYS,
    BILLING_TEST_MODE,
    FREE_DAILY_PICK_LIMIT,
    FREE_MONTHLY_TOKENS,
    FREE_STARTER_TOKENS,
    GRACE_PERIOD_DAYS,
    LOW_TOKEN_WARNING_THRESHOLD,
    PAID_TIERS,
    PREMIUM_CURRENCY,
    TIER_CONFIGS,
    TOKEN_ACTION_MAX_ATTEMPTS,
    TOKEN_ACTION_WINDOW_SECONDS,
    TOKEN_COSTS,
    TOKEN_PACKS,
    TOKEN_REFILL_INTERVAL_DAYS,
    usd_to_ngn_kobo,
)
from src.core.business_config import POLICY_VERSION
from src.core.daily_log import sanitize_secrets
from src.core.json_safe import to_json_safe
from src.core.security import RateLimiter, assert_test_mode_key, validate_email, validate_url_https
from src.core.settings import reload_settings
from src.db.billing_models import (
    ConsentRecord,
    SupportFeedback,
    TokenLedger,
    UnlockedPick,
    UserAccount,
    WebhookEventLog,
    get_billing_session,
    init_billing_db,
    utcnow_naive,
)

PAYSTACK_API_BASE = "https://api.paystack.co"
DEV_TEST_USER_EMAIL = "dev-test-user@localhost.local"
DEV_TEST_AUTH_PROVIDER = "dev_test_local"
_DEFAULT_LIMITER_MEM: Dict[str, RateLimiter] = {}


def _token_rate_limiter(db_url: Optional[str] = None) -> RateLimiter:
    """Keep test temp DB rate limits isolated from workspace data/rate_limits.json."""
    key = db_url or "__default__"
    if db_url:
        lim = _DEFAULT_LIMITER_MEM.get(key)
        if lim is None:
            lim = RateLimiter(
                max_attempts=TOKEN_ACTION_MAX_ATTEMPTS,
                window_seconds=TOKEN_ACTION_WINDOW_SECONDS,
                state_file=None,
            )
            _DEFAULT_LIMITER_MEM[key] = lim
        return lim
    return RateLimiter(
        max_attempts=TOKEN_ACTION_MAX_ATTEMPTS,
        window_seconds=TOKEN_ACTION_WINDOW_SECONDS,
    )


def _begin_immediate(session) -> None:
    """Acquire an atomic SQLite write lock before checking balance and writing ledger rows."""
    try:
        bind = session.get_bind()
        if bind is not None and getattr(bind.dialect, "name", "") == "sqlite":
            session.connection().exec_driver_sql("BEGIN IMMEDIATE")
    except Exception:
        pass


def get_ledger_balance(session, clean_email: str) -> int:
    """Authoritative server-side token balance computed by summing append-only TokenLedger rows."""
    total = (
        session.query(func.coalesce(func.sum(TokenLedger.amount), 0))
        .filter(TokenLedger.user_email == clean_email)
        .scalar()
    )
    return max(0, int(total or 0))


def _append_ledger_entry(
    session,
    user: UserAccount,
    entry_type: str,
    amount: int,
    reason: str,
    match_key: Optional[str] = None,
    idempotency_key: Optional[str] = None,
    now: Optional[datetime] = None,
):
    """Append an immutable ledger entry inside the active transaction and sync cached balance."""
    if idempotency_key:
        existing = (
            session.query(TokenLedger)
            .filter(TokenLedger.idempotency_key == idempotency_key)
            .first()
        )
        if existing:
            return existing, False

    cur_bal = get_ledger_balance(session, user.email)
    new_bal = cur_bal + int(amount)
    if new_bal < 0:
        raise ValueError("Insufficient tokens: token balance cannot go below 0.")

    row = TokenLedger(
        user_email=user.email,
        entry_type=entry_type,
        amount=int(amount),
        balance_after=new_bal,
        reason=str(reason)[:255],
        match_key=match_key,
        idempotency_key=idempotency_key,
        created_at=now or utcnow_naive(),
    )
    session.add(row)
    user.token_balance = new_bal
    session.flush()
    return row, True


def _apply_monthly_refill_in_session(session, user: UserAccount, now: datetime) -> int:
    """Refill monthly token allowance once per 30-day cycle without wiping purchased token packs."""
    if user.token_refill_at is None:
        user.token_refill_at = now + timedelta(days=TOKEN_REFILL_INTERVAL_DAYS)
        return 0
    if now < user.token_refill_at:
        return 0

    eff = get_effective_plan(user, now=now)
    caps = get_tier_capabilities(eff)
    # Advance cycle anchor forward cleanly past now
    refill_at = user.token_refill_at
    while refill_at <= now:
        refill_at = refill_at + timedelta(days=TOKEN_REFILL_INTERVAL_DAYS)
    user.token_refill_at = refill_at

    if caps.get("unlimited"):
        return 0

    monthly_allowance = int(caps.get("tokens") or FREE_MONTHLY_TOKENS)
    cur_bal = get_ledger_balance(session, user.email)
    pack_credits = int(
        session.query(func.coalesce(func.sum(TokenLedger.amount), 0))
        .filter(TokenLedger.user_email == user.email, TokenLedger.entry_type == "pack_purchase")
        .scalar()
        or 0
    )
    est_plan_remaining = max(0, cur_bal - max(0, pack_credits))
    grant = max(0, monthly_allowance - est_plan_remaining)
    if grant > 0:
        cycle_tag = refill_at.strftime("%Y%m%d")
        _append_ledger_entry(
            session,
            user,
            entry_type="monthly_refill",
            amount=grant,
            reason=f"{caps['name']} monthly token refill ({monthly_allowance} allowance)",
            idempotency_key=f"refill:{user.email}:{cycle_tag}",
            now=now,
        )
    return grant


def get_or_create_dev_test_user(db_url: Optional[str] = None) -> UserAccount:
    """Create or fetch the clearly labeled localhost-only developer test user row."""
    init_billing_db(db_url)
    session = get_billing_session(db_url)
    try:
        user = session.query(UserAccount).filter(UserAccount.email == DEV_TEST_USER_EMAIL).first()
        now = utcnow_naive()
        if not user:
            user = UserAccount(
                email=DEV_TEST_USER_EMAIL,
                display_name="Developer Test User",
                auth_provider=DEV_TEST_AUTH_PROVIDER,
                plan="free",
                status="free",
                token_balance=FREE_MONTHLY_TOKENS,
                tokens_used_total=0,
                token_refill_at=now + timedelta(days=TOKEN_REFILL_INTERVAL_DAYS),
                unlocked_matches_json="[]",
                terms_accepted_at=now,
            )
            session.add(user)
            session.flush()
            _append_ledger_entry(
                session,
                user,
                entry_type="grant_starter",
                amount=FREE_MONTHLY_TOKENS,
                reason="Free starter tokens (local developer test user)",
                idempotency_key=f"starter:{DEV_TEST_USER_EMAIL}",
                now=now,
            )
            session.commit()
            session.refresh(user)
        elif user.auth_provider != DEV_TEST_AUTH_PROVIDER or user.token_refill_at is None:
            user.auth_provider = DEV_TEST_AUTH_PROVIDER
            user.display_name = user.display_name or "Developer Test User"
            if user.token_refill_at is None:
                user.token_refill_at = now + timedelta(days=TOKEN_REFILL_INTERVAL_DAYS)
            session.commit()
            session.refresh(user)
        session.expunge(user)
        return user
    finally:
        session.close()


def set_dev_test_user_plan(mode: str = "free", db_url: Optional[str] = None) -> UserAccount:
    """Toggle the localhost-only developer test user between 'free' and 'premium' without payment records."""
    target = str(mode or "free").strip().lower()
    if target not in ("free", "premium"):
        raise ValueError(f"Unsupported dev test mode plan: {mode}")
    init_billing_db(db_url)
    session = get_billing_session(db_url)
    try:
        _begin_immediate(session)
        user = session.query(UserAccount).filter(UserAccount.email == DEV_TEST_USER_EMAIL).first()
        now = utcnow_naive()
        if not user:
            user = UserAccount(
                email=DEV_TEST_USER_EMAIL,
                display_name="Developer Test User",
                auth_provider=DEV_TEST_AUTH_PROVIDER,
                token_balance=FREE_MONTHLY_TOKENS,
                token_refill_at=now + timedelta(days=TOKEN_REFILL_INTERVAL_DAYS),
                unlocked_matches_json="[]",
                tokens_used_total=0,
                terms_accepted_at=now,
            )
            session.add(user)
            session.flush()
            _append_ledger_entry(
                session,
                user,
                entry_type="grant_starter",
                amount=FREE_MONTHLY_TOKENS,
                reason="Free starter tokens (local developer test user)",
                idempotency_key=f"starter:{DEV_TEST_USER_EMAIL}",
                now=now,
            )
        user.auth_provider = DEV_TEST_AUTH_PROVIDER
        user.display_name = user.display_name or "Developer Test User"
        if user.token_refill_at is None:
            user.token_refill_at = now + timedelta(days=TOKEN_REFILL_INTERVAL_DAYS)
        cur_bal = get_ledger_balance(session, DEV_TEST_USER_EMAIL)
        if target == "premium":
            user.plan = "vault"
            user.status = "active"
            user.current_period_start = now
            user.current_period_end = now + timedelta(days=BILLING_PERIOD_DAYS)
            user.grace_until = None
            _append_ledger_entry(
                session,
                user,
                entry_type="plan_upgrade",
                amount=0,
                reason="Local dev toggle: Vault Unlimited view enabled",
                now=now,
            )
        else:
            user.plan = "free"
            user.status = "free"
            user.current_period_end = None
            user.grace_until = None
            delta = FREE_MONTHLY_TOKENS - cur_bal
            if delta != 0:
                _append_ledger_entry(
                    session,
                    user,
                    entry_type="monthly_refill" if delta > 0 else "plan_expiry",
                    amount=delta,
                    reason="Local dev toggle: reset to Free monthly allowance",
                    now=now,
                )
        session.commit()
        session.refresh(user)
        session.expunge(user)
        return user
    finally:
        session.close()


def verify_paystack_signature(raw_body: bytes, signature_header: Optional[str], secret_key: str) -> bool:
    """Verify Paystack's HMAC-SHA512 webhook signature over the raw request bytes."""
    if not raw_body or not signature_header or not secret_key:
        return False
    expected = hmac.new(
        secret_key.strip().encode("utf-8"),
        raw_body,
        hashlib.sha512,
    ).hexdigest()
    return hmac.compare_digest(expected.lower(), signature_header.strip().lower())


PAID_AND_LEGACY_TIERS = (*PAID_TIERS, "premium")


def get_tier_capabilities(tier: Optional[str]) -> Dict:
    """Return capability settings for a tier ('free', 'starter', 'pro', 'vault', or legacy 'premium')."""
    t = str(tier or "free").strip().lower()
    if t == "premium":
        return TIER_CONFIGS["vault"]
    return TIER_CONFIGS.get(t, TIER_CONFIGS["free"])


def get_or_create_user(
    email: str,
    auth_provider: str = "google",
    accept_terms: bool = False,
    display_name: Optional[str] = None,
    db_url: Optional[str] = None,
    accept_marketing: Optional[bool] = None,
    policy_version: str = POLICY_VERSION,
    source_form: str = "account_signup",
) -> UserAccount:
    """Fetch existing user by email or create a minimal account record with 5 free starter tokens."""
    clean_email = validate_email(email)
    init_billing_db(db_url)
    session = get_billing_session(db_url)
    try:
        user = session.query(UserAccount).filter(UserAccount.email == clean_email).first()
        now = utcnow_naive()
        fallback_name = clean_email.split("@", 1)[0].replace(".", " ").title()[:80]
        clean_name = (str(display_name).strip()[:120] if display_name else None)
        if not user:
            user = UserAccount(
                email=clean_email,
                display_name=clean_name or fallback_name,
                auth_provider=auth_provider,
                plan="free",
                status="free",
                token_balance=FREE_MONTHLY_TOKENS,
                tokens_used_total=0,
                token_refill_at=now + timedelta(days=TOKEN_REFILL_INTERVAL_DAYS),
                unlocked_matches_json="[]",
                terms_accepted_at=now if accept_terms else None,
                policy_version=policy_version if accept_terms else None,
                marketing_consent_at=now if accept_marketing is True else None,
            )
            session.add(user)
            session.flush()
            _append_ledger_entry(
                session,
                user,
                entry_type="grant_starter",
                amount=FREE_MONTHLY_TOKENS,
                reason=f"Free monthly starter allowance ({FREE_MONTHLY_TOKENS} tokens)",
                idempotency_key=f"starter:{clean_email}",
                now=now,
            )
            if accept_terms:
                session.add(ConsentRecord(
                    user_email=clean_email,
                    consent_type="terms_privacy_refund_18plus",
                    accepted=1,
                    policy_version=policy_version,
                    source_form=source_form,
                    created_at=now,
                ))
            if accept_marketing is not None:
                session.add(ConsentRecord(
                    user_email=clean_email,
                    consent_type="marketing_telegram",
                    accepted=1 if accept_marketing else 0,
                    policy_version=policy_version,
                    source_form=source_form,
                    created_at=now,
                ))
            session.commit()
            session.refresh(user)
        else:
            dirty = False
            if accept_terms and user.terms_accepted_at is None:
                user.terms_accepted_at = now
                user.policy_version = policy_version
                session.add(ConsentRecord(
                    user_email=clean_email,
                    consent_type="terms_privacy_refund_18plus",
                    accepted=1,
                    policy_version=policy_version,
                    source_form=source_form,
                    created_at=now,
                ))
                dirty = True
            if accept_marketing is not None:
                user.marketing_consent_at = now if accept_marketing else None
                session.add(ConsentRecord(
                    user_email=clean_email,
                    consent_type="marketing_telegram",
                    accepted=1 if accept_marketing else 0,
                    policy_version=policy_version,
                    source_form=source_form,
                    created_at=now,
                ))
                dirty = True
            if clean_name and not user.display_name:
                user.display_name = clean_name
                dirty = True
            if user.token_refill_at is None:
                user.token_refill_at = now + timedelta(days=TOKEN_REFILL_INTERVAL_DAYS)
                dirty = True
            if dirty:
                session.commit()
                session.refresh(user)
        session.expunge(user)
        return user
    finally:
        session.close()


def accept_user_terms(
    email: str,
    db_url: Optional[str] = None,
    policy_version: str = POLICY_VERSION,
    source_form: str = "account_consent",
) -> UserAccount:
    return get_or_create_user(
        email=email,
        accept_terms=True,
        policy_version=policy_version,
        source_form=source_form,
        db_url=db_url,
    )


def record_consent(
    email: str,
    consent_type: str,
    accepted: bool,
    policy_version: str = POLICY_VERSION,
    source_form: str = "account",
    db_url: Optional[str] = None,
) -> Dict:
    """Record explicit consent or withdrawal (what, when, and which policy version)."""
    clean_email = validate_email(email)
    init_billing_db(db_url)
    session = get_billing_session(db_url)
    now = utcnow_naive()
    try:
        user = session.query(UserAccount).filter(UserAccount.email == clean_email).first()
        if user:
            if consent_type == "terms_privacy_refund_18plus" and accepted:
                user.terms_accepted_at = now
                user.policy_version = policy_version
            elif consent_type == "marketing_telegram":
                user.marketing_consent_at = now if accepted else None

        rec = ConsentRecord(
            user_email=clean_email,
            consent_type=str(consent_type)[:80],
            accepted=1 if accepted else 0,
            policy_version=str(policy_version)[:40],
            source_form=str(source_form)[:80],
            created_at=now,
        )
        session.add(rec)
        session.commit()
        return {
            "user_email": clean_email,
            "consent_type": rec.consent_type,
            "accepted": bool(rec.accepted),
            "policy_version": rec.policy_version,
            "source_form": rec.source_form,
            "created_at": rec.created_at.isoformat(),
        }
    finally:
        session.close()


def get_user_consents(email: str, limit: int = 30, db_url: Optional[str] = None) -> List[Dict]:
    """Return consent audit history for a user, newest first."""
    clean_email = validate_email(email)
    init_billing_db(db_url)
    session = get_billing_session(db_url)
    try:
        rows = (
            session.query(ConsentRecord)
            .filter(ConsentRecord.user_email == clean_email)
            .order_by(ConsentRecord.id.desc())
            .limit(max(1, int(limit)))
            .all()
        )
        return [
            {
                "consent_type": r.consent_type,
                "accepted": bool(r.accepted),
                "policy_version": r.policy_version,
                "source_form": r.source_form,
                "created_at": r.created_at.strftime("%Y-%m-%d %H:%M UTC") if r.created_at else "",
            }
            for r in rows
        ]
    finally:
        session.close()


def save_support_feedback(
    category: str,
    subject: str,
    message: str,
    privacy_acknowledged: bool,
    email: Optional[str] = None,
    policy_version: str = POLICY_VERSION,
    db_url: Optional[str] = None,
) -> Dict:
    """Validate and save a Contact / Support / Data Rights inquiry with consent record."""
    if not privacy_acknowledged:
        raise ValueError("Please confirm you have read the Privacy Policy before sending your message.")
    clean_subject = str(subject or "").strip()
    clean_message = str(message or "").strip()
    if len(clean_subject) < 3:
        raise ValueError("Please enter a short subject (at least 3 characters).")
    if len(clean_message) < 10:
        raise ValueError("Please enter details in your message (at least 10 characters).")

    clean_email = validate_email(email) if (email and str(email).strip()) else ""
    init_billing_db(db_url)
    session = get_billing_session(db_url)
    now = utcnow_naive()
    try:
        fb = SupportFeedback(
            user_email=clean_email,
            category=str(category or "general").strip()[:60],
            subject=clean_subject[:160],
            message=clean_message[:4000],
            privacy_acknowledged=1,
            policy_version=str(policy_version)[:40],
            created_at=now,
        )
        session.add(fb)
        if clean_email:
            session.add(ConsentRecord(
                user_email=clean_email,
                consent_type="feedback_support_privacy",
                accepted=1,
                policy_version=str(policy_version)[:40],
                source_form="contact_feedback_form",
                created_at=now,
            ))
        session.commit()
        return {
            "id": fb.id,
            "category": fb.category,
            "subject": fb.subject,
            "policy_version": fb.policy_version,
            "created_at": now.isoformat(),
        }
    finally:
        session.close()


def export_user_data(email: str, db_url: Optional[str] = None) -> Dict:
    """Export all stored personal data for a user (NDPA access & portability copy)."""
    clean_email = validate_email(email)
    init_billing_db(db_url)
    session = get_billing_session(db_url)
    try:
        user = session.query(UserAccount).filter(UserAccount.email == clean_email).first()
        if not user:
            return {"found": False, "email": clean_email}

        ledger = (
            session.query(TokenLedger)
            .filter(TokenLedger.user_email == clean_email)
            .order_by(TokenLedger.id.desc())
            .all()
        )
        picks = (
            session.query(UnlockedPick)
            .filter(UnlockedPick.user_email == clean_email)
            .order_by(UnlockedPick.id.desc())
            .all()
        )
        consents = (
            session.query(ConsentRecord)
            .filter(ConsentRecord.user_email == clean_email)
            .order_by(ConsentRecord.id.desc())
            .all()
        )
        inquiries = (
            session.query(SupportFeedback)
            .filter(SupportFeedback.user_email == clean_email)
            .order_by(SupportFeedback.id.desc())
            .all()
        )

        return {
            "found": True,
            "exported_at_utc": utcnow_naive().isoformat(),
            "policy_version": user.policy_version or POLICY_VERSION,
            "profile": {
                "email": user.email,
                "display_name": user.display_name,
                "auth_provider": user.auth_provider,
                "plan": user.plan,
                "status": user.status,
                "token_balance": get_ledger_balance(session, clean_email),
                "tokens_used_total": int(user.tokens_used_total or 0),
                "terms_accepted_at": user.terms_accepted_at.isoformat() if user.terms_accepted_at else None,
                "marketing_consent_at": user.marketing_consent_at.isoformat() if user.marketing_consent_at else None,
                "email_notifications": bool(getattr(user, "email_notifications", 0)),
                "reduce_motion_pref": bool(getattr(user, "reduce_motion_pref", 0)),
                "large_text_pref": bool(getattr(user, "large_text_pref", 0)),
                "high_contrast_pref": bool(getattr(user, "high_contrast_pref", 0)),
                "created_at": user.created_at.isoformat() if user.created_at else None,
                "current_period_end": user.current_period_end.isoformat() if user.current_period_end else None,
            },
            "consent_history": [
                {
                    "consent_type": c.consent_type,
                    "accepted": bool(c.accepted),
                    "policy_version": c.policy_version,
                    "source_form": c.source_form,
                    "created_at": c.created_at.isoformat() if c.created_at else None,
                }
                for c in consents
            ],
            "unlocked_picks": [
                {
                    "sport": p.sport,
                    "league": p.league,
                    "match": p.match_label,
                    "bet_type": p.bet_type,
                    "pick": p.pick_label,
                    "match_date": p.match_date,
                    "tokens_spent": p.tokens_spent,
                    "unlocked_at": p.unlocked_at.isoformat() if p.unlocked_at else None,
                }
                for p in picks
            ],
            "token_ledger": [
                {
                    "entry_type": l.entry_type,
                    "amount": l.amount,
                    "balance_after": l.balance_after,
                    "reason": l.reason,
                    "created_at": l.created_at.isoformat() if l.created_at else None,
                }
                for l in ledger
            ],
            "support_inquiries": [
                {
                    "category": i.category,
                    "subject": i.subject,
                    "message": i.message,
                    "policy_version": i.policy_version,
                    "created_at": i.created_at.isoformat() if i.created_at else None,
                }
                for i in inquiries
            ],
        }
    finally:
        session.close()


def update_user_account_settings(
    email: str,
    display_name: Optional[str] = None,
    new_email: Optional[str] = None,
    email_notifications: Optional[bool] = None,
    reduce_motion: Optional[bool] = None,
    large_text: Optional[bool] = None,
    high_contrast: Optional[bool] = None,
    db_url: Optional[str] = None,
) -> Dict:
    """Validate and save account profile & appearance settings atomically on the server."""
    clean_email = validate_email(email)
    init_billing_db(db_url)
    session = get_billing_session(db_url)
    now = utcnow_naive()
    try:
        user = session.query(UserAccount).filter(UserAccount.email == clean_email).first()
        if not user:
            return {"ok": False, "error": "Account not found. Please sign in first."}

        target_email = clean_email
        if new_email is not None and str(new_email).strip():
            candidate = validate_email(new_email)
            if candidate != clean_email:
                if clean_email == DEV_TEST_USER_EMAIL or user.auth_provider == DEV_TEST_AUTH_PROVIDER:
                    return {"ok": False, "error": "The local developer test user email cannot be changed."}
                taken = session.query(UserAccount).filter(UserAccount.email == candidate).first()
                if taken:
                    return {"ok": False, "error": "That email address is already registered to another account."}
                session.query(UnlockedPick).filter(UnlockedPick.user_email == clean_email).update(
                    {UnlockedPick.user_email: candidate}, synchronize_session=False
                )
                session.query(TokenLedger).filter(TokenLedger.user_email == clean_email).update(
                    {TokenLedger.user_email: candidate}, synchronize_session=False
                )
                session.query(ConsentRecord).filter(ConsentRecord.user_email == clean_email).update(
                    {ConsentRecord.user_email: candidate}, synchronize_session=False
                )
                session.query(SupportFeedback).filter(SupportFeedback.user_email == clean_email).update(
                    {SupportFeedback.user_email: candidate}, synchronize_session=False
                )
                user.email = candidate
                target_email = candidate

        if display_name is not None:
            clean_name = str(display_name).strip()
            if len(clean_name) < 2 or len(clean_name) > 120:
                return {"ok": False, "error": "Display name must be between 2 and 120 characters."}
            user.display_name = clean_name

        if email_notifications is not None:
            user.email_notifications = 1 if email_notifications else 0
        if reduce_motion is not None:
            user.reduce_motion_pref = 1 if reduce_motion else 0
        if large_text is not None:
            user.large_text_pref = 1 if large_text else 0
        if high_contrast is not None:
            user.high_contrast_pref = 1 if high_contrast else 0

        user.updated_at = now
        session.commit()
        session.refresh(user)
        session.expunge(user)
        return {
            "ok": True,
            "email": target_email,
            "user": user,
            "message": "Settings checked and saved on the server.",
        }
    except ValueError as exc:
        session.rollback()
        return {"ok": False, "error": str(exc)}
    finally:
        session.close()


def delete_user_account(email: str, db_url: Optional[str] = None) -> bool:
    """Delete a user's personal account, unlocked picks, consents, feedback, and token ledger (Nigeria NDPA right to erasure)."""
    clean_email = validate_email(email)
    init_billing_db(db_url)
    session = get_billing_session(db_url)
    try:
        user = session.query(UserAccount).filter(UserAccount.email == clean_email).first()
        if not user:
            return False
        session.query(UnlockedPick).filter(UnlockedPick.user_email == clean_email).delete(synchronize_session=False)
        session.query(TokenLedger).filter(TokenLedger.user_email == clean_email).delete(synchronize_session=False)
        session.query(ConsentRecord).filter(ConsentRecord.user_email == clean_email).delete(synchronize_session=False)
        session.query(SupportFeedback).filter(SupportFeedback.user_email == clean_email).delete(synchronize_session=False)
        try:
            from src.db.billing_models import ChatBan, ChatConsent, ChatMember, ChatMessage
            session.query(ChatMessage).filter(ChatMessage.sender_id == clean_email).delete(synchronize_session=False)
            session.query(ChatMember).filter(ChatMember.user_id == clean_email).delete(synchronize_session=False)
            session.query(ChatConsent).filter(ChatConsent.user_id == clean_email).delete(synchronize_session=False)
            session.query(ChatBan).filter(ChatBan.user_id == clean_email).delete(synchronize_session=False)
        except Exception:
            pass
        session.delete(user)
        session.commit()
        return True
    finally:
        session.close()


def get_effective_plan(user: Optional[UserAccount], now: Optional[datetime] = None) -> str:
    """Compute true plan access ('free', 'starter', 'pro', 'vault', or 'premium') from DB status & dates."""
    if not user or user.plan not in PAID_AND_LEGACY_TIERS:
        return "free"
    now = now or utcnow_naive()

    if user.status == "active":
        if user.current_period_end is None or now <= user.current_period_end:
            return user.plan
        if user.grace_until is not None and now <= user.grace_until:
            return user.plan
        return "free"

    if user.status == "past_due":
        if user.grace_until is not None and now <= user.grace_until:
            return user.plan
        return "free"

    if user.status == "cancelled":
        if user.current_period_end is not None and now <= user.current_period_end:
            return user.plan
        return "free"

    return "free"


def sync_user_expiry(email: str, db_url: Optional[str] = None, now: Optional[datetime] = None) -> Optional[UserAccount]:
    """Downgrade expired paid accounts, apply due monthly token refills, and sync ledger balance."""
    clean_email = validate_email(email)
    init_billing_db(db_url)
    session = get_billing_session(db_url)
    now = now or utcnow_naive()
    try:
        _begin_immediate(session)
        user = session.query(UserAccount).filter(UserAccount.email == clean_email).first()
        if not user:
            return None
        dirty = False
        eff = get_effective_plan(user, now=now)
        if user.plan in PAID_AND_LEGACY_TIERS and eff == "free":
            user.plan = "free"
            if user.status in ("active", "past_due"):
                user.status = "free"
            cur_bal = get_ledger_balance(session, clean_email)
            if cur_bal > 0:
                _append_ledger_entry(
                    session,
                    user,
                    entry_type="plan_expiry",
                    amount=-cur_bal,
                    reason="Paid period expired — expired plan tokens cleared",
                    idempotency_key=f"expiry:{clean_email}:{(user.current_period_end or now).strftime('%Y%m%d%H%M')}",
                    now=now,
                )
            dirty = True

        granted = _apply_monthly_refill_in_session(session, user, now)
        ledger_bal = get_ledger_balance(session, clean_email)
        if not get_tier_capabilities(eff).get("unlimited") and int(user.token_balance or 0) != ledger_bal:
            user.token_balance = ledger_bal
            dirty = True
        if granted or dirty or session.dirty:
            session.commit()
            session.refresh(user)
        session.expunge(user)
        return user
    finally:
        session.close()


def _parse_unlocked_keys(raw_json: Optional[str]) -> List[str]:
    try:
        data = json.loads(raw_json or "[]")
        return [str(x) for x in data] if isinstance(data, list) else []
    except Exception:
        return []


def is_match_unlocked(user: Optional[UserAccount], match_key: str) -> bool:
    if not user:
        return False
    return match_key in _parse_unlocked_keys(user.unlocked_matches_json)


def consume_prediction_token(
    email: str,
    match_key: str,
    cost_type: str = "match_analysis",
    idempotency_key: Optional[str] = None,
    match_meta: Optional[Dict] = None,
    enforce_rate_limit: bool = True,
    limiter: Optional[RateLimiter] = None,
    db_url: Optional[str] = None,
    now: Optional[datetime] = None,
) -> Dict:
    """Atomically verify & spend server-configured tokens using the append-only TokenLedger.

    - Server computes cost strictly from TOKEN_COSTS[cost_type] (never trusts browser values).
    - Uses SQLite BEGIN IMMEDIATE so concurrent clicks cannot spend below zero or double-spend.
    - Idempotent across repeat match_key unlocks or duplicate idempotency_key clicks/refreshes.
    - Never charges Vault / Unlimited accounts.
    """
    clean_email = validate_email(email)
    spend_cost = int(TOKEN_COSTS.get(cost_type, 1))
    if spend_cost <= 0:
        spend_cost = 1

    init_billing_db(db_url)
    session = get_billing_session(db_url)
    now = now or utcnow_naive()
    meta = match_meta or {}
    dedup_key = idempotency_key or f"unlock:{clean_email}:{match_key}"

    try:
        _begin_immediate(session)
        user = session.query(UserAccount).filter(UserAccount.email == clean_email).first()
        if not user:
            session.rollback()
            return {
                "allowed": False,
                "charged": False,
                "already_unlocked": False,
                "unlimited": False,
                "remaining_tokens": 0,
                "plan": "free",
                "spend_ledger_id": None,
                "reason": f"Please sign in first to get {FREE_MONTHLY_TOKENS} free monthly prediction tokens.",
            }

        eff = get_effective_plan(user, now=now)
        if user.plan in PAID_AND_LEGACY_TIERS and eff == "free":
            user.plan = "free"
            if user.status in ("active", "past_due"):
                user.status = "free"
            cur_bal = get_ledger_balance(session, clean_email)
            if cur_bal > 0:
                _append_ledger_entry(
                    session,
                    user,
                    entry_type="plan_expiry",
                    amount=-cur_bal,
                    reason="Paid period expired",
                    idempotency_key=f"expiry:{clean_email}:{(user.current_period_end or now).strftime('%Y%m%d%H%M')}",
                    now=now,
                )

        _apply_monthly_refill_in_session(session, user, now)
        caps = get_tier_capabilities(eff)
        is_unlimited = bool(caps.get("unlimited"))
        unlocked = _parse_unlocked_keys(user.unlocked_matches_json)

        existing_pick = (
            session.query(UnlockedPick)
            .filter(UnlockedPick.user_email == clean_email, UnlockedPick.match_key == match_key)
            .first()
        )
        existing_ledger = (
            session.query(TokenLedger)
            .filter(TokenLedger.idempotency_key == dedup_key)
            .first()
        )

        # Idempotent re-view or duplicate click -> 0 extra tokens charged
        if existing_pick is not None or existing_ledger is not None or match_key in unlocked:
            cur_bal = get_ledger_balance(session, clean_email)
            if existing_pick is None:
                session.add(
                    UnlockedPick(
                        user_email=clean_email,
                        match_key=match_key,
                        sport=str(meta.get("sport") or "Football")[:40],
                        league=str(meta.get("league") or "")[:80],
                        match_label=str(meta.get("match_label") or match_key)[:200],
                        bet_type=str(meta.get("bet_type") or "")[:60],
                        pick_label=str(meta.get("pick_label") or "")[:160],
                        match_date=str(meta.get("match_date") or "")[:20],
                        tokens_spent=0,
                        unlocked_at=now,
                    )
                )
            session.commit()
            return {
                "allowed": True,
                "charged": False,
                "already_unlocked": True,
                "unlimited": is_unlimited,
                "remaining_tokens": None if is_unlimited else cur_bal,
                "plan": eff,
                "next_refill_at": user.token_refill_at,
                "spend_ledger_id": existing_ledger.id if existing_ledger else None,
                "reason": None,
            }

        # Apply server-side rate limiting on net-new unlocks
        if enforce_rate_limit:
            lim = limiter or _token_rate_limiter(db_url)
            if not lim.check_and_record(f"token_spend:{clean_email}"):
                wait_s = lim.remaining_seconds(f"token_spend:{clean_email}")
                cur_bal = get_ledger_balance(session, clean_email)
                session.commit()
                return {
                    "allowed": False,
                    "charged": False,
                    "already_unlocked": False,
                    "unlimited": is_unlimited,
                    "rate_limited": True,
                    "remaining_tokens": None if is_unlimited else cur_bal,
                    "plan": eff,
                    "next_refill_at": user.token_refill_at,
                    "spend_ledger_id": None,
                    "reason": f"Too many token unlock requests. Please wait {wait_s} second(s) and try again.",
                }

        if is_unlimited:
            unlocked.append(match_key)
            user.unlocked_matches_json = json.dumps(to_json_safe(unlocked[-250:]))
            session.add(
                UnlockedPick(
                    user_email=clean_email,
                    match_key=match_key,
                    sport=str(meta.get("sport") or "Football")[:40],
                    league=str(meta.get("league") or "")[:80],
                    match_label=str(meta.get("match_label") or match_key)[:200],
                    bet_type=str(meta.get("bet_type") or "")[:60],
                    pick_label=str(meta.get("pick_label") or "")[:160],
                    match_date=str(meta.get("match_date") or "")[:20],
                    tokens_spent=0,
                    unlocked_at=now,
                )
            )
            session.commit()
            return {
                "allowed": True,
                "charged": False,
                "already_unlocked": False,
                "unlimited": True,
                "remaining_tokens": None,
                "plan": eff,
                "next_refill_at": user.token_refill_at,
                "spend_ledger_id": None,
                "reason": None,
            }

        bal = get_ledger_balance(session, clean_email)
        if bal < spend_cost:
            session.commit()
            refill_txt = (
                user.token_refill_at.strftime("%b %d, %Y")
                if user.token_refill_at
                else "next monthly cycle"
            )
            return {
                "allowed": False,
                "charged": False,
                "already_unlocked": False,
                "unlimited": False,
                "remaining_tokens": bal,
                "plan": eff,
                "next_refill_at": user.token_refill_at,
                "spend_ledger_id": None,
                "reason": (
                    f"You have {bal} token(s) left (next refill: {refill_txt}). "
                    "Buy a Token Pack ($4+) or upgrade to Starter ($6), Pro ($15), or Vault ($25) in Test Mode."
                ),
            }

        label_desc = str(meta.get("match_label") or match_key)
        spend_row, _ = _append_ledger_entry(
            session,
            user,
            entry_type="spend",
            amount=-spend_cost,
            reason=f"Unlock analysis: {label_desc}"[:255],
            match_key=match_key,
            idempotency_key=dedup_key,
            now=now,
        )
        user.tokens_used_total = int(user.tokens_used_total or 0) + spend_cost
        unlocked.append(match_key)
        user.unlocked_matches_json = json.dumps(to_json_safe(unlocked[-250:]))
        session.add(
            UnlockedPick(
                user_email=clean_email,
                match_key=match_key,
                sport=str(meta.get("sport") or "Football")[:40],
                league=str(meta.get("league") or "")[:80],
                match_label=label_desc[:200],
                bet_type=str(meta.get("bet_type") or "")[:60],
                pick_label=str(meta.get("pick_label") or "")[:160],
                match_date=str(meta.get("match_date") or "")[:20],
                tokens_spent=spend_cost,
                unlocked_at=now,
            )
        )
        session.commit()
        return {
            "allowed": True,
            "charged": True,
            "already_unlocked": False,
            "unlimited": False,
            "remaining_tokens": int(user.token_balance),
            "plan": eff,
            "next_refill_at": user.token_refill_at,
            "spend_ledger_id": spend_row.id,
            "reason": None,
        }
    except Exception as exc:
        session.rollback()
        return {
            "allowed": False,
            "charged": False,
            "already_unlocked": False,
            "unlimited": False,
            "remaining_tokens": 0,
            "plan": "free",
            "spend_ledger_id": None,
            "reason": f"Could not verify token balance safely: {exc}",
        }
    finally:
        session.close()


def refund_prediction_token(
    email: str,
    spend_ledger_id: Optional[int] = None,
    match_key: Optional[str] = None,
    reason: str = "Automatic refund: analysis unlock failed",
    db_url: Optional[str] = None,
    now: Optional[datetime] = None,
) -> Dict:
    """Idempotently refund a failed token unlock back to the user's ledger."""
    clean_email = validate_email(email)
    init_billing_db(db_url)
    session = get_billing_session(db_url)
    now = now or utcnow_naive()
    try:
        _begin_immediate(session)
        user = session.query(UserAccount).filter(UserAccount.email == clean_email).first()
        if not user:
            return {"ok": False, "refunded": False, "remaining_tokens": 0}

        spend_row = None
        if spend_ledger_id is not None:
            spend_row = (
                session.query(TokenLedger)
                .filter(
                    TokenLedger.id == int(spend_ledger_id),
                    TokenLedger.user_email == clean_email,
                    TokenLedger.entry_type == "spend",
                )
                .first()
            )
        elif match_key:
            spend_row = (
                session.query(TokenLedger)
                .filter(
                    TokenLedger.user_email == clean_email,
                    TokenLedger.match_key == match_key,
                    TokenLedger.entry_type == "spend",
                )
                .order_by(TokenLedger.id.desc())
                .first()
            )

        if spend_row is None or int(spend_row.amount) >= 0:
            bal = get_ledger_balance(session, clean_email)
            session.commit()
            return {"ok": True, "refunded": False, "remaining_tokens": bal}

        refund_amt = abs(int(spend_row.amount))
        refund_key = f"refund:{spend_row.id}"
        _, inserted = _append_ledger_entry(
            session,
            user,
            entry_type="refund",
            amount=refund_amt,
            reason=reason,
            match_key=spend_row.match_key or match_key,
            idempotency_key=refund_key,
            now=now,
        )
        if inserted:
            user.tokens_used_total = max(0, int(user.tokens_used_total or 0) - refund_amt)
            target_mk = spend_row.match_key or match_key
            if target_mk:
                session.query(UnlockedPick).filter(
                    UnlockedPick.user_email == clean_email,
                    UnlockedPick.match_key == target_mk,
                ).delete(synchronize_session=False)
                unlocked = [k for k in _parse_unlocked_keys(user.unlocked_matches_json) if k != target_mk]
                user.unlocked_matches_json = json.dumps(to_json_safe(unlocked[-250:]))

        bal = get_ledger_balance(session, clean_email)
        session.commit()
        return {"ok": True, "refunded": bool(inserted), "remaining_tokens": bal}
    finally:
        session.close()


def unlock_with_atomic_spend(
    email: str,
    match_key: str,
    unlock_fn: Callable,
    cost_type: str = "match_analysis",
    idempotency_key: Optional[str] = None,
    match_meta: Optional[Dict] = None,
    enforce_rate_limit: bool = True,
    limiter: Optional[RateLimiter] = None,
    db_url: Optional[str] = None,
) -> Dict:
    """Spend tokens atomically, run unlock_fn(), and auto-refund if unlock_fn() fails or raises."""
    res = consume_prediction_token(
        email=email,
        match_key=match_key,
        cost_type=cost_type,
        idempotency_key=idempotency_key,
        match_meta=match_meta,
        enforce_rate_limit=enforce_rate_limit,
        limiter=limiter,
        db_url=db_url,
    )
    if not res.get("allowed"):
        return res

    try:
        payload = unlock_fn()
        if payload is False or (isinstance(payload, dict) and payload.get("ok") is False):
            raise RuntimeError(
                payload.get("error") if isinstance(payload, dict) and payload.get("error") else "Unlock operation failed"
            )
        return {**res, "payload": payload, "refunded": False}
    except Exception as exc:
        refunded = False
        bal = res.get("remaining_tokens")
        if res.get("charged") and res.get("spend_ledger_id") is not None:
            ref = refund_prediction_token(
                email=email,
                spend_ledger_id=res["spend_ledger_id"],
                match_key=match_key,
                reason=f"Auto-refund: {str(exc)[:180]}",
                db_url=db_url,
            )
            refunded = bool(ref.get("refunded"))
            bal = ref.get("remaining_tokens", bal)
        return {
            "allowed": False,
            "charged": False,
            "already_unlocked": False,
            "unlimited": res.get("unlimited", False),
            "remaining_tokens": bal,
            "plan": res.get("plan", "free"),
            "refunded": refunded,
            "reason": f"Could not unlock analysis ({exc}). Your token was automatically refunded." if refunded else str(exc),
        }


def gate_picks_for_plan(
    picks: List[Dict],
    plan: str,
    daily_limit: Optional[int] = None,
) -> Dict:
    """Filter qualified picks and Top value picks according to the user's tier."""
    caps = get_tier_capabilities(plan)
    allow_val = bool(caps.get("allow_value_edges"))
    tier_cap = caps.get("daily_pick_limit")
    if tier_cap is None:
        effective_limit = None
    elif daily_limit is not None and str(plan or "").strip().lower() == "free":
        effective_limit = daily_limit
    else:
        effective_limit = tier_cap

    if allow_val and effective_limit is None:
        return {
            "visible_picks": list(picks),
            "hidden_count": 0,
            "value_locked": False,
            "plan": plan,
        }

    limited = []
    for p in picks:
        if effective_limit is not None and len(limited) >= int(effective_limit):
            break
        copied = dict(p)
        if not allow_val:
            copied["is_value_redacted"] = bool(copied.get("is_value"))
            copied["is_value"] = False
            copied["value_edge"] = None
            copied["bookmaker_prob"] = None
        limited.append(copied)

    hidden_count = max(0, len(picks) - len(limited))
    return {
        "visible_picks": limited,
        "hidden_count": hidden_count,
        "value_locked": not allow_val,
        "plan": plan,
    }


def create_checkout_session(
    user_email: str,
    target_tier: str = "pro",
    callback_url: Optional[str] = None,
    db_url: Optional[str] = None,
    secret_key: Optional[str] = None,
    plan_code: Optional[str] = None,
    http_post: Optional[Callable] = None,
) -> Dict:
    """Create a Paystack Hosted Checkout link in TEST MODE ONLY for Starter ($6), Pro ($15), or Vault ($25)."""
    if not BILLING_TEST_MODE:
        return {"ok": False, "error": "Checkout is locked until live compliance checks are completed."}

    tier = str(target_tier or "pro").strip().lower()
    if tier not in PAID_TIERS:
        return {"ok": False, "error": f"Unknown paid tier: {target_tier}"}
    tier_cfg = TIER_CONFIGS[tier]

    try:
        clean_email = validate_email(user_email)
        if clean_email == DEV_TEST_USER_EMAIL:
            return {
                "ok": False,
                "error": (
                    "Developer test user cannot create payment records. Use the Free / Premium "
                    "toggle buttons in TEST MODE, or sign in with a normal test account to test Paystack checkout."
                ),
            }
        settings = reload_settings()
        sk = assert_test_mode_key(secret_key or settings.get_paystack_secret_key())
        cb_url = validate_url_https(callback_url or settings.BILLING_CALLBACK_URL, allow_localhost=True)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}

    init_billing_db(db_url)
    session = get_billing_session(db_url)
    try:
        user = session.query(UserAccount).filter(UserAccount.email == clean_email).first()
        if not user or user.terms_accepted_at is None:
            return {
                "ok": False,
                "error": "Please accept the Terms of Service, Privacy Policy, and 18+ confirmation before subscribing.",
            }
    finally:
        session.close()

    reference = f"oddvault_test_{tier}_{secrets.token_hex(8)}"
    payload: Dict = {
        "email": clean_email,
        "amount": usd_to_ngn_kobo(tier_cfg["price_usd"]),
        "currency": PREMIUM_CURRENCY,
        "reference": reference,
        "callback_url": cb_url,
        "metadata": {
            "app": "OddVault",
            "test_mode": True,
            "target_tier": tier,
            "price_usd": tier_cfg["price_usd"],
            "cancel_action": cb_url,
        },
    }
    pcode = plan_code or settings.get_paystack_plan_code_for_tier(tier)
    if pcode and not pcode.startswith("PLN_your_"):
        payload["plan"] = pcode

    poster = http_post or requests.post
    try:
        resp = poster(
            f"{PAYSTACK_API_BASE}/transaction/initialize",
            headers={
                "Authorization": f"Bearer {sk}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=15,
        )
        resp.raise_for_status()
        body = resp.json()
        if not body.get("status"):
            return {
                "ok": False,
                "error": sanitize_secrets(str(body.get("message") or "Checkout initialization failed"), [sk, clean_email]),
            }
        data = body.get("data") or {}
        auth_url = validate_url_https(data.get("authorization_url", ""), allow_localhost=False)
        return {
            "ok": True,
            "authorization_url": auth_url,
            "reference": data.get("reference") or reference,
            "tier": tier,
            "error": None,
        }
    except Exception as exc:
        return {
            "ok": False,
            "error": sanitize_secrets(f"Paystack checkout unavailable: {exc}", [sk, clean_email]),
        }


def create_token_pack_checkout(
    user_email: str,
    pack_key: str = "pack_20",
    callback_url: Optional[str] = None,
    db_url: Optional[str] = None,
    secret_key: Optional[str] = None,
    http_post: Optional[Callable] = None,
) -> Dict:
    """Create a Paystack Hosted Checkout link in TEST MODE ONLY for a one-off extra Token Pack."""
    if not BILLING_TEST_MODE:
        return {"ok": False, "error": "Checkout is locked until live compliance checks are completed."}

    p_key = str(pack_key or "").strip().lower()
    pack = TOKEN_PACKS.get(p_key)
    if not pack:
        return {"ok": False, "error": f"Unknown token pack: {pack_key}"}

    try:
        clean_email = validate_email(user_email)
        if clean_email == DEV_TEST_USER_EMAIL:
            return {
                "ok": False,
                "error": (
                    "Developer test user cannot create Paystack payment records. "
                    "Sign in with a normal test account to test Token Pack checkout."
                ),
            }
        settings = reload_settings()
        sk = assert_test_mode_key(secret_key or settings.get_paystack_secret_key())
        cb_url = validate_url_https(callback_url or settings.BILLING_CALLBACK_URL, allow_localhost=True)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}

    init_billing_db(db_url)
    session = get_billing_session(db_url)
    try:
        user = session.query(UserAccount).filter(UserAccount.email == clean_email).first()
        if not user or user.terms_accepted_at is None:
            return {
                "ok": False,
                "error": "Please accept the Terms of Service, Privacy Policy, and 18+ confirmation first.",
            }
    finally:
        session.close()

    reference = f"oddvault_pack_{p_key}_{secrets.token_hex(8)}"
    payload: Dict = {
        "email": clean_email,
        "amount": usd_to_ngn_kobo(pack["price_usd"]),
        "currency": PREMIUM_CURRENCY,
        "reference": reference,
        "callback_url": cb_url,
        "metadata": {
            "app": "OddVault",
            "test_mode": True,
            "purchase_type": "token_pack",
            "pack_key": p_key,
            "price_usd": pack["price_usd"],
            "cancel_action": cb_url,
        },
    }

    poster = http_post or requests.post
    try:
        resp = poster(
            f"{PAYSTACK_API_BASE}/transaction/initialize",
            headers={
                "Authorization": f"Bearer {sk}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=15,
        )
        resp.raise_for_status()
        body = resp.json()
        if not body.get("status"):
            return {
                "ok": False,
                "error": sanitize_secrets(str(body.get("message") or "Checkout initialization failed"), [sk, clean_email]),
            }
        data = body.get("data") or {}
        auth_url = validate_url_https(data.get("authorization_url", ""), allow_localhost=False)
        return {
            "ok": True,
            "authorization_url": auth_url,
            "reference": data.get("reference") or reference,
            "pack_key": p_key,
            "tokens": int(pack["tokens"]),
            "error": None,
        }
    except Exception as exc:
        return {
            "ok": False,
            "error": sanitize_secrets(f"Paystack token pack checkout unavailable: {exc}", [sk, clean_email]),
        }


def _resolve_webhook_target_tier(data: Dict, settings) -> str:
    """Resolve Starter/Pro/Vault tier from webhook metadata or plan code; defaults to 'premium' for legacy payloads."""
    meta = data.get("metadata") or {}
    if isinstance(meta, dict):
        t = str(meta.get("target_tier") or "").strip().lower()
        if t in PAID_TIERS:
            return t
    plan_obj = data.get("plan")
    pcode = plan_obj.get("plan_code") if isinstance(plan_obj, dict) else (plan_obj if isinstance(plan_obj, str) else None)
    if pcode:
        for candidate in PAID_TIERS:
            cfg_code = settings.get_paystack_plan_code_for_tier(candidate)
            if cfg_code and cfg_code == pcode:
                return candidate
    return "premium"


def process_paystack_webhook(
    raw_body: bytes,
    signature_header: Optional[str],
    db_url: Optional[str] = None,
    secret_key: Optional[str] = None,
    now: Optional[datetime] = None,
) -> Dict:
    """Verify HMAC-SHA512 signature, deduplicate events, and apply subscription state transitions."""
    settings = reload_settings()
    try:
        sk = assert_test_mode_key(secret_key or settings.get_paystack_webhook_secret())
    except ValueError as exc:
        return {"ok": False, "status_code": 500, "error": str(exc)}

    if not verify_paystack_signature(raw_body, signature_header, sk):
        return {"ok": False, "status_code": 401, "error": "Invalid webhook signature."}

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except Exception:
        return {"ok": False, "status_code": 400, "error": "Malformed JSON payload."}

    event_type = str(payload.get("event") or "").strip()
    data = payload.get("data") or {}
    if not event_type or not isinstance(data, dict):
        return {"ok": False, "status_code": 400, "error": "Missing event details."}

    if BILLING_TEST_MODE and str(data.get("domain") or "test").lower() == "live":
        return {"ok": False, "status_code": 403, "error": "Rejected live event while test mode is active."}

    # Idempotency key avoids double upgrades / double modifications when Paystack retries
    unique_obj = data.get("id") or data.get("reference") or data.get("subscription_code") or hashlib.sha256(raw_body).hexdigest()[:24]
    event_key = f"{event_type}:{unique_obj}"

    init_billing_db(db_url)
    session = get_billing_session(db_url)
    now = now or utcnow_naive()
    try:
        _begin_immediate(session)
        existing = session.query(WebhookEventLog).filter(WebhookEventLog.event_key == event_key).first()
        if existing:
            return {"ok": True, "status_code": 200, "duplicate": True, "action": "ignored"}

        customer = data.get("customer") or {}
        raw_email = customer.get("email") or data.get("email")
        user = None
        if raw_email:
            clean_email = validate_email(raw_email)
            if clean_email == DEV_TEST_USER_EMAIL:
                return {
                    "ok": False,
                    "status_code": 403,
                    "error": "Developer test user cannot accept Paystack webhooks or payment records.",
                }
            user = session.query(UserAccount).filter(UserAccount.email == clean_email).first()
            if not user and event_type in ("charge.success", "subscription.create"):
                user = UserAccount(
                    email=clean_email,
                    display_name=clean_email.split("@", 1)[0].replace(".", " ").title()[:80],
                    auth_provider="google",
                    plan="free",
                    status="free",
                    token_balance=FREE_MONTHLY_TOKENS,
                    tokens_used_total=0,
                    token_refill_at=now + timedelta(days=TOKEN_REFILL_INTERVAL_DAYS),
                    unlocked_matches_json="[]",
                    terms_accepted_at=now,
                )
                session.add(user)
                session.flush()
                _append_ledger_entry(
                    session,
                    user,
                    entry_type="grant_starter",
                    amount=FREE_MONTHLY_TOKENS,
                    reason="Free starter allowance",
                    idempotency_key=f"starter:{clean_email}",
                    now=now,
                )
        elif data.get("subscription_code"):
            user = (
                session.query(UserAccount)
                .filter(UserAccount.paystack_subscription_code == str(data["subscription_code"]))
                .first()
            )

        action = "no_op"
        if user is not None:
            if customer.get("customer_code"):
                user.paystack_customer_code = str(customer["customer_code"])
            if data.get("subscription_code"):
                user.paystack_subscription_code = str(data["subscription_code"])
            if data.get("email_token"):
                user.paystack_email_token = str(data["email_token"])
            if data.get("reference"):
                user.last_tx_reference = str(data["reference"])

            meta = data.get("metadata") or {}
            purchase_type = str(meta.get("purchase_type") or "").strip().lower() if isinstance(meta, dict) else ""

            if event_type == "charge.success" and purchase_type == "token_pack":
                p_key = str(meta.get("pack_key") or "").strip().lower()
                pack = TOKEN_PACKS.get(p_key)
                if not pack:
                    session.rollback()
                    return {"ok": False, "status_code": 400, "error": f"Unknown token pack: {p_key}"}
                pack_tokens = int(pack["tokens"])
                _append_ledger_entry(
                    session,
                    user,
                    entry_type="pack_purchase",
                    amount=pack_tokens,
                    reason=f"Purchased {pack['name']} (Paystack Test Mode)",
                    idempotency_key=f"webhook:{event_key}",
                    now=now,
                )
                action = f"credited_pack_{p_key}"
            elif event_type in ("charge.success", "subscription.create"):
                target_tier = _resolve_webhook_target_tier(data, settings)
                tier_cfg = get_tier_capabilities(target_tier)
                user.plan = target_tier
                user.status = "active"
                user.current_period_start = now
                user.current_period_end = now + timedelta(days=BILLING_PERIOD_DAYS)
                user.token_refill_at = now + timedelta(days=TOKEN_REFILL_INTERVAL_DAYS)
                user.grace_until = None
                if tier_cfg.get("unlimited"):
                    _append_ledger_entry(
                        session,
                        user,
                        entry_type="plan_upgrade",
                        amount=0,
                        reason=f"Activated {tier_cfg['name']} plan (Unlimited)",
                        idempotency_key=f"webhook:{event_key}",
                        now=now,
                    )
                    user.token_balance = 999999
                else:
                    target_tokens = int(tier_cfg.get("tokens") or FREE_STARTER_TOKENS)
                    cur_bal = get_ledger_balance(session, user.email)
                    pack_credits = int(
                        session.query(func.coalesce(func.sum(TokenLedger.amount), 0))
                        .filter(TokenLedger.user_email == user.email, TokenLedger.entry_type == "pack_purchase")
                        .scalar()
                        or 0
                    )
                    est_plan_bal = max(0, cur_bal - max(0, pack_credits))
                    delta = target_tokens - est_plan_bal
                    _append_ledger_entry(
                        session,
                        user,
                        entry_type="plan_upgrade",
                        amount=delta,
                        reason=f"Activated {tier_cfg['name']} monthly allowance ({target_tokens} tokens)",
                        idempotency_key=f"webhook:{event_key}",
                        now=now,
                    )
                action = "upgraded_premium" if target_tier == "premium" else f"upgraded_{target_tier}"
            elif event_type == "invoice.payment_failed":
                if user.plan in PAID_AND_LEGACY_TIERS:
                    user.status = "past_due"
                    user.grace_until = now + timedelta(days=GRACE_PERIOD_DAYS)
                    action = "grace_period_started"
            elif event_type in ("subscription.disable", "subscription.not_renew"):
                user.status = "cancelled"
                if user.current_period_end is None or now >= user.current_period_end:
                    user.plan = "free"
                    user.grace_until = None
                    cur_bal = get_ledger_balance(session, user.email)
                    if cur_bal > 0:
                        _append_ledger_entry(
                            session,
                            user,
                            entry_type="plan_expiry",
                            amount=-cur_bal,
                            reason="Subscription ended — reverted to Free plan",
                            idempotency_key=f"webhook:{event_key}",
                            now=now,
                        )
                    action = "downgraded_free"
                else:
                    action = "cancelled_until_period_end"

        session.add(WebhookEventLog(event_key=event_key, event_type=event_type, status="processed", processed_at=now))
        session.commit()
        return {"ok": True, "status_code": 200, "duplicate": False, "action": action, "event_type": event_type}
    except ValueError as exc:
        session.rollback()
        return {"ok": False, "status_code": 400, "error": str(exc)}
    except Exception as exc:
        session.rollback()
        return {
            "ok": False,
            "status_code": 500,
            "error": sanitize_secrets(f"Webhook processing error: {exc}", [sk]),
        }
    finally:
        session.close()


def cancel_user_subscription(
    email: str,
    immediate: bool = True,
    db_url: Optional[str] = None,
    secret_key: Optional[str] = None,
    http_post: Optional[Callable] = None,
    now: Optional[datetime] = None,
) -> Dict:
    """Cancel a user's Premium subscription (calls Paystack disable in test mode when tokens exist)."""
    clean_email = validate_email(email)
    init_billing_db(db_url)
    session = get_billing_session(db_url)
    now = now or utcnow_naive()
    try:
        _begin_immediate(session)
        user = session.query(UserAccount).filter(UserAccount.email == clean_email).first()
        if not user:
            return {"ok": False, "error": "Account not found."}

        if user.paystack_subscription_code and user.paystack_email_token and (secret_key or reload_settings().get_paystack_secret_key()):
            sk = assert_test_mode_key(secret_key or reload_settings().get_paystack_secret_key())
            poster = http_post or requests.post
            try:
                poster(
                    f"{PAYSTACK_API_BASE}/subscription/disable",
                    headers={"Authorization": f"Bearer {sk}", "Content-Type": "application/json"},
                    json={"code": user.paystack_subscription_code, "token": user.paystack_email_token},
                    timeout=15,
                )
            except Exception:
                pass

        user.status = "cancelled"
        if immediate or user.current_period_end is None or now >= user.current_period_end:
            user.plan = "free"
            user.current_period_end = now
            user.grace_until = None
            cur_bal = get_ledger_balance(session, clean_email)
            if cur_bal > 0:
                _append_ledger_entry(
                    session,
                    user,
                    entry_type="plan_expiry",
                    amount=-cur_bal,
                    reason="Subscription cancelled — reverted to Free plan",
                    idempotency_key=f"cancel:{clean_email}:{now.strftime('%Y%m%d%H%M%S')}",
                    now=now,
                )
        session.commit()
        session.refresh(user)
        eff = get_effective_plan(user, now=now)
        return {
            "ok": True,
            "plan": eff,
            "status": user.status,
            "message": "Subscription cancelled. Account reverted to Free plan." if eff == "free" else "Auto-renewal cancelled; access stays active until end of billing period.",
        }
    finally:
        session.close()


def get_user_dashboard_data(
    email: str,
    db_url: Optional[str] = None,
    now: Optional[datetime] = None,
) -> Optional[Dict]:
    """Return profile, effective plan, token balance, monthly refill date, ledger history, and unlocked picks."""
    clean_email = validate_email(email)
    now = now or utcnow_naive()
    user = sync_user_expiry(clean_email, db_url=db_url, now=now)
    if not user:
        return None

    session = get_billing_session(db_url)
    try:
        ledger_rows = (
            session.query(TokenLedger)
            .filter(TokenLedger.user_email == clean_email)
            .order_by(TokenLedger.id.desc())
            .limit(100)
            .all()
        )
        unlocked_rows = (
            session.query(UnlockedPick)
            .filter(UnlockedPick.user_email == clean_email)
            .order_by(UnlockedPick.unlocked_at.desc(), UnlockedPick.id.desc())
            .limit(100)
            .all()
        )
        eff = get_effective_plan(user, now=now)
        caps = get_tier_capabilities(eff)
        is_unlimited = bool(caps.get("unlimited"))
        bal = get_ledger_balance(session, clean_email)

        history = [
            {
                "id": r.id,
                "date": r.created_at.strftime("%Y-%m-%d %H:%M") if r.created_at else "",
                "day": r.created_at.strftime("%Y-%m-%d") if r.created_at else "",
                "entry_type": r.entry_type,
                "reason": r.reason,
                "amount": int(r.amount),
                "balance_after": int(r.balance_after),
                "match_key": r.match_key,
            }
            for r in ledger_rows
        ]

        # Build chronological daily chart series (Granted vs Spent)
        daily_map: Dict[str, Dict] = {}
        for item in reversed(history):
            d = item["day"] or "Unknown"
            slot = daily_map.setdefault(d, {"Date": d, "Granted": 0, "Spent": 0})
            if item["amount"] > 0:
                slot["Granted"] += item["amount"]
            elif item["amount"] < 0 and item["entry_type"] == "spend":
                slot["Spent"] += abs(item["amount"])
        usage_chart = list(daily_map.values())

        picks = [
            {
                "id": p.id,
                "match_key": p.match_key,
                "sport": p.sport,
                "league": p.league,
                "match_label": p.match_label,
                "bet_type": p.bet_type,
                "pick_label": p.pick_label,
                "match_date": p.match_date,
                "tokens_spent": int(p.tokens_spent or 0),
                "unlocked_at": p.unlocked_at.strftime("%Y-%m-%d %H:%M") if p.unlocked_at else "",
            }
            for p in unlocked_rows
        ]

        return {
            "profile": {
                "email": user.email,
                "display_name": user.display_name or user.email.split("@", 1)[0].replace(".", " ").title(),
                "auth_provider": user.auth_provider,
                "member_since": user.created_at.strftime("%b %d, %Y") if user.created_at else "Today",
            },
            "plan": eff,
            "plan_name": caps["name"],
            "status": user.status,
            "unlimited": is_unlimited,
            "token_balance": None if is_unlimited else bal,
            "tokens_used_total": int(user.tokens_used_total or 0),
            "low_tokens": (not is_unlimited) and (0 < bal <= LOW_TOKEN_WARNING_THRESHOLD),
            "out_of_tokens": (not is_unlimited) and (bal <= 0),
            "next_refill_at": user.token_refill_at,
            "next_refill_label": user.token_refill_at.strftime("%b %d, %Y") if user.token_refill_at else "Monthly",
            "period_end": user.current_period_end,
            "period_end_label": user.current_period_end.strftime("%b %d, %Y") if user.current_period_end else None,
            "grace_until_label": user.grace_until.strftime("%b %d, %Y") if user.grace_until else None,
            "ledger_history": history,
            "usage_chart": usage_chart,
            "unlocked_picks": picks,
        }
    finally:
        session.close()

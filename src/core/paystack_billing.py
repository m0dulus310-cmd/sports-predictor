"""Paystack Test-Mode billing, webhook verification, subscription lifecycle, and plan gating.

Strictly operates in TEST MODE ONLY while BILLING_TEST_MODE is True.
Card details are never handled by OddVault — Paystack's hosted checkout handles all cards.
Never trust browser redirect parameters to upgrade an account; only verified Paystack webhooks do.
"""

from datetime import datetime, timedelta
import hashlib
import hmac
import json
import secrets
from typing import Callable, Dict, List, Optional

import requests

from src.core.billing_config import (
    BILLING_PERIOD_DAYS,
    BILLING_TEST_MODE,
    FREE_DAILY_PICK_LIMIT,
    FREE_STARTER_TOKENS,
    GRACE_PERIOD_DAYS,
    PAID_TIERS,
    PREMIUM_CURRENCY,
    TIER_CONFIGS,
    usd_to_ngn_kobo,
)
from src.core.daily_log import sanitize_secrets
from src.core.security import assert_test_mode_key, validate_email, validate_url_https
from src.core.settings import reload_settings
from src.db.billing_models import (
    UserAccount,
    WebhookEventLog,
    get_billing_session,
    init_billing_db,
    utcnow_naive,
)

PAYSTACK_API_BASE = "https://api.paystack.co"
DEV_TEST_USER_EMAIL = "dev-test-user@localhost.local"
DEV_TEST_AUTH_PROVIDER = "dev_test_local"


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
                auth_provider=DEV_TEST_AUTH_PROVIDER,
                plan="free",
                status="free",
                token_balance=FREE_STARTER_TOKENS,
                tokens_used_total=0,
                unlocked_matches_json="[]",
                terms_accepted_at=now,
            )
            session.add(user)
            session.commit()
            session.refresh(user)
        elif user.auth_provider != DEV_TEST_AUTH_PROVIDER:
            user.auth_provider = DEV_TEST_AUTH_PROVIDER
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
        user = session.query(UserAccount).filter(UserAccount.email == DEV_TEST_USER_EMAIL).first()
        now = utcnow_naive()
        if not user:
            user = UserAccount(
                email=DEV_TEST_USER_EMAIL,
                auth_provider=DEV_TEST_AUTH_PROVIDER,
                unlocked_matches_json="[]",
                tokens_used_total=0,
                terms_accepted_at=now,
            )
            session.add(user)
        user.auth_provider = DEV_TEST_AUTH_PROVIDER
        if target == "premium":
            user.plan = "vault"
            user.status = "active"
            user.current_period_start = now
            user.current_period_end = now + timedelta(days=BILLING_PERIOD_DAYS)
            user.grace_until = None
        else:
            user.plan = "free"
            user.status = "free"
            user.token_balance = FREE_STARTER_TOKENS
            user.current_period_end = None
            user.grace_until = None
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
    db_url: Optional[str] = None,
) -> UserAccount:
    """Fetch existing user by email or create a minimal account record with 5 free starter tokens."""
    clean_email = validate_email(email)
    init_billing_db(db_url)
    session = get_billing_session(db_url)
    try:
        user = session.query(UserAccount).filter(UserAccount.email == clean_email).first()
        now = utcnow_naive()
        if not user:
            user = UserAccount(
                email=clean_email,
                auth_provider=auth_provider,
                plan="free",
                status="free",
                token_balance=FREE_STARTER_TOKENS,
                tokens_used_total=0,
                unlocked_matches_json="[]",
                terms_accepted_at=now if accept_terms else None,
            )
            session.add(user)
            session.commit()
            session.refresh(user)
        elif accept_terms and user.terms_accepted_at is None:
            user.terms_accepted_at = now
            session.commit()
            session.refresh(user)
        session.expunge(user)
        return user
    finally:
        session.close()


def accept_user_terms(email: str, db_url: Optional[str] = None) -> UserAccount:
    return get_or_create_user(email=email, accept_terms=True, db_url=db_url)


def delete_user_account(email: str, db_url: Optional[str] = None) -> bool:
    """Delete a user's personal account data cleanly (Nigeria NDPA right to erasure)."""
    clean_email = validate_email(email)
    init_billing_db(db_url)
    session = get_billing_session(db_url)
    try:
        user = session.query(UserAccount).filter(UserAccount.email == clean_email).first()
        if not user:
            return False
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
    """Downgrade an expired or grace-lapsed paid user to 'free' in the database."""
    clean_email = validate_email(email)
    init_billing_db(db_url)
    session = get_billing_session(db_url)
    try:
        user = session.query(UserAccount).filter(UserAccount.email == clean_email).first()
        if not user:
            return None
        eff = get_effective_plan(user, now=now)
        if user.plan in PAID_AND_LEGACY_TIERS and eff == "free":
            user.plan = "free"
            user.token_balance = min(int(user.token_balance or 0), 0)
            if user.status in ("active", "past_due"):
                user.status = "free"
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
    db_url: Optional[str] = None,
    now: Optional[datetime] = None,
) -> Dict:
    """Spend 1 prediction token the first time a user unlocks a valid match prediction.

    - Never double-charges if the user already unlocked `match_key`.
    - Never charges Vault / Unlimited accounts.
    - Returns allowed=False cleanly when token_balance <= 0.
    """
    clean_email = validate_email(email)
    init_billing_db(db_url)
    session = get_billing_session(db_url)
    now = now or utcnow_naive()
    try:
        user = session.query(UserAccount).filter(UserAccount.email == clean_email).first()
        if not user:
            return {
                "allowed": False,
                "charged": False,
                "already_unlocked": False,
                "unlimited": False,
                "remaining_tokens": 0,
                "plan": "free",
                "reason": "Please sign in first to get 5 free prediction tokens.",
            }

        eff = get_effective_plan(user, now=now)
        if user.plan in PAID_AND_LEGACY_TIERS and eff == "free":
            user.plan = "free"
            user.token_balance = 0
            if user.status in ("active", "past_due"):
                user.status = "free"

        caps = get_tier_capabilities(eff)
        is_unlimited = bool(caps.get("unlimited"))
        unlocked = _parse_unlocked_keys(user.unlocked_matches_json)

        if match_key in unlocked:
            session.commit()
            return {
                "allowed": True,
                "charged": False,
                "already_unlocked": True,
                "unlimited": is_unlimited,
                "remaining_tokens": None if is_unlimited else int(user.token_balance or 0),
                "plan": eff,
                "reason": None,
            }

        if is_unlimited:
            unlocked.append(match_key)
            user.unlocked_matches_json = json.dumps(unlocked[-250:])
            session.commit()
            return {
                "allowed": True,
                "charged": False,
                "already_unlocked": False,
                "unlimited": True,
                "remaining_tokens": None,
                "plan": eff,
                "reason": None,
            }

        bal = int(user.token_balance or 0)
        if bal <= 0:
            session.commit()
            return {
                "allowed": False,
                "charged": False,
                "already_unlocked": False,
                "unlimited": False,
                "remaining_tokens": 0,
                "plan": eff,
                "reason": (
                    "You have used all tokens on your current plan. "
                    "Upgrade to Starter ($6 · 40 tokens), Pro ($15 · 120 tokens + Top value), "
                    "or Vault ($25 · Unlimited) on the Account page (Test Mode)."
                ),
            }

        user.token_balance = bal - 1
        user.tokens_used_total = int(user.tokens_used_total or 0) + 1
        unlocked.append(match_key)
        user.unlocked_matches_json = json.dumps(unlocked[-250:])
        session.commit()
        return {
            "allowed": True,
            "charged": True,
            "already_unlocked": False,
            "unlimited": False,
            "remaining_tokens": int(user.token_balance),
            "plan": eff,
            "reason": None,
        }
    finally:
        session.close()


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
                    auth_provider="google",
                    plan="free",
                    status="free",
                    token_balance=FREE_STARTER_TOKENS,
                    tokens_used_total=0,
                    unlocked_matches_json="[]",
                    terms_accepted_at=now,
                )
                session.add(user)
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

            if event_type in ("charge.success", "subscription.create"):
                target_tier = _resolve_webhook_target_tier(data, settings)
                tier_cfg = get_tier_capabilities(target_tier)
                user.plan = target_tier
                user.status = "active"
                if tier_cfg.get("unlimited"):
                    user.token_balance = 999999
                else:
                    user.token_balance = int(tier_cfg.get("tokens") or FREE_STARTER_TOKENS)
                user.current_period_start = now
                user.current_period_end = now + timedelta(days=BILLING_PERIOD_DAYS)
                user.grace_until = None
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
                    user.token_balance = 0
                    user.grace_until = None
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
                # Even if remote sandbox disable call fails, honor user cancellation locally
                pass

        user.status = "cancelled"
        if immediate or user.current_period_end is None or now >= user.current_period_end:
            user.plan = "free"
            user.token_balance = 0
            user.current_period_end = now
            user.grace_until = None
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

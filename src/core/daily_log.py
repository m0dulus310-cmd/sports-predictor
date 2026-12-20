"""Daily refresh logging, last-run status tracking, and secret redaction."""

import json
import os
import re
import sys
from datetime import datetime
from typing import Dict, Iterable, Optional

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from src.core.json_safe import to_json_safe
DEFAULT_LOG_FILE = os.path.join(PROJECT_ROOT, "logs", "daily_refresh.log")
DEFAULT_STATUS_FILE = os.path.join(PROJECT_ROOT, "results", "last_daily_run.json")

_PLACEHOLDER_KEYS = {
    "your_pitchapi_key_here",
    "your_basketball_api_key_here",
    "your_nfl_api_key_here",
    "your_odds_api_key_here",
    "your_telegram_bot_token_here",
    "your_telegram_chat_id_here",
    "sk_test_your_paystack_secret_key_here",
    "pk_test_your_paystack_public_key_here",
    "PLN_your_test_plan_code_here",
    "your_paystack_webhook_secret_here",
    "change_me_to_a_strong_admin_password",
}
_KEY_ENV_NAMES = (
    "FOOTBALL_API_KEY",
    "BASKETBALL_API_KEY",
    "AMERICAN_FOOTBALL_API_KEY",
    "ODDS_API_KEY",
    "TELEGRAM_BOT_TOKEN",
    "TELEGRAM_CHAT_ID",
    "PAYSTACK_SECRET_KEY",
    "PAYSTACK_PUBLIC_KEY",
    "PAYSTACK_WEBHOOK_SECRET",
    "ADMIN_PASSWORD",
    "BILLING_DATABASE_URL",
)


def _collect_known_secrets(extra_secrets: Optional[Iterable[str]] = None) -> list:
    secrets = set()
    for name in _KEY_ENV_NAMES:
        val = os.environ.get(name)
        if val and val not in _PLACEHOLDER_KEYS and len(val.strip()) >= 6:
            secrets.add(val.strip())

    try:
        from src.core.settings import get_settings

        settings = get_settings()
        for name in _KEY_ENV_NAMES:
            val = getattr(settings, name, None)
            if val and str(val).strip() not in _PLACEHOLDER_KEYS and len(str(val).strip()) >= 6:
                secrets.add(str(val).strip())
    except Exception:
        pass

    if extra_secrets:
        for s in extra_secrets:
            if s and len(str(s).strip()) >= 4:
                secrets.add(str(s).strip())

    return sorted(secrets, key=len, reverse=True)


def sanitize_secrets(text: Optional[str], extra_secrets: Optional[Iterable[str]] = None) -> str:
    """Replace any API keys or key-like header/query values with [REDACTED_API_KEY]."""
    if not text:
        return ""
    cleaned = str(text)
    for secret in _collect_known_secrets(extra_secrets):
        cleaned = cleaned.replace(secret, "[REDACTED_API_KEY]")

    cleaned = re.sub(
        r"bot\d{5,}:[A-Za-z0-9_\-]{10,}",
        "bot[REDACTED_TELEGRAM_TOKEN]",
        cleaned,
    )
    cleaned = re.sub(
        r"(sk|pk)_(test|live)_[A-Za-z0-9]{10,}",
        r"\1_\2_[REDACTED_PAYSTACK_KEY]",
        cleaned,
    )
    cleaned = re.sub(
        r"whsec_[A-Za-z0-9_\-]{8,}",
        "whsec_[REDACTED_WEBHOOK_SECRET]",
        cleaned,
    )
    cleaned = re.sub(
        r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}",
        "[REDACTED_EMAIL]",
        cleaned,
    )
    cleaned = re.sub(
        r"(?i)(x-apisports-key|api[_-]?key|apikey|token|password|secret)\s*[:=]\s*['\"]?([A-Za-z0-9_\-\.]{6,})['\"]?",
        r"\1=[REDACTED_API_KEY]",
        cleaned,
    )
    return cleaned


def append_daily_log(
    record: Dict,
    log_path: Optional[str] = None,
    extra_secrets: Optional[Iterable[str]] = None,
) -> str:
    """Append a human-readable summary of one daily run to logs/daily_refresh.log."""
    log_path = log_path or DEFAULT_LOG_FILE
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    ts = record.get("timestamp") or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    status = record.get("status", "unknown").upper()
    err = sanitize_secrets(record.get("error") or "", extra_secrets) or "None"

    lines = [
        f"[{ts}] STATUS={status}",
        (
            f"  requests_used={record.get('requests_used', 0)} "
            f"(today={record.get('requests_today', 0)}/{record.get('daily_limit', 90)}, "
            f"limit_reached={bool(record.get('limit_reached', False))})"
        ),
        (
            f"  matches_added={record.get('matches_added', 0)}, "
            f"scores_updated={record.get('scores_updated', 0)}, "
            f"odds_updated={record.get('odds_updated', 0)}"
        ),
        (
            f"  picks_checked={record.get('picks_checked', 0)}, "
            f"picks_saved={record.get('picks_saved', 0)}, "
            f"snapshot_mb={record.get('snapshot_mb', 'N/A')}, "
            f"pushed={bool(record.get('pushed', False))}"
        ),
    ]
    if record.get("ucl_progress"):
        lines.append(f"  ucl_progress={record['ucl_progress']}")
    if record.get("telegram_status"):
        tg_line = f"  telegram={record['telegram_status']}"
        if record.get("telegram_error"):
            tg_line += f" ({sanitize_secrets(record['telegram_error'], extra_secrets)})"
        lines.append(tg_line)
    lines.extend([
        f"  error={err}",
        "-" * 60,
    ])
    entry = "\n".join(lines) + "\n"
    with open(log_path, "a", encoding="utf-8") as f:
        f.write(entry)
    return log_path


def write_last_run_status(
    record: Dict,
    status_path: Optional[str] = None,
    extra_secrets: Optional[Iterable[str]] = None,
) -> str:
    """Save the latest daily run status to results/last_daily_run.json (secrets scrubbed)."""
    status_path = status_path or DEFAULT_STATUS_FILE
    os.makedirs(os.path.dirname(status_path), exist_ok=True)
    safe_record = dict(record)
    if safe_record.get("error"):
        safe_record["error"] = sanitize_secrets(safe_record["error"], extra_secrets)
    if safe_record.get("message"):
        safe_record["message"] = sanitize_secrets(safe_record["message"], extra_secrets)

    with open(status_path, "w", encoding="utf-8") as f:
        json.dump(to_json_safe(safe_record), f, indent=2)
    return status_path


def load_last_run_status(status_path: Optional[str] = None) -> Optional[Dict]:
    """Load the latest daily run status dict, or None if no run recorded yet."""
    status_path = status_path or DEFAULT_STATUS_FILE
    if not os.path.exists(status_path):
        return None
    try:
        with open(status_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def check_fixtures_stale_alert(
    status_path: Optional[str] = None,
    max_age_hours: float = 24.0,
    now_dt: Optional[datetime] = None,
) -> Dict:
    """Return stale-fixture status when daily refresh hasn't succeeded within max_age_hours."""
    ref_now = now_dt or datetime.now()
    last_run = load_last_run_status(status_path=status_path)
    if not last_run or not last_run.get("timestamp"):
        return {
            "is_stale": True,
            "age_hours": None,
            "last_timestamp": None,
            "message": "Alert: No daily fixture refresh has been recorded yet (> 24h stale).",
        }
    ts_str = str(last_run["timestamp"]).strip()
    try:
        last_dt = datetime.strptime(ts_str[:19], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        try:
            last_dt = datetime.fromisoformat(ts_str.replace("Z", "+00:00")).replace(tzinfo=None)
        except ValueError:
            return {
                "is_stale": True,
                "age_hours": None,
                "last_timestamp": ts_str,
                "message": f"Alert: Could not parse last refresh timestamp ({ts_str}).",
            }
    age_hours = max(0.0, (ref_now - last_dt).total_seconds() / 3600.0)
    is_stale = age_hours > float(max_age_hours)
    msg = (
        f"Alert: Fixtures are stale ({age_hours:.1f}h since last refresh at {ts_str}; limit {max_age_hours:.0f}h)."
        if is_stale
        else f"Freshness OK ({age_hours:.1f}h since last refresh at {ts_str})."
    )
    return {
        "is_stale": is_stale,
        "age_hours": round(age_hours, 2),
        "last_timestamp": ts_str,
        "message": msg,
    }

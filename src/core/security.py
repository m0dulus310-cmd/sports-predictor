"""Security helpers: input validation, HTTPS enforcement, test-mode key guard, and rate limiting."""

import hmac
import json
import os
import re
import time
from typing import Dict, List, Optional
from urllib.parse import urlparse

from src.core.billing_config import (
    BILLING_TEST_MODE,
    LOGIN_MAX_ATTEMPTS,
    LOGIN_WINDOW_SECONDS,
)
from src.core.settings import reload_settings

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFAULT_RATE_LIMIT_FILE = os.path.join(PROJECT_ROOT, "data", "rate_limits.json")

_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9.\-]{1,253}\.[A-Za-z]{2,24}$")


def validate_email(raw_email: str) -> str:
    """Validate and normalize an email address; reject whitespace or header injection."""
    if not raw_email or not isinstance(raw_email, str):
        raise ValueError("Email address is required.")
    cleaned = raw_email.strip().lower()
    if any(ch in cleaned for ch in ("\r", "\n", "\x00", " ")):
        raise ValueError("Invalid characters in email address.")
    if not _EMAIL_RE.match(cleaned):
        raise ValueError("Please enter a valid email address.")
    return cleaned


def validate_url_https(url: str, allow_localhost: bool = True) -> str:
    """Require HTTPS for external URLs; permit http://localhost only during local testing."""
    if not url or not isinstance(url, str):
        raise ValueError("URL is required.")
    cleaned = url.strip()
    parsed = urlparse(cleaned)
    host = (parsed.hostname or "").lower()
    is_local = host in ("localhost", "127.0.0.1")
    if parsed.scheme == "https" and host:
        return cleaned
    if allow_localhost and parsed.scheme == "http" and is_local:
        return cleaned
    raise ValueError("URL must use HTTPS (only localhost may use HTTP during local testing).")


def assert_test_mode_key(secret_key: Optional[str]) -> str:
    """Block accidental use of live Paystack keys while BILLING_TEST_MODE is True."""
    if not secret_key or not isinstance(secret_key, str):
        raise ValueError("Paystack test secret key is not configured.")
    key = secret_key.strip()
    if BILLING_TEST_MODE:
        if key.startswith("sk_live_") or key.startswith("pk_live_"):
            raise ValueError("Blocked live Paystack key while BILLING_TEST_MODE is active. Use sk_test_... only.")
        if not key.startswith("sk_test_"):
            raise ValueError("Invalid Paystack test key format (expected sk_test_...).")
    return key


class RateLimiter:
    """Sliding-window rate limiter persisted to JSON (or pure memory when state_file is None)."""

    def __init__(
        self,
        max_attempts: int = LOGIN_MAX_ATTEMPTS,
        window_seconds: int = LOGIN_WINDOW_SECONDS,
        state_file: Optional[str] = DEFAULT_RATE_LIMIT_FILE,
    ):
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self.state_file = state_file
        self._mem: Dict[str, List[float]] = {}

    def _load(self) -> Dict[str, List[float]]:
        if not self.state_file:
            return self._mem
        if os.path.exists(self.state_file):
            try:
                with open(self.state_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    return data
            except Exception:
                pass
        return {}

    def _save(self, data: Dict[str, List[float]]) -> None:
        if not self.state_file:
            self._mem = data
            return
        os.makedirs(os.path.dirname(self.state_file), exist_ok=True)
        with open(self.state_file, "w", encoding="utf-8") as f:
            json.dump(data, f)

    def _prune(self, stamps: List[float], now_ts: float) -> List[float]:
        cutoff = now_ts - self.window_seconds
        return [float(t) for t in stamps if float(t) >= cutoff]

    def is_limited(self, key: str, now_ts: Optional[float] = None) -> bool:
        now_ts = time.time() if now_ts is None else now_ts
        data = self._load()
        recent = self._prune(data.get(key, []), now_ts)
        return len(recent) >= self.max_attempts

    def check_and_record(self, key: str, now_ts: Optional[float] = None) -> bool:
        """Return True and record attempt if allowed; return False if rate-limited."""
        now_ts = time.time() if now_ts is None else now_ts
        data = self._load()
        recent = self._prune(data.get(key, []), now_ts)
        if len(recent) >= self.max_attempts:
            data[key] = recent
            self._save(data)
            return False
        recent.append(now_ts)
        data[key] = recent
        self._save(data)
        return True

    def remaining_seconds(self, key: str, now_ts: Optional[float] = None) -> int:
        now_ts = time.time() if now_ts is None else now_ts
        data = self._load()
        recent = self._prune(data.get(key, []), now_ts)
        if len(recent) < self.max_attempts:
            return 0
        oldest = min(recent)
        return max(1, int((oldest + self.window_seconds) - now_ts))

    def reset(self, key: str) -> None:
        data = self._load()
        if key in data:
            del data[key]
            self._save(data)


def verify_admin_password(
    candidate: str,
    actor_key: str = "admin_login",
    expected_override: Optional[str] = None,
    limiter: Optional[RateLimiter] = None,
) -> Dict:
    """Verify the private Admin page password in constant time with rate limiting."""
    lim = limiter or RateLimiter(max_attempts=LOGIN_MAX_ATTEMPTS, window_seconds=LOGIN_WINDOW_SECONDS)
    if lim.is_limited(actor_key):
        wait_s = lim.remaining_seconds(actor_key)
        return {
            "ok": False,
            "rate_limited": True,
            "error": f"Too many login attempts. Wait {wait_s} seconds before trying again.",
        }

    expected = expected_override if expected_override is not None else reload_settings().get_admin_password()
    if not expected or len(expected) < 8:
        return {
            "ok": False,
            "rate_limited": False,
            "error": "ADMIN_PASSWORD is not configured (minimum 8 characters in .env or Secrets).",
        }

    if candidate and hmac.compare_digest(candidate.encode("utf-8"), expected.encode("utf-8")):
        lim.reset(actor_key)
        return {"ok": True, "rate_limited": False, "error": None}

    allowed = lim.check_and_record(actor_key)
    if not allowed or lim.is_limited(actor_key):
        return {
            "ok": False,
            "rate_limited": True,
            "error": "Incorrect password. Login attempts temporarily locked.",
        }
    return {"ok": False, "rate_limited": False, "error": "Incorrect password."}

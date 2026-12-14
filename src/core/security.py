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
from src.core.json_safe import to_json_safe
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
            json.dump(to_json_safe(data), f)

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


REQUIRED_OIDC_TOP_KEYS = ("redirect_uri", "cookie_secret")
REQUIRED_OIDC_PROVIDER_KEYS = ("client_id", "client_secret", "server_metadata_url")


def _safe_nonempty(mapping: object, key: str) -> bool:
    try:
        val = mapping.get(key) if hasattr(mapping, "get") else None
        if val is None:
            return False
        txt = str(val).strip()
        if not txt or txt.startswith("your_") or "replace_with" in txt.lower():
            return False
        return True
    except Exception:
        return False


def inspect_auth_and_billing_health(auth_secrets: Optional[Dict] = None) -> Dict:
    """Return Yes/No booleans & missing key names for OIDC + Paystack without reading or exposing values."""
    auth_map = auth_secrets
    if auth_map is None:
        try:
            import streamlit as st
            if hasattr(st, "secrets") and "auth" in st.secrets:
                auth_map = st.secrets["auth"]
        except Exception:
            auth_map = None

    missing_keys: List[str] = []
    redirect_valid = False

    if not auth_map or not hasattr(auth_map, "get"):
        missing_keys = list(REQUIRED_OIDC_TOP_KEYS + REQUIRED_OIDC_PROVIDER_KEYS)
    else:
        for k in REQUIRED_OIDC_TOP_KEYS:
            if not _safe_nonempty(auth_map, k):
                missing_keys.append(k)
        try:
            r_uri = str(auth_map.get("redirect_uri") or "").strip()
            redirect_valid = bool(r_uri and r_uri.rstrip("/") != "" and r_uri.endswith("/oauth2callback"))
        except Exception:
            redirect_valid = False

        # Support both single-provider [auth] keys and named [auth.google] / [auth.default] subsections
        prov_map = auth_map.get("google") or auth_map.get("default") or auth_map
        if not hasattr(prov_map, "get"):
            prov_map = auth_map
        for k in REQUIRED_OIDC_PROVIDER_KEYS:
            if not _safe_nonempty(prov_map, k):
                missing_keys.append(k)

    oidc_ready = (len(missing_keys) == 0) and redirect_valid

    settings = reload_settings()
    sk = settings.get_paystack_secret_key()
    pk = settings.get_paystack_public_key()
    admin_pw = settings.get_admin_password()

    paystack_secret_ready = bool(
        sk and (sk.startswith("sk_test_") if BILLING_TEST_MODE else bool(sk.strip()))
    )
    paystack_public_ready = bool(
        pk and (pk.startswith("pk_test_") if BILLING_TEST_MODE else bool(pk.strip()))
    )
    admin_password_ready = bool(admin_pw and len(admin_pw.strip()) >= 8)

    return {
        "oidc_ready": oidc_ready,
        "missing_auth_keys": missing_keys,
        "redirect_uri_valid": redirect_valid,
        "paystack_secret_ready": paystack_secret_ready,
        "paystack_public_ready": paystack_public_ready,
        "admin_password_ready": admin_password_ready,
    }


def friendly_auth_error(exc: Exception, health: Optional[Dict] = None) -> str:
    """Convert any st.login() / OIDC exception into a friendly plain-English message (zero secrets)."""
    raw = str(exc or "").lower()
    h = health or inspect_auth_and_billing_health()
    if h["missing_auth_keys"]:
        keys_str = ", ".join(h["missing_auth_keys"])
        return (
            f"Google sign-in is not configured yet. Add these `[auth]` settings in "
            f"`.streamlit/secrets.toml` locally or Streamlit Secrets online: {keys_str}."
        )
    if not h["redirect_uri_valid"] or "redirect_uri" in raw or "redirect" in raw:
        return (
            "The sign-in `redirect_uri` must end with `/oauth2callback` and match Google Cloud Console "
            "(use `http://localhost:8501/oauth2callback` locally or `https://<your-app>.streamlit.app/oauth2callback` online)."
        )
    if "client" in raw or "secret" in raw or "unauthorized" in raw or "invalid_client" in raw:
        return (
            "Google rejected the OAuth client credentials. Check `client_id` and `client_secret` "
            "under `[auth]` in your secrets."
        )
    if "metadata" in raw or "connect" in raw or "timeout" in raw:
        return "Could not reach Google sign-in right now. Check `server_metadata_url` and your internet connection."
    return "Sign-in could not start right now. Please verify your `[auth]` secrets and Google redirect URL."


def _is_cloud_environment() -> bool:
    """Return True if any Streamlit Community Cloud / hosted runtime marker is present."""
    if os.getenv("STREAMLIT_CLOUD") == "1":
        return True
    if os.getenv("IS_STREAMLIT_CLOUD") == "1":
        return True
    if os.getenv("STREAMLIT_SHARING_MODE"):
        return True
    if str(os.getenv("STREAMLIT_RUNTIME_ENV", "")).strip().lower() == "cloud":
        return True
    if os.path.exists("/mount/src"):
        return True
    return False


def _is_localhost_host(host_header: Optional[str]) -> bool:
    """Validate that a Host header belongs strictly to localhost / loopback."""
    if host_header is None or str(host_header).strip() == "":
        return True
    raw = str(host_header).strip().lower()
    if raw.startswith("["):
        host = raw.split("]", 1)[0].lstrip("[")
    else:
        host = raw.split(":", 1)[0]
    return host in ("localhost", "127.0.0.1", "::1")


def is_local_dev_test_login_enabled(
    host_header: Optional[str] = None,
    env_override: Optional[str] = None,
    env_file: Optional[str] = None,
) -> bool:
    """Strictly allow DEV_TEST_LOGIN=true ONLY on localhost via environment/.env, NEVER via st.secrets or online."""
    if _is_cloud_environment():
        return False
    if not _is_localhost_host(host_header):
        return False

    if env_override is not None:
        raw_val = str(env_override).strip().lower()
    elif "DEV_TEST_LOGIN" in os.environ:
        raw_val = str(os.environ.get("DEV_TEST_LOGIN", "")).strip().lower()
    else:
        raw_val = ""
        target_env = os.path.join(PROJECT_ROOT, ".env") if env_file is None else env_file
        if target_env and os.path.exists(target_env):
            try:
                from dotenv import dotenv_values
                vals = dotenv_values(target_env)
                raw_val = str(vals.get("DEV_TEST_LOGIN") or "").strip().lower()
            except Exception:
                raw_val = ""

    return raw_val in ("true", "1", "yes")

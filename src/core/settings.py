from typing import Optional
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from pathlib import Path


ENV_PATH = Path(__file__).parent.parent.parent / ".env"


def _get_streamlit_secret(key: str) -> Optional[str]:
    """Safely read a secret from Streamlit st.secrets when running on Streamlit Cloud."""
    try:
        import streamlit as st
        if hasattr(st, "secrets") and key in st.secrets:
            val = st.secrets[key]
            return str(val).strip() if val else None
    except Exception:
        pass
    return None


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_PATH,
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=True,
    )

    # Football (Soccer) Data APIs
    FOOTBALL_API_KEY: str = Field(
        default="your_pitchapi_key_here",
        description="API key for API-Football (https://api-football.com) - free tier: 10 req/min"
    )
    
    # Future sports API keys (placeholders)
    BASKETBALL_API_KEY: str = Field(
        default="your_basketball_api_key_here",
        description="API key for basketball data (e.g., SportRadar, BallDontLie, etc.)"
    )
    
    AMERICAN_FOOTBALL_API_KEY: str = Field(
        default="your_nfl_api_key_here",
        description="API key for American football data (e.g., SportRadar, MySportsFeeds, etc.)"
    )

    ICE_HOCKEY_API_KEY: str = Field(
        default="your_ice_hockey_api_key_here",
        description="API key for API-Sports Hockey (falls back to FOOTBALL_API_KEY if unset)"
    )
    
    # Odds provider API key & refresh schedule
    ODDS_API_KEY: str = Field(
        default="your_odds_api_key_here",
        description="API key for betting odds (e.g., The Odds API, Pinnacle, etc.)"
    )
    ODDS_REFRESH_INTERVAL_MINUTES: int = Field(
        default=90,
        description="Single setting for target odds refresh interval in minutes (default 90)"
    )
    ODDS_DAILY_BUDGET: int = Field(
        default=40,
        description="Dedicated daily API request budget for odds refreshes"
    )
    ODDS_PER_RUN_CAP: int = Field(
        default=5,
        description="Maximum API requests allowed per odds refresh run"
    )
    ODDS_STALE_HOURS: float = Field(
        default=3.0,
        description="Hours after which odds are marked as potentially out of date"
    )
    FREE_POPUP_SHOW_VERDICT_AND_TOP_ONLY: bool = Field(
        default=True,
        description="When True, free users see the verdict card + top market and unlock the rest with Premium or 1 token"
    )
    POPUP_UNLOCK_TOKEN_COST: int = Field(
        default=1,
        description="Tokens required to unlock a single match's full prediction popup"
    )

    # Telegram notifications (optional)
    TELEGRAM_BOT_TOKEN: str = Field(
        default="your_telegram_bot_token_here",
        description="Telegram Bot API token from @BotFather"
    )
    TELEGRAM_CHAT_ID: str = Field(
        default="your_telegram_chat_id_here",
        description="Telegram numeric chat ID to receive daily messages"
    )
    TELEGRAM_ENABLED: bool = Field(
        default=True,
        description="Turn daily Telegram messages on or off"
    )

    # Billing (Paystack - Test Mode only until live launch checklist is cleared)
    PAYSTACK_SECRET_KEY: str = Field(
        default="sk_test_your_paystack_secret_key_here",
        description="Paystack Secret Key (must be sk_test_... in test mode)"
    )
    PAYSTACK_PUBLIC_KEY: str = Field(
        default="pk_test_your_paystack_public_key_here",
        description="Paystack Public Key (must be pk_test_... in test mode)"
    )
    PAYSTACK_PLAN_CODE: str = Field(
        default="PLN_your_test_plan_code_here",
        description="Default Paystack test recurring plan code"
    )
    PAYSTACK_STARTER_PLAN_CODE: str = Field(
        default="PLN_your_starter_test_plan_code_here",
        description="Optional Paystack test plan code for Starter ($6) tier"
    )
    PAYSTACK_PRO_PLAN_CODE: str = Field(
        default="PLN_your_pro_test_plan_code_here",
        description="Optional Paystack test plan code for Pro ($15) tier"
    )
    PAYSTACK_VAULT_PLAN_CODE: str = Field(
        default="PLN_your_vault_test_plan_code_here",
        description="Optional Paystack test plan code for Vault ($25) tier"
    )
    PAYSTACK_WEBHOOK_SECRET: str = Field(
        default="your_paystack_webhook_secret_here",
        description="Optional override for Paystack webhook HMAC secret (defaults to PAYSTACK_SECRET_KEY)"
    )
    BILLING_BACKEND_URL: str = Field(
        default="http://127.0.0.1:8000",
        description="URL for OddVault FastAPI billing/webhook backend"
    )
    BILLING_CALLBACK_URL: str = Field(
        default="http://localhost:8501/?page=account",
        description="Return URL after Paystack hosted checkout"
    )
    BILLING_DATABASE_URL: str = Field(
        default="sqlite:///data/billing.db",
        description="Persistent database URL for user accounts & billing (separate from matches.db)"
    )
    ADMIN_PASSWORD: str = Field(
        default="change_me_to_a_strong_admin_password",
        description="Strong password protecting the private Admin page"
    )
    
    # Database
    DATABASE_URL: str = Field(
        default="sqlite:///data/matches.db",
        description="SQLAlchemy database URL"
    )
    
    # Logging
    LOG_LEVEL: str = Field(
        default="INFO",
        description="Logging level (DEBUG, INFO, WARNING, ERROR)"
    )
    
    def _resolve_key(self, attr_name: str, placeholder: str) -> Optional[str]:
        val = getattr(self, attr_name, None)
        if val and val != placeholder:
            return val
        secret = _get_streamlit_secret(attr_name)
        if secret and secret != placeholder:
            return secret
        return None

    def get_football_api_key(self) -> str:
        key = self._resolve_key("FOOTBALL_API_KEY", "your_pitchapi_key_here")
        if not key:
            raise ValueError(
                f"FOOTBALL_API_KEY is not set or still has placeholder value. "
                f"Add it to .env locally ({ENV_PATH.resolve()}) or Streamlit Secrets when hosted online."
            )
        return key

    def get_basketball_api_key(self) -> str:
        key = self._resolve_key("BASKETBALL_API_KEY", "your_basketball_api_key_here")
        if key:
            return key
        try:
            return self.get_football_api_key()
        except ValueError:
            raise ValueError(
                "BASKETBALL_API_KEY is not set. "
                "Add BASKETBALL_API_KEY (or your API-Sports FOOTBALL_API_KEY) to .env or Streamlit Secrets."
            )

    def get_american_football_api_key(self) -> str:
        key = self._resolve_key("AMERICAN_FOOTBALL_API_KEY", "your_nfl_api_key_here")
        if key:
            return key
        try:
            return self.get_football_api_key()
        except ValueError:
            raise ValueError(
                "AMERICAN_FOOTBALL_API_KEY is not set. "
                "Add AMERICAN_FOOTBALL_API_KEY (or your API-Sports FOOTBALL_API_KEY) to .env or Streamlit Secrets."
            )

    def get_ice_hockey_api_key(self) -> str:
        key = self._resolve_key("ICE_HOCKEY_API_KEY", "your_ice_hockey_api_key_here")
        if key:
            return key
        try:
            return self.get_football_api_key()
        except ValueError:
            raise ValueError(
                "ICE_HOCKEY_API_KEY is not set. "
                "Add ICE_HOCKEY_API_KEY (or your API-Sports FOOTBALL_API_KEY) to .env or Streamlit Secrets."
            )

    def get_odds_api_key(self) -> str:
        key = self._resolve_key("ODDS_API_KEY", "your_odds_api_key_here")
        if not key:
            raise ValueError(
                "ODDS_API_KEY is not set. "
                "Add ODDS_API_KEY to .env or Streamlit Secrets."
            )
        return key

    def get_telegram_bot_token(self) -> Optional[str]:
        return self._resolve_key("TELEGRAM_BOT_TOKEN", "your_telegram_bot_token_here")

    def get_telegram_chat_id(self) -> Optional[str]:
        return self._resolve_key("TELEGRAM_CHAT_ID", "your_telegram_chat_id_here")

    def get_paystack_secret_key(self) -> Optional[str]:
        return self._resolve_key("PAYSTACK_SECRET_KEY", "sk_test_your_paystack_secret_key_here")

    def get_paystack_public_key(self) -> Optional[str]:
        return self._resolve_key("PAYSTACK_PUBLIC_KEY", "pk_test_your_paystack_public_key_here")

    def get_paystack_plan_code(self) -> Optional[str]:
        return self._resolve_key("PAYSTACK_PLAN_CODE", "PLN_your_test_plan_code_here")

    def get_paystack_plan_code_for_tier(self, tier: str) -> Optional[str]:
        mapping = {
            "starter": ("PAYSTACK_STARTER_PLAN_CODE", "PLN_your_starter_test_plan_code_here"),
            "pro": ("PAYSTACK_PRO_PLAN_CODE", "PLN_your_pro_test_plan_code_here"),
            "vault": ("PAYSTACK_VAULT_PLAN_CODE", "PLN_your_vault_test_plan_code_here"),
        }
        pair = mapping.get(str(tier or "").lower())
        if pair:
            tier_code = self._resolve_key(pair[0], pair[1])
            if tier_code:
                return tier_code
        return self.get_paystack_plan_code()

    def get_paystack_webhook_secret(self) -> Optional[str]:
        sec = self._resolve_key("PAYSTACK_WEBHOOK_SECRET", "your_paystack_webhook_secret_here")
        return sec or self.get_paystack_secret_key()

    def get_admin_password(self) -> Optional[str]:
        return self._resolve_key("ADMIN_PASSWORD", "change_me_to_a_strong_admin_password")

    def get_billing_database_url(self) -> str:
        val = self._resolve_key("BILLING_DATABASE_URL", "")
        if val:
            return val
        default_db = Path(__file__).parent.parent.parent / "data" / "billing.db"
        return f"sqlite:///{default_db.as_posix()}"



_settings_instance: Optional[Settings] = None


def get_settings() -> Settings:
    global _settings_instance
    if _settings_instance is None:
        _settings_instance = Settings()
    return _settings_instance


def reload_settings() -> Settings:
    global _settings_instance
    _settings_instance = Settings()
    return _settings_instance
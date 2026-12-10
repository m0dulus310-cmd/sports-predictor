"""Central plan limits, token quotas, pricing, currency rates, and test-mode settings for OddVault.

Edit these values in one place to adjust Free / Starter / Pro / Vault limits, tokens, or prices.
BILLING_TEST_MODE stays True until KYC, tax, legal review, and forward accuracy are ready.
"""

from typing import Dict

BILLING_TEST_MODE: bool = True

# Token and daily limit settings
FREE_STARTER_TOKENS: int = 5
FREE_DAILY_PICK_LIMIT: int = 3

# Base USD prices (converted cleanly to NGN for Paystack Nigeria Test Checkout)
PREMIUM_PRICE_NGN: int = 9600
PREMIUM_CURRENCY: str = "NGN"
PREMIUM_INTERVAL: str = "monthly"
BILLING_PERIOD_DAYS: int = 30
GRACE_PERIOD_DAYS: int = 3

# Login / Admin / API action rate limits
LOGIN_MAX_ATTEMPTS: int = 5
LOGIN_WINDOW_SECONDS: int = 300
ACTION_MAX_ATTEMPTS: int = 10
ACTION_WINDOW_SECONDS: int = 60

# Configurable display / checkout currency conversion rates relative to USD
CURRENCY_RATES: Dict[str, Dict] = {
    "USD": {"symbol": "$", "rate": 1.0, "label": "USD ($)", "decimals": 0},
    "NGN": {"symbol": "₦", "rate": 1600.0, "label": "NGN (₦)", "decimals": 0},
    "GBP": {"symbol": "£", "rate": 0.79, "label": "GBP (£)", "decimals": 2},
    "EUR": {"symbol": "€", "rate": 0.92, "label": "EUR (€)", "decimals": 2},
    "GHS": {"symbol": "GH₵", "rate": 15.5, "label": "GHS (GH₵)", "decimals": 0},
    "KES": {"symbol": "KSh ", "rate": 129.0, "label": "KES (KSh)", "decimals": 0},
}

PAID_TIERS = ("starter", "pro", "vault")

TIER_CONFIGS: Dict[str, Dict] = {
    "free": {
        "name": "Free",
        "price_usd": 0,
        "tokens": FREE_STARTER_TOKENS,
        "unlimited": False,
        "daily_pick_limit": FREE_DAILY_PICK_LIMIT,
        "allow_value_edges": False,
        "allow_all_daily_picks": False,
        "allow_telegram": False,
        "allow_live_slot": False,
        "plan_code_env": None,
        "features": [
            f"{FREE_STARTER_TOKENS} free prediction tokens after sign-in",
            f"Up to {FREE_DAILY_PICK_LIMIT} qualified picks preview per day",
            "Results accuracy report & Today's match schedule",
            "Tokens never spent on 'Not enough data' matches",
        ],
    },
    "starter": {
        "name": "Starter",
        "price_usd": 6,
        "tokens": 40,
        "unlimited": False,
        "daily_pick_limit": 5,
        "allow_value_edges": False,
        "allow_all_daily_picks": False,
        "allow_telegram": False,
        "allow_live_slot": False,
        "plan_code_env": "PAYSTACK_STARTER_PLAN_CODE",
        "features": [
            "40 prediction tokens per month",
            "Match Predictor across Football, NBA & NFL",
            "Recent team form & Head-to-Head expanders",
            "Up to 5 qualified picks/day (Top value edges locked)",
        ],
    },
    "pro": {
        "name": "Pro",
        "price_usd": 15,
        "tokens": 120,
        "unlimited": False,
        "daily_pick_limit": None,
        "allow_value_edges": True,
        "allow_all_daily_picks": True,
        "allow_telegram": False,
        "allow_live_slot": False,
        "plan_code_env": "PAYSTACK_PRO_PLAN_CODE",
        "features": [
            "120 prediction tokens per month",
            "All qualified daily picks across all 3 sports",
            "Top value edges (model vs. bookmaker fair odds)",
            "Full multi-market bet reasoning",
        ],
    },
    "vault": {
        "name": "Vault",
        "price_usd": 25,
        "tokens": None,
        "unlimited": True,
        "daily_pick_limit": None,
        "allow_value_edges": True,
        "allow_all_daily_picks": True,
        "allow_telegram": True,
        "allow_live_slot": True,
        "plan_code_env": "PAYSTACK_VAULT_PLAN_CODE",
        "features": [
            "Unlimited match predictions across all sports",
            "All Top value picks + full odds edges",
            "Daily Telegram morning picks & evening results digest",
            "Priority live scores access slot & 3-day grace period",
        ],
    },
}

FREE_PLAN_FEATURES = TIER_CONFIGS["free"]["features"]
PREMIUM_PLAN_FEATURES = TIER_CONFIGS["vault"]["features"]


def convert_usd_amount(usd_amount: float, currency: str = "USD") -> float:
    info = CURRENCY_RATES.get(currency.upper(), CURRENCY_RATES["USD"])
    return float(usd_amount) * float(info["rate"])


def format_tier_price(usd_amount: float, currency: str = "USD") -> str:
    cur = currency.upper() if currency and currency.upper() in CURRENCY_RATES else "USD"
    info = CURRENCY_RATES[cur]
    amt = convert_usd_amount(usd_amount, cur)
    if usd_amount <= 0:
        return f"{info['symbol']}0"
    if info["decimals"] == 0:
        return f"{info['symbol']}{round(amt):,}"
    return f"{info['symbol']}{amt:,.{info['decimals']}f}"


def usd_to_ngn_kobo(usd_amount: float) -> int:
    ngn = convert_usd_amount(usd_amount, "NGN")
    return max(100, int(round(ngn * 100)))

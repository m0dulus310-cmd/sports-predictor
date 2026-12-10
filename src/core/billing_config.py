"""Central plan limits, pricing, grace-period, and test-mode settings for OddVault.

Edit these values in one place to adjust Free vs. Premium limits or prices.
BILLING_TEST_MODE stays True until KYC, tax, legal review, and forward accuracy are ready.
"""

BILLING_TEST_MODE: bool = True

# Free tier limits
FREE_DAILY_PICK_LIMIT: int = 3

# Premium tier configuration (Paystack Test Mode NGN defaults)
PREMIUM_PRICE_NGN: int = 5000
PREMIUM_CURRENCY: str = "NGN"
PREMIUM_INTERVAL: str = "monthly"
BILLING_PERIOD_DAYS: int = 30
GRACE_PERIOD_DAYS: int = 3

# Login / Admin / API action rate limits
LOGIN_MAX_ATTEMPTS: int = 5
LOGIN_WINDOW_SECONDS: int = 300
ACTION_MAX_ATTEMPTS: int = 10
ACTION_WINDOW_SECONDS: int = 60

FREE_PLAN_FEATURES = [
    f"Up to {FREE_DAILY_PICK_LIMIT} qualified picks per day",
    "Today's Matches overview & kick-off times (WAT)",
    "Real Results & backtest comparison page",
    "Match Predictor (standard overview)",
]

PREMIUM_PLAN_FEATURES = [
    "All qualified picks across Football, NBA & NFL (no daily cap)",
    "Top value picks (model vs. bookmaker fair odds edge)",
    "Daily Telegram morning picks & evening results digest",
    "Live scores access slot (when enabled)",
    "Cancel anytime + short 3-day grace period on renewal hiccups",
]

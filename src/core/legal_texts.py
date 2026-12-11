"""Plain-English Legal templates and Paystack Test Mode reference for OddVault."""

LEGAL_LAST_UPDATED = "December 11, 2026"

LEGAL_REVIEW_BANNER = (
    "Template Notice: These legal pages are plain-English starting templates. "
    "Before taking real payments, have a qualified lawyer review them for Nigerian law "
    "(including the Nigeria Data Protection Act - NDPA, gaming/prediction rules, and tax obligations)."
)

LEGAL_RESPONSIBLE_NOTE = (
    "18+ & Responsible Gambling: OddVault picks are research-based probabilities, not guarantees. "
    "Past accuracy never promises future wins. Bet only what you can afford to lose."
)

LEGAL_SUMMARIES = {
    "Terms of Use": (
        "In plain English: OddVault is a statistical sports research tool, not a betting site. "
        "You must be 18+ to use it, picks are never guaranteed, and during Test Mode no real money is charged."
    ),
    "Privacy Policy": (
        "In plain English: We collect only your email, plan tier, token balance, terms consent, and billing dates. "
        "Paystack handles card details securely off-site, and you can delete your account anytime."
    ),
    "Refund and Cancellation": (
        "In plain English: Cancel anytime to stop future renewals, with a 3-day grace window if a renewal fails. "
        "Fees cover software/data access and are not refunded for lost bets."
    ),
}

TERMS_OF_SERVICE_MD = """
### Terms of Service (Template)

1. **What OddVault Is:** OddVault (*Honest picks. Tested accuracy.*) is a sports data and statistical analysis tool. It is **not** a betting operator, bookmaker, or financial advisor.
2. **No Guarantees:** Sports outcomes are unpredictable. Historical accuracy and value edges **never guarantee** wins or future profits. **Picks aren't guaranteed.**
3. **18+ Only:** You must be **18 years or older** (or the legal age in your jurisdiction) to create an account or use OddVault. Bet only what you can afford to lose.
4. **Plans & Billing (Test Mode):** Free accounts receive 5 prediction tokens. Paid tiers (**Starter $6/mo · 40 tokens**, **Pro $15/mo · 120 tokens + Top value**, **Vault $25/mo · Unlimited + Telegram**) unlock higher token limits and features. During testing, no real money moves. Subscriptions can be cancelled anytime from your Account page.
5. **Fair Use:** You may not scrape, resell, or redistribute OddVault picks or attempt to bypass access limits, rate limits, or webhook checks.
"""

PRIVACY_POLICY_MD = """
### Privacy Policy (Template — Nigeria NDPA Aware)

1. **Minimal Data Collected:** When you sign in with Google, OddVault stores **only** what is strictly required to run your account: your **email address**, **current plan tier** (`free`, `starter`, `pro`, or `vault`), **remaining token count**, **subscription status**, **terms-acceptance timestamp**, and **billing period dates**.
2. **Card Details Never Touch OddVault:** Payments run on Paystack's hosted checkout page. OddVault never sees, collects, or stores credit/debit card numbers or CVV codes.
3. **Logs & Confidentiality:** API keys, passwords, webhook secrets, and user emails are excluded/redacted from application logs and public snapshots.
4. **Your Rights & Account Deletion:** Under data protection principles (including Nigeria's NDPA), you can delete your OddVault account and personal data at any time using the **Delete My Account** button on the Account page.
"""

REFUND_POLICY_MD = """
### Refund & Cancellation Policy (Template)

1. **Cancel Anytime:** You can cancel your subscription anytime from **Account -> Manage Subscription**. Cancellation stops future renewals.
2. **Failed Renewal Grace Period:** If a recurring charge fails, OddVault grants a short **3-day grace period** before returning the account to the **Free** plan.
3. **Refunds:** During Test Mode, all transactions use Paystack test cards and involve no real funds. Before switching to live billing, define your live refund window (for example, accidental duplicate charges or technical billing errors refunded within 7 days via Paystack).
4. **No Refunds for Match Losses:** Because sports outcomes carry risk and **picks aren't guaranteed**, subscription fees cover data access and software tools rather than match results.
"""

PAYSTACK_TEST_MODE_GUIDE_MD = """
### How to Test Billing Safely (Paystack Test Mode)

1. Confirm your `.env` (or Streamlit Secrets) uses **`sk_test_...`** (OddVault blocks `sk_live_...` keys while `BILLING_TEST_MODE = True`).
2. Start the small webhook server locally:
   ```bash
   uvicorn src.api.billing_server:app --host 127.0.0.1 --port 8000
   ```
   *(Expose port `8000` with ngrok if testing live webhooks from Paystack's dashboard.)*
3. Sign in on the **Account** page, tick the **Terms / Privacy / 18+** box, and click **Subscribe (Test Mode)** to open Paystack's Hosted Checkout.
4. Use Paystack's official **Test Mode Card** (or Paystack's inline *Success* bank/card simulator on the test checkout page):
   - **Test Card (NGN / Visa):** `4084 0841 2345 6781` · Expiry: any future date (e.g. `12/28`) · CVV: `408` (see Paystack Docs for current sandbox test cards)
5. No real money moves in Test Mode; Paystack sends a signed `charge.success` / `subscription.create` webhook to update your plan to **Premium**.
"""

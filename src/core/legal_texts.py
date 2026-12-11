"""Plain-English Legal, Privacy, Cookie, Refund, Disclaimer, Responsible Gambling,
Accessibility Statement, and Contact pages for OddVault.

All operator details come dynamically from src.core.business_config.
"""

from src.core.business_config import (
    APP_BRAND_NAME,
    APP_TAGLINE,
    BUSINESS_DETAILS as B,
    POLICY_LAST_UPDATED,
    POLICY_VERSION,
)

LEGAL_LAST_UPDATED = POLICY_LAST_UPDATED

# Shown only inside the password-protected Admin view (never in public footer/popup noise).
ADMIN_DRAFT_LEGAL_MARKER = (
    "DRAFT — PENDING LEGAL REVIEW: These legal, privacy, cookie, refund, and compliance texts "
    "are structured templates. Fill every [PLACEHOLDER] in src/core/business_config.py and have "
    "a qualified lawyer review everything before accepting real payments."
)

# Backwards-compatible alias kept for any helper importing LEGAL_REVIEW_BANNER
LEGAL_REVIEW_BANNER = ADMIN_DRAFT_LEGAL_MARKER

LEGAL_RESPONSIBLE_NOTE = (
    f"18+ & Responsible Gambling: {APP_BRAND_NAME} picks are statistical information and opinion only, "
    "not betting or financial advice, and are never guaranteed. Past accuracy never promises future wins. "
    "Bet only what you can afford to lose."
)

ESSENTIAL_STORAGE_NOTICE = (
    f"{APP_BRAND_NAME} uses strictly essential session/login storage only (no analytics, ads, or "
    "third-party tracking cookies)."
)

LEGAL_DOC_TITLES = [
    "Terms of Use",
    "Privacy Policy",
    "Cookie Policy",
    "Refund and Cancellation",
    "Disclaimer",
    "Responsible Gambling",
    "Accessibility Statement",
    "Contact",
]

LEGAL_SUMMARIES = {
    "Terms of Use": (
        f"In plain English: {APP_BRAND_NAME} is a sports statistics and historical accuracy tool, "
        "not a bookmaker or financial adviser. You must be 18+, picks are never guaranteed, "
        "and during Test Mode no real money is charged."
    ),
    "Privacy Policy": (
        "In plain English: We collect only what is needed for sign-in, token accounting, test-mode "
        "subscriptions, consent proof, and support messages. No third-party analytics or Google Fonts "
        "trackers run, card numbers never touch our servers, and you can export or delete your data anytime."
    ),
    "Cookie Policy": (
        f"In plain English: {APP_BRAND_NAME} runs with zero marketing or analytics cookies. "
        "Only strictly essential session storage (Streamlit host/CSRF, Google OIDC login, and Paystack checkout) is used."
    ),
    "Refund and Cancellation": (
        "In plain English: Cancel subscriptions anytime to stop future renewals (with a 3-day grace window "
        "on failed renewals). Tokens unlock research data and are not refunded for lost matches."
    ),
    "Disclaimer": (
        f"In plain English: {APP_BRAND_NAME} provides statistical opinion for informational use only. "
        "We are not a licensed bookmaker, betting exchange, or financial adviser, and nothing is guaranteed."
    ),
    "Responsible Gambling": (
        "In plain English: 18+ only. Never chase losses or bet rent/bill money. "
        "If gambling stops being fun, take a break and use support services."
    ),
    "Accessibility Statement": (
        f"In plain English: {APP_BRAND_NAME} aims for WCAG 2.2 Level AA contrast, keyboard navigation, "
        "non-color status labels, reduced-motion support, and chart data tables, while being honest about Streamlit limits."
    ),
    "Contact": (
        f"In plain English: Reach {APP_BRAND_NAME} support, request a data copy/correction/deletion, "
        "or report an accessibility issue using the form or details below."
    ),
}

_OPERATOR_BLOCK_MD = f"""
**Operator / Business Details**
- **Trading Name:** {B['trading_name']} ({APP_TAGLINE})
- **Legal / Registered Name:** {B['legal_name']}
- **Registered / Business Address:** {B['registered_address']}
- **Contact Email:** {B['contact_email']}
- **Support Phone:** {B['support_phone']}
- **Business Registration Number:** {B['registration_number']}
- **Data Protection Contact:** {B['data_protection_contact']}
- **Policy Version:** `{POLICY_VERSION}` (Last updated: {LEGAL_LAST_UPDATED})
"""

TERMS_OF_SERVICE_MD = f"""
### Terms of Use

1. **Who Runs {APP_BRAND_NAME}:** Operated from {B['operating_country']} by {B['legal_name']} trading as **{B['trading_name']}** ({B['registered_address']}).
2. **What {APP_BRAND_NAME} Is:** {APP_BRAND_NAME} is a statistical sports research platform covering Football, Basketball (NBA), and American Football (NFL). It is **not** a bookmaker, betting operator, tipster guarantee service, or licensed financial adviser.
3. **18+ Age Confirmation:** You must be **at least 18 years old** (or the legal age in your place of residence, if higher) to create an account or view gated picks. Because a sign-up checkbox relies on user honesty rather than government ID verification, underage use is strictly prohibited under these Terms.
4. **No Guarantees:** Sports outcomes are uncertain. Tested accuracy percentages and value edges measure historical or logged performance only and **never guarantee** future results or profit. **Picks aren't guaranteed.**
5. **Accounts, Tokens & Billing (Test Mode):** Free accounts receive 5 starter tokens (up to 5 monthly). Paid tiers (**Starter $6/mo · 40 tokens**, **Pro $15/mo · 120 tokens + Top value**, **Vault $25/mo · Unlimited + Daily Telegram**) and optional one-off token packs operate strictly in **Test Mode** while real-money checks are pending. You may cancel subscriptions anytime from Dashboard / Account.
6. **Acceptable Use & Intellectual Property:** You may not scrape, bulk-download, resell, or redistribute underlying match/odds data or bypass token limits, rate limits, or webhook signature verification. Third-party fixtures, scores, and odds remain the property of their respective providers.
7. **Governing Law & Contact:** Governed by the laws of **{B['governing_law']}**. Questions: {B['contact_email']}.

{_OPERATOR_BLOCK_MD}
"""

PRIVACY_POLICY_MD = f"""
### Privacy Policy (Nigeria NDPA & Global Visitors)

1. **Data Controller:** {B['legal_name']} (trading as **{B['trading_name']}**), {B['registered_address']}. Data Protection Contact: {B['data_protection_contact']}.
2. **Minimal Data Collected (Verified Inventory):**
   - **Account & Profile (via Google OIDC Sign-In):** email address, display name, auth provider (`google`), account creation date.
   - **Subscription & Usage Data:** active plan tier, subscription status, billing cycle start/end/grace dates, Paystack customer/subscription/email reference codes, append-only token balance ledger, unlocked pick history.
   - **Consent & Support Records:** timestamped record of what you consented to (Terms/Privacy/Refund/18+, optional Telegram marketing, feedback privacy acknowledgment) plus policy version (`{POLICY_VERSION}`), and any Contact/Feedback messages you choose to submit.
   - **Card Details:** **Never collected or stored by {APP_BRAND_NAME}.** Paystack processes cards off-site on its hosted checkout page.
   - **No Analytics / Ad Trackers:** We do **not** run Google Analytics, Meta Pixels, ad networks, or external Google Font requests.
3. **Why We Use It & Legal Basis:**
   - **Contract / Service Delivery:** signing you in, managing your token ledger and subscription, preventing duplicate charges.
   - **Consent:** optional marketing/Telegram updates (unticked by default; declining changes nothing) and voluntary feedback messages.
   - **Legal Obligation & Security:** fraud/rate-limit protection, tax/accounting records, webhook signature verification, and proving 18+/policy consent.
4. **Who Receives Your Data:**
   - **Google LLC** (OpenID Connect sign-in when you click Sign in with Google).
   - **Paystack** (only your email, plan/pack metadata, and amount when you initiate Checkout).
   - **Streamlit Community Cloud / Hosting Provider** (processes HTTP requests, TLS, and essential session cookies).
   - **API-Sports & Open CSV Datasets** (**never** receive user personal data; called server-side for match/odds data).
5. **Cross-Border Transfers:** Hosting (Streamlit Cloud) and Google/Paystack infrastructure may process data outside Nigeria; transfers rely on provider safeguards and contractual protections where applicable.
6. **Retention Periods:**
   - Account profile & ledger remain active while your account is open (deleted **immediately** on request via Dashboard -> Delete My Account).
   - Webhook idempotency logs store anonymized event IDs (`no email or card data`).
   - Support inquiries are kept only as long as needed to resolve your request (`[PLACEHOLDER: set exact retention window, e.g. 12 months]`).
7. **Your Privacy Rights (NDPA / UK GDPR / GDPR where applicable):**
   - **Access & Portability:** Download a JSON copy of your profile, token ledger, unlocked picks, consents, and inquiries directly from **Dashboard -> Download My Data**.
   - **Correction, Deletion & Consent Withdrawal:** Update marketing/Telegram toggles anytime (cost-free), delete your account permanently in **Dashboard**, or email {B['data_protection_contact']}.
   - **Complain to a Regulator:** In Nigeria, you can complain to the **Nigeria Data Protection Commission (NDPC)** at [{B['ndpc_regulator_url']}]({B['ndpc_regulator_url']}).

{_OPERATOR_BLOCK_MD}
"""

COOKIE_POLICY_MD = f"""
### Cookie & Browser Storage Policy

1. **No Optional or Tracking Cookies:** {APP_BRAND_NAME} does **not** set analytics, advertising, retargeting, or social-media tracking cookies, and does **not** load third-party web fonts (all fonts are local/system fonts).
2. **Strictly Essential Cookies & Session Storage Used:**
   - **Streamlit Host & WebSocket Session (`st.session_state` / host cookies):** Strictly necessary to keep tabs, popups, match selections, and CSRF protection working as you browse. Stored temporarily in server memory/browser session until your tab or session expires.
   - **Google OIDC Login Cookie (Authlib / Streamlit auth):** Set only when you click **Sign in with Google** to verify your login state and prevent cross-site login forgery (`state`/`nonce`).
   - **Paystack Hosted Checkout Cookies:** Set only on Paystack's domain if you click through to Checkout.
3. **Why There Is No Tracking Consent Banner:** Because zero optional, analytics, or advertising cookies exist, {APP_BRAND_NAME} operates in strictly privacy-friendly mode with no optional scripts to block or opt into.
4. **How to Control Cookies:** You can clear or block cookies in your browser settings at any time; blocking essential login cookies will prevent signing in or viewing your Dashboard.

{_OPERATOR_BLOCK_MD}
"""

REFUND_POLICY_MD = f"""
### Refund & Cancellation Policy (Subscriptions & Token Packs)

1. **Test Mode Notice (Active Now):** While Billing Test Mode is enabled, payments use **Paystack Test Cards only** and **no real money is charged**.
2. **Subscriptions (Starter / Pro / Vault):**
   - **Cancel Anytime:** Go to **Account / Dashboard -> Manage Subscription -> Cancel Subscription** (or contact {B['contact_email']}). Cancelling stops all future renewals immediately while keeping your paid access through the end of the current 30-day cycle.
   - **Failed Renewals:** If a renewal payment fails, {APP_BRAND_NAME} provides a **3-day grace period** before returning the account to Free.
   - **Billing Errors & Live Refunds:** When real payments go live, verified duplicate charges, unauthorized charges, or unresolved technical failures are eligible for a refund request within `[PLACEHOLDER: e.g. 7 or 14 days]` of payment. Approved refunds return via Paystack in **{B['refund_processing_days']}**.
3. **One-Off Token Packs (Starter Pack +25 / Boost Pack +80):**
   - **Unused Packs:** A full refund may be requested within `[PLACEHOLDER: e.g. 7 or 14 days]` only if **none** of the pack's tokens have been spent.
   - **Spent Tokens:** Once tokens have been used to unlock match analysis, those spent tokens are consumed digital content and cannot be refunded (except for automatic system refunds if an unlock fails technically).
4. **No Refunds for Sports Losses:** Picks are statistical estimates, **not guarantees**. Subscription fees and token packs pay for software/data analysis tools, never match outcomes.
5. **How to Ask for a Refund:** Email **{B['contact_email']}** or submit a **Billing / Refund** ticket in the **Contact** tab with your account email and Paystack payment reference. We aim to reply within **{B['support_response_days']}**.

{_OPERATOR_BLOCK_MD}
"""

DISCLAIMER_MD = f"""
### Disclaimer

1. **Information & Opinion Only:** Everything displayed on {APP_BRAND_NAME} — probabilities, confidence rings, bookmaker edge estimates, match previews, and backtest/forward metrics — is statistical information and opinion provided strictly for personal research and educational purposes.
2. **Not Betting, Legal, Tax, or Financial Advice:** Nothing on {APP_BRAND_NAME} is financial advice, investment advice, or a recommendation to risk money.
3. **Not a Licensed Bookmaker:** {APP_BRAND_NAME} does **not** accept wagers, hold player funds, or act as a sportsbook or betting intermediary.
4. **Zero Guarantees:** Historical backtests (`results/`) and live forward accuracy logs reflect past performance only. Bookmaker odds are hard to beat (even high win-rate markets can show negative unit returns), injuries/lineups are not fully modelled, and future losses remain possible at all times.
5. **Your Responsibility (18+):** You are solely responsible for ensuring sports-betting content is legal where you live and for every decision you make.
"""

RESPONSIBLE_GAMBLING_MD = f"""
### 18+ & Responsible Gambling

1. **Adults Only (18+):** {APP_BRAND_NAME} is strictly for adults aged **18 years or older** (or the minimum legal age where you live). Never market, share, or allow underage use. *(Note: online age checkboxes are a self-declaration and cannot replace formal KYC verification.)*
2. **Healthy Habits:**
   - Never treat any model pick or statistical percentage as certain.
   - Set a strict budget before checking odds and never chase losses.
   - Never bet money needed for food, rent, school fees, or bills.
   - Take breaks if betting causes stress, secrecy, or urges to borrow money.
3. **Free Support & Regulation Links:**
   - **Nigeria:** National Lottery Regulatory Commission (NLRC) — [{B['nlrc_help_url']}]({B['nlrc_help_url']})
   - **UK / International Info:** [https://www.begambleaware.org/](https://www.begambleaware.org/) · [https://www.gamblingtherapy.org/](https://www.gamblingtherapy.org/)
"""

ACCESSIBILITY_STATEMENT_MD = f"""
### Accessibility Statement

1. **Target Standard:** {APP_BRAND_NAME} aims to conform to **WCAG 2.2 Level AA** as closely as possible on both phone and desktop browsers.
2. **Accessibility Measures Built In:**
   - **Contrast & Non-Color Meaning:** Theme pairings target at least `4.5:1` for text (`>= 3:1` for large text and UI borders). Every status badge (`Reliable`, `Not reliable yet`, `Live`, `Lost`, `Pending`, `Top value`) displays words and text symbols — never color alone.
   - **Keyboard & Focus:** Skip-to-main-content link, `3px` high-contrast green focus outlines (`:focus-visible`), `Escape` to close popups, minimum `44px` interactive control heights, and `200%` text-zoom wrapping without horizontal overflow.
   - **Motion & Flashing:** Respects `prefers-reduced-motion: reduce` (disables transitions/shimmer/pulse) and avoids rapid flashing (`>3 Hz`).
   - **Screen Reader & Chart Alternatives:** Heading hierarchy, decorative SVG hiding (`aria-hidden="true"`), meaningful logo alt text, explicit form labels/error text, and collapsible **Chart Data Tables** beneath charts.
3. **Known Platform Limitations (Streamlit):**
   - {APP_BRAND_NAME} runs inside Streamlit's managed React/Baseweb DOM. Certain low-level attributes (forcing `<html lang="en">` before page script execution, custom `aria-describedby` wiring directly on native Streamlit input tags, and deterministic focus restoration back to a dynamically re-rendered trigger button across Streamlit script reruns) are constrained by the framework.
4. **Report an Accessibility Barrier:** Use the **Contact** tab here or email **{B['contact_email']}** (`Accessibility` category). We aim to respond within **{B['support_response_days']}**.

{_OPERATOR_BLOCK_MD}
"""

CONTACT_AND_SOURCES_MD = f"""
### Contact Details & Data Sources Attribution

{_OPERATOR_BLOCK_MD}

**Public Bug / Wrong Score Reports:**
- Open an issue at [{B['github_issues_url']}]({B['github_issues_url']}) (never include private emails, passwords, or keys).

**Data & Open-Source Attribution:**
- **API-Sports:** Match schedules, live statuses, and odds feeds sourced via API-Sports (`api-sports.io`) — commercial rights and odds display rules must be cleared directly with API-Sports before paid commercial launch.
- **football-data.co.uk:** Historical football match results & CSV odds sourced from *www.football-data.co.uk*.
- **NocturneBear / NBA-Data-2010-2024:** Historical NBA box-score archive used under the **MIT License**.
- **nflverse / nflverse-data:** Historical NFL team stats used under **CC-BY 4.0** (code under **MIT License**; FTN data subsets noted as **CC-BY-SA 4.0** if used).
- **Open-Source Libraries:** Built with Python, Streamlit (Apache-2.0), Pandas & Authlib & Pytest/Uvicorn/HTTPX (BSD/MIT), SQLAlchemy & Plotly & FastAPI & Loguru (MIT), Requests (Apache-2.0).
"""

PAYSTACK_TEST_MODE_GUIDE_MD = f"""
### How to Test Billing Safely (Paystack Test Mode)

1. Confirm your `.env` (or Streamlit Secrets) uses **`sk_test_...`** ({APP_BRAND_NAME} blocks `sk_live_...` keys while `BILLING_TEST_MODE = True`).
2. Start the small webhook server locally:
   ```bash
   uvicorn src.api.billing_server:app --host 127.0.0.1 --port 8000
   ```
   *(Expose port `8000` with ngrok if testing live webhooks from Paystack's dashboard.)*
3. Sign in on **Account / Dashboard**, tick the **18+, Terms, Privacy & Refund** consent box, and click **Subscribe (Test Mode)** to open Paystack's Hosted Checkout.
4. Use Paystack's official **Test Mode Card** (or Paystack's inline *Success* bank/card simulator on the test checkout page):
   - **Test Card (NGN / Visa):** `4084 0841 2345 6781` · Expiry: any future date (e.g. `12/28`) · CVV: `408`
5. No real money moves in Test Mode; Paystack sends a signed `charge.success` / `subscription.create` webhook to update your plan.
"""

LEGAL_DOC_CONTENT = {
    "Terms of Use": TERMS_OF_SERVICE_MD,
    "Privacy Policy": PRIVACY_POLICY_MD,
    "Cookie Policy": COOKIE_POLICY_MD,
    "Refund and Cancellation": REFUND_POLICY_MD,
    "Disclaimer": DISCLAIMER_MD,
    "Responsible Gambling": RESPONSIBLE_GAMBLING_MD,
    "Accessibility Statement": ACCESSIBILITY_STATEMENT_MD,
    "Contact": CONTACT_AND_SOURCES_MD,
}

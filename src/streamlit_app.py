"""OddVault — Honest picks. Tested accuracy. (Mobile-First Web App: Picks, Match, Results, About)."""

import base64
from datetime import date, timedelta
import json
import os
import sys

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
import streamlit.components.v1 as components

src_dir = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.dirname(src_dir)
for p in (project_root, src_dir):
    if p not in sys.path:
        sys.path.insert(0, p)

from src.core.billing_config import (
    BILLING_TEST_MODE,
    CURRENCY_RATES,
    FREE_DAILY_PICK_LIMIT,
    FREE_STARTER_TOKENS,
    GRACE_PERIOD_DAYS,
    PAID_TIERS,
    PREMIUM_CURRENCY,
    TIER_CONFIGS,
    format_tier_price,
    usd_to_ngn_kobo,
)
from src.core.daily_log import load_last_run_status
from src.core.legal_texts import (
    LEGAL_REVIEW_BANNER,
    PAYSTACK_TEST_MODE_GUIDE_MD,
    PRIVACY_POLICY_MD,
    REFUND_POLICY_MD,
    TERMS_OF_SERVICE_MD,
)
from src.core.paystack_billing import (
    accept_user_terms,
    cancel_user_subscription,
    consume_prediction_token,
    create_checkout_session,
    delete_user_account,
    gate_picks_for_plan,
    get_effective_plan,
    get_or_create_user,
    get_tier_capabilities,
    sync_user_expiry,
)
from src.core.security import RateLimiter, verify_admin_password
from src.core.settings import reload_settings
from src.core.today_matches import (
    build_today_matches_view,
    format_bet_type_label,
    format_confidence_label,
    format_plain_english_pick,
    get_picks_page_status,
    now_wat,
)
from src.core.ui_motion import (
    COUNT_UP_JS_HTML,
    count_up_span,
    render_confidence_ring_html,
    render_live_badge_html,
    render_skeleton_cards_html,
    render_sport_slider_html,
)
from src.core.weekly_report import (
    DRIFT_THRESHOLD,
    MIN_FORWARD_SAMPLES_TO_FLAG,
    build_weekly_report,
    set_bet_type_override,
)
from src.db.models import (
    AmericanFootballMatch,
    AmericanFootballPredictionLog,
    AmericanFootballTeamGameStats,
    BasketballMatch,
    BasketballPredictionLog,
    BasketballTeamGameStats,
    Match,
    PredictionLog,
    get_session,
    init_db,
)
from sports.american_football.backtest.predict import (
    AmericanFootballBacktestEngine,
    DEFAULT_NFL_SPREAD_LINE,
    DEFAULT_NFL_TOTAL_LINE,
)
from sports.american_football.picks.top_picks import find_top_nfl_picks, load_nfl_backtest_results
from sports.basketball.backtest.predict import (
    BasketballBacktestEngine,
    DEFAULT_SPREAD_LINE,
    DEFAULT_TOTAL_LINE,
)
from sports.basketball.picks.top_picks import find_top_basketball_picks, load_basketball_backtest_results
from sports.football.backtest.predict import BacktestEngine, get_calibrated_prob
from sports.football.picks.top_picks import find_top_picks, load_backtest_results, load_ucl_backtest_results
from sports.football.stats.compute_stats import TeamStatsCalculator
from sports.football.value.analysis import (
    VALUE_THRESHOLD,
    get_pick_odds_and_bookmaker_prob,
    is_value_pick,
    value_edge,
)

FAVICON_PNG_PATH = os.path.join(project_root, "assets", "oddvault-favicon.png")
APPLE_ICON_PNG_PATH = os.path.join(project_root, "assets", "oddvault-apple-touch-icon.png")
LOGO_SVG_PATH = os.path.join(project_root, "assets", "oddvault-logo.svg")

st.set_page_config(
    page_title="OddVault — Honest picks. Tested accuracy.",
    page_icon=FAVICON_PNG_PATH if os.path.exists(FAVICON_PNG_PATH) else "🔍",
    layout="centered",
    initial_sidebar_state="collapsed",
)


def _read_asset_b64(path: str) -> str:
    if os.path.exists(path):
        with open(path, "rb") as f:
            return base64.b64encode(f.read()).decode("ascii")
    return ""


def _read_logo_svg() -> str:
    if os.path.exists(LOGO_SVG_PATH):
        with open(LOGO_SVG_PATH, "r", encoding="utf-8") as f:
            return f.read().replace('width="128" height="128"', 'width="44" height="44"')
    return ""


_fav_b64 = _read_asset_b64(FAVICON_PNG_PATH)
_apple_b64 = _read_asset_b64(APPLE_ICON_PNG_PATH) or _fav_b64
_icon_links_html = ""
if _fav_b64:
    _icon_links_html += f'<link rel="icon" type="image/png" href="data:image/png;base64,{_fav_b64}">'
if _apple_b64:
    _icon_links_html += f'<link rel="apple-touch-icon" sizes="180x180" href="data:image/png;base64,{_apple_b64}">'

# OddVault dark obsidian & green theme (Sora headings, Inter body, system font fallback)
st.markdown(
    f"""
{_icon_links_html}
<style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Sora:wght@600;700;800&display=swap');

    :root {{
        --bg: #0A0F0D;
        --card: #121A16;
        --border: #1F2D26;
        --green: #22C55E;
        --green-bright: #4ADE80;
        --text: #F1F5F2;
        --muted: #8FA39A;
        --red: #EF4444;
        --amber: #F59E0B;
    }}

    [data-testid="stSidebar"], [data-testid="collapsedControl"], [data-testid="stHeader"], #MainMenu {{
        display: none !important;
    }}
    html, body, .stApp, [data-testid="stAppViewContainer"] {{
        background-color: #0A0F0D !important;
        color: #F1F5F2 !important;
        font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
        overflow-x: hidden;
    }}
    .stApp p, .stApp li, .stApp label, .stMarkdown, .stCaption, [data-testid="stCaptionContainer"] {{
        font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
        overflow-wrap: break-word;
    }}
    .stCaption, [data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p {{
        color: #8FA39A !important;
    }}
    h1, h2, h3, h4, .brand-title, .card-title {{
        font-family: 'Sora', 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif !important;
        color: #F1F5F2 !important;
        letter-spacing: -0.015em;
    }}
    .block-container {{
        max-width: 920px;
        padding-top: 1.5rem;
        padding-bottom: 2.5rem;
        padding-left: 1.25rem;
        padding-right: 1.25rem;
        box-sizing: border-box;
    }}
    .brand-bar {{
        position: relative;
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 0.85rem;
        padding-bottom: 0.75rem;
        margin-bottom: 0.85rem;
        border-bottom: 1px solid #1F2D26;
    }}
    .brand-bar::before {{
        content: "";
        position: absolute;
        left: -6%;
        right: -6%;
        top: -22px;
        bottom: -6px;
        background: radial-gradient(ellipse at 24% 35%, rgba(34, 197, 94, 0.14), rgba(10, 15, 13, 0) 68%);
        pointer-events: none;
        z-index: 0;
        animation: oddvaultGlowIn 450ms ease-out both;
    }}
    .brand-bar > * {{
        position: relative;
        z-index: 1;
    }}
    .brand-left {{
        display: flex;
        align-items: center;
        gap: 0.8rem;
    }}
    .brand-logo {{
        width: 44px;
        height: 44px;
        flex-shrink: 0;
        display: flex;
        align-items: center;
        justify-content: center;
    }}
    .brand-title {{
        font-size: 1.55rem;
        font-weight: 800;
        color: #F1F5F2;
        line-height: 1.15;
        margin: 0;
    }}
    .brand-sub {{
        font-size: 0.88rem;
        color: #8FA39A;
        margin: 0.15rem 0 0 0;
    }}
    .brand-mode-pill {{
        font-size: 0.76rem;
        font-weight: 600;
        color: #8FA39A;
        background-color: #121A16;
        border: 1px solid #1F2D26;
        border-radius: 999px;
        padding: 0.25rem 0.65rem;
        white-space: nowrap;
    }}
    .card {{
        background-color: #121A16;
        border: 1px solid #1F2D26;
        border-radius: 14px;
        padding: 1rem 1.1rem;
        margin-bottom: 0.75rem;
        transition: transform 220ms cubic-bezier(0.22, 1, 0.36, 1), opacity 220ms ease;
    }}
    .card:hover {{
        transform: translateY(-2px);
        border-color: rgba(34, 197, 94, 0.55);
        box-shadow: 0 6px 20px rgba(34, 197, 94, 0.10);
    }}
    .card:active {{
        transform: scale(0.99);
    }}
    @keyframes oddvaultGlowIn {{
        from {{ opacity: 0; transform: translateY(-4px); }}
        to {{ opacity: 1; transform: translateY(0); }}
    }}
    @keyframes oddvaultEnter {{
        from {{ opacity: 0; transform: translateY(8px); }}
        to {{ opacity: 1; transform: translateY(0); }}
    }}
    .oddvault-enter {{
        animation: oddvaultEnter 320ms cubic-bezier(0.22, 1, 0.36, 1) both;
        animation-delay: calc(var(--stagger-i, 0) * 60ms);
    }}
    /* Confidence ring */
    .conf-ring-row {{
        display: flex;
        align-items: center;
        gap: 0.7rem;
        margin-top: 0.45rem;
    }}
    .conf-ring-wrap {{
        position: relative;
        width: 46px;
        height: 46px;
        flex-shrink: 0;
        display: flex;
        align-items: center;
        justify-content: center;
    }}
    .conf-ring-svg {{
        display: block;
    }}
    .conf-ring-arc {{
        animation: oddvaultRingIn 440ms cubic-bezier(0.22, 1, 0.36, 1) both;
    }}
    @keyframes oddvaultRingIn {{
        from {{ opacity: 0.2; transform: scale(0.92); }}
        to {{ opacity: 1; transform: scale(1); }}
    }}
    .conf-ring-label {{
        position: absolute;
        font-family: 'Sora', 'Inter', sans-serif;
        font-size: 0.7rem;
        font-weight: 700;
        color: #F1F5F2;
    }}
    .conf-ring-meta {{
        line-height: 1.3;
    }}
    .conf-ring-title {{
        font-size: 0.8rem;
        font-weight: 600;
        color: #F1F5F2;
    }}
    .conf-ring-sub {{
        font-size: 0.8rem;
        color: #8FA39A;
    }}
    /* Live pulsing green dot & score change flash */
    .live-dot-wrap {{
        position: relative;
        display: inline-flex;
        align-items: center;
        justify-content: center;
        width: 10px;
        height: 10px;
        margin-right: 0.38rem;
        vertical-align: middle;
    }}
    .live-dot-core {{
        width: 7px;
        height: 7px;
        border-radius: 999px;
        background-color: #4ADE80;
    }}
    .live-dot-ring {{
        position: absolute;
        width: 10px;
        height: 10px;
        border-radius: 999px;
        border: 1.5px solid #4ADE80;
        animation: livePulse 480ms ease-out infinite alternate;
    }}
    @keyframes livePulse {{
        from {{ opacity: 0.8; transform: scale(1); }}
        to {{ opacity: 0.15; transform: scale(1.65); }}
    }}
    .score-flash {{
        display: inline-block;
        color: #4ADE80;
        font-weight: 800;
        animation: scoreFlash 460ms ease-out both;
    }}
    @keyframes scoreFlash {{
        0% {{ opacity: 0.45; transform: scale(1.08); }}
        100% {{ opacity: 1; transform: scale(1); }}
    }}
    /* Sport tabs sliding indicator */
    .sport-slider-track {{
        position: relative;
        width: 100%;
        height: 3px;
        background-color: #1F2D26;
        border-radius: 999px;
        overflow: hidden;
        margin: 0.15rem 0 0.85rem 0;
    }}
    .sport-slider-thumb {{
        width: 33.3333%;
        height: 100%;
        background-color: #4ADE80;
        border-radius: 999px;
        animation: sportSlide 280ms cubic-bezier(0.22, 1, 0.36, 1) forwards;
    }}
    @keyframes sportSlide {{
        from {{ transform: translateX(var(--from-x, 0%)); }}
        to {{ transform: translateX(var(--to-x, 0%)); }}
    }}
    /* Skeleton shimmer cards (compositor transform-only) */
    .skeleton-card {{
        padding: 0.95rem 1.1rem;
    }}
    .skel-bar {{
        position: relative;
        overflow: hidden;
        background-color: #1F2D26;
        border-radius: 8px;
        height: 12px;
        margin-bottom: 0.55rem;
    }}
    .skel-bar:last-child {{
        margin-bottom: 0;
    }}
    .skel-sm {{ width: 38%; }}
    .skel-lg {{ width: 76%; height: 16px; }}
    .skel-md {{ width: 54%; }}
    .skel-bar::after {{
        content: "";
        position: absolute;
        inset: 0;
        background: linear-gradient(90deg, rgba(31,45,38,0) 0%, rgba(74,222,128,0.16) 50%, rgba(31,45,38,0) 100%);
        animation: skelSweep 480ms ease-in-out infinite;
    }}
    @keyframes skelSweep {{
        from {{ transform: translateX(-100%); }}
        to {{ transform: translateX(100%); }}
    }}
    .card-title {{
        font-size: 1.05rem;
        font-weight: 700;
        color: #F1F5F2;
        margin-bottom: 0.28rem;
    }}
    .card-meta {{
        font-size: 0.86rem;
        color: #8FA39A;
        margin-bottom: 0.35rem;
    }}
    .card-meta strong {{
        color: #F1F5F2;
    }}
    .pick-line {{
        font-size: 1.1rem;
        font-weight: 700;
        color: #F1F5F2;
        margin: 0.28rem 0;
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: 0.35rem;
    }}
    .badge {{
        display: inline-block;
        padding: 0.22rem 0.62rem;
        border-radius: 999px;
        font-size: 0.76rem;
        font-weight: 700;
        line-height: 1.25;
        letter-spacing: 0.01em;
    }}
    .badge-reliable {{
        background-color: rgba(34, 197, 94, 0.14);
        color: #22C55E;
        border: 1px solid #22C55E;
    }}
    .badge-value {{
        background-color: rgba(74, 222, 128, 0.18);
        color: #4ADE80;
        border: 1px solid #4ADE80;
    }}
    .badge-neutral {{
        background-color: #18221D;
        color: #8FA39A;
        border: 1px solid #1F2D26;
    }}
    .badge-warning {{
        background-color: rgba(245, 158, 11, 0.15);
        color: #F59E0B;
        border: 1px solid #F59E0B;
    }}
    .badge-loss {{
        background-color: rgba(239, 68, 68, 0.16);
        color: #EF4444;
        border: 1px solid #EF4444;
    }}
    .badge-live {{
        background-color: rgba(74, 222, 128, 0.12);
        color: #4ADE80;
        border: 1px solid #22C55E;
    }}
    .badge-finished {{
        background-color: #18221D;
        color: #F1F5F2;
        border: 1px solid #1F2D26;
    }}
    .caution-banner {{
        background-color: rgba(245, 158, 11, 0.10);
        border: 1px solid #F59E0B;
        border-left: 4px solid #F59E0B;
        border-radius: 12px;
        padding: 0.8rem 1rem;
        margin: 0.5rem 0 0.75rem 0;
        color: #F1F5F2;
        font-size: 0.9rem;
    }}
    .caution-banner strong {{
        color: #F59E0B;
    }}
    /* Primary & secondary buttons */
    button[kind="primary"], button[kind="secondary"] {{
        transition: transform 120ms ease, opacity 120ms ease !important;
    }}
    button[kind="primary"]:active, button[kind="secondary"]:active {{
        transform: scale(0.97) !important;
        opacity: 0.92 !important;
    }}
    button[kind="primary"] {{
        background-color: #22C55E !important;
        color: #06110B !important;
        border: 1px solid #22C55E !important;
        font-weight: 700 !important;
        border-radius: 10px !important;
    }}
    button[kind="primary"]:hover {{
        background-color: #4ADE80 !important;
        border-color: #4ADE80 !important;
        color: #06110B !important;
    }}
    button[kind="secondary"] {{
        background-color: #121A16 !important;
        color: #F1F5F2 !important;
        border: 1px solid #1F2D26 !important;
        font-weight: 600 !important;
        border-radius: 10px !important;
    }}
    button[kind="secondary"]:hover {{
        border-color: #22C55E !important;
        color: #4ADE80 !important;
    }}
    /* Selectboxes, expanders, metrics, tables */
    [data-baseweb="select"] > div {{
        background-color: #121A16 !important;
        border-color: #1F2D26 !important;
        color: #F1F5F2 !important;
        border-radius: 10px !important;
    }}
    [data-baseweb="popover"] ul, [data-baseweb="menu"] {{
        background-color: #121A16 !important;
        border: 1px solid #1F2D26 !important;
    }}
    [data-baseweb="menu"] li {{
        color: #F1F5F2 !important;
    }}
    [data-baseweb="menu"] li:hover {{
        background-color: #1F2D26 !important;
    }}
    [data-testid="stExpander"] {{
        background-color: #121A16 !important;
        border: 1px solid #1F2D26 !important;
        border-radius: 12px !important;
    }}
    [data-testid="stMetric"] {{
        background-color: #121A16;
        border: 1px solid #1F2D26;
        border-radius: 12px;
        padding: 0.75rem 0.9rem;
    }}
    [data-testid="stMetricLabel"] p {{
        color: #8FA39A !important;
    }}
    [data-testid="stMetricValue"] {{
        color: #F1F5F2 !important;
        font-family: 'Sora', 'Inter', sans-serif !important;
    }}
    hr {{
        border-color: #1F2D26 !important;
    }}
    .footer-box {{
        background-color: #121A16;
        border: 1px solid #1F2D26;
        border-left: 4px solid #F59E0B;
        border-radius: 12px;
        padding: 0.9rem 1.05rem;
        margin-top: 1.75rem;
        font-size: 0.86rem;
        color: #F1F5F2;
        line-height: 1.5;
    }}
    .footer-brand {{
        font-family: 'Sora', 'Inter', sans-serif;
        font-weight: 700;
        color: #4ADE80;
        margin-bottom: 0.2rem;
    }}
    .footer-box a {{
        color: #F59E0B;
        font-weight: 700;
        text-decoration: underline;
    }}
    @media (max-width: 640px) {{
        .block-container {{
            padding-top: 1rem;
            padding-left: 0.85rem;
            padding-right: 0.85rem;
        }}
        .brand-bar {{
            flex-wrap: wrap;
        }}
        .brand-title {{
            font-size: 1.3rem;
        }}
    }}
    @media (prefers-reduced-motion: reduce) {{
        *, *::before, *::after {{
            animation: none !important;
            transition: none !important;
        }}
        .card:hover, .card:active, button[kind="primary"]:active, button[kind="secondary"]:active {{
            transform: none !important;
        }}
    }}
</style>
""",
    unsafe_allow_html=True,
)

PAGES = ["Picks", "Match", "Results", "Account", "About"]
EXTRA_PAGES = {"legal": "Legal", "admin": "Admin"}
SPORTS = ["Football", "Basketball", "American Football"]
NLRC_HELP_URL = "https://www.nlrc.gov.ng/"


def _oidc_configured() -> bool:
    try:
        return bool(hasattr(st, "secrets") and "auth" in st.secrets and st.secrets["auth"].get("client_id"))
    except Exception:
        return False


def get_signed_in_email() -> str:
    """Safely read verified OIDC user email from st.user without crashing if unconfigured."""
    try:
        if bool(getattr(st.user, "is_logged_in", False)):
            em = getattr(st.user, "email", "")
            return str(em).strip().lower() if em else ""
    except Exception:
        pass
    return ""


def get_current_user_plan() -> dict:
    """Resolve current user's effective tier, token balance, and capabilities strictly from DB state."""
    email = get_signed_in_email()
    if not email:
        return {
            "logged_in": False,
            "email": "",
            "plan": "free",
            "tokens_left": FREE_STARTER_TOKENS,
            "unlimited": False,
            "caps": get_tier_capabilities("free"),
            "user": None,
        }
    user = sync_user_expiry(email)
    if user is None:
        user = get_or_create_user(email, auth_provider="google", accept_terms=False)
    eff = get_effective_plan(user)
    caps = get_tier_capabilities(eff)
    return {
        "logged_in": True,
        "email": email,
        "plan": eff,
        "tokens_left": None if caps.get("unlimited") else int(user.token_balance or 0),
        "unlimited": bool(caps.get("unlimited")),
        "caps": caps,
        "user": user,
    }


def _render_signin_gate_card(action_label: str = "unlock this prediction", key_suffix: str = "gate"):
    """Prompt signed-out visitors on their first prediction with 5 free starter tokens."""
    st.markdown(
        f"""
        <div class="card" style="border-color:#22C55E;">
            <div class="card-meta" style="color:#4ADE80;">Free Starter Access</div>
            <div class="card-title">Sign in to {action_label}</div>
            <div class="card-meta">
                OddVault starts free: new accounts get <strong>{FREE_STARTER_TOKENS} free prediction tokens</strong>
                (no card required). Tokens are never spent on matches with not enough data.
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    agreed = st.checkbox(
        "I am 18+, accept the Terms of Service and Privacy Policy (NDPA), and understand OddVault picks aren't guaranteed.",
        key=f"gate_terms_{key_suffix}",
    )
    c1, c2 = st.columns(2)
    with c1:
        if _oidc_configured():
            if st.button("Sign in with Google (Get 5 Free Tokens)", type="primary", disabled=not agreed, key=f"gate_login_{key_suffix}"):
                st.login()
        else:
            st.info("Google Login activates once `[auth]` is configured in Secrets. Visit **Account** for setup & plans.")
    with c2:
        if st.button("View Plans ($6 · $15 · $25)", key=f"gate_plans_{key_suffix}"):
            st.session_state["active_page"] = "Account"
            st.query_params["page"] = "account"
            st.rerun()


def _unlock_match_access(match_key: str, action_label: str = "unlock this prediction", key_suffix: str = "m") -> dict:
    """Enforce soft sign-in + fair 1-token unlock (0 tokens charged if already unlocked or Vault)."""
    ctx = get_current_user_plan()
    if not ctx["logged_in"]:
        _render_signin_gate_card(action_label=action_label, key_suffix=key_suffix)
        return {"ok": False}

    res = consume_prediction_token(ctx["email"], match_key=match_key)
    if not res["allowed"]:
        st.markdown(
            f'<div class="caution-banner"><strong>Out of prediction tokens (0 left):</strong> {res["reason"]}</div>',
            unsafe_allow_html=True,
        )
        if st.button("Upgrade Plan on Account Page ($6 · $15 · $25)", type="primary", key=f"upg_btn_{key_suffix}"):
            st.session_state["active_page"] = "Account"
            st.query_params["page"] = "account"
            st.rerun()
        return {"ok": False}

    if res.get("unlimited"):
        note = "Vault Unlimited — no token used"
    elif res.get("already_unlocked"):
        note = f"Already unlocked — 0 tokens charged ({res['remaining_tokens']} left)"
    else:
        note = f"1 token used · {res['remaining_tokens']} token(s) left"
    return {"ok": True, "plan": res["plan"], "caps": get_tier_capabilities(res["plan"]), "token_note": note}


def is_online_readonly() -> bool:
    """Detect whether the app is running online (read-only snapshot mode)."""
    if os.getenv("STREAMLIT_CLOUD") == "1" or os.getenv("STREAMLIT_SHARING_MODE") or os.path.exists("/mount/src"):
        return True
    full_db = os.path.join(project_root, "data", "matches.db")
    return not os.path.exists(full_db)


def get_db_path() -> str:
    full_db = os.path.join(project_root, "data", "matches.db")
    snapshot_db = os.path.join(project_root, "data", "snapshot.db")
    if is_online_readonly() and os.path.exists(snapshot_db):
        return snapshot_db
    if os.path.exists(full_db):
        return full_db
    return snapshot_db if os.path.exists(snapshot_db) else full_db


def _badge_html(text: str, tone: str = "neutral") -> str:
    tone_cls = {
        "reliable": "badge-reliable",
        "neutral": "badge-neutral",
        "warning": "badge-warning",
        "loss": "badge-loss",
        "live": "badge-live",
        "finished": "badge-finished",
        "value": "badge-value",
    }.get(tone, "badge-neutral")
    return f'<span class="badge {tone_cls}">{text}</span>'


def render_footer():
    st.markdown(
        f"""
        <div class="footer-box">
            <div class="footer-brand">OddVault — Honest picks. Tested accuracy.</div>
            <strong>18+ Responsible Gambling:</strong> Picks are based on historical patterns, not guarantees.
            Past performance never promises future results. Bet only what you can afford to lose.
            Need support or regulation info in Nigeria? Visit
            <a href="{NLRC_HELP_URL}" target="_blank" rel="noopener noreferrer">National Lottery Regulatory Commission (NLRC)</a>.
            <div style="margin-top:0.4rem; color:#8FA39A; font-size:0.8rem;">
                <a href="?page=legal" target="_self" style="color:#8FA39A;">Terms · Privacy (NDPA) · Refunds</a>
                &nbsp;|&nbsp;
                <a href="?page=admin" target="_self" style="color:#8FA39A;">Admin</a>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_top_nav() -> str:
    alias = {
        "picks": "Picks",
        "top5": "Picks",
        "home": "Picks",
        "match": "Match",
        "predictor": "Match",
        "results": "Results",
        "accuracy": "Results",
        "log": "Results",
        "account": "Account",
        "billing": "Account",
        "subscribe": "Account",
        "legal": "Legal",
        "terms": "Legal",
        "privacy": "Legal",
        "admin": "Admin",
        "about": "About",
    }
    all_valid = set(PAGES) | set(EXTRA_PAGES.values())
    qp = st.query_params.get("page", "")
    if isinstance(qp, list):
        qp = qp[0] if qp else ""
    initial = alias.get(str(qp).strip().lower(), "Picks")
    if "active_page" not in st.session_state:
        st.session_state["active_page"] = initial
    elif qp and alias.get(str(qp).strip().lower()) in all_valid:
        st.session_state["active_page"] = alias[str(qp).strip().lower()]

    user_ctx = get_current_user_plan()
    if not user_ctx["logged_in"]:
        plan_pill = f"Free Preview · {FREE_STARTER_TOKENS} free tokens"
    elif user_ctx["unlimited"]:
        plan_pill = f"{user_ctx['caps']['name']} (Unlimited)"
    else:
        plan_pill = f"{user_ctx['caps']['name']} ({user_ctx['tokens_left']} tokens left)"
    mode_lbl = "Online Snapshot" if is_online_readonly() else "Laptop Mode"
    logo_svg = _read_logo_svg()
    st.markdown(
        f"""
        <div class="brand-bar">
            <div class="brand-left">
                <div class="brand-logo">{logo_svg}</div>
                <div>
                    <div class="brand-title">OddVault</div>
                    <div class="brand-sub">Honest picks. Tested accuracy.</div>
                </div>
            </div>
            <div class="brand-mode-pill">{plan_pill} · {mode_lbl}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    cols = st.columns(len(PAGES))
    for col, page_name in zip(cols, PAGES):
        is_active = st.session_state["active_page"] == page_name
        with col:
            if st.button(
                page_name,
                key=f"nav_{page_name}",
                type="primary" if is_active else "secondary",
                use_container_width=True,
            ):
                st.session_state["active_page"] = page_name
                st.query_params["page"] = page_name.lower()
                st.rerun()

    return st.session_state["active_page"]


def render_sport_tabs(key_prefix: str) -> str:
    if f"{key_prefix}_sport" not in st.session_state:
        st.session_state[f"{key_prefix}_sport"] = "Football"
    if f"{key_prefix}_prev_idx" not in st.session_state:
        st.session_state[f"{key_prefix}_prev_idx"] = 0

    icons = {"Football": "⚽ Football", "Basketball": "🏀 Basketball", "American Football": "🏈 NFL"}
    cur_sport = st.session_state[f"{key_prefix}_sport"]
    cur_idx = SPORTS.index(cur_sport) if cur_sport in SPORTS else 0
    prev_idx = st.session_state.get(f"{key_prefix}_prev_idx", cur_idx)

    cols = st.columns(3)
    for idx, (col, sp) in enumerate(zip(cols, SPORTS)):
        active = cur_sport == sp
        with col:
            if st.button(
                icons[sp],
                key=f"{key_prefix}_tab_{sp}",
                type="primary" if active else "secondary",
                use_container_width=True,
            ):
                st.session_state[f"{key_prefix}_prev_idx"] = cur_idx
                st.session_state[f"{key_prefix}_sport"] = sp
                st.rerun()

    st.markdown(render_sport_slider_html(cur_idx, prev_idx), unsafe_allow_html=True)
    if prev_idx != cur_idx:
        st.session_state[f"{key_prefix}_prev_idx"] = cur_idx
    return st.session_state[f"{key_prefix}_sport"]


# ============================================================
# PAGE 1: PICKS (TODAY'S MATCHES + TOP 5 PICKS)
# ============================================================
def _render_match_detail_panel(card: dict, user_plan: str = "free"):
    st.markdown(f"#### {card['home_team']} vs {card['away_team']}")
    stage_note = f" · {card['stage']}" if card.get("stage") else ""
    leg_note = f" (Leg {card['leg']})" if card.get("leg") else ""
    st.caption(f"{card['league']}{stage_note}{leg_note} · {card['date']} at {card['kickoff_wat']}")

    if card["state"] in ("live", "finished"):
        score_txt = (
            f"Final 90-min score: **{card['home_score']} - {card['away_score']}**"
            if card["home_score"] is not None
            else "Score pending final update"
        )
        badge_txt = "Finished" if card["state"] == "finished" else "Live / Started"
        st.info(f"**{badge_txt}** — Predictions lock at kickoff. {score_txt}")

        if card["saved_picks"]:
            st.markdown("**Saved pre-kickoff prediction(s):**")
            for sp in card["saved_picks"]:
                outcome_badge = ""
                if sp["status"] == "correct":
                    outcome_badge = _badge_html("Right", "reliable")
                elif sp["status"] == "incorrect":
                    outcome_badge = _badge_html("Wrong", "loss")
                else:
                    outcome_badge = _badge_html("Pending result", "neutral")

                odds_txt = f" · Odds {sp['odds']:.2f}" if sp.get("odds") else ""
                st.markdown(
                    f"""
                    <div class="card">
                        <div class="pick-line">{sp['plain_pick']} {outcome_badge}</div>
                        <div class="card-meta">{sp['bet_type_label']} · Confidence {sp['confidence_label']}{odds_txt}</div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
        else:
            st.caption("No prediction was saved for this match before kickoff.")
        return

    if card["state"] == "upcoming" and card.get("not_enough_data_reason"):
        st.warning(f"Not enough data: {card['not_enough_data_reason']}")
        return

    unlock = _unlock_match_access(
        match_key=f"today:{card.get('sport', 'sport')}:{card['match_id']}:{card['date']}",
        action_label="view this match prediction",
        key_suffix=f"td_{card['match_id']}",
    )
    if not unlock["ok"]:
        return

    st.caption(unlock["token_note"])
    allow_val = bool(unlock["caps"].get("allow_value_edges"))

    for p_idx, pred in enumerate(card["predictions"]):
        status_badge = _badge_html("Reliable", "reliable") if pred["qualified"] else _badge_html("Not reliable yet", "neutral")
        val_badge = _badge_html("Top value", "value") if (allow_val and pred["qualified"] and pred.get("is_value")) else ""
        odds_txt = f"Odds: <strong>{count_up_span(pred['odds'], decimals=2)}</strong>" if pred.get("odds") else "Odds: N/A"
        ring_html = render_confidence_ring_html(
            prob=pred.get("model_prob") or pred.get("confidence", 0.5),
            tested_accuracy=pred.get("tested_accuracy"),
            sample_size=pred.get("sample_size", 0),
            is_premium_value=(allow_val and pred["qualified"] and pred.get("is_value")),
        )

        st.markdown(
            f"""
            <div class="card oddvault-enter" style="--stagger-i:{min(p_idx, 5)};">
                <div class="card-meta">{pred['bet_type_label']}</div>
                <div class="pick-line">{pred['plain_pick']} {status_badge}{val_badge}</div>
                <div class="card-meta">Confidence: <strong>{pred['confidence_label']}</strong> · {odds_txt}</div>
                {ring_html}
            </div>
            """,
            unsafe_allow_html=True,
        )
        with st.expander("Why this pick?"):
            acc_pct = f"{pred['tested_accuracy']:.1%}" if pred.get("sample_size") else "Not tested yet"
            st.markdown(
                f"- **Tested accuracy:** {acc_pct} ({pred.get('sample_size', 0)} past games)",
                help="Accuracy measured strictly on older matches before making picks, compared against guessing the most common result.",
            )
            if pred.get("bookmaker_prob") is not None:
                if allow_val:
                    st.markdown(
                        f"- **Bookmaker implied chance:** {pred['bookmaker_prob']:.1%} (edge: {pred['value_edge']:+.1%})",
                        help="Bookmaker odds converted to a fair percentage after removing bookmaker profit margin. Value Picks have at least +5% edge.",
                    )
                else:
                    st.caption("Top value bookmaker edge details are unlocked on Pro ($15) & Vault ($25).")
            for reason in pred["reasons"]:
                st.markdown(f"- {reason}")
            if card.get("home_form") or card.get("away_form"):
                st.markdown("**Recent form (across all competitions):**")
                if card.get("home_form"):
                    st.markdown(f"- {card['home_team']}: {card['home_form']}")
                if card.get("away_form"):
                    st.markdown(f"- {card['away_team']}: {card['away_form']}")


def _render_today_section(db_path: str, sport: str, user_plan: str = "free"):
    today_wat = now_wat().date()
    day_options = {
        f"Today ({today_wat.strftime('%a %d %b')})": today_wat,
        f"Tomorrow ({(today_wat + timedelta(days=1)).strftime('%a %d %b')})": today_wat + timedelta(days=1),
        f"Day after ({(today_wat + timedelta(days=2)).strftime('%a %d %b')})": today_wat + timedelta(days=2),
    }

    c_day, c_league = st.columns([1.2, 1.3])
    with c_day:
        chosen_day_lbl = st.selectbox("Day", list(day_options.keys()), key="picks_day_sel")
    target_dt = day_options[chosen_day_lbl]

    skel = st.empty()
    skel.markdown(render_skeleton_cards_html(3), unsafe_allow_html=True)

    # Preview available leagues for selected sport/date
    pre_view = build_today_matches_view(
        db_path=db_path,
        sport=sport,
        target_date=target_dt,
        league_filter=None,
        allow_log=False,
    )
    league_choices = ["All Leagues"] + pre_view["leagues"]
    with c_league:
        chosen_league = st.selectbox("League", league_choices, key=f"picks_league_{sport}")

    view = build_today_matches_view(
        db_path=db_path,
        sport=sport,
        target_date=target_dt,
        league_filter=chosen_league,
        allow_log=not is_online_readonly(),
    )
    skel.empty()

    st.subheader("Today's Matches")
    page_status = get_picks_page_status(db_path=db_path, sport=sport, days_ahead=7)
    if not view["all_cards"]:
        qual_str = ", ".join(page_status["qualified_labels"]) if page_status["qualified_labels"] else "None yet"
        next_str = (
            ", ".join(d.strftime("%a %d %b") for d in view["next_dates"][:3])
            if view["next_dates"]
            else "None loaded"
        )
        st.markdown(
            f"""
            <div class="card">
                <div class="card-meta">No {sport} fixtures saved for {target_dt.strftime('%A %d %b')}</div>
                <div class="card-title">{page_status['reason']}</div>
                <div class="card-meta" style="margin-top:0.4rem;">
                    <strong>Next 7 days saved:</strong> {page_status['upcoming_count']} match(es) ·
                    <strong>With enough data:</strong> {page_status['with_data_count']} ·
                    <strong>Qualified markets:</strong> {qual_str} ·
                    <strong>Next matchdays:</strong> {next_str}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        return

    selected_id = st.session_state.get("selected_today_match_id")
    prev_scores = st.session_state.setdefault("prev_match_scores", {})

    def _draw_match_group(title: str, group_cards: list, base_idx: int = 0):
        if not group_cards:
            return
        st.markdown(f"**{title}**")
        for g_idx, c in enumerate(group_cards):
            if c.get("badge_tone") == "live":
                badge_html = render_live_badge_html(c["badge"])
            else:
                badge_html = _badge_html(c["badge"], c["badge_tone"])
            val_badge_html = (
                _badge_html("Top value", "value")
                if (get_tier_capabilities(user_plan).get("allow_value_edges") and c.get("has_value"))
                else ""
            )

            m_key = f"{sport}:{c['match_id']}"
            cur_sc = (c.get("home_score"), c.get("away_score"))
            changed = m_key in prev_scores and prev_scores[m_key] != cur_sc and cur_sc[0] is not None
            prev_scores[m_key] = cur_sc

            if c["home_score"] is not None:
                raw_score = f"{c['home_score']} - {c['away_score']}"
                score_or_time = f'<span class="score-flash">{raw_score}</span>' if changed else raw_score
            else:
                score_or_time = c["kickoff_wat"]
            best_txt = ""
            if c.get("best_pick"):
                best_txt = f"Best look: {c['best_pick']['plain_pick']} ({c['best_pick']['confidence_label']})"
            elif c["state"] in ("live", "finished") and c["saved_picks"]:
                best_txt = f"Saved before kickoff: {c['saved_picks'][0]['plain_pick']}"

            col_info, col_btn = st.columns([3.2, 1])
            with col_info:
                st.markdown(
                    f"""
                    <div class="card oddvault-enter" style="--stagger-i:{min(base_idx + g_idx, 5)};">
                        <div class="card-meta">{c['league']} · {score_or_time}</div>
                        <div class="card-title">{c['home_team']} vs {c['away_team']}</div>
                        <div>{badge_html}{val_badge_html}</div>
                        {"<div class='card-meta' style='margin-top:0.35rem;'>" + best_txt + "</div>" if best_txt else ""}
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
            with col_btn:
                is_open = selected_id == (sport, c["match_id"])
                lbl = "Hide" if is_open else "Open"
                if st.button(lbl, key=f"open_{sport}_{c['match_id']}", use_container_width=True):
                    st.session_state["selected_today_match_id"] = None if is_open else (sport, c["match_id"])
                    st.rerun()

            if selected_id == (sport, c["match_id"]):
                _render_match_detail_panel(c, user_plan=user_plan)

    _draw_match_group("Recommended", view["recommended"], base_idx=0)
    _draw_match_group("Other matches", view["other"], base_idx=len(view["recommended"]))


def _render_top5_cards(db_path: str, sport: str, user_plan: str = "free"):
    st.markdown("---")
    st.subheader("Top Qualified Picks (Next 7 Days)")
    allow_log = not is_online_readonly()

    skel = st.empty()
    skel.markdown(render_skeleton_cards_html(2), unsafe_allow_html=True)
    if sport == "Football":
        raw_picks = find_top_picks(db_path, days_ahead=7, log_predictions=allow_log)
    elif sport == "Basketball":
        raw_picks = find_top_basketball_picks(db_path, days_ahead=7, log_predictions=allow_log)
    else:
        raw_picks = find_top_nfl_picks(db_path, days_ahead=7, log_predictions=allow_log)
    skel.empty()

    gated = gate_picks_for_plan(raw_picks, plan=user_plan)
    picks = gated["visible_picks"]
    allow_val = not gated["value_locked"]

    if gated["value_locked"]:
        tier_lbl = get_tier_capabilities(user_plan)["name"]
        lim = get_tier_capabilities(user_plan).get("daily_pick_limit") or FREE_DAILY_PICK_LIMIT
        extra_note = (
            f" ({gated['hidden_count']} more pick(s) and Top value edges locked on {tier_lbl})"
            if raw_picks
            else ""
        )
        st.caption(
            f"{tier_lbl} Plan includes up to {lim} qualified picks per day.{extra_note} "
            "Upgrade to Pro ($15) or Vault ($25) in Test Mode on Account to unlock all picks and Top value edges."
        )

    if not picks:
        st_info = get_picks_page_status(db_path=db_path, sport=sport, days_ahead=7)
        qual_str = ", ".join(st_info["qualified_labels"]) if st_info["qualified_labels"] else "None yet"
        st.markdown(
            f"""
            <div class="card">
                <div class="card-meta">Why Top Qualified Picks is empty ({sport})</div>
                <div class="card-title">{st_info['reason']}</div>
                <div class="card-meta" style="margin-top:0.4rem;">
                    <strong>Upcoming matches (next 7 days):</strong> {st_info['upcoming_count']} ·
                    <strong>With enough team data:</strong> {st_info['with_data_count']} ·
                    <strong>Qualified bet types:</strong> {qual_str}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        return

    for idx, pick in enumerate(picks, 1):
        teams = pick["match"].split(" vs ", 1)
        home_t = teams[0] if len(teams) == 2 else "Home"
        away_t = teams[1] if len(teams) == 2 else "Away"
        plain_pick = format_plain_english_pick(pick["type"], pick["pick"], home_t, away_t)
        prob = pick.get("model_prob", pick["confidence"])
        conf_lbl = format_confidence_label(prob)
        odds_txt = f"Odds: <strong>{count_up_span(pick['odds'], decimals=2)}</strong>" if pick.get("odds") else "Odds: N/A"
        is_top_val = (allow_val and pick.get("is_value"))
        val_badge = _badge_html("Top value", "value") if is_top_val else ""
        rel_badge = _badge_html("Reliable", "reliable")
        ring_html = render_confidence_ring_html(
            prob=prob,
            tested_accuracy=pick.get("tested_accuracy"),
            sample_size=pick.get("sample_size", 0),
            is_premium_value=is_top_val,
        )

        st.markdown(
            f"""
            <div class="card oddvault-enter" style="--stagger-i:{min(idx - 1, 5)};">
                <div class="card-meta">{idx}. {pick.get('league', sport)} · {pick['date']} {pick.get('time') or ''}</div>
                <div class="card-title">{pick['match']}</div>
                <div class="pick-line">{plain_pick} {rel_badge}{val_badge}</div>
                <div class="card-meta">Confidence: <strong>{conf_lbl}</strong> · {odds_txt}</div>
                {ring_html}
            </div>
            """,
            unsafe_allow_html=True,
        )
        with st.expander("Why this pick?"):
            st.markdown(
                f"- **Tested accuracy:** {pick['tested_accuracy']:.1%} ({pick['sample_size']} historical games)",
                help="Out-of-sample test accuracy using prior-only team form.",
            )
            if allow_val and pick.get("bookmaker_prob") is not None:
                st.markdown(
                    f"- **Bookmaker implied chance:** {pick['bookmaker_prob']:.1%} (value edge: {pick['value_edge']:+.1%})",
                    help="Difference between our model's calibrated chance and bookmaker fair odds.",
                )
            elif pick.get("is_value_redacted"):
                st.caption("Top value edge calculation is unlocked on Pro ($15) & Vault ($25).")
            for r in pick["reasons"]:
                st.markdown(f"- {r}")


def render_picks_page():
    sport = render_sport_tabs("picks")
    db_path = get_db_path()
    eff_plan = get_current_user_plan()["plan"]
    _render_today_section(db_path, sport, user_plan=eff_plan)
    _render_top5_cards(db_path, sport, user_plan=eff_plan)


# ============================================================
# PAGE 2: MATCH PREDICTOR
# ============================================================
def render_match_page():
    sport = render_sport_tabs("match")
    db_path = get_db_path()
    session = get_session(db_path)

    if sport == "Football":
        model_cls = Match
    elif sport == "Basketball":
        model_cls = BasketballMatch
    else:
        model_cls = AmericanFootballMatch

    league_names = sorted({r[0] for r in session.query(model_cls.league).distinct().all() if r[0]})
    if not league_names:
        session.close()
        st.info(f"No {sport} matches saved yet.")
        return

    c_lg, c_home, c_away, c_go = st.columns([1.2, 1.3, 1.3, 0.9])
    with c_lg:
        selected_league = st.selectbox("League", league_names, key=f"mp_league_{sport}")

    h_teams = {r[0] for r in session.query(model_cls.home_team).filter(model_cls.league == selected_league).distinct().all()}
    a_teams = {r[0] for r in session.query(model_cls.away_team).filter(model_cls.league == selected_league).distinct().all()}
    team_names = sorted(h_teams | a_teams)

    with c_home:
        home_team = st.selectbox("Home team", team_names, key=f"mp_home_{sport}_{selected_league}")
    with c_away:
        away_choices = [t for t in team_names if t != home_team] or team_names
        away_team = st.selectbox("Away team", away_choices, key=f"mp_away_{sport}_{selected_league}")
    with c_go:
        st.markdown("<div style='height:1.75rem'></div>", unsafe_allow_html=True)
        run_btn = st.button("Predict", type="primary", use_container_width=True, key="mp_predict_btn")

    session.close()

    state_key = f"mp_active_{sport}_{selected_league}_{home_team}_{away_team}"
    if run_btn:
        st.session_state["mp_last_selection"] = state_key

    # Auto-render once Predict has been clicked (or preserve result across interactions)
    if st.session_state.get("mp_last_selection") != state_key and not run_btn:
        st.info("Choose a league and two teams, then tap **Predict**.")
        return

    if home_team == away_team:
        st.warning("Pick two different teams to compare.")
        return

    if sport == "Football":
        _render_football_match_detail(db_path, selected_league, home_team, away_team)
    elif sport == "Basketball":
        _render_basketball_match_detail(db_path, selected_league, home_team, away_team)
    else:
        _render_nfl_match_detail(db_path, selected_league, home_team, away_team)


def _render_football_match_detail(db_path: str, league: str, home_team: str, away_team: str):
    skel = st.empty()
    skel.markdown(render_skeleton_cards_html(2), unsafe_allow_html=True)
    session = get_session(db_path)
    upcoming = session.query(Match).filter(
        Match.home_team == home_team,
        Match.away_team == away_team,
        Match.home_score.is_(None),
    ).order_by(Match.match_date.asc()).first()

    ref_date = upcoming.match_date if upcoming and upcoming.match_date else date.today() + timedelta(days=1)
    probe = upcoming or Match(
        league=league,
        season=str(date.today().year),
        match_date=ref_date,
        home_team=home_team,
        away_team=away_team,
    )
    calc = TeamStatsCalculator(db_path)
    hs, as_ = calc.compute_team_stats_for_match(probe)
    calc.close()

    h2h = session.query(Match).filter(
        ((Match.home_team == home_team) & (Match.away_team == away_team))
        | ((Match.home_team == away_team) & (Match.away_team == home_team)),
        Match.home_score.isnot(None),
    ).order_by(Match.match_date.desc()).limit(5).all()
    session.close()

    if not hs or not as_ or hs.has_enough_data_l5 != 1 or as_.has_enough_data_l5 != 1:
        skel.empty()
        st.warning(
            f"Not enough data yet ({home_team}: {hs.prior_matches_count if hs else 0} prior matches, "
            f"{away_team}: {as_.prior_matches_count if as_ else 0} prior matches; need 5+ across all competitions)."
        )
        return

    skel.empty()
    unlock = _unlock_match_access(
        match_key=f"mp:football:{league}:{home_team}:{away_team}:{ref_date.isoformat()}",
        action_label="generate this Football prediction",
        key_suffix=f"fb_{league}_{home_team}_{away_team}",
    )
    if not unlock["ok"]:
        return

    allow_val = bool(unlock["caps"].get("allow_value_edges"))
    st.caption(unlock["token_note"])

    is_ucl = (league == "Champions League")
    bt_data = (load_ucl_backtest_results() if is_ucl else load_backtest_results()) or {}
    results = bt_data.get("results", {})
    baselines = bt_data.get("baselines", {})
    cal = bt_data.get("calibration", {})

    engine = BacktestEngine(db_path)
    ctx = engine.predictor.get_match_context(upcoming or probe, hs, as_)
    preds = engine.predictor.make_all_predictions(hs, as_, match_context=ctx)
    engine.close()

    enriched = []
    for p in preds:
        bt = p["type"]
        res = results.get(bt, {})
        qual = res.get("qualified", False)
        prob = get_calibrated_prob(bt, p["confidence"], cal)
        odds, bm_prob = get_pick_odds_and_bookmaker_prob(upcoming, bt, p["pick"])
        enriched.append({
            **p,
            "plain_pick": format_plain_english_pick(bt, p["pick"], home_team, away_team),
            "bet_label": format_bet_type_label(bt),
            "prob": prob,
            "conf_lbl": format_confidence_label(prob),
            "qualified": qual,
            "tested_accuracy": res.get("accuracy", 0.0),
            "sample_size": res.get("total", 0),
            "baseline": baselines.get(bt, {}).get("accuracy", 0.0),
            "odds": odds,
            "bm_prob": bm_prob,
            "edge": value_edge(prob, bm_prob) if bm_prob is not None else None,
        })

    qual_list = [x for x in enriched if x["qualified"]]
    mw = next((x for x in enriched if x["type"] == "match_winner"), enriched[0])
    headline = qual_list[0] if qual_list else mw

    badge = _badge_html("Reliable", "reliable") if headline["qualified"] else _badge_html("Not reliable yet", "neutral")
    val_headline_badge = (
        _badge_html("Top value", "value")
        if (allow_val and headline["qualified"] and headline.get("edge") is not None and headline["edge"] >= VALUE_THRESHOLD)
        else ""
    )
    ring_html = render_confidence_ring_html(
        prob=headline.get("prob", headline["confidence"]),
        tested_accuracy=headline.get("tested_accuracy"),
        sample_size=headline.get("sample_size", 0),
        is_premium_value=bool(val_headline_badge),
    )
    st.markdown(
        f"""
        <div class="card oddvault-enter" style="--stagger-i:0;">
            <div class="card-meta">{league} · Quick Summary</div>
            <div class="card-title">Favoured lean: {mw['plain_pick']}</div>
            <div class="pick-line">Best look: {headline['plain_pick']} {badge}{val_headline_badge}</div>
            <div class="card-meta">Confidence: <strong>{headline['conf_lbl']}</strong></div>
            {ring_html}
        </div>
        """,
        unsafe_allow_html=True,
    )

    with st.expander("All bet types & reasoning"):
        for item in enriched:
            b_html = _badge_html("Reliable", "reliable") if item["qualified"] else _badge_html("Not reliable yet", "neutral")
            v_html = (
                _badge_html("Top value", "value")
                if (allow_val and item["qualified"] and item.get("edge") is not None and item["edge"] >= VALUE_THRESHOLD)
                else ""
            )
            odds_txt = f" · Odds {item['odds']:.2f}" if item["odds"] else ""
            st.markdown(
                f"**{item['bet_label']}:** {item['plain_pick']} {b_html}{v_html} — Confidence {item['conf_lbl']}{odds_txt}",
                unsafe_allow_html=True,
            )
            st.caption(f"Tested accuracy: {item['tested_accuracy']:.1%} ({item['sample_size']} games) · Baseline: {item['baseline']:.1%}")
            for r in item["reasons"]:
                st.markdown(f"- {r}")

    with st.expander("Team form & stats (last 5 games across all competitions)"):
        c1, c2 = st.columns(2)
        with c1:
            st.markdown(f"**{home_team} (Home)**")
            st.write(f"Record: {hs.l5_wins}W-{hs.l5_draws}D-{hs.l5_losses}L")
            st.write(f"Avg goals: {(hs.l5_goals_for or 0):.2f} for / {(hs.l5_goals_against or 0):.2f} against")
            st.write(f"Avg shots on target: {(hs.l5_shots_on_target_for or 0):.1f}")
            if getattr(hs, "days_rest", None) is not None:
                st.write(f"Rest since last match: {hs.days_rest} day(s)")
        with c2:
            st.markdown(f"**{away_team} (Away)**")
            st.write(f"Record: {as_.l5_wins}W-{as_.l5_draws}D-{as_.l5_losses}L")
            st.write(f"Avg goals: {(as_.l5_goals_for or 0):.2f} for / {(as_.l5_goals_against or 0):.2f} against")
            st.write(f"Avg shots on target: {(as_.l5_shots_on_target_for or 0):.1f}")
            if getattr(as_, "days_rest", None) is not None:
                st.write(f"Rest since last match: {as_.days_rest} day(s)")

    with st.expander("Head-to-Head"):
        if h2h:
            for m in h2h:
                st.markdown(f"- {m.match_date} ({m.league}): {m.home_team} **{m.home_score}-{m.away_score}** {m.away_team}")
        else:
            st.write("No previous head-to-head matches in the database.")


def _render_basketball_match_detail(db_path: str, league: str, home_team: str, away_team: str):
    session = get_session(db_path)
    hl = session.query(BasketballMatch).filter(
        BasketballMatch.league == league,
        (BasketballMatch.home_team == home_team) | (BasketballMatch.away_team == home_team),
        BasketballMatch.home_score.isnot(None),
    ).order_by(BasketballMatch.match_date.desc()).first()
    al = session.query(BasketballMatch).filter(
        BasketballMatch.league == league,
        (BasketballMatch.home_team == away_team) | (BasketballMatch.away_team == away_team),
        BasketballMatch.home_score.isnot(None),
    ).order_by(BasketballMatch.match_date.desc()).first()
    if not hl or not al:
        session.close()
        st.warning("Not enough completed games for one or both teams.")
        return

    hs = session.query(BasketballTeamGameStats).filter(
        BasketballTeamGameStats.match_id == hl.id, BasketballTeamGameStats.team_name == home_team
    ).first()
    as_ = session.query(BasketballTeamGameStats).filter(
        BasketballTeamGameStats.match_id == al.id, BasketballTeamGameStats.team_name == away_team
    ).first()
    session.close()

    if not hs or not as_ or hs.has_enough_data_l5 != 1 or as_.has_enough_data_l5 != 1:
        st.warning("Not enough data yet (need at least 5 prior games for both teams).")
        return

    unlock = _unlock_match_access(
        match_key=f"mp:basketball:{league}:{home_team}:{away_team}:{date.today().isoformat()}",
        action_label="generate this Basketball prediction",
        key_suffix=f"bb_{league}_{home_team}_{away_team}",
    )
    if not unlock["ok"]:
        return
    st.caption(unlock["token_note"])

    bt_data = load_basketball_backtest_results() or {}
    results = bt_data.get("results", {})
    s_line = bt_data.get("spread_line", DEFAULT_SPREAD_LINE)
    t_line = bt_data.get("total_line", DEFAULT_TOTAL_LINE)

    eng = BasketballBacktestEngine(db_path)
    preds = eng.predictor.make_all_predictions(hs, as_, spread_line=s_line, total_line=t_line)
    eng.close()

    gw = preds[0]
    gw_res = results.get(gw["type"], {})
    gw_qual = gw_res.get("qualified", False)
    badge = _badge_html("Reliable", "reliable") if gw_qual else _badge_html("Not reliable yet", "neutral")
    ring_html = render_confidence_ring_html(
        prob=gw["confidence"],
        tested_accuracy=gw_res.get("accuracy"),
        sample_size=gw_res.get("total", 0),
    )
    st.markdown(
        f"""
        <div class="card oddvault-enter" style="--stagger-i:0;">
            <div class="card-meta">{league} · Quick Summary</div>
            <div class="pick-line">{format_plain_english_pick(gw['type'], gw['pick'], home_team, away_team)} {badge}</div>
            <div class="card-meta">Confidence: <strong>{format_confidence_label(gw['confidence'])}</strong></div>
            {ring_html}
        </div>
        """,
        unsafe_allow_html=True,
    )

    with st.expander("All bet types & reasoning"):
        for p in preds:
            res = results.get(p["type"], {})
            b_html = _badge_html("Reliable", "reliable") if res.get("qualified") else _badge_html("Not reliable yet", "neutral")
            st.markdown(
                f"**{format_bet_type_label(p['type'])}:** {format_plain_english_pick(p['type'], p['pick'], home_team, away_team)} {b_html} — Confidence {format_confidence_label(p['confidence'])}",
                unsafe_allow_html=True,
            )
            for r in p["reasons"]:
                st.markdown(f"- {r}")

    with st.expander("Team form & box score averages (Last 5 games)"):
        c1, c2 = st.columns(2)
        with c1:
            st.markdown(f"**{home_team}**")
            st.write(f"Record: {hs.l5_wins}W-{hs.l5_losses}L | PTS: {hs.l5_pts_for or 0:.1f} for / {hs.l5_pts_against or 0:.1f} against")
            st.write(f"FG%: {(hs.l5_fg_pct or 0):.1%} | 3P%: {(hs.l5_3p_pct or 0):.1%}")
        with c2:
            st.markdown(f"**{away_team}**")
            st.write(f"Record: {as_.l5_wins}W-{as_.l5_losses}L | PTS: {as_.l5_pts_for or 0:.1f} for / {as_.l5_pts_against or 0:.1f} against")
            st.write(f"FG%: {(as_.l5_fg_pct or 0):.1%} | 3P%: {(as_.l5_3p_pct or 0):.1%}")


def _render_nfl_match_detail(db_path: str, league: str, home_team: str, away_team: str):
    session = get_session(db_path)
    hl = session.query(AmericanFootballMatch).filter(
        AmericanFootballMatch.league == league,
        (AmericanFootballMatch.home_team == home_team) | (AmericanFootballMatch.away_team == home_team),
        AmericanFootballMatch.home_score.isnot(None),
    ).order_by(AmericanFootballMatch.match_date.desc()).first()
    al = session.query(AmericanFootballMatch).filter(
        AmericanFootballMatch.league == league,
        (AmericanFootballMatch.home_team == away_team) | (AmericanFootballMatch.away_team == away_team),
        AmericanFootballMatch.home_score.isnot(None),
    ).order_by(AmericanFootballMatch.match_date.desc()).first()
    if not hl or not al:
        session.close()
        st.warning("Not enough completed games for one or both teams.")
        return

    hs = session.query(AmericanFootballTeamGameStats).filter(
        AmericanFootballTeamGameStats.match_id == hl.id, AmericanFootballTeamGameStats.team_name == home_team
    ).first()
    as_ = session.query(AmericanFootballTeamGameStats).filter(
        AmericanFootballTeamGameStats.match_id == al.id, AmericanFootballTeamGameStats.team_name == away_team
    ).first()
    session.close()

    if not hs or not as_ or hs.has_enough_data_l3 != 1 or as_.has_enough_data_l3 != 1:
        st.warning("Not enough data yet (need at least 3 earlier games in the same season).")
        return

    unlock = _unlock_match_access(
        match_key=f"mp:nfl:{league}:{home_team}:{away_team}:{date.today().isoformat()}",
        action_label="generate this NFL prediction",
        key_suffix=f"nfl_{league}_{home_team}_{away_team}",
    )
    if not unlock["ok"]:
        return
    st.caption(unlock["token_note"])

    bt_data = load_nfl_backtest_results() or {}
    results = bt_data.get("results", {})
    eng = AmericanFootballBacktestEngine(db_path)
    preds = eng.predictor.make_all_predictions(hs, as_, spread_line=DEFAULT_NFL_SPREAD_LINE, total_line=DEFAULT_NFL_TOTAL_LINE)
    eng.close()

    gw = preds[0]
    gw_res = results.get(gw["type"], {})
    gw_qual = gw_res.get("qualified", False)
    badge = _badge_html("Reliable", "reliable") if gw_qual else _badge_html("Not reliable yet", "neutral")
    ring_html = render_confidence_ring_html(
        prob=gw["confidence"],
        tested_accuracy=gw_res.get("accuracy"),
        sample_size=gw_res.get("total", 0),
    )
    st.markdown(
        f"""
        <div class="card oddvault-enter" style="--stagger-i:0;">
            <div class="card-meta">{league} · Quick Summary</div>
            <div class="pick-line">{format_plain_english_pick(gw['type'], gw['pick'], home_team, away_team)} {badge}</div>
            <div class="card-meta">Confidence: <strong>{format_confidence_label(gw['confidence'])}</strong></div>
            {ring_html}
        </div>
        """,
        unsafe_allow_html=True,
    )

    with st.expander("All bet types & reasoning"):
        for p in preds:
            res = results.get(p["type"], {})
            b_html = _badge_html("Reliable", "reliable") if res.get("qualified") else _badge_html("Not reliable yet", "neutral")
            st.markdown(
                f"**{format_bet_type_label(p['type'])}:** {format_plain_english_pick(p['type'], p['pick'], home_team, away_team)} {b_html} — Confidence {format_confidence_label(p['confidence'])}",
                unsafe_allow_html=True,
            )
            for r in p["reasons"]:
                st.markdown(f"- {r}")

    with st.expander("Team stats (Same season, prior games only)"):
        c1, c2 = st.columns(2)
        with c1:
            st.markdown(f"**{home_team}**")
            st.write(f"Season: {hs.season_wins}W-{hs.season_losses}L | L3 PTS: {hs.l3_pts_for or 0:.1f} for / {hs.l3_pts_against or 0:.1f} against")
            st.write(f"L5 Total Yards: {hs.l5_total_yards or 0:.0f}")
        with c2:
            st.markdown(f"**{away_team}**")
            st.write(f"Season: {as_.season_wins}W-{as_.season_losses}L | L3 PTS: {as_.l3_pts_for or 0:.1f} for / {as_.l3_pts_against or 0:.1f} against")
            st.write(f"L5 Total Yards: {as_.l5_total_yards or 0:.0f}")


# ============================================================
# PAGE 3: RESULTS (REAL FORWARD PREDICTIONS + BACKTEST COMPARISON)
# ============================================================
def render_results_page():
    st.subheader("Real Prediction Results")
    st.caption("Only picks saved before kickoff are counted here, compared side-by-side with historical backtest results.")

    last_run = load_last_run_status()
    if last_run:
        run_status = last_run.get("status", "unknown")
        run_ts = last_run.get("timestamp", "Unknown time")
        if run_status == "failed":
            err_raw = last_run.get("error") or "Unknown error"
            short_err = err_raw if len(err_raw) <= 140 else err_raw[:140].rstrip() + "..."
            st.error(f"Last automatic run failed ({run_ts}) — {short_err}")
            if len(err_raw) > 140:
                with st.expander("Full run error details"):
                    st.write(err_raw)
        elif run_status == "stopped_limit":
            st.markdown(
                f'<div class="caution-banner"><strong>Paused at API limit:</strong> Last daily run stopped politely at the 90/day API limit ({run_ts}).</div>',
                unsafe_allow_html=True,
            )
        else:
            st.success(f"Last daily update succeeded ({run_ts}).")
        if last_run.get("ucl_progress"):
            st.info(f"Champions League progress: {last_run['ucl_progress']}")

    period = st.radio(
        "Show picks from",
        ["All Time", "Last 7 Days", "Last 30 Days"],
        horizontal=True,
        key="results_period",
    )
    days_back = 7 if "7 Days" in period else (30 if "30 Days" in period else None)

    db_path = get_db_path()
    skel = st.empty()
    skel.markdown(render_skeleton_cards_html(2), unsafe_allow_html=True)
    report = build_weekly_report(db_path=db_path, days_back=days_back)
    skel.empty()
    ov = report["overall"]

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        st.metric("Picks Made", ov["resolved"])
    with c2:
        st.metric("Right Picks", ov["correct"])
    with c3:
        st.metric("Real Accuracy", f"{ov['accuracy']:.1%}" if ov["resolved"] else "N/A")
    with c4:
        st.metric("Pending", ov["pending"])

    # One simple chart
    vp = report["value_pnl"]
    if vp["curve"]:
        curve_df = pd.DataFrame(vp["curve"])
        fig = go.Figure()
        fig.add_trace(
            go.Scatter(
                x=curve_df["bet_number"],
                y=curve_df["cumulative_profit"],
                mode="lines+markers",
                name="Profit / Loss (units)",
                line=dict(color="#22C55E", width=3),
                marker=dict(color="#4ADE80", size=7),
            )
        )
        fig.add_hline(y=0, line_dash="dash", line_color="#8FA39A", annotation_text="Break-even")
        fig.update_layout(
            height=300,
            title="Running Value Picks Profit / Loss (1 unit stake)",
            xaxis_title="Settled Value Bet #",
            yaxis_title="Profit / Loss (units)",
            paper_bgcolor="#121A16",
            plot_bgcolor="#121A16",
            font=dict(color="#F1F5F2", family="Inter, sans-serif"),
            xaxis=dict(gridcolor="#1F2D26", zerolinecolor="#1F2D26"),
            yaxis=dict(gridcolor="#1F2D26", zerolinecolor="#1F2D26"),
            margin=dict(t=46, b=34, l=24, r=24),
        )
        st.plotly_chart(fig, use_container_width=True)
    else:
        chart_rows = []
        for item in report["by_sport_bet"]:
            if item["backtest_accuracy"] is not None:
                chart_rows.append({
                    "Category": f"{item['sport'].replace('_', ' ').title()} · {item['bet_type'].replace('_', ' ').title()}",
                    "Backtest Accuracy": item["backtest_accuracy"],
                })
        if chart_rows:
            fig = px.bar(
                pd.DataFrame(chart_rows),
                x="Category",
                y="Backtest Accuracy",
                title="Historical Backtest Accuracy by Qualified Bet Type (Live Forward Picks Populate Over Time)",
                color_discrete_sequence=["#22C55E"],
            )
            fig.add_hline(y=0.60, line_dash="dash", line_color="#EF4444", annotation_text="60% rule")
            fig.update_layout(
                height=300,
                yaxis_tickformat=".0%",
                paper_bgcolor="#121A16",
                plot_bgcolor="#121A16",
                font=dict(color="#F1F5F2", family="Inter, sans-serif"),
                xaxis=dict(gridcolor="#1F2D26"),
                yaxis=dict(gridcolor="#1F2D26"),
                margin=dict(t=46, b=34, l=24, r=24),
            )
            st.plotly_chart(fig, use_container_width=True)

    # Details table underneath (Real vs Backtest side-by-side)
    st.markdown("**Details: Real Accuracy vs. Backtest Accuracy**")
    rows = []
    for item in report["by_sport_bet"]:
        if item["resolved"] == 0 and item["pending"] == 0 and not item["backtest_qualified"]:
            continue
        rows.append({
            "Sport": item["sport"].replace("_", " ").title(),
            "Bet Type": format_bet_type_label(item["bet_type"]),
            "Picks": item["resolved"],
            "Right": item["correct"],
            "Real Accuracy": f"{item['real_accuracy']:.1%}" if item["real_accuracy"] is not None else "Pending",
            "Backtest Accuracy": f"{item['backtest_accuracy']:.1%}" if item["backtest_accuracy"] is not None else "—",
            "Top 5 Status": item["control_status"],
        })

    ucl_bt = load_ucl_backtest_results()
    if ucl_bt:
        ucl_dc = (ucl_bt.get("results") or {}).get("double_chance", {})
        rows.append({
            "Sport": "Football (Champions League)",
            "Bet Type": "Win or Draw (Double Chance)",
            "Picks": 0,
            "Right": 0,
            "Real Accuracy": "Pending",
            "Backtest Accuracy": f"{ucl_dc.get('accuracy', 0):.1%} ({ucl_dc.get('total', 0)} games)" if ucl_dc else "Not reliable yet",
            "Top 5 Status": "Not reliable yet" if not ucl_bt.get("qualified_types") else "Active",
        })

    if rows:
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

    if vp["bets"] > 0:
        st.caption(
            f"Value Bets (1u stake): {vp['wins']}/{vp['bets']} won ({vp['win_rate']:.1%}) · "
            f"Profit/Loss: {vp['total_profit']:+.2f}u (ROI: {vp['roi']:+.1%})"
        )

    if report["flagged"]:
        for item in report["flagged"]:
            st.markdown(
                f'<div class="caution-banner"><strong>Paused:</strong> {item["sport"].replace("_", " ").title()} — '
                f'{format_bet_type_label(item["bet_type"])} ({item["control_status"]}) because real accuracy dropped below its backtest.</div>',
                unsafe_allow_html=True,
            )

    with st.expander("Full Backtest Details & Value Study"):
        dom_bt = load_backtest_results()
        if dom_bt and dom_bt.get("value_backtest"):
            vb = dom_bt["value_backtest"]["summary"]
            st.markdown(
                f"- **Qualified Value Picks (`Double Chance` +5% edge):** "
                f"{vb['qualified_value_picks']['bets']} bets, {vb['qualified_value_picks']['profit']:+.2f}u profit"
            )
            st.markdown(
                f"- **Betting on Everything:** {vb['betting_on_everything']['bets']} bets, "
                f"{vb['betting_on_everything']['profit']:+.2f}u profit"
            )
        if ucl_bt:
            st.markdown(f"- **Champions League separate test:** {ucl_bt.get('status_message', 'In progress')}")

    if not is_online_readonly():
        with st.expander("Manage Top 5 Bet Types (Laptop only)"):
            managed = [r for r in report["by_sport_bet"] if r["backtest_qualified"] or r["override"] != "auto" or r["flagged"]]
            for item in managed:
                sp_lbl = item["sport"].replace("_", " ").title()
                bt_lbl = format_bet_type_label(item["bet_type"])
                c_n, c_s, c_b1, c_b2 = st.columns([3, 1.5, 1.5, 1.5])
                with c_n:
                    st.write(f"**{sp_lbl} — {bt_lbl}**")
                with c_s:
                    st.write(item["control_status"])
                with c_b1:
                    if not item["allowed_in_top5"]:
                        if st.button("Turn On", key=f"on_{item['sport']}_{item['bet_type']}"):
                            set_bet_type_override(item["sport"], item["bet_type"], "force_on")
                            st.rerun()
                    else:
                        if st.button("Pause", key=f"off_{item['sport']}_{item['bet_type']}"):
                            set_bet_type_override(item["sport"], item["bet_type"], "force_off")
                            st.rerun()
                with c_b2:
                    if item["override"] != "auto" and st.button("Auto", key=f"auto_{item['sport']}_{item['bet_type']}"):
                        set_bet_type_override(item["sport"], item["bet_type"], "auto")
                        st.rerun()


# ============================================================
# PAGE 4: ABOUT
# ============================================================
def render_about_page():
    st.subheader("How OddVault Works")
    st.caption("Honest picks. Tested accuracy.")
    st.markdown(
        """
        OddVault is an honest multi-sport research tool covering **Football**, **Basketball (NBA)**, and **American Football (NFL)**.

        1. **No looking into the future:** For every match, team form (recent wins, goals/points, shots, rest days) is calculated **only from games played before that date**.
        2. **Beat a simple baseline:** Every bet type must clear **60%+ accuracy** on at least **50 out-of-sample test matches**, and beat simply picking the most common outcome by **3+ percentage points**. Anything else is labeled **Not reliable yet**.
        3. **Value over raw win rate:** Winning 60% of the time still loses money if bookmaker odds are too short. Odds are converted to fair probabilities (margin removed) to spot picks where the model sees a meaningful edge.
        4. **Pre-kickoff logging:** Predictions lock before kickoff. Live or finished games show only what was saved before the game began.
        """
    )

    st.subheader("What the Colours Mean")
    st.markdown(
        f"""
        <div class="card">
            <div style="margin-bottom:0.45rem;">{_badge_html("Reliable", "reliable")} — Market passed the 60%+ accuracy and baseline checks.</div>
            <div style="margin-bottom:0.45rem;">{_badge_html("Top value", "value")} — Best value pick where OddVault's probability meaningfully beats bookmaker fair odds.</div>
            <div style="margin-bottom:0.45rem;">{_badge_html("Not reliable yet", "neutral")} — Not enough test evidence yet; treat as informational only.</div>
            <div style="margin-bottom:0.45rem;">{_badge_html("Wrong", "loss")} — A settled pick that lost.</div>
            <div>{_badge_html("Paused / Caution", "warning")} — Caution notice, missing team data, or a market paused due to drift.</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    st.subheader("Limitations")
    st.markdown(
        """
        - **Not guaranteed:** Sport results carry heavy randomness. Historical patterns do not guarantee future wins.
        - **Bookmaker odds are hard to beat:** Even our best tested football market (**Win or Draw** at 72.4%) showed **-8.05 units** in historical value backtesting against closing odds.
        - **No player injury/lineup feeds yet:** Missing star players (like starting QBs or injured scorers) aren't tracked yet.
        - **Free API budget:** Fixtures and scores refresh once per day within a strict **90 requests/day** limit. The online app never spends API requests—it reads the slim database snapshot pushed from your laptop.
        """
    )

    st.subheader("Third-Party Assets & Licences")
    st.caption(
        "All OddVault logos, icons, SVG confidence rings, skeleton cards, and animations are original code written for this project. "
        "Web typography uses Google Fonts (**Sora** and **Inter**), both licensed under the **SIL Open Font License 1.1 (OFL-1.1)**, "
        "which allows free commercial and personal use, with clean system-font fallbacks offline."
    )

    if not is_online_readonly():
        with st.expander("Laptop Refresh & API Status (Hidden Online)"):
            st.code("python src/daily_refresh.py")
            usage_file = os.path.join(project_root, "data", "api_usage.json")
            if os.path.exists(usage_file):
                with open(usage_file, "r", encoding="utf-8") as uf:
                    usage = json.load(uf)
                used = usage.get("daily_usage", {}).get(date.today().isoformat(), 0)
                st.write(f"Today's Football API usage: **{used}/90**")


# ============================================================
# PAGE 5: ACCOUNT & TEST-MODE BILLING
# ============================================================
def render_account_page():
    st.subheader("Account & Plans")
    mode_tag = "TEST MODE ONLY (no real money moves)" if BILLING_TEST_MODE else "Live Mode"
    st.markdown(
        f'<div class="caution-banner"><strong>Billing Mode:</strong> {mode_tag}. '
        "Card details never touch OddVault—Paystack's hosted checkout handles all payments safely.</div>",
        unsafe_allow_html=True,
    )

    if st.query_params.get("reference") or st.query_params.get("trxref"):
        st.info(
            "Returned from Paystack checkout. OddVault never upgrades from a browser URL—"
            "your plan updates automatically once Paystack's signed webhook confirms payment."
        )

    cur_keys = list(CURRENCY_RATES.keys())
    selected_cur = st.selectbox(
        "Display currency (approximate conversion; Paystack Nigeria charges NGN equivalent in Test Mode)",
        cur_keys,
        format_func=lambda c: CURRENCY_RATES[c]["label"],
        key="acct_currency_sel",
    )

    # Display all 4 tiers in a clean 2x2 grid (Free + Starter $6 + Pro $15 + Vault $25)
    tier_order = ("free", "starter", "pro", "vault")
    for row_pair in (("free", "starter"), ("pro", "vault")):
        cols = st.columns(2)
        for col, t_key in zip(cols, row_pair):
            cfg = TIER_CONFIGS[t_key]
            items_html = "".join(f"<li>{it}</li>" for it in cfg["features"])
            if cfg["price_usd"] == 0:
                price_str = f"{format_tier_price(0, selected_cur)} · {cfg['tokens']} free tokens"
            else:
                local_p = format_tier_price(cfg["price_usd"], selected_cur)
                usd_note = f" (${cfg['price_usd']}/mo)" if selected_cur != "USD" else "/mo"
                tok_lbl = "Unlimited" if cfg["unlimited"] else f"{cfg['tokens']} tokens/mo"
                price_str = f"{local_p}{usd_note} · {tok_lbl}"
            border_style = "border-color:#4ADE80;" if t_key == "vault" else ("border-color:#22C55E;" if t_key == "pro" else "")
            meta_color = "color:#4ADE80;" if t_key in ("pro", "vault") else ""
            sub_tag = "Starter Tier" if t_key == "free" else "Test Mode Subscription"
            with col:
                st.markdown(
                    f"""
                    <div class="card" style="{border_style}">
                        <div class="card-meta" style="{meta_color}">{sub_tag}</div>
                        <div class="card-title">{cfg['name']} — {price_str}</div>
                        <ul style="margin:0.5rem 0 0 1.1rem; color:#F1F5F2; font-size:0.88rem;">{items_html}</ul>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

    user_ctx = get_current_user_plan()
    if not user_ctx["logged_in"]:
        st.markdown("#### Sign in or Create Free Account (5 Tokens Included)")
        st.caption(
            "OddVault uses Google Login (OpenID Connect) so you never need another password. "
            "We store only your email, plan status, token balance, terms consent, and subscription dates."
        )
        agreed = st.checkbox(
            "I am 18+, accept the Terms of Service and Privacy Policy (NDPA), and understand OddVault picks aren't guaranteed.",
            key="signup_terms_check",
        )
        if _oidc_configured():
            if st.button("Sign in with Google", type="primary", disabled=not agreed, key="google_login_btn"):
                st.login()
        else:
            st.info(
                "Google Login is ready once `[auth]` (`redirect_uri`, `cookie_secret`, `client_id`, `client_secret`) "
                "is added to `.streamlit/secrets.toml` locally or Streamlit Cloud Secrets. "
                "Until then, visitors can browse previews on the Free tier."
            )
    else:
        user = user_ctx["user"]
        eff_plan = user_ctx["plan"]
        caps = user_ctx["caps"]
        tok_txt = "Unlimited tokens" if user_ctx["unlimited"] else f"{user_ctx['tokens_left']} prediction token(s) left"
        badge_tone = "value" if caps.get("allow_value_edges") else ("reliable" if eff_plan != "free" else "neutral")
        badge = _badge_html(caps["name"], badge_tone)
        st.markdown(
            f"""
            <div class="card">
                <div class="card-meta">Signed in account</div>
                <div class="pick-line">{user.email} {badge}</div>
                <div class="card-meta">Tokens: <strong>{tok_txt}</strong> · Status: <strong>{user.status}</strong></div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        if user.status == "past_due" and user.grace_until:
            st.markdown(
                f'<div class="caution-banner"><strong>Payment failed — Grace period active:</strong> '
                f"Access stays open until {user.grace_until.strftime('%Y-%m-%d %H:%M UTC')} "
                f"({GRACE_PERIOD_DAYS}-day grace window) before reverting to Free.</div>",
                unsafe_allow_html=True,
            )

        if user.terms_accepted_at is None:
            if st.checkbox(
                "I am 18+, accept the Terms of Service and Privacy Policy (NDPA), and understand OddVault picks aren't guaranteed.",
                key="existing_terms_check",
            ):
                if st.button("Save Terms Consent", type="primary", key="save_terms_btn"):
                    accept_user_terms(user.email)
                    st.rerun()

        st.markdown("#### Upgrade or Switch Plan (Paystack Test Mode)")
        u_cols = st.columns(len(PAID_TIERS))
        for col, t_key in zip(u_cols, PAID_TIERS):
            cfg = TIER_CONFIGS[t_key]
            is_cur = (eff_plan == t_key)
            btn_lbl = f"Current: {cfg['name']}" if is_cur else f"Upgrade: {cfg['name']} (${cfg['price_usd']})"
            with col:
                if st.button(
                    btn_lbl,
                    type="primary" if t_key == "pro" else "secondary",
                    disabled=is_cur,
                    use_container_width=True,
                    key=f"checkout_tier_{t_key}",
                ):
                    lim = RateLimiter(max_attempts=5, window_seconds=60)
                    if not lim.check_and_record(f"checkout:{user.email}"):
                        st.warning("Too many checkout attempts. Please wait a minute and try again.")
                    else:
                        res = create_checkout_session(user_email=user.email, target_tier=t_key)
                        if res.get("ok"):
                            st.session_state["paystack_checkout_url"] = res["authorization_url"]
                            st.session_state["paystack_checkout_tier"] = cfg["name"]
                        else:
                            st.warning(res.get("error") or "Could not start test checkout.")

        if st.session_state.get("paystack_checkout_url"):
            sel_name = st.session_state.get("paystack_checkout_tier", "Paid Tier")
            st.link_button(
                f"Open Paystack Hosted Checkout — {sel_name} (Test Mode)",
                st.session_state["paystack_checkout_url"],
                type="primary",
            )

        if eff_plan != "free":
            st.markdown("#### Manage Subscription")
            if user.current_period_end:
                st.caption(f"Current period ends: {user.current_period_end.strftime('%Y-%m-%d %H:%M UTC')}")
            if st.button("Cancel Subscription", key="cancel_sub_btn"):
                c_res = cancel_user_subscription(user.email, immediate=True)
                if c_res.get("ok"):
                    st.success(c_res["message"])
                    st.rerun()
                else:
                    st.warning(c_res.get("error") or "Could not cancel subscription.")

        if st.button("Log out", key="logout_btn"):
            st.logout()

        with st.expander("Delete My Account & Data (Privacy / NDPA)"):
            st.caption("This permanently deletes your account row and subscription metadata from OddVault.")
            confirm_del = st.text_input("Type DELETE to confirm", key="delete_confirm_input")
            if st.button("Delete My Account Permanently", key="delete_acct_btn"):
                if confirm_del.strip() == "DELETE":
                    delete_user_account(user.email)
                    st.success("Your OddVault account data has been deleted.")
                    st.logout()
                else:
                    st.warning("Please type DELETE exactly to confirm.")

    with st.expander("Legal Pages & Test Card Instructions"):
        st.markdown(PAYSTACK_TEST_MODE_GUIDE_MD)
        if st.button("Open Terms, Privacy & Refund Pages", key="open_legal_from_acct"):
            st.session_state["active_page"] = "Legal"
            st.query_params["page"] = "legal"
            st.rerun()


# ============================================================
# PAGE 6: LEGAL TEMPLATES (TERMS, PRIVACY / NDPA, REFUNDS)
# ============================================================
def render_legal_page():
    st.subheader("Legal, Privacy & Refund Policies")
    st.markdown(
        f'<div class="caution-banner"><strong>Important Notice:</strong> {LEGAL_REVIEW_BANNER}</div>',
        unsafe_allow_html=True,
    )
    t_terms, t_priv, t_ref, t_test = st.tabs(
        ["Terms of Service", "Privacy Policy (NDPA)", "Refunds & Cancellation", "Test Cards"]
    )
    with t_terms:
        st.markdown(TERMS_OF_SERVICE_MD)
    with t_priv:
        st.markdown(PRIVACY_POLICY_MD)
    with t_ref:
        st.markdown(REFUND_POLICY_MD)
    with t_test:
        st.markdown(PAYSTACK_TEST_MODE_GUIDE_MD)


# ============================================================
# PAGE 7: PRIVATE ADMIN PAGE (STRONG PASSWORD REQUIRED)
# ============================================================
def render_admin_page():
    st.subheader("Admin Status (Private)")
    if not st.session_state.get("admin_unlocked"):
        st.caption("Restricted to the owner. Protected by constant-time password verification and login rate limits.")
        pw = st.text_input("Admin Password", type="password", key="admin_pw_input")
        if st.button("Unlock Admin", type="primary", key="admin_unlock_btn"):
            res = verify_admin_password(pw, actor_key="streamlit_admin")
            if res["ok"]:
                st.session_state["admin_unlocked"] = True
                st.rerun()
            else:
                st.warning(res["error"])
        return

    if st.button("Lock Admin Session", key="admin_lock_btn"):
        st.session_state["admin_unlocked"] = False
        st.rerun()

    settings = reload_settings()
    sk = settings.get_paystack_secret_key()
    key_state = "Configured (Test Mode `sk_test_...`)" if (sk and sk.startswith("sk_test_")) else "Not set / Non-test key"
    last_run = load_last_run_status() or {}

    c1, c2, c3 = st.columns(3)
    with c1:
        st.metric("Billing Mode", "TEST ONLY" if BILLING_TEST_MODE else "LIVE")
    with c2:
        st.metric("Paystack Key", "Ready" if (sk and sk.startswith("sk_test_")) else "Missing")
    with c3:
        st.metric("Last Daily Run", str(last_run.get("status", "N/A")).upper())

    st.markdown(
        f"""
        <div class="card">
            <div class="card-meta">Security & Billing Readiness</div>
            <div>Paystack Sandbox Key: <strong>{key_state}</strong></div>
            <div>Last Refresh Timestamp: <strong>{last_run.get('timestamp', 'N/A')}</strong></div>
            <div>API Quota Used Last Run: <strong>{last_run.get('requests_today', 'N/A')}/{last_run.get('daily_limit', 90)}</strong></div>
            <div class="card-meta" style="margin-top:0.4rem;">Secrets, database files, and customer emails are never displayed here.</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


# ============================================================
# MAIN
# ============================================================
def main():
    db_path = get_db_path()
    init_db(db_path)

    page = render_top_nav()
    if page == "Picks":
        render_picks_page()
    elif page == "Match":
        render_match_page()
    elif page == "Results":
        render_results_page()
    elif page == "Account":
        render_account_page()
    elif page == "Legal":
        render_legal_page()
    elif page == "Admin":
        render_admin_page()
    else:
        render_about_page()

    render_footer()
    components.html(COUNT_UP_JS_HTML, height=0)


if __name__ == "__main__":
    main()

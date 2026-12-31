"""OddVault — Honest picks. Tested accuracy. (Mobile-First Web App: Picks, Match, Results, About)."""

import base64
from datetime import date, datetime, timedelta
import functools
import html
import json
import logging
import os
import sys
from typing import Dict, List, Optional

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
    FREE_MONTHLY_TOKENS,
    FREE_STARTER_TOKENS,
    GRACE_PERIOD_DAYS,
    LOW_TOKEN_WARNING_THRESHOLD,
    PAID_TIERS,
    PREMIUM_CURRENCY,
    TIER_CONFIGS,
    TOKEN_COSTS,
    TOKEN_PACKS,
    build_plans_popup_data,
    format_tier_price,
    usd_to_ngn_kobo,
)
from src.core.business_config import (
    APP_BRAND_NAME,
    APP_TAGLINE,
    BUSINESS_DETAILS,
    POLICY_VERSION,
    get_missing_business_placeholders,
)
from src.core.daily_log import load_last_run_status
from src.core.legal_texts import (
    ADMIN_DRAFT_LEGAL_MARKER,
    ESSENTIAL_STORAGE_NOTICE,
    LEGAL_DOC_CONTENT,
    LEGAL_DOC_TITLES,
    LEGAL_LAST_UPDATED,
    LEGAL_RESPONSIBLE_NOTE,
    LEGAL_REVIEW_BANNER,
    LEGAL_SUMMARIES,
    PAYSTACK_TEST_MODE_GUIDE_MD,
    PRIVACY_POLICY_MD,
    REFUND_POLICY_MD,
    TERMS_OF_SERVICE_MD,
)
from src.core.json_safe import restore_chart_dates, to_json_safe
from src.core.group_chat_ui import (
    GROUP_CHAT_CSS,
    format_date_divider,
    render_chat_list_row_html,
    render_message_bubble_html,
)
from src.core.league_registry import get_league_display_map
from src.core.lucide_icons import lucide_svg
from src.core.match_row_ui import (
    MATCH_POPUP_CSS,
    build_match_uid,
    build_teams_match_uid,
    parse_match_uid,
    render_clickable_match_row_html,
)
from src.core.nav_sidebar import (
    NAV_KEYBOARD_JS_HTML,
    SIDEBAR_NAV_CSS,
    render_sidebar_and_mobile_nav_html,
)
from src.core.paystack_billing import (
    DEV_TEST_AUTH_PROVIDER,
    DEV_TEST_USER_EMAIL,
    accept_user_terms,
    cancel_user_subscription,
    consume_prediction_token,
    create_checkout_session,
    create_token_pack_checkout,
    delete_user_account,
    export_user_data,
    gate_picks_for_plan,
    get_effective_plan,
    get_user_consents,
    record_consent,
    save_support_feedback,
    update_user_account_settings,
    get_or_create_dev_test_user,
    get_or_create_user,
    get_tier_capabilities,
    get_user_dashboard_data,
    refund_prediction_token,
    set_dev_test_user_plan,
    sync_user_expiry,
)
from src.core.security import (
    RateLimiter,
    friendly_auth_error,
    inspect_auth_and_billing_health,
    is_local_dev_test_login_enabled,
    verify_admin_password,
)
from src.core.settings import reload_settings
from src.core.telegram_notifier import load_telegram_state, set_telegram_enabled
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
    email_initials,
    format_pnl_split_html,
    render_confidence_ring_html,
    render_empty_state_html,
    render_initials_circle_html,
    render_kpi_card_html,
    render_live_badge_html,
    render_market_chips_html,
    render_match_progress_html,
    render_skeleton_cards_html,
    render_sport_slider_html,
    render_token_coin_svg,
    render_token_pill_skeleton_html,
    team_initials,
    time_greeting_wat,
)
from src.core.prediction_cards import (
    render_bet_type_cards_html,
    render_pair_bars_html,
    render_expected_total_vs_line_html,
)
from src.core.past_meetings import (
    compute_summary,
    get_past_meetings,
    result_chip,
)
from src.core.weekly_report import (
    DRIFT_THRESHOLD,
    MIN_FORWARD_SAMPLES_TO_FLAG,
    build_weekly_report,
    set_bet_type_override,
)
from src.db.models import (
    AmericanFootballMatch,
    IceHockeyMatch,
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


@st.cache_data(ttl=600, show_spinner=False)
def _read_asset_b64(path: str) -> str:
    if os.path.exists(path):
        with open(path, "rb") as f:
            return base64.b64encode(f.read()).decode("ascii")
    return ""


@st.cache_data(ttl=600, show_spinner=False)
def _read_logo_svg() -> str:
    if os.path.exists(LOGO_SVG_PATH):
        with open(LOGO_SVG_PATH, "r", encoding="utf-8") as f:
            return f.read().replace('width="128" height="128"', 'width="44" height="44"')
    return ""


def _db_mtime_sig(db_path: str) -> str:
    """Lightweight file-stat signature so caches auto-refresh when matches.db updates."""
    try:
        st_info = os.stat(db_path)
        return f"{st_info.st_mtime_ns}:{st_info.st_size}"
    except OSError:
        return "missing"


@st.cache_resource(show_spinner=False)
def _ensure_app_db_initialized(db_path: str) -> bool:
    init_db(db_path)
    return True


MODEL_VERSION = "2026-12-20.1"


@st.cache_data(ttl=120, show_spinner=False)
def _cached_today_view(
    db_path: str,
    sport: str,
    target_date_iso: str,
    allow_log: bool,
    db_sig: str,
    window_hours: Optional[int] = None,
    model_version: str = MODEL_VERSION,
) -> dict:
    return build_today_matches_view(
        db_path=db_path,
        sport=sport,
        target_date=date.fromisoformat(target_date_iso),
        league_filter=None,
        allow_log=allow_log,
        window_hours=window_hours,
    )


@st.cache_data(ttl=120, show_spinner=False)
def _cached_picks_status(db_path: str, sport: str, days_ahead: int, db_sig: str, model_version: str = MODEL_VERSION) -> dict:
    return get_picks_page_status(db_path=db_path, sport=sport, days_ahead=days_ahead)


@st.cache_data(ttl=120, show_spinner=False)
def _cached_top5(db_path: str, sport: str, days_ahead: int, log_predictions: bool, db_sig: str, model_version: str = MODEL_VERSION) -> list:
    if sport == "Football":
        return find_top_picks(db_path, days_ahead=days_ahead, log_predictions=log_predictions)
    if sport == "Basketball":
        return find_top_basketball_picks(db_path, days_ahead=days_ahead, log_predictions=log_predictions)
    return find_top_nfl_picks(db_path, days_ahead=days_ahead, log_predictions=log_predictions)


@st.cache_data(ttl=120, show_spinner=False)
def _cached_weekly_report(db_path: str, days_back: Optional[int], db_sig: str) -> dict:
    return build_weekly_report(db_path=db_path, days_back=days_back)


@st.cache_data(ttl=300, show_spinner=False)
def _cached_match_leagues_and_teams(
    db_path: str,
    sport: str,
    selected_league: Optional[str],
    db_sig: str,
    selected_api_id: Optional[int] = None,
) -> tuple:
    from src.core.ucl_clubs import get_ucl_clubs_overview

    session = get_session(db_path)
    try:
        if sport == "Football":
            model_cls = Match
        elif sport == "Basketball":
            model_cls = BasketballMatch
        elif sport == "Ice Hockey":
            model_cls = IceHockeyMatch
        else:
            model_cls = AmericanFootballMatch

        leagues = sorted({r[0] for r in session.query(model_cls.league).distinct().all() if r[0]})
        if selected_league is None and not leagues:
            return [], []

        # Never silently fall back to leagues[0] (Bundesliga) when a league is selected
        if sport == "Football" and (selected_api_id is not None or selected_league is not None):
            aliases = set()
            if selected_league:
                aliases.add(selected_league)
            if selected_api_id == 2 or (selected_league and "champions league" in selected_league.lower()):
                aliases.update({"Champions League", "UEFA Champions League"})

            conds = [model_cls.league.in_(sorted(aliases))] if aliases else []
            if selected_api_id is not None:
                conds.append(model_cls.league_api_id == int(selected_api_id))

            teams_set = set()
            if conds:
                from sqlalchemy import or_
                h_teams = {r[0] for r in session.query(model_cls.home_team).filter(or_(*conds)).distinct().all() if r[0]}
                a_teams = {r[0] for r in session.query(model_cls.away_team).filter(or_(*conds)).distinct().all() if r[0]}
                teams_set |= h_teams | a_teams

            if selected_api_id == 2 or (selected_league and "champions league" in selected_league.lower()):
                for c in get_ucl_clubs_overview(db_path, include_qualifying=True):
                    if c.get("name"):
                        teams_set.add(c["name"])
            elif selected_api_id is not None and not teams_set:
                from src.db.models import TeamRegistry
                reg_t = {r[0] for r in session.query(TeamRegistry.name).filter(TeamRegistry.last_league_api_id == int(selected_api_id)).distinct().all() if r[0]}
                teams_set |= reg_t

            return leagues, sorted(teams_set)

        if not leagues:
            return [], []
        active_lg = selected_league if selected_league in leagues else leagues[0]
        h_teams = {r[0] for r in session.query(model_cls.home_team).filter(model_cls.league == active_lg).distinct().all() if r[0]}
        a_teams = {r[0] for r in session.query(model_cls.away_team).filter(model_cls.league == active_lg).distinct().all() if r[0]}
        return leagues, sorted(h_teams | a_teams)
    finally:
        session.close()


@st.cache_data(ttl=300, show_spinner=False)
def _cached_results_accuracy_fig(acc_series_json: str, sel_range: str):
    acc_series = json.loads(acc_series_json)
    acc_series = restore_chart_dates(acc_series)
    if not acc_series:
        fig = go.Figure()
        fig.update_layout(
            height=300,
            title=f"Running Real Accuracy Over Time ({sel_range})",
            paper_bgcolor="#111915",
            plot_bgcolor="#111915",
            font=dict(color="#F1F5F2", family="Inter, sans-serif"),
        )
        return fig
    s_df = pd.DataFrame(acc_series)
    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=s_df["bet_number"],
            y=s_df["running_accuracy"],
            mode="lines+markers",
            name="Real Accuracy (%)",
            line=dict(color="#22C55E", width=3, shape="spline", smoothing=0.65),
            fill="tozeroy",
            fillcolor="rgba(34, 197, 94, 0.10)",
            marker=dict(color="#4ADE80", size=8, line=dict(color="#0A0F0D", width=1.5)),
            customdata=s_df[["date", "match", "pick", "status"]].values,
            hovertemplate=(
                "<b>%{customdata[1]}</b><br>"
                "Date: %{customdata[0]} · Pick: %{customdata[2]} (%{customdata[3]})<br>"
                "Running Accuracy: <b>%{y:.1f}%</b><extra></extra>"
            ),
        )
    )
    fig.add_hline(y=60, line_dash="dash", line_color="#F59E0B", annotation_text="60% target")
    fig.update_layout(
        height=300,
        title=f"Running Real Accuracy Over Time ({sel_range})",
        xaxis_title="Settled Forward Pick #",
        yaxis_title="Accuracy (%)",
        yaxis=dict(range=[0, 105], gridcolor="#1F2D26", zerolinecolor="#1F2D26"),
        xaxis=dict(gridcolor="#1F2D26", zerolinecolor="#1F2D26"),
        hovermode="x unified",
        paper_bgcolor="#111915",
        plot_bgcolor="#111915",
        font=dict(color="#F1F5F2", family="Inter, sans-serif"),
        margin=dict(t=46, b=34, l=24, r=24),
    )
    return fig


@st.cache_data(ttl=300, show_spinner=False)
def _cached_results_bt_fig(chart_rows_json: str):
    chart_rows = json.loads(chart_rows_json)
    chart_rows = restore_chart_dates(chart_rows)
    if not chart_rows:
        return go.Figure()
    fig_bt = px.bar(
        pd.DataFrame(chart_rows),
        x="Category",
        y="Backtest Accuracy",
        title="Out-of-Sample Backtest Accuracy by Qualified Market",
        color_discrete_sequence=["#22C55E"],
    )
    fig_bt.add_hline(y=0.60, line_dash="dash", line_color="#EF4444", annotation_text="60% rule")
    fig_bt.update_layout(
        height=290,
        yaxis_tickformat=".0%",
        paper_bgcolor="#111915",
        plot_bgcolor="#111915",
        font=dict(color="#F1F5F2", family="Inter, sans-serif"),
        xaxis=dict(gridcolor="#1F2D26"),
        yaxis=dict(gridcolor="#1F2D26"),
        margin=dict(t=46, b=34, l=24, r=24),
    )
    return fig_bt


@st.cache_data(ttl=120, show_spinner=False)
def _cached_token_usage_fig(usage_chart_json: str):
    rows = json.loads(usage_chart_json)
    rows = restore_chart_dates(rows)
    if not rows:
        return go.Figure()
    df = pd.DataFrame(rows)
    fig = go.Figure()
    fig.add_bar(name="Tokens Granted", x=df["Date"], y=df["Granted"], marker_color="#22C55E")
    fig.add_bar(name="Tokens Spent", x=df["Date"], y=df["Spent"], marker_color="#4ADE80", opacity=0.55)
    fig.update_layout(
        barmode="group",
        height=250,
        title="Token Grants vs. Usage",
        paper_bgcolor="#111915",
        plot_bgcolor="#111915",
        font=dict(color="#F1F5F2", family="Inter, sans-serif"),
        xaxis=dict(gridcolor="#1F2D26"),
        yaxis=dict(gridcolor="#1F2D26", dtick=1),
        margin=dict(t=42, b=28, l=24, r=24),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
    )
    return fig


_fav_b64 = _read_asset_b64(FAVICON_PNG_PATH)
_apple_b64 = _read_asset_b64(APPLE_ICON_PNG_PATH) or _fav_b64
_icon_links_html = ""
if _fav_b64:
    _icon_links_html += f'<link rel="icon" type="image/png" href="data:image/png;base64,{_fav_b64}">'
if _apple_b64:
    _icon_links_html += f'<link rel="apple-touch-icon" sizes="180x180" href="data:image/png;base64,{_apple_b64}">'

# OddVault dark obsidian & green theme (local/system sans fonts — zero external tracker requests)
st.markdown(
    f"""
{_icon_links_html}
<style>
    :root {{
        --bg: #0A0F0D;
        --card: #121A16;
        --border: #4D735F;
        --green: #22C55E;
        --green-bright: #4ADE80;
        --text: #F1F5F2;
        --muted: #9CB2A7;
        --red: #FCA5A5;
        --amber: #F59E0B;
    }}
    .skip-link {{
        position: fixed;
        top: -100px;
        left: 12px;
        z-index: 99999;
        background: #22C55E;
        color: #06110B !important;
        font-weight: 800;
        padding: 0.6rem 1rem;
        border-radius: 10px;
        text-decoration: none;
        box-shadow: 0 6px 20px rgba(0,0,0,0.6);
    }}
    .skip-link:focus, .skip-link:focus-visible {{
        top: 12px;
        outline: 3px solid #F1F5F2 !important;
        outline-offset: 2px !important;
    }}
    a:focus-visible, button:focus-visible, input:focus-visible, select:focus-visible,
    textarea:focus-visible, [tabindex]:focus-visible, [role="button"]:focus-visible {{
        outline: 3px solid #4ADE80 !important;
        outline-offset: 2px !important;
    }}

    [data-testid="stSidebar"], [data-testid="collapsedControl"], [data-testid="stHeader"], #MainMenu {{
        display: none !important;
    }}
    html, body, .stApp, [data-testid="stAppViewContainer"] {{
        background-color: #0A0F0D !important;
        background-image: radial-gradient(ellipse 85% 42% at 50% -6%, rgba(34, 197, 94, 0.11), rgba(10, 15, 13, 0) 70%);
        color: #F1F5F2 !important;
        font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
        overflow-x: hidden;
    }}
    .stApp p, .stApp li, .stApp label, .stMarkdown, .stCaption, [data-testid="stCaptionContainer"] {{
        font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
        overflow-wrap: break-word;
    }}
    .stCaption, [data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p {{
        color: #9CB2A7 !important;
    }}
    h1, h2, h3, h4, .brand-title, .card-title {{
        font-family: 'Sora', 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif !important;
        color: #F1F5F2 !important;
        letter-spacing: -0.015em;
    }}
    .block-container {{
        max-width: 920px;
        padding-top: 3.6rem;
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
        color: #A8BDB2;
        background: linear-gradient(160deg, #16221C 0%, #101814 100%);
        border: 1px solid #223229;
        border-radius: 999px;
        padding: 0.28rem 0.7rem;
        white-space: nowrap;
        box-shadow: inset 0 1px 0 rgba(241, 245, 242, 0.05);
    }}
    .brand-right {{
        display: flex;
        align-items: center;
        gap: 0.65rem;
        flex-wrap: wrap;
        justify-content: flex-end;
    }}
    .greeting-pill {{
        display: inline-flex;
        align-items: center;
        gap: 0.5rem;
        background: linear-gradient(160deg, #16231C 0%, #0F1713 100%);
        border: 1px solid #223229;
        border-radius: 999px;
        padding: 0.2rem 0.65rem 0.2rem 0.24rem;
        font-size: 0.78rem;
        font-weight: 600;
        color: #F1F5F2;
        box-shadow: inset 0 1px 0 rgba(241, 245, 242, 0.05);
    }}
    .card {{
        background: linear-gradient(165deg, #16221C 0%, #101814 100%);
        border: 1px solid #223229;
        border-radius: 16px;
        padding: 1rem 1.15rem;
        margin-bottom: 0.78rem;
        box-shadow: inset 0 1px 0 rgba(241, 245, 242, 0.05), 0 8px 22px rgba(0, 0, 0, 0.34);
        transition: transform 200ms cubic-bezier(0.22, 1, 0.36, 1), opacity 200ms cubic-bezier(0.22, 1, 0.36, 1);
    }}
    .card:hover {{
        transform: translateY(-2px);
        border-color: rgba(34, 197, 94, 0.55);
        box-shadow: inset 0 1px 0 rgba(74, 222, 128, 0.08), 0 10px 26px rgba(34, 197, 94, 0.12);
    }}
    .card:active {{
        transform: scale(0.99);
    }}
    .card-featured {{
        background: linear-gradient(155deg, rgba(24, 43, 33, 0.96) 0%, rgba(15, 23, 19, 0.98) 100%);
        border-color: rgba(74, 222, 128, 0.48);
        box-shadow: inset 0 1px 0 rgba(74, 222, 128, 0.14), 0 10px 28px rgba(0, 0, 0, 0.42), 0 0 22px rgba(34, 197, 94, 0.13);
    }}
    /* Initials circles (teams & profile) */
    .avatar-circle {{
        display: inline-flex;
        align-items: center;
        justify-content: center;
        border-radius: 999px;
        font-family: 'Sora', 'Inter', sans-serif;
        font-weight: 800;
        letter-spacing: 0.02em;
        flex-shrink: 0;
    }}
    .avatar-team {{
        background: linear-gradient(150deg, #1B2B23 0%, #111A15 100%);
        color: #DDF5E6;
        border: 1px solid #2A4135;
        box-shadow: inset 0 1px 0 rgba(241, 245, 242, 0.08);
    }}
    .avatar-user {{
        background: linear-gradient(150deg, rgba(34, 197, 94, 0.25) 0%, rgba(16, 26, 21, 0.95) 100%);
        color: #4ADE80;
        border: 1px solid rgba(74, 222, 128, 0.65);
        box-shadow: 0 0 14px rgba(34, 197, 94, 0.18);
    }}
    /* Empty state card */
    .empty-card {{
        display: flex;
        align-items: flex-start;
        gap: 0.9rem;
        background: linear-gradient(165deg, #141E19 0%, #0E1511 100%);
        border: 1px dashed #2A3D33;
        border-radius: 16px;
        padding: 1.05rem 1.15rem;
        margin-bottom: 0.65rem;
        box-shadow: inset 0 1px 0 rgba(241, 245, 242, 0.04);
    }}
    .empty-icon {{
        flex-shrink: 0;
        line-height: 0;
    }}
    .empty-title {{
        font-family: 'Sora', 'Inter', sans-serif;
        font-size: 0.98rem;
        font-weight: 700;
        color: #F1F5F2;
        margin-bottom: 0.22rem;
    }}
    .empty-reason {{
        font-size: 0.88rem;
        color: #A2B8AD;
        line-height: 1.45;
    }}
    .empty-meta {{
        font-size: 0.8rem;
        color: #8CA297;
        margin-top: 0.45rem;
        line-height: 1.45;
    }}
    .empty-meta strong {{
        color: #DCE8E1;
    }}
    /* Match card teams + Kickoff->FT progress timeline */
    .match-row-head {{
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 0.5rem;
        margin: 0.35rem 0 0.5rem 0;
    }}
    .match-team-side {{
        display: flex;
        align-items: center;
        gap: 0.5rem;
        min-width: 0;
        flex: 1 1 0;
    }}
    .match-team-away {{
        justify-content: flex-end;
        text-align: right;
    }}
    .match-team-name {{
        font-family: 'Sora', 'Inter', sans-serif;
        font-size: 0.94rem;
        font-weight: 700;
        color: #F1F5F2;
        line-height: 1.25;
        overflow-wrap: break-word;
    }}
    .match-center-score {{
        font-family: 'Sora', 'Inter', sans-serif;
        font-size: 0.9rem;
        font-weight: 800;
        color: #F1F5F2;
        background: #0D1411;
        border: 1px solid #223229;
        border-radius: 10px;
        padding: 0.25rem 0.55rem;
        white-space: nowrap;
        flex-shrink: 0;
    }}
    .match-progress-wrap {{
        margin: 0.35rem 0 0.55rem 0;
    }}
    .match-progress-labels {{
        display: flex;
        justify-content: space-between;
        font-size: 0.72rem;
        font-weight: 600;
        color: #93AA9E;
        margin-bottom: 0.25rem;
    }}
    .progress-track {{
        position: relative;
        width: 100%;
        height: 4px;
        background-color: #1D2B24;
        border-radius: 999px;
        overflow: visible;
    }}
    .progress-fill {{
        width: 100%;
        height: 100%;
        border-radius: 999px;
        transform-origin: left center;
        background: linear-gradient(90deg, #22C55E 0%, #4ADE80 100%);
    }}
    .progress-fill-done {{
        background: linear-gradient(90deg, #2B4236 0%, #3F6350 100%);
    }}
    .progress-live-dot {{
        position: absolute;
        top: 50%;
        width: 9px;
        height: 9px;
        margin-top: -4.5px;
        margin-left: -4.5px;
        border-radius: 999px;
        background-color: #4ADE80;
        box-shadow: 0 0 10px rgba(74, 222, 128, 0.8);
        animation: liveDotPulse 480ms ease-out infinite alternate;
    }}
    @keyframes liveDotPulse {{
        from {{ opacity: 0.75; transform: scale(0.95); }}
        to {{ opacity: 1; transform: scale(1.28); }}
    }}
    /* Market accuracy chips */
    .market-chip-row {{
        display: flex;
        flex-wrap: wrap;
        gap: 0.38rem;
        margin-top: 0.5rem;
    }}
    .market-chip {{
        font-size: 0.74rem;
        padding: 0.18rem 0.52rem;
        border-radius: 999px;
        line-height: 1.3;
    }}
    .market-chip-ok {{
        background: rgba(34, 197, 94, 0.12);
        border: 1px solid rgba(34, 197, 94, 0.42);
        color: #B8F5CC;
    }}
    .market-chip-muted {{
        background: #141E19;
        border: 1px solid #223229;
        color: #93AA9E;
    }}
    /* KPI Cards & P&L Dimmed Decimals */
    .kpi-card {{
        background: linear-gradient(165deg, #16241D 0%, #101814 100%);
        border: 1px solid #223229;
        border-radius: 16px;
        padding: 0.9rem 1rem;
        margin-bottom: 0.6rem;
        box-shadow: inset 0 1px 0 rgba(241, 245, 242, 0.05), 0 8px 20px rgba(0, 0, 0, 0.3);
    }}
    .kpi-top {{
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 0.35rem;
        margin-bottom: 0.35rem;
    }}
    .kpi-label {{
        font-size: 0.78rem;
        font-weight: 600;
        color: #9BB0A5;
    }}
    .kpi-value {{
        font-family: 'Sora', 'Inter', sans-serif;
        font-size: 1.6rem;
        font-weight: 800;
        color: #F1F5F2;
        line-height: 1.15;
    }}
    .kpi-sub {{
        font-size: 0.76rem;
        color: #8CA297;
        margin-top: 0.22rem;
    }}
    .kpi-chip {{
        font-size: 0.7rem;
        font-weight: 700;
        padding: 0.12rem 0.45rem;
        border-radius: 999px;
        white-space: nowrap;
    }}
    .kpi-chip-up {{
        background: rgba(34, 197, 94, 0.16);
        color: #4ADE80;
        border: 1px solid rgba(34, 197, 94, 0.45);
    }}
    .kpi-chip-down {{
        background: rgba(239, 68, 68, 0.16);
        color: #EF4444;
        border: 1px solid rgba(239, 68, 68, 0.45);
    }}
    .kpi-chip-neutral {{
        background: #141E19;
        color: #93AA9E;
        border: 1px solid #223229;
    }}
    .pnl-hero {{
        font-family: 'Sora', 'Inter', sans-serif;
        font-weight: 800;
        letter-spacing: -0.02em;
    }}
    .pnl-int {{
        font-size: 1em;
    }}
    .pnl-dec {{
        font-size: 0.68em;
        opacity: 0.56;
        font-weight: 700;
    }}
    .pnl-pos .pnl-int {{ color: #4ADE80; }}
    .pnl-pos .pnl-dec {{ color: #4ADE80; }}
    .pnl-neg .pnl-int {{ color: #EF4444; }}
    .pnl-neg .pnl-dec {{ color: #EF4444; }}
    .pnl-flat .pnl-int {{ color: #F1F5F2; }}
    .pnl-flat .pnl-dec {{ color: #8FA39A; }}
    /* Compact History list */
    .history-row {{
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 0.75rem;
        background: linear-gradient(165deg, #141F1A 0%, #0F1713 100%);
        border: 1px solid #203028;
        border-radius: 12px;
        padding: 0.65rem 0.85rem;
        margin-bottom: 0.42rem;
    }}
    .history-main {{
        min-width: 0;
        flex: 1 1 auto;
    }}
    .history-match {{
        font-size: 0.88rem;
        font-weight: 700;
        color: #F1F5F2;
        line-height: 1.25;
    }}
    .history-sub {{
        font-size: 0.77rem;
        color: #9BB0A5;
        margin-top: 0.14rem;
    }}
    .history-right {{
        display: flex;
        align-items: center;
        gap: 0.45rem;
        flex-shrink: 0;
    }}
    .history-odds {{
        font-size: 0.8rem;
        font-weight: 700;
        color: #DCE8E1;
    }}
    /* Fixed Top-Right Token Balance Pill & Skeleton Slot */
    div[data-testid="stHorizontalBlock"]:has(.ov-fixed-pill-marker) {{
        position: fixed !important;
        top: 10px !important;
        right: 16px !important;
        z-index: 999995 !important;
        width: auto !important;
        max-width: calc(100vw - 24px) !important;
        min-width: 152px !important;
        min-height: 38px !important;
        display: inline-flex !important;
        flex-direction: row !important;
        flex-wrap: nowrap !important;
        align-items: center !important;
        justify-content: flex-end !important;
        gap: 0.35rem !important;
        background: rgba(15, 23, 19, 0.94) !important;
        backdrop-filter: blur(8px);
        border: 1px solid #23382C !important;
        border-radius: 999px !important;
        padding: 0.18rem 0.35rem 0.18rem 0.32rem !important;
        box-shadow: 0 8px 24px rgba(0, 0, 0, 0.52) !important;
        transition: transform 200ms cubic-bezier(0.22, 1, 0.36, 1), opacity 200ms cubic-bezier(0.22, 1, 0.36, 1) !important;
    }}
    div[data-testid="stHorizontalBlock"]:has(.ov-fixed-pill-marker):has(.ov-pill-tone-low) {{
        border-color: rgba(245, 158, 11, 0.65) !important;
    }}
    div[data-testid="stHorizontalBlock"]:has(.ov-fixed-pill-marker):has(.ov-pill-tone-empty) {{
        border-color: rgba(239, 68, 68, 0.7) !important;
    }}
    div[data-testid="stHorizontalBlock"]:has(.ov-fixed-pill-marker) > [data-testid="stColumn"] {{
        width: auto !important;
        min-width: 0 !important;
        flex: 0 0 auto !important;
    }}
    div[data-testid="stHorizontalBlock"]:has(.ov-fixed-pill-marker) [data-testid="stPopover"] > button {{
        background: transparent !important;
        border: none !important;
        padding: 0.18rem 0.45rem !important;
        min-height: 30px !important;
        color: #F1F5F2 !important;
        font-family: 'Sora', 'Inter', sans-serif !important;
        font-size: 0.8rem !important;
        font-weight: 700 !important;
        white-space: nowrap !important;
        box-shadow: none !important;
        transition: transform 160ms cubic-bezier(0.22, 1, 0.36, 1), opacity 160ms cubic-bezier(0.22, 1, 0.36, 1) !important;
    }}
    div[data-testid="stHorizontalBlock"]:has(.ov-fixed-pill-marker) [data-testid="stPopover"] > button:active {{
        transform: scale(0.97) !important;
    }}
    .ov-pill-left-icons {{
        display: inline-flex;
        align-items: center;
        gap: 0.32rem;
        line-height: 1;
    }}
    .token-pill-skeleton {{
        display: inline-flex;
        align-items: center;
        gap: 0.35rem;
        min-width: 146px;
        height: 34px;
        padding: 0 0.65rem;
        border-radius: 999px;
        background: #121A16;
        border: 1px solid #223229;
        position: relative;
        overflow: hidden;
    }}
    .token-pill-skeleton .skel-dot {{
        width: 16px;
        height: 16px;
        border-radius: 999px;
        background: #1F2D26;
    }}
    .token-pill-skeleton .skel-pill-txt {{
        width: 82px;
        height: 11px;
        border-radius: 999px;
        background: #1F2D26;
    }}
    .token-pill-skeleton::after {{
        content: "";
        position: absolute;
        inset: 0;
        background: linear-gradient(90deg, rgba(31,45,38,0) 0%, rgba(74,222,128,0.16) 50%, rgba(31,45,38,0) 100%);
        animation: skelSweep 300ms cubic-bezier(0.22, 1, 0.36, 1) infinite;
    }}
    .chart-slot {{
        min-height: 300px;
    }}
    .kpi-card {{
        min-height: 110px;
    }}
    @keyframes oddvaultEnter {{
        from {{ opacity: 0; transform: translateY(6px); }}
        to {{ opacity: 1; transform: translateY(0); }}
    }}
    .oddvault-enter {{
        animation: oddvaultEnter 240ms cubic-bezier(0.22, 1, 0.36, 1) both;
        animation-delay: calc(min(var(--stagger-i, 0), 3) * 20ms);
    }}
    .oddvault-steady {{
        opacity: 1;
        transform: none;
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
        animation: oddvaultRingReveal 260ms cubic-bezier(0.22, 1, 0.36, 1) both;
    }}
    @keyframes oddvaultRingReveal {{
        from {{ opacity: 0.3; transform: scale(0.92) rotate(-18deg); }}
        to {{ opacity: 1; transform: scale(1) rotate(0deg); }}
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
        animation: livePulse 280ms cubic-bezier(0.22, 1, 0.36, 1) infinite alternate;
    }}
    @keyframes livePulse {{
        from {{ opacity: 0.8; transform: scale(1); }}
        to {{ opacity: 0.25; transform: scale(1.55); }}
    }}
    .score-flash {{
        display: inline-block;
        color: #4ADE80;
        font-weight: 800;
        animation: scoreFlash 260ms cubic-bezier(0.22, 1, 0.36, 1) both;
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
        animation: sportSlide 240ms cubic-bezier(0.22, 1, 0.36, 1) forwards;
    }}
    @keyframes sportSlide {{
        from {{ transform: translateX(var(--from-x, 0%)); }}
        to {{ transform: translateX(var(--to-x, 0%)); }}
    }}
    /* Skeleton shimmer cards (compositor transform-only) */
    .skeleton-card {{
        padding: 0.95rem 1.1rem;
        min-height: 112px;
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
        animation: skelSweep 300ms cubic-bezier(0.22, 1, 0.36, 1) infinite;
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
        color: #4ADE80;
        border: 1px solid #22C55E;
    }}
    .badge-value {{
        background-color: rgba(74, 222, 128, 0.18);
        color: #4ADE80;
        border: 1px solid #4ADE80;
    }}
    .badge-neutral {{
        background-color: #18221D;
        color: #B5C7BE;
        border: 1px solid #4D735F;
    }}
    .badge-warning {{
        background-color: rgba(245, 158, 11, 0.15);
        color: #FCD34D;
        border: 1px solid #F59E0B;
    }}
    .badge-loss {{
        background-color: rgba(239, 68, 68, 0.16);
        color: #FCA5A5;
        border: 1px solid #F87171;
    }}
    .badge-live {{
        background-color: rgba(74, 222, 128, 0.12);
        color: #4ADE80;
        border: 1px solid #22C55E;
    }}
    .badge-finished {{
        background-color: #18221D;
        color: #F1F5F2;
        border: 1px solid #4D735F;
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
    .dev-test-banner {{
        background: linear-gradient(135deg, rgba(239, 68, 68, 0.20) 0%, rgba(127, 29, 29, 0.22) 100%);
        border: 1.5px solid #EF4444;
        border-left: 5px solid #EF4444;
        border-radius: 12px;
        padding: 0.78rem 1rem;
        margin: 0.4rem 0 0.75rem 0;
        color: #FEE2E2;
        font-size: 0.9rem;
        line-height: 1.45;
    }}
    .dev-test-pill {{
        display: inline-block;
        background-color: #EF4444;
        color: #140505;
        font-family: 'Sora', 'Inter', sans-serif;
        font-size: 0.72rem;
        font-weight: 800;
        letter-spacing: 0.04em;
        padding: 0.14rem 0.5rem;
        border-radius: 999px;
        margin-right: 0.45rem;
        text-transform: uppercase;
    }}
    /* Primary & secondary buttons */
    button[kind="primary"], button[kind="secondary"] {{
        transition: transform 160ms cubic-bezier(0.22, 1, 0.36, 1), opacity 160ms cubic-bezier(0.22, 1, 0.36, 1) !important;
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
        min-height: 44px !important;
    }}
    button[kind="primary"]:hover {{
        background-color: #4ADE80 !important;
        border-color: #4ADE80 !important;
        color: #06110B !important;
    }}
    button[kind="secondary"] {{
        background-color: #121A16 !important;
        color: #F1F5F2 !important;
        border: 1.5px solid #4D735F !important;
        font-weight: 600 !important;
        border-radius: 10px !important;
        min-height: 44px !important;
    }}
    button[kind="secondary"]:hover {{
        border-color: #4ADE80 !important;
        color: #4ADE80 !important;
    }}
    /* Selectboxes, expanders, metrics, tables (WCAG 1.4.11 border contrast >= 3:1) */
    [data-baseweb="select"] > div, input, textarea {{
        background-color: #121A16 !important;
        border-color: #4D735F !important;
        color: #F1F5F2 !important;
        border-radius: 10px !important;
    }}
    [data-baseweb="popover"] ul, [data-baseweb="menu"] {{
        background-color: #121A16 !important;
        border: 1px solid #4D735F !important;
    }}
    [data-baseweb="menu"] li {{
        color: #F1F5F2 !important;
    }}
    [data-baseweb="menu"] li:hover {{
        background-color: #1F2D26 !important;
    }}
    [data-testid="stExpander"] {{
        background-color: #121A16 !important;
        border: 1px solid #4D735F !important;
        border-radius: 12px !important;
    }}
    [data-testid="stMetric"] {{
        background-color: #121A16;
        border: 1px solid #4D735F;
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
    /* Popup Dialogs (st.dialog width="large" ~720px, dimmed backdrop, centered, internal scroll) */
    [data-testid="stDialog"] [data-baseweb="modal"] {{
        background-color: rgba(4, 9, 7, 0.78) !important;
        backdrop-filter: blur(4px);
    }}
    [data-testid="stDialog"] [data-baseweb="modal"] > div {{
        display: flex !important;
        align-items: center !important;
        justify-content: center !important;
        width: 100% !important;
        background: transparent !important;
    }}
    [data-testid="stDialog"] [role="dialog"],
    [data-baseweb="modal"] [role="dialog"] {{
        margin: auto !important;
        width: min(720px, calc(100vw - 24px)) !important;
        max-width: 720px !important;
        max-height: 85vh !important;
        overflow-y: auto !important;
        background: linear-gradient(165deg, #16221C 0%, #0F1713 100%) !important;
        border: 1px solid rgba(74, 222, 128, 0.36) !important;
        border-radius: 18px !important;
        color: #F1F5F2 !important;
        box-shadow: 0 24px 60px rgba(0, 0, 0, 0.72), 0 0 28px rgba(34, 197, 94, 0.14) !important;
        animation: oddvaultDialogIn 220ms cubic-bezier(0.22, 1, 0.36, 1) both;
    }}
    @keyframes oddvaultDialogIn {{
        from {{ opacity: 0; transform: translateY(8px) scale(0.985); }}
        to {{ opacity: 1; transform: translateY(0) scale(1); }}
    }}
    [data-testid="stDialog"] [role="dialog"] button[aria-label="Close"] {{
        color: #F1F5F2 !important;
        background-color: #1B2922 !important;
        border: 1px solid #2A3F34 !important;
        border-radius: 999px !important;
    }}
    [data-testid="stDialog"] [role="dialog"] button[aria-label="Close"]:focus-visible {{
        outline: 2px solid #4ADE80 !important;
        outline-offset: 2px !important;
    }}
    .check-list {{
        list-style: none;
        padding-left: 0;
        margin: 0.65rem 0 0 0;
    }}
    .check-list li {{
        display: flex;
        align-items: flex-start;
        gap: 0.45rem;
        font-size: 0.88rem;
        color: #E6EFEA;
        margin-bottom: 0.36rem;
        line-height: 1.4;
    }}
    .check-mark {{
        color: #4ADE80;
        font-weight: 800;
        flex-shrink: 0;
    }}
    .legal-summary-box {{
        background: rgba(34, 197, 94, 0.08);
        border: 1px solid rgba(34, 197, 94, 0.32);
        border-radius: 12px;
        padding: 0.72rem 0.9rem;
        margin: 0.45rem 0 0.75rem 0;
        font-size: 0.88rem;
        color: #E6EFEA;
        line-height: 1.45;
    }}
    @media (max-width: 767px) {{
        [data-testid="stDialog"] [role="dialog"],
        [data-baseweb="modal"] [role="dialog"] {{
            width: calc(100vw - 20px) !important;
            max-width: calc(100vw - 20px) !important;
            max-height: 85vh !important;
            border-radius: 16px !important;
        }}
        *, *::before, *::after {{
            box-sizing: border-box;
        }}
        html, body, .stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"],
        section.main, [data-testid="stMainBlockContainer"], .block-container,
        [data-testid="stVerticalBlock"], [data-testid="stElementContainer"],
        [data-testid="stMarkdownContainer"], [data-testid="stColumn"] > div,
        iframe, [data-testid="stIFrame"], [data-testid="stPlotlyChart"],
        [data-testid="stDataFrame"], [data-testid="stAlert"] {{
            max-width: 100% !important;
            min-width: 0 !important;
            width: 100% !important;
            overflow-x: hidden !important;
        }}
        .block-container, [data-testid="stMainBlockContainer"] {{
            padding-top: 3.6rem !important;
            padding-left: 0.65rem !important;
            padding-right: 0.65rem !important;
            overflow-x: hidden !important;
        }}
        .brand-bar {{
            flex-wrap: wrap;
            overflow: hidden;
        }}
        .brand-bar::before {{
            left: 0;
            right: 0;
        }}
        .brand-right {{
            width: 100%;
            justify-content: flex-start;
        }}
        .brand-mode-pill {{
            white-space: normal;
            font-size: 0.72rem;
            padding: 0.24rem 0.55rem;
            max-width: 100%;
        }}
        [data-testid="stHorizontalBlock"] {{
            width: 100% !important;
            max-width: 100% !important;
            gap: 0.35rem !important;
        }}
        [data-testid="stHorizontalBlock"]:has(button):not(:has(.card)):not(:has([data-baseweb="select"])):not(:has([data-testid="stSelectbox"])):not(:has(.ov-fixed-pill-marker)) {{
            flex-direction: row !important;
            flex-wrap: wrap !important;
        }}
        [data-testid="stHorizontalBlock"]:has(button):not(:has(.card)):not(:has([data-baseweb="select"])):not(:has([data-testid="stSelectbox"])):not(:has(.ov-fixed-pill-marker)) > [data-testid="stColumn"] {{
            width: calc(50% - 0.35rem) !important;
            min-width: 0 !important;
            max-width: calc(50% - 0.35rem) !important;
            flex: 0 0 calc(50% - 0.35rem) !important;
        }}
        [data-testid="stHorizontalBlock"]:has([data-baseweb="select"]),
        [data-testid="stHorizontalBlock"]:has([data-testid="stSelectbox"]),
        [data-testid="stHorizontalBlock"]:has(.kpi-card),
        [data-testid="stHorizontalBlock"]:has(.card) {{
            flex-direction: column !important;
        }}
        [data-testid="stHorizontalBlock"]:has([data-baseweb="select"]) > [data-testid="stColumn"],
        [data-testid="stHorizontalBlock"]:has([data-testid="stSelectbox"]) > [data-testid="stColumn"],
        [data-testid="stHorizontalBlock"]:has(.kpi-card) > [data-testid="stColumn"],
        [data-testid="stHorizontalBlock"]:has(.card) > [data-testid="stColumn"] {{
            width: 100% !important;
            max-width: 100% !important;
            flex: 1 1 100% !important;
        }}
        [data-testid="stHorizontalBlock"]:has(button):not(:has(.card)):not(:has([data-baseweb="select"])):not(:has([data-testid="stSelectbox"])):not(:has(.ov-fixed-pill-marker)) button {{
            padding: 0.36rem 0.4rem !important;
            font-size: 0.8rem !important;
            white-space: nowrap !important;
            overflow: hidden !important;
            text-overflow: ellipsis !important;
        }}
        div[data-testid="stHorizontalBlock"]:has(.ov-fixed-pill-marker) {{
            top: 8px !important;
            right: 10px !important;
            width: auto !important;
            min-width: 132px !important;
            overflow: visible !important;
        }}
        div[data-testid="stHorizontalBlock"]:has(.ov-fixed-pill-marker) [data-testid="stColumn"] > div,
        div[data-testid="stHorizontalBlock"]:has(.ov-fixed-pill-marker) [data-testid="stElementContainer"],
        div[data-testid="stHorizontalBlock"]:has(.ov-fixed-pill-marker) [data-testid="stMarkdownContainer"] {{
            width: auto !important;
            max-width: fit-content !important;
            overflow: visible !important;
        }}
        .brand-title {{
            font-size: 1.28rem;
        }}
        .match-row-head {{
            gap: 0.28rem;
        }}
        .match-team-side {{
            gap: 0.3rem;
            min-width: 0;
        }}
        .match-team-name {{
            font-size: 0.78rem;
            word-break: break-word;
            min-width: 0;
        }}
        .match-center-score {{
            padding: 0.18rem 0.36rem;
            font-size: 0.75rem;
        }}
        .card .avatar-team {{
            width: 24px !important;
            height: 24px !important;
            font-size: 9px !important;
        }}
        .kpi-value {{
            font-size: 1.35rem;
        }}
        .history-row {{
            flex-wrap: wrap;
            gap: 0.4rem;
        }}
    }}
    @media (prefers-reduced-motion: reduce) {{
        *, *::before, *::after {{
            animation: none !important;
            transition: none !important;
        }}
        .card:hover, .card:active, button[kind="primary"]:active, button[kind="secondary"]:active,
        div[data-testid="stHorizontalBlock"]:has(.ov-fixed-pill-marker) [data-testid="stPopover"] > button:active {{
            transform: none !important;
        }}
    }}
    {SIDEBAR_NAV_CSS}
</style>
""",
    unsafe_allow_html=True,
)

PAGES = ["Today", "Picks", "Match", "Results", "Dashboard", "Groups", "Account", "About"]
EXTRA_PAGES = {"legal": "Legal", "admin": "Admin"}
SPORTS = ["Football", "Basketball", "American Football", "Ice Hockey"]
NLRC_HELP_URL = "https://www.nlrc.gov.ng/"


def _auth_health() -> dict:
    return inspect_auth_and_billing_health()


def _oidc_configured() -> bool:
    return bool(_auth_health()["oidc_ready"])


def _format_missing_auth_message(health: dict) -> str:
    missing = health.get("missing_auth_keys") or []
    if missing:
        keys_txt = ", ".join(missing)
        return (
            f"Google Sign-In is turned off right now because `[auth]` is missing: **{keys_txt}** "
            "in `.streamlit/secrets.toml` (laptop) or Streamlit Cloud Secrets (online)."
        )
    if not health.get("redirect_uri_valid"):
        return (
            "Google Sign-In needs a valid `redirect_uri` ending in `/oauth2callback` "
            "(`http://localhost:8501/oauth2callback` locally or `https://<your-app>.streamlit.app/oauth2callback` online)."
        )
    return "Google Sign-In is ready."


def _current_request_host() -> Optional[str]:
    """Safely read request Host header from st.context without failing outside HTTP context."""
    try:
        hdrs = getattr(st.context, "headers", None)
        if hdrs:
            return hdrs.get("Host") or hdrs.get("host")
    except Exception:
        pass
    return None


def is_dev_login_allowed() -> bool:
    """Strictly allow localhost developer test login ONLY when DEV_TEST_LOGIN=true locally."""
    return is_local_dev_test_login_enabled(host_header=_current_request_host())


def _safe_start_login(health: dict):
    """Invoke st.login() and catch OIDC configuration errors with plain-English messages (never expose secrets)."""
    try:
        st.login()
    except Exception as exc:
        st.error(friendly_auth_error(exc, health=health))


def _invalidate_user_plan_cache():
    st.session_state.pop("_run_user_ctx", None)


def _request_plans_popup():
    st.session_state["_open_plans_requested"] = True


def _request_settings_popup(tab_name: str = "Account"):
    st.session_state["settings_popup_tab"] = tab_name
    st.session_state["_open_settings_requested"] = True


def _toggle_sports_nav():
    st.session_state["nav_sports_expanded"] = not bool(st.session_state.get("nav_sports_expanded", False))


def _toggle_more_drawer(open_state: Optional[bool] = None):
    if open_state is None:
        st.session_state["nav_more_drawer_open"] = not bool(st.session_state.get("nav_more_drawer_open", False))
    else:
        st.session_state["nav_more_drawer_open"] = bool(open_state)


def _select_global_sport(new_sport: str):
    if new_sport not in SPORTS:
        return
    st.session_state["active_sport"] = new_sport
    _select_sport("picks", new_sport)
    _select_sport("match", new_sport)
    if st.session_state.get("active_page") not in ("Today", "Picks", "Match"):
        st.session_state["active_page"] = "Today"
        st.query_params["page"] = "today"
    st.session_state["nav_more_drawer_open"] = False


def _nav_to(page_name: str, query_val: Optional[str] = None):
    st.session_state["active_page"] = page_name
    st.query_params["page"] = (query_val or page_name).lower()
    st.session_state["nav_more_drawer_open"] = False
    st.session_state.pop("_last_painted_view", None)


def _set_dev_plan(mode: str):
    set_dev_test_user_plan(mode)
    _invalidate_user_plan_cache()


def _exit_dev_user():
    st.session_state.pop("dev_test_user_active", None)
    _invalidate_user_plan_cache()


def _select_sport(key_prefix: str, new_sport: str):
    cur = st.session_state.get(f"{key_prefix}_sport", "Football")
    cur_idx = SPORTS.index(cur) if cur in SPORTS else 0
    st.session_state[f"{key_prefix}_prev_idx"] = cur_idx
    st.session_state[f"{key_prefix}_sport"] = new_sport
    st.session_state[f"_just_switched_sport_{key_prefix}"] = (cur != new_sport)


def _toggle_today_match(sport: str, match_id: int):
    target = (sport, match_id)
    if st.session_state.get("selected_today_match_id") == target:
        st.session_state["selected_today_match_id"] = None
    else:
        st.session_state["selected_today_match_id"] = target


def _select_results_range(r_lbl: str):
    st.session_state["results_chart_range"] = r_lbl


def _page_enter_class(view_tag: str) -> str:
    """Animate entrance once per view switch; never re-trigger opacity 0->1 on same-page clicks."""
    painted = st.session_state.get("_painted_views_once")
    if not isinstance(painted, set):
        painted = set()
    active_view = st.session_state.get("_active_view_tag")
    if active_view != view_tag:
        st.session_state["_active_view_tag"] = view_tag
        return "oddvault-enter"
    if view_tag not in painted:
        return "oddvault-enter"
    return "oddvault-steady"


def get_signed_in_email() -> str:
    """Safely read verified OIDC user email from st.user without crashing if unconfigured."""
    try:
        if bool(getattr(st.user, "is_logged_in", False)):
            em = getattr(st.user, "email", "")
            return str(em).strip().lower() if em else ""
    except Exception:
        pass
    return ""


def _get_signed_in_name() -> Optional[str]:
    try:
        if bool(getattr(st.user, "is_logged_in", False)):
            nm = getattr(st.user, "name", None)
            return str(nm).strip()[:120] if nm else None
    except Exception:
        pass
    return None


def get_current_user_plan() -> dict:
    """Resolve current user's effective tier, token balance, refill date, and capabilities strictly from DB state."""
    cached = st.session_state.get("_run_user_ctx")
    if isinstance(cached, dict) and cached.get("_memo_active"):
        return cached

    email = get_signed_in_email()
    if not email:
        if st.session_state.get("dev_test_user_active"):
            if is_dev_login_allowed():
                user = get_or_create_dev_test_user()
                eff = get_effective_plan(user)
                caps = get_tier_capabilities(eff)
                bal = None if caps.get("unlimited") else int(user.token_balance or 0)
                refill_lbl = user.token_refill_at.strftime("%b %d, %Y") if user.token_refill_at else "Monthly"
                ctx = {
                    "_memo_active": True,
                    "logged_in": True,
                    "is_dev_test": True,
                    "email": user.email,
                    "display_name": user.display_name or "Developer Test User",
                    "plan": eff,
                    "tokens_left": bal,
                    "unlimited": bool(caps.get("unlimited")),
                    "low_tokens": (bal is not None) and (0 < bal <= LOW_TOKEN_WARNING_THRESHOLD),
                    "out_of_tokens": (bal is not None) and (bal <= 0),
                    "next_refill_label": refill_lbl,
                    "caps": caps,
                    "user": user,
                }
                st.session_state["_run_user_ctx"] = ctx
                return ctx
            st.session_state.pop("dev_test_user_active", None)
        ctx = {
            "_memo_active": True,
            "logged_in": False,
            "is_dev_test": False,
            "email": "",
            "display_name": "Guest",
            "plan": "free",
            "tokens_left": FREE_MONTHLY_TOKENS,
            "unlimited": False,
            "low_tokens": False,
            "out_of_tokens": False,
            "next_refill_label": "After sign-in",
            "caps": get_tier_capabilities("free"),
            "user": None,
        }
        st.session_state["_run_user_ctx"] = ctx
        return ctx

    user = sync_user_expiry(email)
    if user is None:
        accepted_on_gate = any(
            bool(st.session_state.get(k))
            for k in list(st.session_state.keys())
            if str(k).startswith("gate_terms_") or k == "signup_terms_check"
        )
        mkt_pref = st.session_state.pop("pending_signup_marketing_opt_in", None)
        user = get_or_create_user(
            email,
            auth_provider="google",
            accept_terms=accepted_on_gate,
            accept_marketing=mkt_pref,
            display_name=_get_signed_in_name(),
        )
    eff = get_effective_plan(user)
    caps = get_tier_capabilities(eff)
    bal = None if caps.get("unlimited") else int(user.token_balance or 0)
    refill_lbl = user.token_refill_at.strftime("%b %d, %Y") if user.token_refill_at else "Monthly"
    ctx = {
        "_memo_active": True,
        "logged_in": True,
        "is_dev_test": False,
        "email": email,
        "display_name": user.display_name or email.split("@", 1)[0].replace(".", " ").title(),
        "plan": eff,
        "tokens_left": bal,
        "unlimited": bool(caps.get("unlimited")),
        "low_tokens": (bal is not None) and (0 < bal <= LOW_TOKEN_WARNING_THRESHOLD),
        "out_of_tokens": (bal is not None) and (bal <= 0),
        "next_refill_label": refill_lbl,
        "caps": caps,
        "user": user,
    }
    st.session_state["_run_user_ctx"] = ctx
    return ctx


def _trigger_terms_popup(tab_name: str = "Terms of Use"):
    """Open the Terms/Privacy/Refunds dialog focused on the requested document."""
    st.session_state["terms_popup_doc"] = tab_name
    open_terms_popup()


@st.dialog("Plans & Access", width="large", dismissible=True)
def open_plans_popup():
    """Focused Free vs Premium comparison popup (reads all plan data from billing_config)."""
    user_ctx = get_current_user_plan()
    health = _auth_health()
    eff_plan = user_ctx["plan"]
    is_paid = eff_plan in (*PAID_TIERS, "premium")

    mode_txt = "TEST MODE ONLY · No real money moves" if BILLING_TEST_MODE else "Live Billing"
    st.caption(f"{mode_txt} · Card details are handled safely on Paystack's hosted checkout.")

    if not user_ctx["logged_in"]:
        if health["oidc_ready"]:
            st.info("Please sign in to choose a plan and unlock paid subscriptions.")
        else:
            st.warning(
                "Please sign in to choose a plan. " + _format_missing_auth_message(health)
            )
    elif (not is_paid) and (not health["paystack_secret_ready"]):
        st.warning(
            "Test checkout cannot start yet because `PAYSTACK_SECRET_KEY` (`sk_test_...`) "
            "is missing from `.env` (laptop) or Streamlit Cloud Secrets (online)."
        )

    c_cur, c_tier = st.columns(2)
    cur_keys = list(CURRENCY_RATES.keys())
    with c_cur:
        sel_cur = st.selectbox(
            "Currency",
            cur_keys,
            format_func=lambda c: CURRENCY_RATES[c]["label"],
            key="plans_popup_currency",
        )
    with c_tier:
        if is_paid:
            active_tier_key = "vault" if eff_plan == "premium" else eff_plan
            st.caption(f"Current Premium option: **{TIER_CONFIGS[active_tier_key]['name']}**")
            sel_tier = active_tier_key
        else:
            sel_tier = st.selectbox(
                "Premium option",
                list(PAID_TIERS),
                index=list(PAID_TIERS).index("pro") if "pro" in PAID_TIERS else 0,
                format_func=lambda k: f"{TIER_CONFIGS[k]['name']} (${TIER_CONFIGS[k]['price_usd']}/mo)",
                key="plans_popup_tier_sel",
            )

    pdata = build_plans_popup_data(user_plan=eff_plan, currency=sel_cur, selected_paid_tier=sel_tier)
    free_c = pdata["free_card"]
    prem_c = pdata["premium_card"]

    col_free, col_prem = st.columns(2)
    with col_free:
        free_badge = _badge_html("Your plan", "neutral") if free_c["is_current"] else ""
        free_items = "".join(
            f'<li><span class="check-mark">&#10003;</span><span>{it}</span></li>'
            for it in free_c["features"]
        )
        free_border = "border-color:#22C55E;" if free_c["is_current"] else ""
        st.markdown(
            f"""
            <div class="card plan-card" style="{free_border}">
                <div class="card-meta">Starter Access {free_badge}</div>
                <div class="card-title">{free_c['name']} — {free_c['price']}</div>
                <ul class="check-list">{free_items}</ul>
            </div>
            """,
            unsafe_allow_html=True,
        )
        if free_c["is_current"]:
            if st.button(free_c["button_label"], use_container_width=True, key="plans_pop_free_btn"):
                st.rerun()
        else:
            if st.button(free_c["button_label"], use_container_width=True, key="plans_pop_free_acct_btn"):
                st.session_state["active_page"] = "Account"
                st.query_params["page"] = "account"
                st.rerun()

    with col_prem:
        rec_badge = _badge_html(prem_c["recommended_label"], "value")
        cur_badge = _badge_html("Your plan", "reliable") if prem_c["is_current"] else ""
        prem_items = "".join(
            f'<li><span class="check-mark">&#10003;</span><span>{it}</span></li>'
            for it in prem_c["features"]
        )
        st.markdown(
            f"""
            <div class="card plan-card card-featured" style="border:1.5px solid #22C55E;">
                <div class="card-meta" style="color:#4ADE80;">{rec_badge}{cur_badge}</div>
                <div class="card-title">{prem_c['name']} — {prem_c['price']}</div>
                <ul class="check-list">{prem_items}</ul>
            </div>
            """,
            unsafe_allow_html=True,
        )
        if prem_c["show_subscribe_button"]:
            if user_ctx.get("is_dev_test"):
                if st.button("Switch to Premium (Test User)", type="primary", use_container_width=True, key="plans_pop_dev_prem_btn"):
                    set_dev_test_user_plan("premium")
                    st.rerun()
            elif user_ctx["logged_in"]:
                if not health["paystack_secret_ready"]:
                    st.button(
                        f"Subscribe — {prem_c['tier_name']} (Test Key Missing)",
                        disabled=True,
                        use_container_width=True,
                        key="plans_pop_sub_missing_key_btn",
                    )
                elif st.button(prem_c["button_label"], type="primary", use_container_width=True, key="plans_pop_sub_btn"):
                    lim = RateLimiter(max_attempts=5, window_seconds=60)
                    if not lim.check_and_record(f"checkout:{user_ctx['email']}"):
                        st.warning("Too many checkout attempts. Please wait a minute and try again.")
                    else:
                        res = create_checkout_session(user_email=user_ctx["email"], target_tier=sel_tier)
                        if res.get("ok"):
                            st.session_state["popup_checkout_url"] = res["authorization_url"]
                            st.session_state["popup_checkout_name"] = prem_c["tier_name"]
                        else:
                            st.warning(res.get("error") or "Could not start Paystack Test checkout.")
            else:
                if health["oidc_ready"]:
                    if st.button("Sign in to Subscribe", type="primary", use_container_width=True, key="plans_pop_signin_btn"):
                        _safe_start_login(health)
                else:
                    st.button(
                        "Please Sign In to Choose a Plan",
                        disabled=True,
                        use_container_width=True,
                        key="plans_pop_signin_disabled_btn",
                    )
        else:
            if user_ctx.get("is_dev_test"):
                if st.button("Switch to Free (Test User)", type="secondary", use_container_width=True, key="plans_pop_dev_free_btn"):
                    set_dev_test_user_plan("free")
                    st.rerun()
            elif st.button("Manage Subscription", type="secondary", use_container_width=True, key="plans_pop_manage_btn"):
                st.session_state["active_page"] = "Account"
                st.query_params["page"] = "account"
                st.rerun()

    if (not user_ctx["logged_in"]) and is_dev_login_allowed():
        if st.button("Continue as test user", use_container_width=True, key="plans_pop_dev_login_btn"):
            get_or_create_dev_test_user()
            st.session_state["dev_test_user_active"] = True
            _invalidate_user_plan_cache()
            st.rerun()

    if st.session_state.get("popup_checkout_url") and not is_paid:
        st.link_button(
            f"Open Paystack Hosted Checkout — {st.session_state.get('popup_checkout_name', 'Premium')} (Test Mode)",
            st.session_state["popup_checkout_url"],
            type="primary",
            use_container_width=True,
        )

    st.markdown("---")
    st.markdown("#### Extra Token Packs (Test Mode Only)")
    st.caption(
        "Need extra analyses before your next monthly refill? Buy a one-off pack in TEST MODE ONLY. "
        "Tokens unlock match analysis — they never promise or guarantee winnings."
    )
    pk_cols = st.columns(len(TOKEN_PACKS))
    for p_col, p_key in zip(pk_cols, TOKEN_PACKS):
        pack = TOKEN_PACKS[p_key]
        p_price = format_tier_price(pack["price_usd"], sel_cur)
        with p_col:
            st.markdown(
                f"""
                <div class="card" style="padding:0.75rem 0.85rem;margin-bottom:0.45rem;">
                    <div class="card-meta" style="color:#4ADE80;">{pack['badge']}</div>
                    <div class="card-title">{pack['tokens']} Tokens</div>
                    <div class="card-meta"><strong>{p_price}</strong> (${pack['price_usd']})</div>
                </div>
                """,
                unsafe_allow_html=True,
            )
            pack_disabled = (not user_ctx["logged_in"]) or user_ctx.get("is_dev_test") or (not health["paystack_secret_ready"])
            if st.button(
                f"Buy {pack['tokens']} Tokens",
                disabled=pack_disabled,
                use_container_width=True,
                key=f"plans_pop_pack_{p_key}",
            ):
                lim = RateLimiter(max_attempts=5, window_seconds=60)
                if not lim.check_and_record(f"checkout_pack:{user_ctx['email']}"):
                    st.warning("Too many checkout attempts. Please wait a minute and try again.")
                else:
                    p_res = create_token_pack_checkout(user_email=user_ctx["email"], pack_key=p_key)
                    if p_res.get("ok"):
                        st.session_state["popup_pack_checkout_url"] = p_res["authorization_url"]
                        st.session_state["popup_pack_name"] = pack["name"]
                    else:
                        st.warning(p_res.get("error") or "Could not initialize token pack checkout.")

    if st.session_state.get("popup_pack_checkout_url"):
        st.link_button(
            f"Open Paystack Checkout — {st.session_state.get('popup_pack_name', 'Token Pack')} (Test Mode)",
            st.session_state["popup_pack_checkout_url"],
            type="primary",
            use_container_width=True,
        )

    st.caption(
        f"{pdata['note']} Unspent token packs and billing errors follow our Refund Policy; spent tokens and lost picks are non-refundable. "
        "Tokens unlock analysis only and never promise winnings."
    )
    pop_r1, pop_r2 = st.columns(2)
    with pop_r1:
        if st.button("Read Refund Policy", use_container_width=True, key="plans_popup_refund_btn"):
            _trigger_terms_popup("Refund and Cancellation")
    with pop_r2:
        if st.button("Close", use_container_width=True, key="plans_popup_close"):
            st.session_state.pop("popup_checkout_url", None)
            st.session_state.pop("popup_pack_checkout_url", None)
            st.rerun()


def _render_contact_feedback_form(key_prefix: str = "contact_pop", prefill_email: str = ""):
    """Render accessible Contact, Support & Data Rights form with explicit consent notice."""
    st.markdown("#### Send a Message, Accessibility Report, or Data Request")
    st.caption(
        "What we collect: only the category, subject, message, and optional email you enter here so we can "
        f"reply or fix the issue (Privacy Policy version `{POLICY_VERSION}`). Nothing is shared with advertisers."
    )
    if st.button("Read Privacy Policy", key=f"{key_prefix}_priv_link"):
        _trigger_terms_popup("Privacy Policy")

    cat_options = [
        "General support",
        "Wrong score or bug report",
        "Billing or refund request",
        "Accessibility barrier (WCAG)",
        "Privacy / data access or deletion",
    ]
    with st.form(key=f"{key_prefix}_form"):
        fb_cat = st.selectbox("Topic (required)", cat_options, key=f"{key_prefix}_cat")
        fb_email = st.text_input(
            "Your email (optional for bug reports; required if you want a reply)",
            value=prefill_email,
            key=f"{key_prefix}_email",
        )
        fb_subj = st.text_input("Subject (required)", key=f"{key_prefix}_subj")
        fb_msg = st.text_area("Message (required, at least 10 characters)", height=110, key=f"{key_prefix}_msg")
        fb_priv_ok = st.checkbox(
            "Required: I confirm I have read the Privacy Policy describing how this support message is handled.",
            value=False,
            key=f"{key_prefix}_priv_ok",
        )
        submitted = st.form_submit_button("Send Message", type="primary", use_container_width=True)
        if submitted:
            try:
                saved_fb = save_support_feedback(
                    category=fb_cat,
                    subject=fb_subj,
                    message=fb_msg,
                    privacy_acknowledged=fb_priv_ok,
                    email=fb_email.strip() or None,
                    policy_version=POLICY_VERSION,
                )
                st.success(
                    f"Message #{saved_fb['id']} saved under Privacy Policy {saved_fb['policy_version']}. "
                    f"Expected reply: {BUSINESS_DETAILS['support_response_days']}."
                )
            except ValueError as exc:
                st.error(f"Error in form: {exc}")


def _record_bar_html(rec: str) -> str:
    """Three-part record bar (W/D/L counts) for a record like '1W-0D-1L'."""
    parts = (rec or "").split("-")
    if len(parts) != 3:
        return ""
    nums = []
    for p in parts:
        digits = "".join(ch for ch in p if ch.isdigit())
        if not digits:
            return ""
        nums.append(int(digits))
    if sum(nums) <= 0:
        return ""
    colors = ("#2e7d32", "#f9a825", "#c62828")
    spans = "".join(
        f'<span style="flex:1;background:{colors[i]};min-width:4px;">{nums[i]}</span>'
        for i in range(3)
    )
    return f'<div style="display:flex;gap:2px;">{spans}</div>'


def _fmt_pair(vals) -> str:
    if vals is None:
        return "n/a"
    if isinstance(vals, (list, tuple)) and len(vals) == 2:
        if all(v is None for v in vals):
            return "n/a"
        return f"{vals[0]} - {vals[1]}"
    return str(vals)


@st.dialog("Past Meetings", width="large", dismissible=True)
def open_past_meetings_popup(db_path, home_team, away_team):
    """Head-to-head history between two teams (football, basketball, NFL rows)."""
    home_team = (home_team or "").strip()
    away_team = (away_team or "").strip()

    last_n_choice = st.selectbox("Show last N", ["all", "5", "10"], index=0, key="pm_last_n")
    same_venue = st.checkbox(f"Only when {home_team} is home", value=False)
    comp_input = st.text_input("Competition contains", value="").strip()
    since_txt = st.text_input("Since year (blank = any)").strip()
    since_year = int(since_txt) if since_txt.isdigit() else None

    meetings = get_past_meetings(
        db_path,
        home_team,
        away_team,
        last_n=last_n_choice,
        same_venue=same_venue,
        competition=comp_input or None,
        since_year=since_year,
    )

    s = compute_summary(meetings)
    st.caption(f"Head-to-head between {home_team} and {away_team} (newest first)")

    lines = []
    lines.append(f"Total meetings: {s['total']}")
    if s["date_range"]:
        lines.append(f"Date range: {s['date_range']}")
    lines.append(f"Home record: {s['home_record']}")
    lines.append(f"Away record: {s['away_record']}")
    if s["avg_total_goals"] is not None:
        lines.append(f"Average total goals: {s['avg_total_goals']}")
    if s["btts_freq"] is not None:
        lines.append(f"BTTS frequency: {s['btts_freq']:.0%}")
    if s["over_2_5_freq"] is not None:
        lines.append(f"Over 2.5 frequency: {s['over_2_5_freq']:.0%}")
    if s["avg_corners"] is not None:
        lines.append(f"Average corners: {s['avg_corners']}")
    if s["avg_cards"] is not None:
        lines.append(f"Average cards: {s['avg_cards']}")
    st.write("\n".join(lines))

    for side in ("Home", "Away"):
        rec = s[f"{side.lower()}_record"]
        bar = _record_bar_html(rec)
        if bar:
            st.markdown(
                f'<div style="margin:0.5rem 0;">'
                f"<span style=\"font-weight:600;\">{side} record: {rec}</span>{bar}</div>",
                unsafe_allow_html=True,
            )

    st.subheader(f"Matches ({len(meetings)})")
    if not meetings:
        st.write("No past meetings found for these filters.")
    for m in meetings:
        chip = result_chip(m)
        with st.expander(f"{m['date']} · {m['home']} vs {m['away']} · {chip}"):
            if m["home_score"] is not None and m["away_score"] is not None:
                st.write(f"Full time: {m['home_score']} - {m['away_score']}")
            if m["ht_home"] is not None or m["ht_away"] is not None:
                st.write(f"Half time: {m['ht_home']} - {m['ht_away']}")
            st.write(f"Shots: {_fmt_pair(m.get('shots'))}")
            st.write(f"Shots on target: {_fmt_pair(m.get('sot'))}")
            st.write(f"Corners: {_fmt_pair(m.get('corners'))}")
            st.write(f"Fouls: {_fmt_pair(m.get('fouls'))}")
            st.write(f"Yellow cards: {_fmt_pair(m.get('yellow'))}")
            st.write(f"Red cards: {_fmt_pair(m.get('red'))}")
            odds_txt = _fmt_pair([m.get("home_odds"), m.get("away_odds")])
            if odds_txt != "n/a":
                st.write(f"Odds: {odds_txt}")
    if st.button("Close", use_container_width=True, key="pm_close_btn"):
        st.rerun()


def open_match_popup(match_uid: str) -> None:
    if not match_uid:
        return
    st.session_state["active_match_popup"] = str(match_uid)
    try:
        st.query_params["match"] = str(match_uid)
    except Exception:
        pass


def close_match_popup() -> None:
    st.session_state.pop("active_match_popup", None)
    try:
        if "match" in st.query_params:
            del st.query_params["match"]
    except Exception:
        pass
    st.session_state["_restore_match_focus"] = True


def _toggle_bookmark_match(match_uid: str) -> None:
    bm = st.session_state.setdefault("bookmarked_matches", [])
    if match_uid in bm:
        bm.remove(match_uid)
    else:
        bm.append(match_uid)


def _load_match_popup_payload(match_uid: str, db_path: str) -> Optional[dict]:
    parsed = parse_match_uid(match_uid)
    if not parsed:
        return None
    session = get_session(db_path)
    try:
        if parsed["kind"] == "id":
            sp = parsed["sport"]
            mid = parsed["match_id"]
            if sp == "Football":
                m = session.query(Match).filter(Match.id == mid).first()
            elif sp == "Basketball":
                m = session.query(BasketballMatch).filter(BasketballMatch.id == mid).first()
            elif sp == "Ice Hockey":
                m = session.query(IceHockeyMatch).filter(IceHockeyMatch.id == mid).first()
            else:
                m = session.query(AmericanFootballMatch).filter(AmericanFootballMatch.id == mid).first()
            if not m:
                return None
            return {
                "uid": match_uid,
                "sport": sp,
                "match_id": m.id,
                "league": m.league,
                "date": str(m.match_date),
                "kickoff_wat": getattr(m, "match_time", None) or "TBD",
                "home_team": m.home_team,
                "away_team": m.away_team,
                "home_score": getattr(m, "home_score", None),
                "away_score": getattr(m, "away_score", None),
                "status": getattr(m, "fixture_status", None) or ("FT" if getattr(m, "home_score", None) is not None else "NS"),
                "home_odds": getattr(m, "home_odds", None),
                "draw_odds": getattr(m, "draw_odds", None),
                "away_odds": getattr(m, "away_odds", None),
            }
        return {
            "uid": match_uid,
            "sport": parsed["sport"],
            "match_id": None,
            "league": parsed["league"],
            "date": "",
            "kickoff_wat": "",
            "home_team": parsed["home_team"],
            "away_team": parsed["away_team"],
            "home_score": None,
            "away_score": None,
            "status": "Preview",
            "home_odds": None,
            "draw_odds": None,
            "away_odds": None,
        }
    finally:
        session.close()


@st.cache_data(ttl=60, show_spinner=False)
def _cached_match_popup_data(
    match_uid: str,
    db_path: str,
    db_sig: str,
    allow_log: bool,
    model_version: str = MODEL_VERSION,
):
    from src.core.match_popup_service import build_match_popup_data
    return build_match_popup_data(
        match_uid=match_uid,
        db_path=db_path,
        allow_log=allow_log,
        model_version=model_version,
    )


@st.dialog("Match Details", width="large", dismissible=True)
def open_match_detail_popup(match_uid: str):
    """Large desktop popup / full-screen mobile sheet with remembered tabs."""
    from src.core.match_popup_service import apply_popup_plan_gating
    from src.core.paystack_billing import consume_prediction_token
    from src.core.settings import get_settings

    top_c1, top_c2 = st.columns([4, 1])
    with top_c2:
        if st.button("← Back", key="match_popup_close_btn", use_container_width=True):
            close_match_popup()
            st.rerun()

    skel_slot = st.empty()
    if st.session_state.get("_match_popup_loading") == match_uid:
        skel_slot.markdown(render_skeleton_cards_html(1), unsafe_allow_html=True)
        st.session_state.pop("_match_popup_loading", None)

    db_path = get_db_path()
    db_sig = _db_mtime_sig(db_path)
    raw_popup = _cached_match_popup_data(
        match_uid=match_uid,
        db_path=db_path,
        db_sig=db_sig,
        allow_log=not is_online_readonly(),
        model_version=MODEL_VERSION,
    )
    skel_slot.empty()

    if not raw_popup:
        st.warning("That match could not be found in the current database.")
        return

    user_ctx = get_current_user_plan()
    user_plan = user_ctx["plan"]
    unlocked_set = set(st.session_state.setdefault("unlocked_popup_matches", []))
    popup = apply_popup_plan_gating(raw_popup, user_plan=user_plan, unlocked_uids=unlocked_set)

    # 1. Header with initials circles, league & country, WAT kickoff, status, Last updated
    h_av = render_initials_circle_html(team_initials(popup["home_team"]), variant="team", size=38)
    a_av = render_initials_circle_html(team_initials(popup["away_team"]), variant="team", size=38)
    country_part = f" ({popup['country']})" if popup.get("country") else ""
    score_part = f" · Score: {popup['home_score']} - {popup['away_score']}" if popup.get("home_score") is not None else ""
    with top_c1:
        st.markdown(
            f'<div style="display:flex;align-items:center;gap:0.65rem;flex-wrap:wrap;">'
            f'{h_av}<strong>{html.escape(popup["home_team"])}</strong>'
            f'<span style="color:#8FA39A;">vs</span>'
            f'{a_av}<strong>{html.escape(popup["away_team"])}</strong>'
            f'</div>',
            unsafe_allow_html=True,
        )
        st.caption(
            f"{popup['sport']} · {popup['league']}{country_part} · "
            f"{popup['date']} {popup['kickoff_wat']} · Status: {popup['status']}{score_part} · "
            f"Last updated: {popup['last_updated']}"
        )

    # 2. Verdict Card (always visible above tabs)
    bm_list = st.session_state.setdefault("bookmarked_matches", [])
    is_bm = match_uid in bm_list
    verdict = popup.get("verdict") or {}
    v_col1, v_col2 = st.columns([3.5, 1])
    with v_col1:
        v_badge = _badge_html("Reliable" if verdict.get("has_reliable") else "Not reliable yet", "reliable" if verdict.get("has_reliable") else "neutral")
        v_nums = ""
        if verdict.get("this_match_prob") is not None:
            v_nums = (
                f"<div class='card-meta' style='margin-top:0.25rem;'>"
                f"This match: <strong>{verdict['this_match_prob']*100:.1f}%</strong> · "
                f"Bet type record: <strong>{verdict.get('tested_accuracy', 0)*100:.1f}%</strong> "
                f"({verdict.get('sample_size', 0)} tests)</div>"
            )
        st.markdown(
            f'<div class="card card-featured" style="padding:0.75rem 1rem; margin-bottom:0.65rem;">'
            f'<div class="card-meta">Verdict {v_badge}</div>'
            f'<div><strong>{html.escape(str(verdict.get("title", "No reliable pick for this match")))}</strong></div>'
            f'<div class="card-meta">{html.escape(str(verdict.get("subtitle", "")))}</div>'
            f'{v_nums}</div>',
            unsafe_allow_html=True,
        )
    with v_col2:
        if st.button("★ Saved" if is_bm else "☆ Bookmark", key="popup_bm_btn", use_container_width=True):
            _toggle_bookmark_match(match_uid)
            st.rerun()

    if user_ctx["logged_in"]:
        from src.core.group_chat import GroupChatError
        from src.core.group_chat_db import PersistentGroupChatStore
        _gstore = PersistentGroupChatStore()
        _my_groups = _gstore.get_groups_for_user(user_ctx["email"])
        if _my_groups:
            with st.expander("Share match to a group (discussion only)", expanded=False):
                _gmap = {g["id"]: g["name"] for g in _my_groups}
                _sgid = st.selectbox("Group", list(_gmap.keys()), format_func=lambda x: _gmap[x], key="popup_share_gid")
                if st.button("Post match card to group", key="popup_share_post_btn"):
                    try:
                        _gstore.share_match_to_group(
                            group_id=_sgid,
                            user_id=user_ctx["email"],
                            match_label=f"{popup['home_team']} vs {popup['away_team']}",
                            league=popup["league"],
                            kickoff_wat=f"{popup['date']} {popup['kickoff_wat']}",
                            match_uid=match_uid,
                        )
                        st.success("Match card shared for discussion.")
                    except GroupChatError as exc:
                        st.warning(str(exc))

    # 3. Remembered Tabs (Prediction, Odds, Form, Past meetings, Stats)
    tab_choices = ["Prediction", "Odds", "Form", "Past meetings", "Stats"]
    if st.session_state.get("match_popup_tab") not in tab_choices:
        st.session_state["match_popup_tab"] = "Prediction"

    active_tab = st.radio(
        "Match sections",
        tab_choices,
        horizontal=True,
        key="match_popup_tab",
        label_visibility="collapsed",
    )

    if active_tab == "Prediction":
        if popup["state"] in ("live", "finished"):
            logs = popup.get("saved_logs") or []
            if not logs:
                st.info("No pre-match prediction was saved before kick-off for this match.")
            else:
                st.caption("Saved pre-match predictions (settled against final result):")
                for lg in logs:
                    st_lbl = lg["status"].upper()
                    st_tone = "reliable" if lg["status"] == "correct" else ("warning" if lg["status"] == "incorrect" else "neutral")
                    st.markdown(
                        f'<div class="card" style="padding:0.7rem 0.9rem;margin-bottom:0.5rem;">'
                        f'<strong>{html.escape(lg["bet_type_label"])}: {html.escape(lg["plain_pick"])}</strong> '
                        f'{_badge_html(st_lbl, st_tone)}'
                        f'<div class="card-meta">This match (pre-match): {lg["model_prob"]*100:.1f}% · '
                        f'Bet type record: {lg["tested_accuracy"]*100:.1f}% ({lg["sample_size"]} tests)</div>'
                        f'</div>',
                        unsafe_allow_html=True,
                    )
        elif popup.get("not_enough_data"):
            st.warning(popup.get("missing_reason") or "No prediction: not enough data.")
        else:
            eg = popup.get("expected_goals")
            if eg:
                st.markdown(
                    render_pair_bars_html([
                        (f"{popup['home_team']} expected goals", eg["home"]),
                        (f"{popup['away_team']} expected goals", eg["away"]),
                    ]),
                    unsafe_allow_html=True,
                )
            top_sc = popup.get("top_scores") or []
            grid = popup.get("score_grid")
            if top_sc:
                sc_str = " · ".join(f"**{s['score']}** ({s['prob']*100:.1f}%)" for s in top_sc)
                st.markdown(f"Most likely scores: {sc_str}")
            if grid:
                with st.expander("Score probability heat-grid (0–3 goals)", expanded=False):
                    max_p = max((grid[h][a] for h in range(4) for a in range(4)), default=0.15) or 0.15
                    rows_html = ["<table role='table' aria-label='Score probability grid' style='width:100%;border-collapse:collapse;font-size:0.82rem;text-align:center;'>"]
                    rows_html.append("<tr><th>H\\A</th><th>0</th><th>1</th><th>2</th><th>3</th></tr>")
                    for h_g in range(4):
                        rows_html.append(f"<tr><th>{h_g}</th>")
                        for a_g in range(4):
                            pv = float(grid[h_g][a_g])
                            alpha = min(0.85, max(0.08, (pv / max_p) * 0.75))
                            rows_html.append(
                                f"<td style='padding:4px;border:1px solid #1F2D26;background:rgba(34,197,94,{alpha:.2f});'>"
                                f"{pv*100:.1f}%</td>"
                            )
                        rows_html.append("</tr>")
                    rows_html.append("</table>")
                    st.markdown("".join(rows_html), unsafe_allow_html=True)

            for idx_m, mk in enumerate(popup.get("markets") or []):
                st.markdown(
                    render_bet_type_card_html({
                        "bet_type": mk["bet_type"],
                        "pick": mk["plain_pick"],
                        "confidence": mk["this_match_prob"],
                        "model_prob": mk["this_match_prob"],
                        "qualified": mk["qualified"],
                        "tested_accuracy": mk["tested_accuracy"],
                        "sample_size": mk["sample_size"],
                        "reasons": mk.get("reasons") or [],
                    }),
                    unsafe_allow_html=True,
                )
                if mk.get("reasons"):
                    with st.expander(f"Why {mk['bet_type_label']}?", expanded=False):
                        for r_txt in mk["reasons"]:
                            st.write(f"- {r_txt}")

            if popup.get("is_locked_preview"):
                locked_list = popup.get("locked_markets") or []
                locked_names = ", ".join(m["bet_type_label"] for m in locked_list)
                st.markdown(
                    f'<div class="card" style="border:1px dashed #22C55E;padding:0.85rem;margin-top:0.5rem;">'
                    f'<strong>{len(locked_list)} more market(s) locked on Free plan:</strong> {html.escape(locked_names)}'
                    f'<div class="card-meta">Upgrade to Premium or spend {get_settings().POPUP_UNLOCK_TOKEN_COST} token to unlock this match.</div>'
                    f'</div>',
                    unsafe_allow_html=True,
                )
                u_c1, u_c2 = st.columns(2)
                with u_c1:
                    if st.button("Unlock with Premium or a token", key=f"popup_unlock_btn_{match_uid}", type="primary", use_container_width=True):
                        if not user_ctx["logged_in"]:
                            st.session_state["active_page"] = "Account"
                            close_match_popup()
                            st.rerun()
                        else:
                            res_tok = consume_prediction_token(user_ctx["email"], match_key=f"popup:{match_uid}", cost_type="match_analysis")
                            if res_tok.get("ok"):
                                st.session_state.setdefault("unlocked_popup_matches", []).append(match_uid)
                                st.rerun()
                            else:
                                st.warning(res_tok.get("error") or "Not enough tokens.")
                with u_c2:
                    if st.button("View Plans", key=f"popup_plans_btn_{match_uid}", use_container_width=True):
                        st.session_state["open_plans_modal"] = True
                        st.rerun()

    elif active_tab == "Odds":
        of = popup.get("odds_freshness") or {}
        if of.get("has_timestamp"):
            st.caption(f"Source: {popup['odds_source']} · {of['label']} — prices change quickly, check before betting.")
            if of.get("is_stale"):
                st.warning("Odds may be out of date (older than 3 hours).")
        else:
            st.info("Odds not available yet for this match. Model fair odds are shown below.")

        mkts = popup.get("markets") or []
        if not mkts:
            st.caption("Fair odds require enough prior team matches to compute probabilities.")
        for mk in mkts:
            fair_txt = f"{mk['fair_odds']:.2f}" if mk.get("fair_odds") else "N/A"
            best_txt = f"{mk['best_odds']:.2f}" if mk.get("best_odds") else "N/A"
            avg_txt = f"{mk['avg_odds']:.2f}" if mk.get("avg_odds") else "N/A"
            bm_p_txt = f"{mk['bookmaker_prob']*100:.1f}%" if mk.get("bookmaker_prob") is not None else "N/A"
            edge_txt = f"{mk['edge']*100:+.1f}pp" if mk.get("edge") is not None else "N/A"
            val_badge = _badge_html("Possible value", "value") if mk.get("possible_value") else ""
            bt_val = mk.get("value_backtest")
            val_bt_txt = ""
            if mk.get("possible_value") and bt_val:
                val_bt_txt = (
                    f"<div class='card-meta'>Value backtest ({mk['bet_type_label']}): "
                    f"{bt_val.get('bets', 0)} bets · {bt_val.get('win_rate', 0)*100:.1f}% win · "
                    f"{bt_val.get('profit_units', 0):+.2f}u</div>"
                )
            st.markdown(
                f'<div class="card" style="padding:0.7rem 0.9rem;margin-bottom:0.5rem;">'
                f'<div><strong>{html.escape(mk["bet_type_label"])} — {html.escape(mk["plain_pick"])}</strong> {val_badge}</div>'
                f'<div class="card-meta">Model: <strong>{mk["this_match_prob"]*100:.1f}%</strong> (Fair odds: <strong>{fair_txt}</strong>) · '
                f'Best/Avg bookmaker: <strong>{best_txt} / {avg_txt}</strong> · Market prob (no margin): <strong>{bm_p_txt}</strong> · '
                f'Diff: <strong>{edge_txt}</strong></div>'
                f'{val_bt_txt}</div>',
                unsafe_allow_html=True,
            )
        st.caption("18+ only · Picks and odds are never guaranteed · Check live prices and bet only what you can afford to lose.")

    elif active_tab == "Form":
        st.markdown(f"**{popup['home_team']} vs {popup['away_team']} — Recent Form**")
        if popup["sport"] == "Football":
            hs = get_team_stats_before_match(popup["home_team"], datetime.now().date(), db_path=db_path)
            as_ = get_team_stats_before_match(popup["away_team"], datetime.now().date(), db_path=db_path)
            if hs and as_:
                st.write(f"- **{popup['home_team']}** (last 5): {hs.get('form_last_5', 'N/A')} · {hs.get('days_rest', 'N/A')} rest day(s)")
                st.write(f"- **{popup['away_team']}** (last 5): {as_.get('form_last_5', 'N/A')} · {as_.get('days_rest', 'N/A')} rest day(s)")
            else:
                st.info("Not enough recent matches saved yet for form.")
        else:
            st.info(f"Recent form summary is shown inside the Prediction view for {popup['sport']}.")
    elif active_tab == "Past meetings":
        from src.core.past_meetings import get_past_meetings_summary
        pm = get_past_meetings_summary(db_path, popup["home_team"], popup["away_team"], sport=popup["sport"])
        if not pm or not pm.get("meetings"):
            st.info("No past meetings between these two sides are saved yet.")
        else:
            st.write(
                f"Last {len(pm['meetings'])} meetings: "
                f"**{popup['home_team']}** {pm.get('home_wins', 0)}W · "
                f"Draws {pm.get('draws', 0)} · "
                f"**{popup['away_team']}** {pm.get('away_wins', 0)}W"
            )
            for m in pm["meetings"][:10]:
                h_n = m.get("home_team", popup["home_team"])
                a_n = m.get("away_team", popup["away_team"])
                sub_uid = build_teams_match_uid(popup["sport"], popup["league"], h_n, a_n)
                st.markdown(
                    render_clickable_match_row_html(
                        match_uid=sub_uid,
                        home_team=h_n,
                        away_team=a_n,
                        meta_line=f"{m.get('date', '')} · {m.get('league', popup['league'])}",
                        center_pill=f"{m.get('home_score', '-')} - {m.get('away_score', '-')}",
                        show_actions=False,
                    ),
                    unsafe_allow_html=True,
                )
    elif active_tab == "Stats":
        if popup["sport"] == "Football":
            hs = get_team_stats_before_match(popup["home_team"], datetime.now().date(), db_path=db_path)
            as_ = get_team_stats_before_match(popup["away_team"], datetime.now().date(), db_path=db_path)
            if hs and as_:
                st.markdown(render_pair_bars_html([
                    (f"{popup['home_team']} goals/game", hs.get("goals_scored_avg")),
                    (f"{popup['away_team']} goals/game", as_.get("goals_scored_avg")),
                    (f"{popup['home_team']} conceded/game", hs.get("goals_conceded_avg")),
                    (f"{popup['away_team']} conceded/game", as_.get("goals_conceded_avg")),
                ]), unsafe_allow_html=True)
            else:
                st.info("Not enough stats saved yet.")
        else:
            st.info(f"Detailed stats are shown in the Prediction tab for {popup['sport']}.")


@st.dialog("Terms, Privacy & Legal Info", width="large", dismissible=True)
def open_terms_popup():
    """Focused 8-document Legal, Privacy, Cookie, Refund, Responsible Gambling, Accessibility & Contact popup."""
    st.caption(f"Last updated: {LEGAL_LAST_UPDATED} · Policy Version: {POLICY_VERSION}")

    if st.session_state.get("terms_popup_doc") not in LEGAL_DOC_TITLES:
        st.session_state["terms_popup_doc"] = "Terms of Use"

    chosen_doc = st.radio(
        "Legal & Policy Document",
        LEGAL_DOC_TITLES,
        horizontal=True,
        key="terms_popup_doc",
    )

    summary_txt = LEGAL_SUMMARIES.get(chosen_doc, "")
    if summary_txt:
        st.markdown(f'<div class="legal-summary-box">{summary_txt}</div>', unsafe_allow_html=True)

    with st.container(height=275, border=True):
        st.markdown(LEGAL_DOC_CONTENT.get(chosen_doc, TERMS_OF_SERVICE_MD))
        if chosen_doc == "Refund and Cancellation":
            with st.expander("Paystack Test Mode Cards Reference"):
                st.markdown(PAYSTACK_TEST_MODE_GUIDE_MD)
        elif chosen_doc == "Contact":
            u_ctx = get_current_user_plan()
            prefill = u_ctx.get("email") if (u_ctx.get("logged_in") and not u_ctx.get("is_dev_test")) else ""
            _render_contact_feedback_form(key_prefix="legal_contact", prefill_email=prefill or "")

    st.markdown(
        f'<div class="caution-banner" style="margin-top:0.75rem;">{LEGAL_RESPONSIBLE_NOTE}</div>',
        unsafe_allow_html=True,
    )
    if st.button("Close", use_container_width=True, key="terms_popup_close"):
        st.rerun()


@st.dialog("Settings", width="large", dismissible=True)
def open_settings_popup():
    """Focused 6-section Settings popup (Account, Plan & Billing, Notifications, Appearance, Privacy, Help)."""
    user_ctx = get_current_user_plan()
    tabs = ["Account", "Plan & Billing", "Notifications", "Appearance", "Privacy", "Help"]
    if st.session_state.get("settings_popup_tab") not in tabs:
        st.session_state["settings_popup_tab"] = "Account"

    chosen_tab = st.radio(
        "Settings Section",
        tabs,
        horizontal=True,
        key="settings_popup_tab",
    )

    sec_icon_map = {
        "Account": "user",
        "Plan & Billing": "credit-card",
        "Notifications": "bell",
        "Appearance": "eye",
        "Privacy": "lock",
        "Help": "circle-question-mark",
    }
    sec_ico = lucide_svg(sec_icon_map.get(chosen_tab, "settings"), size=18, stroke="#4ADE80")
    st.markdown(
        f'<div style="display:flex;align-items:center;gap:0.5rem;margin:0.35rem 0 0.65rem 0;">'
        f'{sec_ico}<strong style="font-size:1.05rem;">{chosen_tab}</strong></div>',
        unsafe_allow_html=True,
    )

    with st.container(height=320, border=True):
        if chosen_tab == "Account":
            if not user_ctx["logged_in"]:
                st.info("You are browsing in Free Preview mode. Sign in or create a free account (5 starter tokens) to manage account details.")
                a1, a2 = st.columns(2)
                with a1:
                    if st.button("Go to Sign In", type="primary", use_container_width=True, key="set_go_signin"):
                        _nav_to("Account", "account")
                        st.rerun()
                with a2:
                    if st.button("Create Free Account", use_container_width=True, key="set_go_signup"):
                        _nav_to("Account", "account")
                        st.rerun()
            else:
                u = user_ctx["user"]
                st.caption(f"Current email: **{u.email}** · Signed in via `{u.auth_provider}`")
                new_disp = st.text_input("Display Name", value=user_ctx["display_name"], key="set_disp_name")
                new_em = st.text_input(
                    "Change Email Address",
                    value=u.email,
                    disabled=bool(user_ctx.get("is_dev_test")),
                    help="Must be a valid, unused email address. Developer test account email is fixed.",
                    key="set_change_email",
                )
                if st.button("Save Account Details", type="primary", use_container_width=True, key="set_save_acct_btn"):
                    res = update_user_account_settings(
                        email=u.email,
                        display_name=new_disp,
                        new_email=None if user_ctx.get("is_dev_test") else new_em,
                    )
                    if res.get("ok"):
                        _invalidate_user_plan_cache()
                        st.success(res["message"])
                    else:
                        st.error(res.get("error") or "Could not save account details.")

                st.markdown("---")
                st.markdown("**Delete Account & Data**")
                st.caption("Permanently erases your profile, token ledger, unlocked picks, consents, and inquiries.")
                del_in = st.text_input("Type DELETE to confirm account removal", key="set_del_confirm")
                if st.button("Delete My Account Permanently", use_container_width=True, key="set_del_acct_btn"):
                    if del_in.strip() == "DELETE":
                        delete_user_account(u.email)
                        _invalidate_user_plan_cache()
                        if user_ctx.get("is_dev_test"):
                            st.session_state.pop("dev_test_user_active", None)
                        st.success("Your account and personal data have been permanently deleted.")
                        st.rerun()
                    else:
                        st.warning("Type DELETE in capitals to confirm.")

        elif chosen_tab == "Plan & Billing":
            caps = user_ctx["caps"]
            tok_txt = "Unlimited tokens" if user_ctx["unlimited"] else f"{user_ctx['tokens_left']} token(s) left"
            st.markdown(f"**Current Plan:** {caps['name']} ({tok_txt})")
            if user_ctx.get("logged_in") and getattr(user_ctx["user"], "current_period_end", None):
                st.caption(f"Current period ends: {user_ctx['user'].current_period_end.strftime('%Y-%m-%d %H:%M UTC')}")
            pb1, pb2 = st.columns(2)
            with pb1:
                if st.button("Manage / Compare Plans", type="primary", use_container_width=True, key="set_open_plans_btn"):
                    _request_plans_popup()
                    st.rerun()
            with pb2:
                if st.button("Read Refund Policy", use_container_width=True, key="set_open_refund_btn"):
                    _trigger_terms_popup("Refund and Cancellation")
            if user_ctx.get("logged_in") and user_ctx["plan"] != "free" and not user_ctx.get("is_dev_test"):
                if st.button("Cancel Subscription", use_container_width=True, key="set_cancel_sub_btn"):
                    c_res = cancel_user_subscription(user_ctx["email"], immediate=True)
                    if c_res.get("ok"):
                        _invalidate_user_plan_cache()
                        st.success(c_res["message"])
                    else:
                        st.warning(c_res.get("error") or "Could not cancel subscription.")

        elif chosen_tab == "Notifications":
            tg_state = load_telegram_state()
            cur_tg = bool(tg_state.get("enabled", True))
            cur_em_notif = bool(getattr(user_ctx.get("user"), "email_notifications", 0)) if user_ctx["logged_in"] else False
            cur_mkt = bool(getattr(user_ctx.get("user"), "marketing_consent_at", None) is not None) if user_ctx["logged_in"] else False

            tg_on = st.toggle(
                "Telegram daily digest messages (laptop automation)",
                value=cur_tg,
                disabled=is_online_readonly(),
                key="set_tg_notif_toggle",
            )
            em_on = st.toggle(
                "Email match & account alerts",
                value=cur_em_notif,
                disabled=not user_ctx["logged_in"],
                key="set_em_notif_toggle",
            )
            mkt_ok = st.checkbox(
                "Optional: I consent to receiving marketing picks & product update emails (unticked by default; declining costs nothing).",
                value=cur_mkt if user_ctx["logged_in"] else False,
                disabled=not user_ctx["logged_in"],
                key="set_mkt_consent_chk",
            )
            if st.button("Save Notification Preferences", type="primary", use_container_width=True, key="set_save_notif_btn"):
                if not is_online_readonly():
                    set_telegram_enabled(bool(tg_on))
                if user_ctx["logged_in"]:
                    res = update_user_account_settings(user_ctx["email"], email_notifications=bool(em_on))
                    record_consent(
                        user_ctx["email"],
                        "marketing_telegram",
                        accepted=bool(mkt_ok),
                        policy_version=POLICY_VERSION,
                        source_form="settings_notifications",
                    )
                    _invalidate_user_plan_cache()
                    if res.get("ok"):
                        st.success("Notification preferences and consent record saved on the server.")
                    else:
                        st.error(res.get("error") or "Could not save notification preferences.")
                else:
                    st.success("Notification settings noted (sign in to store email & marketing preferences).")

        elif chosen_tab == "Appearance":
            cur_rm = bool(
                getattr(user_ctx.get("user"), "reduce_motion_pref", st.session_state.get("pref_reduce_motion", False))
                if user_ctx["logged_in"]
                else st.session_state.get("pref_reduce_motion", False)
            )
            cur_lt = bool(
                getattr(user_ctx.get("user"), "large_text_pref", st.session_state.get("pref_large_text", False))
                if user_ctx["logged_in"]
                else st.session_state.get("pref_large_text", False)
            )
            cur_hc = bool(
                getattr(user_ctx.get("user"), "high_contrast_pref", st.session_state.get("pref_high_contrast", False))
                if user_ctx["logged_in"]
                else st.session_state.get("pref_high_contrast", False)
            )
            p_rm = st.checkbox("Reduce motion (turn off slide/ring/count-up animations)", value=cur_rm, key="set_app_rm")
            p_lt = st.checkbox("Larger text (increase readable font scale)", value=cur_lt, key="set_app_lt")
            p_hc = st.checkbox("High contrast borders & secondary labels", value=cur_hc, key="set_app_hc")

            if st.button("Save Appearance", type="primary", use_container_width=True, key="set_save_app_btn"):
                st.session_state["pref_reduce_motion"] = bool(p_rm)
                st.session_state["pref_large_text"] = bool(p_lt)
                st.session_state["pref_high_contrast"] = bool(p_hc)
                if user_ctx["logged_in"]:
                    res = update_user_account_settings(
                        user_ctx["email"],
                        reduce_motion=bool(p_rm),
                        large_text=bool(p_lt),
                        high_contrast=bool(p_hc),
                    )
                    _invalidate_user_plan_cache()
                    if res.get("ok"):
                        st.success("Appearance settings checked and saved on the server.")
                    else:
                        st.error(res.get("error") or "Could not save appearance settings.")
                else:
                    st.success("Appearance settings applied for this session.")

        elif chosen_tab == "Privacy":
            st.caption(ESSENTIAL_STORAGE_NOTICE)
            if st.button("Open Cookie Policy", use_container_width=True, key="set_priv_cookie_btn"):
                _trigger_terms_popup("Cookie Policy")
            if user_ctx["logged_in"]:
                export_json = json.dumps(to_json_safe(export_user_data(user_ctx["email"])), indent=2)
                st.download_button(
                    "Download a Copy of My Data (JSON)",
                    data=export_json,
                    file_name="oddvault_my_data.json",
                    mime="application/json",
                    use_container_width=True,
                    key="set_priv_export_btn",
                )
                cons_list = get_user_consents(user_ctx["email"], limit=15)
                if cons_list:
                    st.markdown("**Consent History**")
                    st.dataframe(
                        pd.DataFrame([
                            {
                                "Type": c["consent_type"],
                                "Choice": "Accepted" if c["accepted"] else "Declined/Withdrawn",
                                "Version": c["policy_version"],
                                "Date": c["created_at"],
                            }
                            for c in cons_list
                        ]),
                        use_container_width=True,
                        hide_index=True,
                    )
                else:
                    st.caption("No consent records logged yet.")
            else:
                st.info("Sign in to download your personal data export or view consent history.")

        elif chosen_tab == "Help":
            prefill = user_ctx.get("email") if (user_ctx.get("logged_in") and not user_ctx.get("is_dev_test")) else ""
            _render_contact_feedback_form(key_prefix="settings_help", prefill_email=prefill or "")
            st.caption(f"Report public code bugs at {BUSINESS_DETAILS['github_issues_url']}")

    if st.button("Close", use_container_width=True, key="settings_popup_close"):
        st.rerun()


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
        "Required: I am 18+, accept the Terms of Use, Privacy Policy, Cookie Policy, Refund Policy & Disclaimer, and understand picks aren't guaranteed.",
        value=False,
        key=f"gate_terms_{key_suffix}",
    )
    opt_mkt = st.checkbox(
        "Optional: Send me daily match pick summaries & product updates (unticked by default; declining costs nothing).",
        value=False,
        key=f"gate_mkt_{key_suffix}",
    )
    st.session_state["pending_signup_marketing_opt_in"] = bool(opt_mkt)
    st.caption("Age note: confirming 18+ here is a self-declaration and does not replace official ID verification.")
    l1, l2, l3, l4 = st.columns(4)
    with l1:
        if st.button("Terms", use_container_width=True, key=f"gate_tos_{key_suffix}"):
            _trigger_terms_popup("Terms of Use")
    with l2:
        if st.button("Privacy", use_container_width=True, key=f"gate_priv_{key_suffix}"):
            _trigger_terms_popup("Privacy Policy")
    with l3:
        if st.button("Refunds", use_container_width=True, key=f"gate_ref_{key_suffix}"):
            _trigger_terms_popup("Refund and Cancellation")
    with l4:
        if st.button("Disclaimer", use_container_width=True, key=f"gate_disc_{key_suffix}"):
            _trigger_terms_popup("Disclaimer")

    health = _auth_health()
    if not health["oidc_ready"]:
        st.info(_format_missing_auth_message(health))
    elif not agreed:
        st.caption("Required checkbox above must be ticked before signing in.")

    c1, c2 = st.columns(2)
    with c1:
        can_login = health["oidc_ready"] and agreed
        btn_lbl = "Sign in with Google (Get 5 Free Tokens)" if health["oidc_ready"] else "Sign in with Google (Setup Needed)"
        if st.button(btn_lbl, type="primary", disabled=not can_login, use_container_width=True, key=f"gate_login_{key_suffix}"):
            _safe_start_login(health)
    with c2:
        if st.button("View Plans ($6 · $15 · $25)", use_container_width=True, key=f"gate_plans_{key_suffix}"):
            open_plans_popup()
    if is_dev_login_allowed():
        if st.button("Continue as test user", use_container_width=True, key=f"gate_dev_login_{key_suffix}"):
            get_or_create_dev_test_user()
            st.session_state["dev_test_user_active"] = True
            _invalidate_user_plan_cache()
            st.rerun()


def _unlock_match_access(
    match_key: str,
    action_label: str = "unlock this prediction",
    key_suffix: str = "m",
    match_meta: Optional[dict] = None,
    cost_type: str = "match_analysis",
) -> dict:
    """Enforce soft sign-in + atomic server-side token check/spend (0 tokens if already unlocked or Vault)."""
    ctx = get_current_user_plan()
    if not ctx["logged_in"]:
        _render_signin_gate_card(action_label=action_label, key_suffix=key_suffix)
        return {"ok": False}

    res = consume_prediction_token(
        ctx["email"],
        match_key=match_key,
        cost_type=cost_type,
        match_meta=match_meta,
    )
    if res.get("charged"):
        _invalidate_user_plan_cache()
        st.session_state["_pending_pill_refresh"] = True

    if not res["allowed"]:
        refill_dt = res.get("next_refill_at")
        refill_lbl = refill_dt.strftime("%b %d, %Y") if refill_dt else ctx.get("next_refill_label", "Monthly")
        st.markdown(
            f'<div class="caution-banner"><strong>Out of prediction tokens (0 left):</strong> {res["reason"]}<br>'
            f'<span>Tokens unlock analysis — they never promise winnings. Next monthly refill: <strong>{refill_lbl}</strong>.</span></div>',
            unsafe_allow_html=True,
        )
        b1, b2, b3 = st.columns(3)
        with b1:
            if st.button("Get More Tokens", type="primary", use_container_width=True, key=f"upg_btn_{key_suffix}"):
                open_plans_popup()
        with b2:
            st.button("Open Dashboard", use_container_width=True, key=f"upg_dash_btn_{key_suffix}", on_click=_nav_to, args=("Dashboard",))
        with b3:
            if st.button("Terms & Refunds", use_container_width=True, key=f"upg_terms_btn_{key_suffix}"):
                _trigger_terms_popup("Refund and Cancellation")
        return {"ok": False}

    rem = res.get("remaining_tokens")
    if res.get("unlimited"):
        note = "Vault Unlimited — 0 tokens used"
    elif res.get("already_unlocked"):
        note = f"Already unlocked — 0 extra tokens charged ({rem} left)"
    else:
        note = f"{TOKEN_COSTS.get(cost_type, 1)} token used · {rem} token(s) left"

    low_warning = None
    if (not res.get("unlimited")) and (rem is not None) and (0 < rem <= LOW_TOKEN_WARNING_THRESHOLD):
        low_warning = (
            f"Low token balance: only {rem} token(s) left before your next refill "
            f"({ctx.get('next_refill_label', 'Monthly')})."
        )

    return {
        "ok": True,
        "plan": res["plan"],
        "caps": get_tier_capabilities(res["plan"]),
        "token_note": note,
        "charged": bool(res.get("charged")),
        "spend_ledger_id": res.get("spend_ledger_id"),
        "low_warning": low_warning,
        "user_email": ctx["email"],
    }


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
    icon_map = {
        "reliable": "✓ ",
        "value": "★ ",
        "neutral": "○ ",
        "warning": "⚠ ",
        "loss": "✗ ",
        "finished": "■ ",
        "live": "● ",
    }
    sym = icon_map.get(tone, "")
    return f'<span class="badge {tone_cls}"><span aria-hidden="true">{sym}</span>{text}</span>'


def render_footer():
    st.markdown(
        f"""
        <footer class="footer-box" role="contentinfo" aria-label="Site disclaimers">
            <div class="footer-brand">{APP_BRAND_NAME} — {APP_TAGLINE}</div>
            <div>
                <strong>18+ Responsible Gambling &amp; Disclaimer:</strong> Picks are statistical information and opinion only,
                not betting or financial advice, and are never guaranteed. Bet only what you can afford to lose.
                Support in Nigeria:
                <a href="{NLRC_HELP_URL}" target="_blank" rel="noopener noreferrer">National Lottery Regulatory Commission (NLRC)</a>.
            </div>
            <div style="margin-top:0.3rem; font-size:0.78rem; color:#8FA39A;">
                Data Sources: Historical football results &amp; odds via
                <a href="https://www.football-data.co.uk/" target="_blank" rel="noopener noreferrer">Football-Data.co.uk</a>;
                live &amp; fixture feeds via
                <a href="https://www.api-football.com/" target="_blank" rel="noopener noreferrer">API-Football (API-Sports)</a>.
            </div>
        </footer>
        """,
        unsafe_allow_html=True,
    )


def _render_floating_token_pill(user_ctx: dict) -> None:
    """Fixed top-right token balance pill + profile circle (always visible when signed in)."""
    if not user_ctx.get("logged_in"):
        return

    email = user_ctx["email"]
    u_initials = email_initials(email)
    u_avatar = render_initials_circle_html(u_initials, variant="user", size=28)

    if user_ctx["unlimited"]:
        tone = "ok"
        pill_label = "∞ Unlimited"
        bal_line = "Unlimited analysis tokens"
    else:
        bal = int(user_ctx.get("tokens_left") or 0)
        tone = "empty" if bal <= 0 else ("low" if bal <= LOW_TOKEN_WARNING_THRESHOLD else "ok")
        pill_label = f"{bal} token" if bal == 1 else f"{bal} tokens"
        bal_line = f"{bal} token(s) remaining"

    tone_marker = (
        '<span class="ov-pill-tone-empty"></span>'
        if tone == "empty"
        else ('<span class="ov-pill-tone-low"></span>' if tone == "low" else "")
    )
    coin_svg = render_token_coin_svg(size=16, tone=tone)
    refill_lbl = user_ctx.get("next_refill_label") or "Monthly"
    plan_lbl = user_ctx["caps"]["name"]

    c_ico, c_pop = st.columns([0.42, 1.35])
    with c_ico:
        st.markdown(
            f'<div class="ov-fixed-pill-marker ov-pill-left-icons">{tone_marker}{u_avatar}{coin_svg}</div>',
            unsafe_allow_html=True,
        )
    with c_pop:
        with st.popover(pill_label):
            st.markdown(f"**{bal_line}**")
            st.caption(f"Plan: **{plan_lbl}** · Next refill: **{refill_lbl}**")
            if user_ctx.get("out_of_tokens"):
                st.warning("Out of tokens. Wait for your monthly refill or get more tokens.")
            elif user_ctx.get("low_tokens"):
                st.caption("Low balance warning: 2 or fewer tokens left.")
            st.caption("Tokens unlock match analysis only and never promise winnings.")
            p_b1, p_b2 = st.columns(2)
            with p_b1:
                st.button(
                    "Get more tokens",
                    type="primary",
                    use_container_width=True,
                    key="pill_get_tokens_btn",
                    on_click=_request_plans_popup,
                )
            with p_b2:
                st.button(
                    "Dashboard",
                    use_container_width=True,
                    key="pill_open_dash_btn",
                    on_click=_nav_to,
                    args=("Dashboard", "dashboard"),
                )


def render_top_nav() -> str:
    alias = {
        "today": "Today",
        "picks": "Picks",
        "top5": "Picks",
        "home": "Picks",
        "match": "Match",
        "predictor": "Match",
        "results": "Results",
        "accuracy": "Results",
        "log": "Results",
        "dashboard": "Dashboard",
        "groups": "Groups",
        "chat": "Groups",
        "tokens": "Dashboard",
        "profile": "Dashboard",
        "account": "Account",
        "createaccount": "Account",
        "billing": "Account",
        "subscribe": "Account",
        "legal": "About",
        "terms": "About",
        "privacy": "About",
        "admin": "Admin",
        "about": "About",
        "learn": "About",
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

    qp_match = st.query_params.get("match", "")
    if isinstance(qp_match, list):
        qp_match = qp_match[0] if qp_match else ""
    if qp_match and st.session_state.get("active_match_popup") != str(qp_match):
        st.session_state["active_match_popup"] = str(qp_match)
        st.session_state["_match_popup_loading"] = str(qp_match)

    user_ctx = get_current_user_plan()
    if st.session_state.pop("_open_plans_requested", False):
        open_plans_popup()
    if st.session_state.pop("_open_settings_requested", False):
        open_settings_popup()
    if st.session_state.get("active_match_popup"):
        open_match_detail_popup(st.session_state["active_match_popup"])

    # Apply server/session Appearance preferences cleanly via CSS rules
    rm_on = bool(
        getattr(user_ctx.get("user"), "reduce_motion_pref", False)
        if user_ctx.get("logged_in")
        else st.session_state.get("pref_reduce_motion", False)
    )
    lt_on = bool(
        getattr(user_ctx.get("user"), "large_text_pref", False)
        if user_ctx.get("logged_in")
        else st.session_state.get("pref_large_text", False)
    )
    hc_on = bool(
        getattr(user_ctx.get("user"), "high_contrast_pref", False)
        if user_ctx.get("logged_in")
        else st.session_state.get("pref_high_contrast", False)
    )
    pref_css = []
    if rm_on:
        pref_css.append("*, *::before, *::after { animation: none !important; transition: none !important; }")
    if lt_on:
        pref_css.append("html, body, .stApp p, .stApp li, .card-meta { font-size: 1.07rem !important; line-height: 1.58 !important; }")
    if hc_on:
        pref_css.append(".card, [data-testid='stExpander'], .ov-sidebar { border-color: #4ADE80 !important; } .card-meta, .stCaption { color: #E2ECE6 !important; }")
    if pref_css:
        st.markdown(f"<style>{' '.join(pref_css)}</style>", unsafe_allow_html=True)

    active_page = st.session_state["active_page"]
    active_sport = st.session_state.get("active_sport") or st.session_state.get("picks_sport") or "Football"
    sports_expanded = bool(st.session_state.get("nav_sports_expanded", False))
    more_drawer_open = bool(st.session_state.get("nav_more_drawer_open", False))

    logo_svg = _read_logo_svg()
    from src.sports.ice_hockey.collectors.api_hockey import get_nhl_readiness
    nhl_status = get_nhl_readiness(get_db_path())
    avail_sports = ("Football", "Basketball", "American Football", "Ice Hockey") if nhl_status["ready"] else ("Football", "Basketball", "American Football")
    nav_html = render_sidebar_and_mobile_nav_html(
        active_page=active_page,
        active_sport=active_sport,
        user_ctx=user_ctx,
        sports_expanded=sports_expanded,
        more_drawer_open=more_drawer_open,
        logo_svg=logo_svg,
        available_sports=avail_sports,
    )
    st.markdown(nav_html, unsafe_allow_html=True)

    # Accessible visually-hidden bridge buttons so sidebar/mobile JS triggers instant Streamlit reruns without full reloads
    with st.container(key="ov_nav_bridge"):
        st.markdown('<span class="ov-bridge-anchor" aria-hidden="true"></span>', unsafe_allow_html=True)
        st.button("Today", key="nav_bridge_Today", on_click=_nav_to, args=("Today", "today"))
        st.button("Picks", key="nav_bridge_Picks", on_click=_nav_to, args=("Picks", "picks"))
        st.button("Match", key="nav_bridge_Match", on_click=_nav_to, args=("Match", "match"))
        st.button("Results", key="nav_bridge_Results", on_click=_nav_to, args=("Results", "results"))
        st.button("Dashboard", key="nav_bridge_Dashboard", on_click=_nav_to, args=("Dashboard", "dashboard"))
        st.button("Groups", key="nav_bridge_Groups", on_click=_nav_to, args=("Groups", "groups"))
        if st.button("Plans", key="nav_bridge_Plans"):
            open_plans_popup()
        st.button("Sports", key="nav_bridge_Sports", on_click=_toggle_sports_nav)
        st.button("Football", key="nav_bridge_Sport_Football", on_click=_select_global_sport, args=("Football",))
        st.button("Basketball", key="nav_bridge_Sport_Basketball", on_click=_select_global_sport, args=("Basketball",))
        st.button("American Football", key="nav_bridge_Sport_NFL", on_click=_select_global_sport, args=("American Football",))
        st.button("Ice Hockey", key="nav_bridge_Sport_IceHockey", on_click=_select_global_sport, args=("Ice Hockey",))
        st.button("About", key="nav_bridge_About", on_click=_nav_to, args=("About", "about"))
        if st.button("Terms", key="nav_bridge_Legal"):
            _trigger_terms_popup("Terms of Use")
        if st.button("Settings", key="nav_bridge_Settings"):
            open_settings_popup()
        st.button("Account", key="nav_bridge_Account", on_click=_nav_to, args=("Account", "account"))
        st.button("Create account", key="nav_bridge_CreateAccount", on_click=_nav_to, args=("Account", "account"))
        if user_ctx.get("logged_in"):
            if st.button("Sign out", key="nav_bridge_SignOut"):
                _invalidate_user_plan_cache()
                if user_ctx.get("is_dev_test"):
                    st.session_state.pop("dev_test_user_active", None)
                    st.rerun()
                else:
                    st.logout()
        st.button("More", key="nav_bridge_More", on_click=_toggle_more_drawer, args=(None,))
        st.button("Close More", key="nav_bridge_MoreClose", on_click=_toggle_more_drawer, args=(False,))
        st.text_input("Match UID", key="ov_match_uid_bridge", label_visibility="collapsed")
        if st.button("Open Match Popup", key="nav_bridge_MatchOpen"):
            uid_val = st.session_state.get("ov_match_uid_bridge", "").strip()
            if uid_val:
                st.session_state["_match_popup_loading"] = uid_val
                open_match_popup(uid_val)
                st.rerun()
        if st.button("Bookmark Match", key="nav_bridge_MatchBookmark"):
            uid_val = st.session_state.get("ov_match_uid_bridge", "").strip()
            if uid_val:
                _toggle_bookmark_match(uid_val)
                st.rerun()
        if st.button("Close Match Popup", key="nav_bridge_MatchClose"):
            close_match_popup()
            st.rerun()

    pill_slot = st.empty()
    with pill_slot.container():
        if user_ctx.get("logged_in"):
            _render_floating_token_pill(user_ctx)
        else:
            pass

    greeting = time_greeting_wat()
    if not user_ctx["logged_in"]:
        plan_pill = f"Free Preview · {FREE_STARTER_TOKENS} free tokens"
        greet_label = greeting
        u_initials = "OV"
    elif user_ctx["unlimited"]:
        plan_pill = f"{user_ctx['caps']['name']} (Unlimited)"
        handle = user_ctx.get("display_name") or user_ctx["user"].email.split("@", 1)[0]
        greet_label = f"{greeting}, {handle}"
        u_initials = email_initials(user_ctx["user"].email)
    else:
        plan_pill = f"{user_ctx['caps']['name']} ({user_ctx['tokens_left']} tokens left)"
        handle = user_ctx.get("display_name") or user_ctx["user"].email.split("@", 1)[0]
        greet_label = f"{greeting}, {handle}"
        u_initials = email_initials(user_ctx["user"].email)
    u_avatar = render_initials_circle_html(u_initials, variant="user", size=28)
    mode_lbl = "Online Snapshot" if is_online_readonly() else "Laptop Mode"
    st.markdown(
        f"""
        <a href="#main-content" class="skip-link">Skip to main content</a>
        <header class="brand-bar" role="banner">
            <div class="brand-left">
                <div class="brand-logo" aria-hidden="true">{logo_svg}</div>
                <div>
                    <h1 class="brand-title">OddVault</h1>
                    <p class="brand-sub">Honest picks. Tested accuracy.</p>
                </div>
            </div>
            <div class="brand-right">
                <div class="greeting-pill">{u_avatar}<span>{greet_label}</span></div>
                <div class="brand-mode-pill">{plan_pill} · {mode_lbl}</div>
            </div>
        </header>
        <div id="main-content" tabindex="-1" aria-label="Main content start"></div>
        """,
        unsafe_allow_html=True,
    )

    if user_ctx.get("is_dev_test") and is_dev_login_allowed():
        cur_mode_lbl = "Free" if user_ctx["plan"] == "free" else f"Premium ({user_ctx['caps']['name']})"
        st.markdown(
            f"""
            <div class="dev-test-banner">
                <span class="dev-test-pill">TEST MODE</span>
                Local developer test user active (<strong>{user_ctx['email']}</strong> · labelled <code>{DEV_TEST_AUTH_PROVIDER}</code>) ·
                Current view: <strong>{cur_mode_lbl}</strong>. No real payment records are created.
            </div>
            """,
            unsafe_allow_html=True,
        )
        tb1, tb2, tb3 = st.columns(3)
        with tb1:
            st.button(
                "Switch to Free",
                disabled=(user_ctx["plan"] == "free"),
                use_container_width=True,
                key="dev_banner_free_btn",
                on_click=_set_dev_plan,
                args=("free",),
            )
        with tb2:
            st.button(
                "Switch to Premium",
                type="primary",
                disabled=(user_ctx["plan"] != "free"),
                use_container_width=True,
                key="dev_banner_prem_btn",
                on_click=_set_dev_plan,
                args=("premium",),
            )
        with tb3:
            st.button(
                "Exit Test User",
                use_container_width=True,
                key="dev_banner_exit_btn",
                on_click=_exit_dev_user,
            )

    return st.session_state["active_page"]


def render_sport_tabs(key_prefix: str) -> str:
    from src.sports.ice_hockey.collectors.api_hockey import get_nhl_readiness
    nhl_status = get_nhl_readiness(get_db_path())
    active_sports = (
        ["Football", "Basketball", "American Football", "Ice Hockey"]
        if nhl_status["ready"]
        else ["Football", "Basketball", "American Football"]
    )
    if f"{key_prefix}_sport" not in st.session_state or st.session_state[f"{key_prefix}_sport"] not in active_sports:
        st.session_state[f"{key_prefix}_sport"] = "Football"
    if f"{key_prefix}_prev_idx" not in st.session_state:
        st.session_state[f"{key_prefix}_prev_idx"] = 0

    icons = {"Football": "Football", "Basketball": "Basketball", "American Football": "NFL", "Ice Hockey": "NHL"}
    cur_sport = st.session_state[f"{key_prefix}_sport"]
    cur_idx = active_sports.index(cur_sport) if cur_sport in active_sports else 0
    prev_idx = st.session_state.get(f"{key_prefix}_prev_idx", cur_idx)

    cols = st.columns(len(active_sports))
    for col, sp in zip(cols, active_sports):
        active = cur_sport == sp
        with col:
            st.button(
                icons[sp],
                key=f"{key_prefix}_tab_{sp}",
                type="primary" if active else "secondary",
                use_container_width=True,
                on_click=_select_sport,
                args=(key_prefix, sp),
            )
    if not nhl_status["ready"]:
        st.caption(f"NHL (Ice Hockey): coming soon, data is loading ({nhl_status['progress_text']}).")
    elif cur_sport == "Ice Hockey":
        st.caption("NHL kick-off times are shown in Nigerian time (WAT) — most games start late at night (00:00–04:30 WAT).")

    st.markdown(render_sport_slider_html(cur_idx, prev_idx), unsafe_allow_html=True)
    if prev_idx != cur_idx:
        st.session_state[f"{key_prefix}_prev_idx"] = cur_idx
    return st.session_state[f"{key_prefix}_sport"]


@st.cache_data(ttl=600, show_spinner=False)
def _get_sport_market_chips(sport: str, league: str = "") -> list:
    """Return compact tested-accuracy chips for key markets in the given sport."""
    short_labels = {
        "match_winner": "Winner",
        "double_chance": "Double Chance",
        "over_under_25": "Goals O/U 2.5",
        "btts": "BTTS",
        "shots_on_target": "Shots",
        "corners": "Corners",
        "game_winner": "Winner",
        "point_spread": "Spread",
        "total_points": "Total Pts",
    }
    if sport == "Football":
        bt = (load_ucl_backtest_results() if league == "Champions League" else load_backtest_results()) or {}
        order = ("double_chance", "match_winner", "over_under_25", "btts")
    elif sport == "Basketball":
        bt = load_basketball_backtest_results() or {}
        order = ("game_winner", "point_spread", "total_points")
    elif sport == "Ice Hockey":
        from src.sports.ice_hockey.picks.top_picks import load_ice_hockey_backtest_results
        raw_bt = load_ice_hockey_backtest_results() or {}
        bt = {"results": raw_bt.get("bet_types", {})}
        order = ("game_winner", "puck_line", "total_goals")
    else:
        bt = load_nfl_backtest_results() or {}
        order = ("game_winner", "point_spread", "total_points")

    results = bt.get("results", {})
    chips = []
    for k in order:
        info = results.get(k)
        if not info:
            continue
        acc = info.get("accuracy")
        chips.append({
            "label": short_labels.get(k, format_bet_type_label(k)),
            "accuracy": acc if (info.get("total", 0) > 0 and acc is not None and acc > 0) else None,
            "qualified": bool(info.get("qualified")),
        })
    return chips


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

    best_p = card.get("best_pick") or (card["predictions"][0] if card.get("predictions") else {})
    match_key = f"today:{card.get('sport', 'sport')}:{card['match_id']}:{card['date']}"
    unlock = _unlock_match_access(
        match_key=match_key,
        action_label="view this match prediction",
        key_suffix=f"td_{card['match_id']}",
        match_meta={
            "sport": card.get("sport", "Football"),
            "league": card.get("league", ""),
            "match_label": f"{card['home_team']} vs {card['away_team']}",
            "bet_type": best_p.get("bet_type", ""),
            "pick_label": best_p.get("plain_pick", ""),
            "match_date": card.get("date", ""),
        },
        cost_type="match_analysis",
    )
    if not unlock["ok"]:
        return

    if unlock.get("low_warning"):
        st.markdown(f'<div class="caution-banner"><strong>Low tokens:</strong> {unlock["low_warning"]}</div>', unsafe_allow_html=True)

    st.caption(f"{unlock['token_note']} · Tokens unlock analysis only (no outcome guaranteed).")
    allow_val = bool(unlock["caps"].get("allow_value_edges"))
    preds_list = card.get("predictions") or []
    if not preds_list and unlock.get("charged") and unlock.get("spend_ledger_id"):
        refund_prediction_token(unlock["user_email"], spend_ledger_id=unlock["spend_ledger_id"], match_key=match_key)
        _invalidate_user_plan_cache()
        st.warning("No predictions were available for this match; your token was automatically refunded.")
        return

    enter_cls = _page_enter_class(f"picks_detail_{card['match_id']}")
    for p_idx, pred in enumerate(preds_list):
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
            <div class="card {enter_cls}" style="--stagger-i:{min(p_idx, 3)};">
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

    if unlock.get("charged"):
        st.rerun(scope="app")


def _render_ice_hockey_match_detail(db_path: str, league: str, home_team: str, away_team: str):
    from src.sports.ice_hockey.picks.top_picks import predict_ice_hockey_match

    pred = predict_ice_hockey_match(home_team, away_team, db_path=db_path)
    if not pred.get("sufficient_data"):
        st.info(pred.get("reason") or "Not enough earlier NHL games saved for these teams yet.")
        return

    unlock = _consume_match_unlock_if_needed("Ice Hockey", league, home_team, away_team, label=f"{home_team} vs {away_team}")
    if not unlock.get("allowed"):
        return

    picks = pred.get("picks") or {}
    card_items = []
    for bt_key, bt_lbl in (("game_winner", "Game Winner"), ("puck_line", "Puck Line"), ("total_goals", "Total Goals")):
        p = picks.get(bt_key)
        if not p:
            continue
        card_items.append({
            "bet_type": bt_lbl,
            "pick": p["pick"],
            "confidence": p.get("confidence", 0.5),
            "qualified": bool(p.get("qualified")),
            "tested_accuracy": p.get("tested_accuracy"),
            "sample_size": p.get("sample_size"),
            "reasons": p.get("reasons") or [],
        })
    st.markdown(render_bet_type_cards_html(card_items), unsafe_allow_html=True)

    hs = pred.get("home_stats") or {}
    as_ = pred.get("away_stats") or {}
    with st.expander("Team stats (Prior games only)"):
        st.markdown(render_pair_bars_html([
            (f"{home_team} L5 goals for", hs.get("l5_goals_for")),
            (f"{away_team} L5 goals for", as_.get("l5_goals_for")),
            (f"{home_team} L5 goals against", hs.get("l5_goals_against")),
            (f"{away_team} L5 goals against", as_.get("l5_goals_against")),
        ]), unsafe_allow_html=True)

    if unlock.get("charged"):
        st.rerun(scope="app")


def _filter_today_view_by_league(view: dict, chosen_league: Optional[str]) -> dict:
    """Filter cached All-Leagues today view in memory (0 extra SQL queries)."""
    if not chosen_league or chosen_league == "All Leagues":
        return view
    rec = [c for c in view["recommended"] if c.get("league") == chosen_league]
    oth = [c for c in view["other"] if c.get("league") == chosen_league]
    return {
        **view,
        "recommended": rec,
        "other": oth,
        "all_cards": rec + oth,
    }


def _render_today_section(db_path: str, sport: str, user_plan: str = "free"):
    today_wat = now_wat().date()
    day_options = {
        "Today (Next 36h WAT)": (today_wat, 36),
        "Next 3 Days (72h WAT)": (today_wat, 72),
        f"Tomorrow ({(today_wat + timedelta(days=1)).strftime('%a %d %b')})": (today_wat + timedelta(days=1), None),
        f"Day after ({(today_wat + timedelta(days=2)).strftime('%a %d %b')})": (today_wat + timedelta(days=2), None),
    }

    c_day, c_league, c_all = st.columns([1.15, 1.25, 0.75])
    with c_day:
        chosen_day_lbl = st.selectbox("Window / Day", list(day_options.keys()), key="picks_day_sel")
    target_dt, chosen_window_h = day_options[chosen_day_lbl]

    db_sig = _db_mtime_sig(db_path)
    try:
        full_view = _cached_today_view(
            db_path=db_path,
            sport=sport,
            target_date_iso=target_dt.isoformat(),
            allow_log=not is_online_readonly(),
            db_sig=db_sig,
            window_hours=chosen_window_h,
        )
        page_status = _cached_picks_status(db_path=db_path, sport=sport, days_ahead=7, db_sig=db_sig)
    except Exception:
        st.warning("Could not load Today's matches right now. Please try again.")
        if st.button("Retry", key=f"today_retry_{sport}", type="primary"):
            st.cache_data.clear()
            st.rerun()
        return

    league_choices = ["All Leagues"] + full_view["leagues"]
    with c_league:
        chosen_league = st.selectbox("League", league_choices, key=f"picks_league_{sport}")
    with c_all:
        st.markdown("<div style='height: 1.65rem;'></div>", unsafe_allow_html=True)
        show_all_leagues = st.toggle("Show all leagues", value=True, key=f"today_show_all_{sport}")

    effective_league = "All Leagues" if show_all_leagues else chosen_league
    view = _filter_today_view_by_league(full_view, effective_league)

    last_upd = page_status.get("last_updated") or "Unknown"
    st.subheader("Today's Matches" if chosen_window_h else "Matches")
    st.caption(
        f"Last updated: {last_upd} · Saved fixtures in window: {len(view['all_cards'])} "
        f"(all leagues: {len(full_view['all_cards'])}, next 7 days: {page_status.get('upcoming_count', 0)})"
    )
    if not view["all_cards"]:
        qual_str = ", ".join(page_status["qualified_labels"]) if page_status["qualified_labels"] else "None yet"
        next_str = (
            ", ".join(d.strftime("%a %d %b") for d in view["next_dates"][:3])
            if view["next_dates"]
            else "None loaded"
        )
        win_lbl = chosen_day_lbl if chosen_window_h else target_dt.strftime("%A %d %b")
        empty_reason = page_status["reason"]
        if full_view["all_cards"] and effective_league != "All Leagues":
            empty_reason = (
                f"No matches in your selected league ({effective_league}) for this window. "
                "Turn on 'Show all leagues' or pick 'All Leagues' to see all "
                f"{len(full_view['all_cards'])} saved match(es)."
            )
        details_html = (
            f"<strong>Last updated:</strong> {last_upd} · "
            f"<strong>Next 7 days saved:</strong> {page_status['upcoming_count']} match(es) · "
            f"<strong>With enough data:</strong> {page_status['with_data_count']} · "
            f"<strong>Qualified markets:</strong> {qual_str} · "
            f"<strong>Next matchdays:</strong> {next_str}"
        )
        st.markdown(
            render_empty_state_html(
                icon_kind="matches",
                title=f"No {sport} fixtures in {win_lbl}",
                reason=empty_reason,
                details_html=details_html,
            ),
            unsafe_allow_html=True,
        )
        act_cols = st.columns([1.2, 1.2, 2])
        with act_cols[0]:
            if sport != "Football":
                st.button(
                    "See Football matches",
                    type="primary",
                    key=f"empty_sw_fb_{sport}",
                    on_click=_select_sport,
                    args=("picks", "Football"),
                )
            else:
                st.button(
                    "Open Match Predictor",
                    type="primary",
                    key=f"empty_go_match_{sport}",
                    on_click=_nav_to,
                    args=("Match", "match"),
                )
        with act_cols[1]:
            if sport != "Football":
                st.button(
                    "Open Match Predictor",
                    key=f"empty_go_match2_{sport}",
                    on_click=_nav_to,
                    args=("Match", "match"),
                )
        return

    selected_id = st.session_state.get("selected_today_match_id")
    prev_scores = st.session_state.setdefault("prev_match_scores", {})
    enter_cls = _page_enter_class(f"picks_{sport}_{target_dt.isoformat()}_{chosen_league}")

    def _draw_match_group(title: str, group_cards: list, base_idx: int = 0):
        if not group_cards:
            return
        st.markdown(f"**{title}**")
        card_counter = 0
        for bucket in ("Tonight", "Tomorrow", "Later"):
            bucket_cards = [c for c in group_cards if c.get("time_bucket", "Later") == bucket]
            if not bucket_cards:
                continue
            st.caption(f"**{bucket}** · {len(bucket_cards)} match(es)")
            for c in bucket_cards:
                g_idx = card_counter
                card_counter += 1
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
                    center_pill = f'<span class="score-flash">{raw_score}</span>' if changed else raw_score
                else:
                    center_pill = c["kickoff_wat"].replace(" WAT", "")

                h_avatar = render_initials_circle_html(team_initials(c["home_team"]), variant="team", size=34)
                a_avatar = render_initials_circle_html(team_initials(c["away_team"]), variant="team", size=34)
                progress_html = render_match_progress_html(
                    state=c["state"],
                    kickoff_wat=c["kickoff_wat"],
                    progress_pct=c.get("progress_pct", 0.0),
                    status_label=c.get("progress_label", ""),
                )

                best_txt = ""
                if c.get("best_pick"):
                    best_txt = f"Saved look: {c['best_pick']['plain_pick']} ({c['best_pick']['confidence_label']})"
                elif c["state"] in ("live", "finished") and c["saved_picks"]:
                    best_txt = f"Saved before kickoff: {c['saved_picks'][0]['plain_pick']}"
                of = c.get("odds_freshness") or {}
                if of.get("has_timestamp"):
                    stale_tag = " · Odds may be out of date" if of.get("is_stale") else ""
                    best_txt = f"{best_txt} · {of['label']}{stale_tag}".strip(" ·")

                short_map = {
                    "double_chance": "Double Chance",
                    "match_winner": "Winner",
                    "over_under_25": "Goals O/U 2.5",
                    "btts": "BTTS",
                    "game_winner": "Winner",
                    "point_spread": "Spread",
                    "total_points": "Total Pts",
                }
                pred_chips = []
                for p_item in (c.get("predictions") or []):
                    bt_k = p_item.get("bet_type", "")
                    if bt_k not in short_map:
                        continue
                    acc_val = p_item.get("tested_accuracy")
                    pred_chips.append({
                        "label": short_map[bt_k],
                        "accuracy": acc_val if (p_item.get("sample_size") and acc_val is not None and acc_val > 0) else None,
                        "qualified": bool(p_item.get("qualified")),
                    })
                chips_html = render_market_chips_html(pred_chips)
                featured_cls = "card-featured" if c.get("is_recommended") else ""
                m_uid = build_match_uid(sport, c["match_id"])
                bm_list = st.session_state.get("bookmarked_matches", [])
                lg_disp = (
                    get_league_display_map(db_path).get(c["league"], c["league"])
                    if sport == "Football" else c["league"]
                )
                row_html = render_clickable_match_row_html(
                    match_uid=m_uid,
                    home_team=c["home_team"],
                    away_team=c["away_team"],
                    meta_line=f"{lg_disp} · {c['date']} · {c['kickoff_wat']}",
                    center_pill=center_pill,
                    badges_html=f"{badge_html}{val_badge_html}",
                    sub_line=best_txt,
                    extra_html=f"{progress_html}{chips_html}",
                    h_avatar_html=h_avatar,
                    a_avatar_html=a_avatar,
                    is_featured=bool(featured_cls),
                    is_bookmarked=(m_uid in bm_list),
                    show_actions=True,
                    aria_when=f"{c['date']} {c['kickoff_wat']}",
                )
                st.markdown(row_html, unsafe_allow_html=True)

    if not view["recommended"] and view["other"] and view.get("recommended_empty_reason"):
        st.info(view["recommended_empty_reason"])
    _draw_match_group("Recommended", view["recommended"], base_idx=0)
    _draw_match_group("Other matches", view["other"], base_idx=len(view["recommended"]))

    if sport == "Football":
        from src.core.global_football_sync import get_worldwide_today_grouped
        favs = st.session_state.get("favorite_leagues", ["Premier League", "La Liga", "Champions League"])
        ww_groups = get_worldwide_today_grouped(db_path=db_path, target_date=target_dt, favorite_leagues=favs)
        if ww_groups:
            st.markdown("#### Worldwide Today (By Country)")
            show_all_ww = st.session_state.get("ww_show_all", False)
            visible_groups = ww_groups if show_all_ww else ww_groups[:8]
            for grp in visible_groups:
                fav_tag = "★ " if grp["has_fav"] else ""
                with st.expander(f"{fav_tag}[{grp['badge']}] {grp['country']} · {len(grp['matches'])} match(es)", expanded=False):
                    for wm in grp["matches"][:25]:
                        w_uid = build_match_uid("Football", wm["match_id"])
                        w_center = f"{wm['home_score']} - {wm['away_score']}" if wm["home_score"] is not None else wm["kickoff_wat"]
                        st.markdown(
                            render_clickable_match_row_html(
                                match_uid=w_uid,
                                home_team=wm["home_team"],
                                away_team=wm["away_team"],
                                meta_line=f"[{grp['badge']}] {wm['league']} · {wm['quality_badge']}",
                                center_pill=w_center,
                                show_actions=False,
                                aria_when=f"{wm['date']} {wm['kickoff_wat']}",
                            ),
                            unsafe_allow_html=True,
                        )
            if len(ww_groups) > 8:
                btn_lbl = "Show fewer countries" if show_all_ww else f"See more ({len(ww_groups) - 8} more countries)"
                if st.button(btn_lbl, key="ww_toggle_more_btn"):
                    st.session_state["ww_show_all"] = not show_all_ww
                    st.rerun()


def _render_top5_cards(db_path: str, sport: str, user_plan: str = "free"):
    st.markdown("---")
    st.subheader("Top Qualified Picks (Next 7 Days)")
    allow_log = not is_online_readonly()
    db_sig = _db_mtime_sig(db_path)

    raw_picks = _cached_top5(
        db_path=db_path,
        sport=sport,
        days_ahead=7,
        log_predictions=allow_log,
        db_sig=db_sig,
    )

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
            "Upgrade to Pro ($15) or Vault ($25) in Test Mode on Dashboard to unlock all picks and Top value edges."
        )

    if not picks:
        st_info = _cached_picks_status(db_path=db_path, sport=sport, days_ahead=7, db_sig=db_sig)
        qual_str = ", ".join(st_info["qualified_labels"]) if st_info["qualified_labels"] else "None yet"
        details_html = (
            f"<strong>Upcoming matches (next 7 days):</strong> {st_info['upcoming_count']} · "
            f"<strong>With enough data:</strong> {st_info['with_data_count']} · "
            f"<strong>Qualified markets:</strong> {qual_str}"
        )
        st.markdown(
            render_empty_state_html(
                icon_kind="picks",
                title=f"No qualified {sport} Top Picks yet",
                reason=st_info["reason"],
                details_html=details_html,
            ),
            unsafe_allow_html=True,
        )
        cta_cols = st.columns([1.4, 2])
        with cta_cols[0]:
            if sport != "Football" and st_info["upcoming_count"] == 0:
                st.button(
                    "See today's matches",
                    type="primary",
                    key=f"top_empty_btn_{sport}",
                    on_click=_select_sport,
                    args=("picks", "Football"),
                )
            else:
                st.button(
                    "See today's matches",
                    type="primary",
                    key=f"top_empty_btn_{sport}",
                    on_click=_nav_to,
                    args=("Match", "match"),
                )
        return

    sport_chips = _get_sport_market_chips(sport)
    chips_html = render_market_chips_html(sport_chips)
    enter_cls = _page_enter_class(f"top5_{sport}")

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
        feat_cls = "card-featured" if (is_top_val or idx == 1) else ""
        h_av = render_initials_circle_html(team_initials(home_t), variant="team", size=28)
        a_av = render_initials_circle_html(team_initials(away_t), variant="team", size=28)
        pick_uid = (
            build_match_uid(sport, pick["match_id"])
            if pick.get("match_id")
            else build_teams_match_uid(sport, pick.get("league", sport), home_t, away_t)
        )
        bm_list = st.session_state.get("bookmarked_matches", [])
        top_lg = pick.get("league", sport)
        top_lg_disp = get_league_display_map(db_path).get(top_lg, top_lg) if sport == "Football" else top_lg
        pick_row_html = render_clickable_match_row_html(
            match_uid=pick_uid,
            home_team=home_t,
            away_team=away_t,
            meta_line=f"{idx}. {top_lg_disp} · {pick['date']} {pick.get('time') or ''}",
            center_pill=f"{pick['odds']:.2f}" if pick.get("odds") else "VS",
            badges_html=f"{rel_badge}{val_badge}",
            sub_line=f"{plain_pick} · Confidence: {conf_lbl}",
            extra_html=f"{ring_html}{chips_html}",
            h_avatar_html=h_av,
            a_avatar_html=a_av,
            is_featured=bool(feat_cls),
            is_bookmarked=(pick_uid in bm_list),
            show_actions=True,
            aria_when=f"{pick['date']} {pick.get('time') or ''}",
        )
        st.markdown(pick_row_html, unsafe_allow_html=True)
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


def safe_section(func):
    """Wrap a page section so failures show a friendly message + retry."""
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except Exception:
            logging.exception("Page section failed")
            st.error("This part couldn't load. Try again.")
            if st.button("Retry", key=f"_safe_retry_{func.__name__}"):
                st.rerun()
    return wrapper


@st.fragment
@safe_section
def _picks_workspace_fragment():
    sport = render_sport_tabs("picks")
    db_path = get_db_path()
    eff_plan = get_current_user_plan()["plan"]
    _render_today_section(db_path, sport, user_plan=eff_plan)
    _render_top5_cards(db_path, sport, user_plan=eff_plan)
    painted = st.session_state.setdefault("_painted_views_once", set())
    if isinstance(painted, set):
        painted.add(st.session_state.get("_active_view_tag", "picks"))


def render_picks_page():
    _picks_workspace_fragment()


@st.fragment
@safe_section
def _today_workspace_fragment():
    sport = render_sport_tabs("picks")
    db_path = get_db_path()
    eff_plan = get_current_user_plan()["plan"]
    _render_today_section(db_path, sport, user_plan=eff_plan)
    painted = st.session_state.setdefault("_painted_views_once", set())
    if isinstance(painted, set):
        painted.add("today")


def render_today_page():
    _today_workspace_fragment()


# ============================================================
# PAGE 2: MATCH PREDICTOR
# ============================================================
@st.fragment
@safe_section
def _match_predictor_fragment():
    sport = render_sport_tabs("match")
    db_path = get_db_path()
    db_sig = _db_mtime_sig(db_path)

    try:
        from src.core.sport_health import get_sport_health_summary
        _sp_health = next((r for r in get_sport_health_summary(db_path) if r["sport"] == sport), None)
        if _sp_health and _sp_health["status"] != "Working":
            st.caption(f"Status: **{_sp_health['status']}** — {_sp_health['status_note']}")
    except Exception:
        pass

    league_names, _ = _cached_match_leagues_and_teams(db_path, sport, None, db_sig)
    if not league_names:
        st.info(f"No {sport} matches saved yet.")
        return

    if sport == "Football":
        from src.core.league_registry import get_picker_leagues, sync_league_registry_from_cache

        if not st.session_state.get("_registry_synced_once"):
            sync_league_registry_from_cache(db_path=db_path)
            st.session_state["_registry_synced_once"] = True

        fav_ids = st.session_state.setdefault("favorite_league_ids", [39, 140, 2])
        s_col1, s_col2 = st.columns([2.2, 1.3])
        with s_col1:
            search_q = st.text_input(
                "Search league or country",
                placeholder="Type e.g. egypt, england, premier...",
                key="mp_league_search",
            )
        with s_col2:
            st.markdown("<div style='height:1.75rem'></div>", unsafe_allow_html=True)
            show_empty = st.checkbox("Show leagues with no data yet", value=False, key="mp_show_empty_leagues")

        picker_rows = get_picker_leagues(
            db_path=db_path,
            search_query=search_q,
            only_with_data=(not show_empty),
            favorite_api_ids=fav_ids,
        )
        if picker_rows:
            display_labels = [r["display_label"] for r in picker_rows]
            meta_by_label = {r["display_label"]: r for r in picker_rows}
            label_by_api_id = {r["api_id"]: r["display_label"] for r in picker_rows}
        else:
            display_labels = league_names
            meta_by_label = {}
            label_by_api_id = {}
    else:
        picker_rows = []
        display_labels = league_names
        meta_by_label = {}
        label_by_api_id = {}

    c_lg, c_home, c_away, c_go = st.columns([1.4, 1.2, 1.2, 0.9])
    with c_lg:
        # League is identified by permanent api_id, never by name. The choice lives in
        # session state and in the page address (?league=ID) so it survives re-runs,
        # page switches, popups and sport changes.
        label_by_api_id: Dict[int, str] = {}
        meta_by_api_id: Dict[int, dict] = {}
        if picker_rows:
            display_labels = [r["display_label"] for r in picker_rows]
            meta_by_api_id = {r["api_id"]: r for r in picker_rows}
            label_by_api_id = {r["api_id"]: r["display_label"] for r in picker_rows}
        else:
            display_labels = league_names

        # Resolve the chosen league id: live widget value > URL param > saved state > default.
        widget_key = f"mp_league_{sport}"
        current_label = st.session_state.get(widget_key)
        current_api_id = None
        if sport == "Football" and current_label in label_by_api_id.values():
            current_api_id = next((aid for aid, lbl in label_by_api_id.items() if lbl == current_label), None)
        url_api_id = None
        if sport == "Football":
            try:
                url_val = st.query_params.get("league")
                if url_val:
                    url_api_id = int(url_val)
            except (TypeError, ValueError):
                url_api_id = None
        if current_api_id is not None:
            chosen_api_id = current_api_id
        elif url_api_id is not None and url_api_id in label_by_api_id:
            chosen_api_id = url_api_id
        elif sport == "Football" and st.session_state.get("mp_league_api_id") in label_by_api_id:
            chosen_api_id = st.session_state["mp_league_api_id"]
        elif picker_rows:
            chosen_api_id = picker_rows[0]["api_id"]
        else:
            chosen_api_id = None

        chosen_label = label_by_api_id.get(chosen_api_id) if chosen_api_id is not None else None
        if chosen_label is None and display_labels:
            chosen_label = display_labels[0]
            if sport == "Football" and picker_rows:
                chosen_api_id = picker_rows[0]["api_id"]

        # Persist the choice without overwriting a user selection made this run.
        if chosen_label is not None:
            st.session_state[widget_key] = chosen_label
        if sport == "Football" and chosen_api_id is not None:
            st.session_state["mp_league_api_id"] = chosen_api_id
            try:
                if st.query_params.get("league") != str(chosen_api_id):
                    st.query_params["league"] = str(chosen_api_id)
            except Exception:
                pass

        selected_label = st.selectbox(
            "League",
            display_labels,
            key=widget_key,
        )
        # React to a fresh user pick: update the stored id and the page address.
        if sport == "Football" and picker_rows:
            sel_meta = meta_by_api_id.get(chosen_api_id)
            # If the widget value moved, remap to the newly picked api_id.
            picked_api_id = next((aid for aid, lbl in label_by_api_id.items() if lbl == selected_label), None)
            if picked_api_id is not None and picked_api_id != chosen_api_id:
                chosen_api_id = picked_api_id
                sel_meta = meta_by_api_id.get(chosen_api_id)
                st.session_state[widget_key] = sel_meta["display_label"]
                st.session_state["mp_league_api_id"] = chosen_api_id
                try:
                    st.query_params["league"] = str(chosen_api_id)
                except Exception:
                    pass
        else:
            sel_meta = None
        selected_league = sel_meta["name"] if sel_meta else selected_label
        if sport == "Football" and sel_meta:
            st.caption(f"{sel_meta['group']} · {sel_meta['matches_saved']} matches" + (" · Data loading" if sel_meta.get("data_loading") else ""))
            fav_ids = st.session_state.setdefault("favorite_league_ids", [39, 140, 2])
            is_fav = sel_meta["api_id"] in fav_ids
            if st.button("★ Unfavourite" if is_fav else "☆ Favourite", key="mp_fav_toggle"):
                if is_fav:
                    fav_ids.remove(sel_meta["api_id"])
                else:
                    fav_ids.append(sel_meta["api_id"])
                st.rerun()

    sel_api_id = sel_meta["api_id"] if (sport == "Football" and sel_meta) else None
    _, team_names = _cached_match_leagues_and_teams(
        db_path, sport, selected_league, db_sig, selected_api_id=sel_api_id
    )

    is_ucl_selected = sport == "Football" and (
        (sel_meta and sel_meta.get("api_id") == 2) or "Champions League" in str(selected_league)
    )
    if is_ucl_selected:
        ucl_tab_pred, ucl_tab_clubs = st.tabs(["Match Prediction", "Clubs"])
    else:
        ucl_tab_pred = st.container()
        ucl_tab_clubs = None

    if ucl_tab_clubs is not None:
        with ucl_tab_clubs:
            from src.core.ucl_clubs import get_ucl_clubs_overview
            ucl_search = st.text_input("Search Champions League clubs (by name or country)", key="ucl_club_search")
            clubs_list = get_ucl_clubs_overview(db_path, search_query=ucl_search, include_qualifying=True)
            if not clubs_list:
                st.info("No Champions League clubs match your search.")
            else:
                st.caption(f"Showing {len(clubs_list)} participating club(s) · Initials only (no club crests).")
                sel_club_name = st.selectbox(
                    "Open club details",
                    [c["name"] for c in clubs_list],
                    key="ucl_selected_club",
                )
                for c in clubs_list[:30]:
                    av = render_initials_circle_html(team_initials(c["name"]), variant="team", size=34)
                    b_tone = "reliable" if c["data_quality_badge"] == "Full history" else ("neutral" if c["data_quality_badge"] == "Scores only" else "warning")
                    st.markdown(
                        f'<div class="card" style="display:flex;align-items:center;justify-content:space-between;padding:0.6rem 0.85rem;margin-bottom:0.45rem;">'
                        f'<div style="display:flex;align-items:center;gap:0.6rem;">{av}<div><strong>{html.escape(c["name"])}</strong>'
                        f'<div class="card-meta">{html.escape(c["country"])} · {html.escape(c["domestic_league"])} ({html.escape(c["domestic_status"])}) · {c["matches_saved"]} matches</div></div></div>'
                        f'<div>{_badge_html(c["data_quality_badge"], b_tone)} {_badge_html(c["form_index_label"], "neutral")}</div>'
                        f'</div>',
                        unsafe_allow_html=True,
                    )
                chosen_club = next((c for c in clubs_list if c["name"] == sel_club_name), None)
                if chosen_club:
                    with st.expander(f"Club Profile: {chosen_club['name']} ({chosen_club['country']})", expanded=True):
                        rat = chosen_club["rating"]
                        if rat.get("not_enough_data"):
                            st.warning(rat.get("reason") or "Not enough data")
                        else:
                            st.write(
                                f"Cross-competition rating ({rat['matches_count']} matches): "
                                f"**Attack {rat['attack_rating']}** · **Defence {rat['defence_rating']}** · "
                                f"Form: **{chosen_club['form_index_label']}**"
                            )
                        if chosen_club["recent_results"]:
                            st.markdown("**Recent results (all competitions):**")
                            for rm in chosen_club["recent_results"]:
                                st.write(f"- {rm['date']} ({rm['league']}): {rm['home_team']} {rm['score']} {rm['away_team']}")
                        if chosen_club["upcoming_fixtures"]:
                            st.markdown("**Upcoming fixtures:**")
                            for um in chosen_club["upcoming_fixtures"]:
                                st.write(f"- {um['date']} ({um['league']}): {um['home_team']} vs {um['away_team']}")

    with ucl_tab_pred:
        pass

    if not team_names:
        st.info(f"No clubs saved for {selected_league} yet (data loading).")
        return

    with c_home:
        home_team = st.selectbox("Home team", team_names, key=f"mp_home_{sport}_{selected_league}")
    with c_away:
        away_choices = [t for t in team_names if t != home_team] or team_names
        away_team = st.selectbox("Away team", away_choices, key=f"mp_away_{sport}_{selected_league}")
    with c_go:
        st.markdown("<div style='height:1.75rem'></div>", unsafe_allow_html=True)
        run_btn = st.button("Predict", type="primary", use_container_width=True, key="mp_predict_btn")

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
    elif sport == "Ice Hockey":
        _render_ice_hockey_match_detail(db_path, selected_league, home_team, away_team)
    else:
        _render_nfl_match_detail(db_path, selected_league, home_team, away_team)


def render_match_page():
    _match_predictor_fragment()


def _render_football_match_detail(db_path: str, league: str, home_team: str, away_team: str):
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
        st.warning(
            f"Not enough data yet ({home_team}: {hs.prior_matches_count if hs else 0} prior matches, "
            f"{away_team}: {as_.prior_matches_count if as_ else 0} prior matches; need 5+ across all competitions)."
        )
        return

    m_key = f"mp:football:{league}:{home_team}:{away_team}:{ref_date.isoformat()}"
    unlock = _unlock_match_access(
        match_key=m_key,
        action_label="generate this Football prediction",
        key_suffix=f"fb_{league}_{home_team}_{away_team}",
        match_meta={
            "sport": "Football",
            "league": league,
            "match_label": f"{home_team} vs {away_team}",
            "bet_type": "match_analysis",
            "pick_label": f"{home_team} vs {away_team} analysis",
            "match_date": ref_date.isoformat(),
        },
        cost_type="match_analysis",
    )
    if not unlock["ok"]:
        return

    if unlock.get("low_warning"):
        st.markdown(f'<div class="caution-banner"><strong>Low tokens:</strong> {unlock["low_warning"]}</div>', unsafe_allow_html=True)

    allow_val = bool(unlock["caps"].get("allow_value_edges"))
    st.caption(f"{unlock['token_note']} · Tokens unlock analysis only (no outcome guaranteed).")

    try:
        is_ucl = (league == "Champions League")
        bt_data = (load_ucl_backtest_results() if is_ucl else load_backtest_results()) or {}
        results = bt_data.get("results", {})
        baselines = bt_data.get("baselines", {})
        cal = bt_data.get("calibration", {})

        engine = BacktestEngine(db_path)
        ctx = engine.predictor.get_match_context(upcoming or probe, hs, as_)
        preds = engine.predictor.make_all_predictions(hs, as_, match_context=ctx)
        engine.close()
    except Exception as exc:
        if unlock.get("charged") and unlock.get("spend_ledger_id"):
            refund_prediction_token(unlock["user_email"], spend_ledger_id=unlock["spend_ledger_id"], match_key=m_key)
            _invalidate_user_plan_cache()
            st.error(f"Could not compute Football analysis ({exc}). Your token was automatically refunded.")
        else:
            st.error(f"Could not compute Football analysis ({exc}).")
        return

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
    h_av = render_initials_circle_html(team_initials(home_team), variant="team", size=34)
    a_av = render_initials_circle_html(team_initials(away_team), variant="team", size=34)
    mp_chips = render_market_chips_html(_get_sport_market_chips("Football", league))
    feat_cls = "card-featured" if headline["qualified"] else ""
    enter_cls = _page_enter_class(f"mp_fb_{m_key}")
    st.markdown(
        f"""
        <div class="card {feat_cls} {enter_cls}" style="--stagger-i:0;">
            <div class="card-meta">{league} · Quick Summary</div>
            <div class="match-row-head" style="margin-bottom:0.4rem;">
                <div class="match-team-side">{h_av}<span class="match-team-name">{home_team}</span></div>
                <div class="match-center-score">VS</div>
                <div class="match-team-side match-team-away"><span class="match-team-name">{away_team}</span>{a_av}</div>
            </div>
            <div class="card-title">Favoured lean: {mw['plain_pick']}</div>
            <div class="pick-line">Best look: {headline['plain_pick']} {badge}{val_headline_badge}</div>
            <div class="card-meta">Confidence: <strong>{headline['conf_lbl']}</strong></div>
            {ring_html}
            {mp_chips}
        </div>
        """,
        unsafe_allow_html=True,
    )

    with st.expander("All bet types & reasoning"):
        st.markdown(render_bet_type_cards_html(enriched), unsafe_allow_html=True)

    with st.expander("Team form & stats (last 5 games across all competitions)"):
        st.markdown(render_pair_bars_html([
            (f"{home_team} avg goals for", hs.l5_goals_for),
            (f"{away_team} avg goals for", as_.l5_goals_for),
        ]), unsafe_allow_html=True)
        st.caption(f"Records: {home_team} {hs.l5_wins}W-{hs.l5_draws}D-{hs.l5_losses}L · {away_team} {as_.l5_wins}W-{as_.l5_draws}D-{as_.l5_losses}L")

    if st.button("Past meetings", use_container_width=True, key="fm_h2h_pm_btn"):
        open_past_meetings_popup(db_path, home_team, away_team)

    with st.expander("Head-to-Head"):
        if h2h:
            for m in h2h:
                st.markdown(f"- {m.match_date} ({m.league}): {m.home_team} **{m.home_score}-{m.away_score}** {m.away_team}")
        else:
            st.write("No previous head-to-head matches in the database.")

    if unlock.get("charged"):
        st.rerun(scope="app")


def _render_ice_hockey_match_detail(db_path: str, league: str, home_team: str, away_team: str):
    from src.sports.ice_hockey.picks.top_picks import predict_ice_hockey_match

    pred = predict_ice_hockey_match(home_team, away_team, db_path=db_path)
    if not pred.get("sufficient_data"):
        st.info(pred.get("reason") or "Not enough earlier NHL games saved for these teams yet.")
        return

    unlock = _consume_match_unlock_if_needed("Ice Hockey", league, home_team, away_team, label=f"{home_team} vs {away_team}")
    if not unlock.get("allowed"):
        return

    picks = pred.get("picks") or {}
    card_items = []
    for bt_key, bt_lbl in (("game_winner", "Game Winner"), ("puck_line", "Puck Line"), ("total_goals", "Total Goals")):
        p = picks.get(bt_key)
        if not p:
            continue
        card_items.append({
            "bet_type": bt_lbl,
            "pick": p["pick"],
            "confidence": p.get("confidence", 0.5),
            "qualified": bool(p.get("qualified")),
            "tested_accuracy": p.get("tested_accuracy"),
            "sample_size": p.get("sample_size"),
            "reasons": p.get("reasons") or [],
        })
    st.markdown(render_bet_type_cards_html(card_items), unsafe_allow_html=True)

    hs = pred.get("home_stats") or {}
    as_ = pred.get("away_stats") or {}
    with st.expander("Team stats (Prior games only)"):
        st.markdown(render_pair_bars_html([
            (f"{home_team} L5 goals for", hs.get("l5_goals_for")),
            (f"{away_team} L5 goals for", as_.get("l5_goals_for")),
            (f"{home_team} L5 goals against", hs.get("l5_goals_against")),
            (f"{away_team} L5 goals against", as_.get("l5_goals_against")),
        ]), unsafe_allow_html=True)

    if unlock.get("charged"):
        st.rerun(scope="app")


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

    m_key = f"mp:basketball:{league}:{home_team}:{away_team}:{date.today().isoformat()}"
    unlock = _unlock_match_access(
        match_key=m_key,
        action_label="generate this Basketball prediction",
        key_suffix=f"bb_{league}_{home_team}_{away_team}",
        match_meta={
            "sport": "Basketball",
            "league": league,
            "match_label": f"{home_team} vs {away_team}",
            "bet_type": "game_winner",
            "pick_label": f"{home_team} vs {away_team} analysis",
            "match_date": date.today().isoformat(),
        },
        cost_type="match_analysis",
    )
    if not unlock["ok"]:
        return
    if unlock.get("low_warning"):
        st.markdown(f'<div class="caution-banner"><strong>Low tokens:</strong> {unlock["low_warning"]}</div>', unsafe_allow_html=True)
    st.caption(f"{unlock['token_note']} · Tokens unlock analysis only (no outcome guaranteed).")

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
        card_items = []
        for p in preds:
            res = results.get(p["type"], {})
            card_items.append({
                "type": p["type"],
                "bet_label": format_bet_type_label(p["type"]),
                "plain_pick": format_plain_english_pick(p["type"], p["pick"], home_team, away_team),
                "qualified": bool(res.get("qualified")),
                "tested_accuracy": res.get("accuracy"),
                "sample_size": res.get("total"),
                "reasons": p.get("reasons") or [],
            })
        st.markdown(render_bet_type_cards_html(card_items), unsafe_allow_html=True)

    with st.expander("Team form & box score averages (Last 5 games)"):
        st.markdown(render_pair_bars_html([
            (f"{home_team} avg pts for", hs.l5_pts_for),
            (f"{away_team} avg pts for", as_.l5_pts_for),
        ]), unsafe_allow_html=True)
        st.caption(f"Records: {home_team} {hs.l5_wins}W-{hs.l5_losses}L · {away_team} {as_.l5_wins}W-{as_.l5_losses}L")


    if unlock.get("charged"):
        st.rerun(scope="app")


def _render_ice_hockey_match_detail(db_path: str, league: str, home_team: str, away_team: str):
    from src.sports.ice_hockey.picks.top_picks import predict_ice_hockey_match

    pred = predict_ice_hockey_match(home_team, away_team, db_path=db_path)
    if not pred.get("sufficient_data"):
        st.info(pred.get("reason") or "Not enough earlier NHL games saved for these teams yet.")
        return

    unlock = _consume_match_unlock_if_needed("Ice Hockey", league, home_team, away_team, label=f"{home_team} vs {away_team}")
    if not unlock.get("allowed"):
        return

    picks = pred.get("picks") or {}
    card_items = []
    for bt_key, bt_lbl in (("game_winner", "Game Winner"), ("puck_line", "Puck Line"), ("total_goals", "Total Goals")):
        p = picks.get(bt_key)
        if not p:
            continue
        card_items.append({
            "bet_type": bt_lbl,
            "pick": p["pick"],
            "confidence": p.get("confidence", 0.5),
            "qualified": bool(p.get("qualified")),
            "tested_accuracy": p.get("tested_accuracy"),
            "sample_size": p.get("sample_size"),
            "reasons": p.get("reasons") or [],
        })
    st.markdown(render_bet_type_cards_html(card_items), unsafe_allow_html=True)

    hs = pred.get("home_stats") or {}
    as_ = pred.get("away_stats") or {}
    with st.expander("Team stats (Prior games only)"):
        st.markdown(render_pair_bars_html([
            (f"{home_team} L5 goals for", hs.get("l5_goals_for")),
            (f"{away_team} L5 goals for", as_.get("l5_goals_for")),
            (f"{home_team} L5 goals against", hs.get("l5_goals_against")),
            (f"{away_team} L5 goals against", as_.get("l5_goals_against")),
        ]), unsafe_allow_html=True)

    if unlock.get("charged"):
        st.rerun(scope="app")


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

    m_key = f"mp:nfl:{league}:{home_team}:{away_team}:{date.today().isoformat()}"
    unlock = _unlock_match_access(
        match_key=m_key,
        action_label="generate this NFL prediction",
        key_suffix=f"nfl_{league}_{home_team}_{away_team}",
        match_meta={
            "sport": "American Football",
            "league": league,
            "match_label": f"{home_team} vs {away_team}",
            "bet_type": "game_winner",
            "pick_label": f"{home_team} vs {away_team} analysis",
            "match_date": date.today().isoformat(),
        },
        cost_type="match_analysis",
    )
    if not unlock["ok"]:
        return
    if unlock.get("low_warning"):
        st.markdown(f'<div class="caution-banner"><strong>Low tokens:</strong> {unlock["low_warning"]}</div>', unsafe_allow_html=True)
    st.caption(f"{unlock['token_note']} · Tokens unlock analysis only (no outcome guaranteed).")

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
        card_items = []
        for p in preds:
            res = results.get(p["type"], {})
            card_items.append({
                "type": p["type"],
                "bet_label": format_bet_type_label(p["type"]),
                "plain_pick": format_plain_english_pick(p["type"], p["pick"], home_team, away_team),
                "qualified": bool(res.get("qualified")),
                "tested_accuracy": res.get("accuracy"),
                "sample_size": res.get("total"),
                "reasons": p.get("reasons") or [],
            })
        st.markdown(render_bet_type_cards_html(card_items), unsafe_allow_html=True)

    with st.expander("Team stats (Same season, prior games only)"):
        st.markdown(render_pair_bars_html([
            (f"{home_team} L3 pts for", hs.l3_pts_for),
            (f"{away_team} L3 pts for", as_.l3_pts_for),
        ]), unsafe_allow_html=True)
        st.caption(f"Seasons: {home_team} {hs.season_wins}W-{hs.season_losses}L · {away_team} {as_.season_wins}W-{as_.season_losses}L")

    if unlock.get("charged"):
        st.rerun(scope="app")


def _render_ice_hockey_match_detail(db_path: str, league: str, home_team: str, away_team: str):
    from src.sports.ice_hockey.picks.top_picks import predict_ice_hockey_match

    pred = predict_ice_hockey_match(home_team, away_team, db_path=db_path)
    if not pred.get("sufficient_data"):
        st.info(pred.get("reason") or "Not enough earlier NHL games saved for these teams yet.")
        return

    unlock = _consume_match_unlock_if_needed("Ice Hockey", league, home_team, away_team, label=f"{home_team} vs {away_team}")
    if not unlock.get("allowed"):
        return

    picks = pred.get("picks") or {}
    card_items = []
    for bt_key, bt_lbl in (("game_winner", "Game Winner"), ("puck_line", "Puck Line"), ("total_goals", "Total Goals")):
        p = picks.get(bt_key)
        if not p:
            continue
        card_items.append({
            "bet_type": bt_lbl,
            "pick": p["pick"],
            "confidence": p.get("confidence", 0.5),
            "qualified": bool(p.get("qualified")),
            "tested_accuracy": p.get("tested_accuracy"),
            "sample_size": p.get("sample_size"),
            "reasons": p.get("reasons") or [],
        })
    st.markdown(render_bet_type_cards_html(card_items), unsafe_allow_html=True)

    hs = pred.get("home_stats") or {}
    as_ = pred.get("away_stats") or {}
    with st.expander("Team stats (Prior games only)"):
        st.markdown(render_pair_bars_html([
            (f"{home_team} L5 goals for", hs.get("l5_goals_for")),
            (f"{away_team} L5 goals for", as_.get("l5_goals_for")),
            (f"{home_team} L5 goals against", hs.get("l5_goals_against")),
            (f"{away_team} L5 goals against", as_.get("l5_goals_against")),
        ]), unsafe_allow_html=True)

    if unlock.get("charged"):
        st.rerun(scope="app")


# ============================================================
# PAGE 3: RESULTS (REAL FORWARD PREDICTIONS + BACKTEST COMPARISON)
# ============================================================
@st.fragment
@safe_section
def _results_dashboard_fragment():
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

    if "results_chart_range" not in st.session_state:
        st.session_state["results_chart_range"] = "All"
    range_map = {"1W": 7, "1M": 30, "3M": 90, "All": None}
    r_cols = st.columns(4)
    for col, r_lbl in zip(r_cols, ("1W", "1M", "3M", "All")):
        is_active = st.session_state["results_chart_range"] == r_lbl
        with col:
            st.button(
                r_lbl,
                key=f"res_range_{r_lbl}",
                type="primary" if is_active else "secondary",
                use_container_width=True,
                on_click=_select_results_range,
                args=(r_lbl,),
            )

    sel_range = st.session_state["results_chart_range"]
    days_back = range_map[sel_range]

    db_path = get_db_path()
    db_sig = _db_mtime_sig(db_path)
    report = _cached_weekly_report(db_path=db_path, days_back=days_back, db_sig=db_sig)
    ov = report["overall"]
    vp = report["value_pnl"]
    vlm = report.get("vs_last_month", {})

    if vlm.get("accuracy_delta") is not None:
        ad = vlm["accuracy_delta"]
        acc_delta = f"{'▲' if ad >= 0 else '▼'} {ad:+.1f}% vs last mo"
        acc_tone = "up" if ad > 0 else ("down" if ad < 0 else "neutral")
    else:
        acc_delta, acc_tone = "New window", "neutral"

    if vlm.get("picks_delta") is not None:
        pd_val = vlm["picks_delta"]
        picks_delta = f"{'▲' if pd_val >= 0 else '▼'} {pd_val:+d} vs last mo"
        picks_tone = "up" if pd_val > 0 else ("down" if pd_val < 0 else "neutral")
    else:
        picks_delta, picks_tone = f"{ov['pending']} pending", "neutral"

    if vlm.get("profit_delta") is not None:
        pfd = vlm["profit_delta"]
        pnl_delta = f"{'▲' if pfd >= 0 else '▼'} {pfd:+.2f}u vs last mo"
        pnl_tone = "up" if pfd > 0 else ("down" if pfd < 0 else "neutral")
    else:
        pnl_delta, pnl_tone = "1u flat stake", "neutral"

    acc_val_html = count_up_span(ov["accuracy"] * 100.0, suffix="%", decimals=1) if ov["resolved"] else "N/A"
    picks_val_html = count_up_span(float(ov["resolved"]), decimals=0)
    pnl_val_html = format_pnl_split_html(vp["total_profit"], suffix="u")

    k1, k2, k3 = st.columns(3)
    with k1:
        st.markdown(
            render_kpi_card_html(
                "Real Accuracy",
                acc_val_html,
                delta_text=acc_delta,
                delta_tone=acc_tone,
                subtext=f"{ov['correct']} right of {ov['resolved']} settled",
                stagger_idx=0,
            ),
            unsafe_allow_html=True,
        )
    with k2:
        st.markdown(
            render_kpi_card_html(
                "Picks Made",
                picks_val_html,
                delta_text=picks_delta,
                delta_tone=picks_tone,
                subtext=f"{ov['pending']} waiting for final score",
                stagger_idx=1,
            ),
            unsafe_allow_html=True,
        )
    with k3:
        st.markdown(
            render_kpi_card_html(
                "Units Won / Lost",
                pnl_val_html,
                delta_text=pnl_delta,
                delta_tone=pnl_tone,
                subtext=f"{vp['bets']} settled value bet(s)",
                stagger_idx=2,
            ),
            unsafe_allow_html=True,
        )

    acc_series = report.get("accuracy_series", [])
    if acc_series:
        st.markdown('<div class="chart-slot">', unsafe_allow_html=True)
        fig = _cached_results_accuracy_fig(json.dumps(to_json_safe(acc_series)), sel_range)
        st.plotly_chart(fig, use_container_width=True)
        st.markdown('</div>', unsafe_allow_html=True)
        with st.expander("Chart Data Table (Screen-Reader / Text Alternative)"):
            st.dataframe(
                pd.DataFrame([
                    {
                        "Pick": int(pt.get("pick_num", i + 1)),
                        "Date": pt.get("date", ""),
                        "Sport": pt.get("sport", ""),
                        "Cumulative Accuracy": f"{float(pt.get('cum_accuracy', 0.0)):.1%}",
                    }
                    for i, pt in enumerate(acc_series)
                ]),
                use_container_width=True,
                hide_index=True,
            )
    else:
        st.markdown(
            render_empty_state_html(
                icon_kind="results",
                title=f"No settled forward picks in {sel_range} yet",
                reason="Real accuracy plots automatically as logged pre-kickoff picks finish and get scored.",
                details_html=f"<strong>Pending picks right now:</strong> {ov['pending']} waiting for full-time.",
            ),
            unsafe_allow_html=True,
        )
        st.button(
            "See today's picks",
            type="primary",
            key="res_empty_picks_btn",
            on_click=_nav_to,
            args=("Picks", "picks"),
        )

    st.markdown("**Compact Pick History**")
    history_rows = report.get("history", [])
    if history_rows:
        pnl_big = format_pnl_split_html(vp["total_profit"], suffix="u")
        st.markdown(
            f"""
            <div class="card" style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:0.6rem;">
                <div>
                    <div class="card-meta" style="margin-bottom:0.15rem;">Settled Value P&L (1u flat stake)</div>
                    <div class="card-meta" style="margin-bottom:0;">{vp['wins']}/{vp['bets']} wins ({vp['win_rate']:.1%}) · ROI {vp['roi']:+.1%}</div>
                </div>
                <div style="font-size:1.7rem;">{pnl_big}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        for h in history_rows[:20]:
            st_raw = (h.get("status") or "pending").lower()
            if st_raw == "correct":
                chip = _badge_html("Won", "reliable")
            elif st_raw == "incorrect":
                chip = _badge_html("Lost", "loss")
            else:
                chip = _badge_html("Pending", "neutral")

            teams_sp = str(h.get("match", "")).split(" vs ", 1)
            plain_p = format_plain_english_pick(
                h["bet_type"],
                h["pick"],
                teams_sp[0] if len(teams_sp) == 2 else "Home",
                teams_sp[1] if len(teams_sp) == 2 else "Away",
            )
            odds_s = f"@ {h['odds']:.2f}" if h.get("odds") else "No odds"
            pnl_s = f" · {h['profit']:+.2f}u" if h.get("profit") is not None else ""
            h_home = teams_sp[0] if len(teams_sp) == 2 else h["match"]
            h_away = teams_sp[1] if len(teams_sp) == 2 else ""
            h_uid = build_teams_match_uid(h.get("sport", "Football"), h.get("league", "Premier League"), h_home, h_away)
            st.markdown(
                render_clickable_match_row_html(
                    match_uid=h_uid,
                    home_team=h_home,
                    away_team=h_away or "Away",
                    meta_line=f"{h['date']} · {plain_p} ({format_bet_type_label(h['bet_type'])})",
                    center_pill=f"{odds_s}{pnl_s}",
                    badges_html=chip,
                    show_actions=False,
                    aria_when=str(h.get("date", "")),
                ),
                unsafe_allow_html=True,
            )
    else:
        st.markdown(
            render_empty_state_html(
                icon_kind="history",
                title="No forward picks logged yet",
                reason="Once picks are saved before kickoff, every match appears here with odds and a Won, Lost, or Pending chip.",
            ),
            unsafe_allow_html=True,
        )
        st.button("Go to Picks", key="hist_empty_picks_btn", on_click=_nav_to, args=("Picks", "picks"))

    chart_rows = []
    for item in report["by_sport_bet"]:
        if item["backtest_accuracy"] is not None:
            chart_rows.append({
                "Category": f"{item['sport'].replace('_', ' ').title()} · {item['bet_type'].replace('_', ' ').title()}",
                "Backtest Accuracy": item["backtest_accuracy"],
            })
    if chart_rows:
        with st.expander("Historical Backtest Reference Chart"):
            fig_bt = _cached_results_bt_fig(json.dumps(to_json_safe(chart_rows)))
            st.plotly_chart(fig_bt, use_container_width=True)
            st.markdown("**Chart Data Table (Text Alternative)**")
            st.dataframe(
                pd.DataFrame([
                    {
                        "Sport & Market": r["Category"],
                        "Tested Accuracy": f"{float(r['Backtest Accuracy']):.1%}",
                    }
                    for r in chart_rows
                ]),
                use_container_width=True,
                hide_index=True,
            )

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
                    else:
                        if st.button("Pause", key=f"off_{item['sport']}_{item['bet_type']}"):
                            set_bet_type_override(item["sport"], item["bet_type"], "force_off")
                with c_b2:
                    if item["override"] != "auto" and st.button("Auto", key=f"auto_{item['sport']}_{item['bet_type']}"):
                        set_bet_type_override(item["sport"], item["bet_type"], "auto")


def render_results_page():
    _results_dashboard_fragment()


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

    st.subheader("Limitations & Live Evidence")
    about_db = get_db_path()
    live_rep = build_weekly_report(db_path=about_db)
    live_ov = live_rep["overall"]
    live_acc_str = f"{live_ov['accuracy']:.1%}" if live_ov["resolved"] else "N/A (awaiting finished matches)"
    dom_bt_about = load_backtest_results() or {}
    vb_sum = (dom_bt_about.get("value_backtest") or {}).get("summary", {})
    qvp = vb_sum.get("qualified_value_picks", {})
    dc_res = (dom_bt_about.get("results") or {}).get("double_chance", {})
    split_dt = dom_bt_about.get("split_date", "2024-01-01")
    if dc_res and qvp:
        dc_line = (
            f"For reference, on Football Double Chance historical backtests (`{split_dt}` onward, "
            f"{dc_res.get('total', 0)} out-of-sample matches), accuracy was **{dc_res.get('accuracy', 0):.1%}**, "
            f"yet qualified value picks ({qvp.get('bets', 0)} bets) returned **{qvp.get('profit', 0.0):+.2f} units** "
            f"against closing odds."
        )
    else:
        dc_line = "No historical value backtest summary file is loaded yet."

    st.markdown(
        f"""
        - **Information & Opinion Only (18+):** OddVault is not a licensed bookmaker or financial adviser. Statistical probabilities **never guarantee** future wins.
        - **Live Forward Track Record (Logged Before Kickoff):** **{live_ov['correct']}/{live_ov['resolved']}** resolved picks correct (**{live_acc_str}**, plus {live_ov['pending']} pending). Judge real performance strictly by the **Results** page.
        - **Bookmaker Odds Are Hard to Beat:** {dc_line}
        - **Missing Context:** Live player injuries, late tactical lineups, and mid-match weather shifts are not modelled yet.
        - **API Limits:** Laptop refresh scripts stay within 90 API requests/day; the online app uses the pushed read-only snapshot (`data/snapshot.db`).
        """
    )

    st.subheader("Data Sources, Assets & Open-Source Attribution")
    st.markdown(
        """
        - **Original Visual Assets:** All logos, icons, SVG confidence rings, skeleton cards, and CSS animations are original project code. Typography uses clean local/system fonts (**zero Google Fonts or third-party tracker requests**).
        - **API-Sports:** Schedules, live scores, and odds sourced via API-Sports (`api-sports.io`). Commercial odds/betting display rights must be confirmed directly with API-Sports before live monetization.
        - **football-data.co.uk:** Historical football match results and CSV odds attributed to `www.football-data.co.uk`.
        - **NocturneBear / NBA-Data-2010-2024:** Historical NBA box scores used under the **MIT License**.
        - **nflverse / nflverse-data:** Historical NFL weekly team stats used under **CC-BY 4.0** (code under **MIT License**).
        - **Software Stack:** Built with Python, Streamlit (Apache-2.0), Pandas & Authlib & HTTPX & Pytest & Uvicorn (BSD/MIT), SQLAlchemy & Plotly & FastAPI & Loguru (MIT), and Requests (Apache-2.0).
        """
    )
    a_pop1, a_pop2 = st.columns(2)
    with a_pop1:
        if st.button("Open Contact & Feedback Form", use_container_width=True, key="about_open_contact_pop"):
            _trigger_terms_popup("Contact")
    with a_pop2:
        if st.button("Read Accessibility & Legal Pages", use_container_width=True, key="about_open_a11y_pop"):
            _trigger_terms_popup("Accessibility Statement")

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
# PAGE 5: USER DASHBOARD (PROFILE, PLAN, TOKENS, HISTORY, PICKS)
# ============================================================
@st.cache_data(ttl=120, show_spinner=False)
def _resolve_saved_pick_results(db_path: str, unlocked_picks_json: str, db_sig: str) -> list:
    """Enrich unlocked/saved user picks with latest score and forward log result from matches.db."""
    picks = json.loads(unlocked_picks_json or "[]")
    if not picks:
        return []
    session = get_session(db_path)
    out = []
    try:
        for p in picks:
            mk = str(p.get("match_key") or "")
            sport = str(p.get("sport") or "Football")
            score_txt = "Upcoming"
            status_lbl = "Unlocked"
            tone = "neutral"

            match_id = None
            if mk.startswith("today:"):
                parts = mk.split(":")
                if len(parts) >= 3 and parts[2].isdigit():
                    match_id = int(parts[2])

            m_cls = Match if sport == "Football" else (BasketballMatch if sport == "Basketball" else AmericanFootballMatch)
            l_cls = PredictionLog if sport == "Football" else (BasketballPredictionLog if sport == "Basketball" else AmericanFootballPredictionLog)
            m_obj = None
            if match_id is not None:
                m_obj = session.query(m_cls).filter(m_cls.id == match_id).first()
            elif p.get("match_label") and " vs " in p["match_label"]:
                ht, at = [x.strip() for x in p["match_label"].split(" vs ", 1)]
                m_obj = (
                    session.query(m_cls)
                    .filter(m_cls.home_team == ht, m_cls.away_team == at)
                    .order_by(m_cls.match_date.desc())
                    .first()
                )

            if m_obj is not None:
                if m_obj.home_score is not None and m_obj.away_score is not None:
                    score_txt = f"{m_obj.home_score} - {m_obj.away_score}"
                    log_row = (
                        session.query(l_cls)
                        .filter(l_cls.match_id == m_obj.id)
                        .order_by(l_cls.id.desc())
                        .first()
                    )
                    if log_row and log_row.status == "correct":
                        status_lbl, tone = "Won", "reliable"
                    elif log_row and log_row.status == "incorrect":
                        status_lbl, tone = "Lost", "loss"
                    else:
                        status_lbl, tone = "Finished", "finished"
                else:
                    log_row = session.query(l_cls).filter(l_cls.match_id == m_obj.id).first()
                    if log_row:
                        status_lbl, tone = "Pending", "neutral"

            out.append({
                **p,
                "score_txt": score_txt,
                "result_label": status_lbl,
                "result_tone": tone,
            })
        return out
    finally:
        session.close()


@st.fragment
@safe_section
def _dashboard_workspace_fragment():
    user_ctx = get_current_user_plan()
    if not user_ctx["logged_in"]:
        st.subheader("Your Dashboard")
        _render_signin_gate_card(action_label="open your personal Dashboard & Token Ledger", key_suffix="dash")
        return

    dash = get_user_dashboard_data(user_ctx["email"])
    if not dash:
        st.warning("Could not load dashboard profile right now.")
        return

    prof = dash["profile"]
    u_init = email_initials(prof["email"])
    av_lg = render_initials_circle_html(u_init, variant="user", size=48)
    plan_badge = _badge_html(dash["plan_name"], "value" if dash["plan"] in ("pro", "vault", "premium") else "reliable")
    tok_num_txt = "∞ Unlimited" if dash["unlimited"] else f"{dash['token_balance']} tokens"
    coin_svg = render_token_coin_svg(size=18, tone="empty" if dash["out_of_tokens"] else ("low" if dash["low_tokens"] else "ok"))

    st.markdown(
        f"""
        <div class="card card-featured { _page_enter_class('dashboard') }" style="--stagger-i:0;">
            <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:0.9rem;">
                <div style="display:flex;align-items:center;gap:0.9rem;">
                    {av_lg}
                    <div>
                        <div class="card-meta" style="margin-bottom:0.1rem;">Member since {prof['member_since']} · {prof['auth_provider']}</div>
                        <div class="card-title" style="margin-bottom:0.12rem;">{prof['display_name']}</div>
                        <div class="card-meta" style="margin-bottom:0;">{prof['email']} {plan_badge}</div>
                    </div>
                </div>
                <div style="display:inline-flex;align-items:center;gap:0.45rem;background:#0F1713;border:1px solid #223229;border-radius:999px;padding:0.4rem 0.8rem;">
                    {coin_svg}
                    <strong style="font-family:'Sora','Inter',sans-serif;font-size:1rem;">{tok_num_txt}</strong>
                </div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if dash["out_of_tokens"]:
        st.markdown(
            f'<div class="caution-banner"><strong>0 tokens remaining:</strong> '
            f'Your monthly refill arrives on <strong>{dash["next_refill_label"]}</strong>, or you can buy a Test Mode token pack / upgrade right now. '
            f'Tokens unlock analysis only — they never promise winnings.</div>',
            unsafe_allow_html=True,
        )
        c_emp1, c_emp2 = st.columns(2)
        with c_emp1:
            if st.button("Get More Tokens", type="primary", use_container_width=True, key="dash_zero_get_btn"):
                open_plans_popup()
        with c_emp2:
            st.caption(f"Next automatic monthly refill: **{dash['next_refill_label']}**")
    elif dash["low_tokens"]:
        st.markdown(
            f'<div class="caution-banner"><strong>Gentle low-balance warning:</strong> '
            f'You only have <strong>{dash["token_balance"]} token(s)</strong> left before your {dash["next_refill_label"]} refill. '
            f'Tokens unlock analysis only — they never promise winnings.</div>',
            unsafe_allow_html=True,
        )

    renewal_txt = dash["period_end_label"] or f"Monthly Free refill on {dash['next_refill_label']}"
    d1, d2, d3 = st.columns(3)
    with d1:
        st.markdown(
            render_kpi_card_html(
                "Current Plan",
                dash["plan_name"],
                delta_text=str(dash["status"]).replace("_", " ").title(),
                delta_tone="up" if dash["status"] == "active" else "neutral",
                subtext=f"Renewal / Expiry: {renewal_txt}",
                stagger_idx=0,
            ),
            unsafe_allow_html=True,
        )
    with d2:
        bal_val = "Unlimited" if dash["unlimited"] else count_up_span(float(dash["token_balance"]), decimals=0)
        st.markdown(
            render_kpi_card_html(
                "Token Balance",
                bal_val,
                delta_text="Monthly refill",
                delta_tone="neutral",
                subtext=f"Next refill: {dash['next_refill_label']}",
                stagger_idx=1,
            ),
            unsafe_allow_html=True,
        )
    with d3:
        st.markdown(
            render_kpi_card_html(
                "Tokens Spent",
                count_up_span(float(dash["tokens_used_total"]), decimals=0),
                delta_text="Append-only ledger",
                delta_tone="neutral",
                subtext=f"{len(dash['unlocked_picks'])} match(es) unlocked",
                stagger_idx=2,
            ),
            unsafe_allow_html=True,
        )

    dm1, dm2, dm3 = st.columns(3)
    with dm1:
        if st.button("Manage Plan / Buy Tokens", type="primary", use_container_width=True, key="dash_manage_btn"):
            open_plans_popup()
    with dm2:
        st.button("Billing Details", use_container_width=True, key="dash_go_acct_btn", on_click=_nav_to, args=("Account", "account"))
    with dm3:
        st.button("Today's Picks", use_container_width=True, key="dash_go_picks_btn", on_click=_nav_to, args=("Picks", "picks"))

    st.markdown("#### Token Balance & Usage")
    if dash["usage_chart"]:
        st.markdown('<div class="chart-slot" style="min-height:250px;">', unsafe_allow_html=True)
        st.plotly_chart(_cached_token_usage_fig(json.dumps(to_json_safe(dash["usage_chart"]))), use_container_width=True)
        st.markdown('</div>', unsafe_allow_html=True)
        with st.expander("Token Usage Chart Table (Text Alternative)"):
            st.dataframe(
                pd.DataFrame([
                    {"Date": pt.get("date", ""), "Balance": int(pt.get("balance", 0))}
                    for pt in dash["usage_chart"]
                ]),
                use_container_width=True,
                hide_index=True,
            )
    else:
        st.markdown(
            render_empty_state_html("history", "No token activity yet", "Your starter tokens, monthly refills, and match unlocks plot here automatically."),
            unsafe_allow_html=True,
        )

    st.markdown("#### Token History (Append-Only Ledger)")
    if dash["ledger_history"]:
        hist_df = pd.DataFrame([
            {
                "Date (UTC)": h["date"],
                "Activity": h["reason"],
                "Amount": f"{h['amount']:+d}",
                "Balance After": h["balance_after"],
            }
            for h in dash["ledger_history"][:25]
        ])
        st.dataframe(hist_df, use_container_width=True, hide_index=True)
    else:
        st.caption("No token ledger rows recorded yet.")

    st.markdown("#### My Saved & Unlocked Picks")
    db_path = get_db_path()
    resolved_picks = _resolve_saved_pick_results(db_path, json.dumps(to_json_safe(dash["unlocked_picks"])), _db_mtime_sig(db_path))
    if resolved_picks:
        for rp in resolved_picks[:15]:
            r_badge = _badge_html(rp["result_label"], rp["result_tone"])
            cost_lbl = f"{rp['tokens_spent']} token" if rp["tokens_spent"] else "0 tokens"
            pick_sub = f"{rp['pick_label']} · " if rp.get("pick_label") else ""
            u_teams = str(rp["match_label"]).split(" vs ", 1)
            u_home = u_teams[0] if len(u_teams) == 2 else rp["match_label"]
            u_away = u_teams[1] if len(u_teams) == 2 else "Away"
            u_uid = build_teams_match_uid(rp["sport"], rp.get("league", ""), u_home, u_away)
            st.markdown(
                render_clickable_match_row_html(
                    match_uid=u_uid,
                    home_team=u_home,
                    away_team=u_away,
                    meta_line=f"{rp.get('match_date', '')} · {rp['sport']} · {pick_sub}Spent: {cost_lbl}",
                    center_pill=rp["score_txt"],
                    badges_html=r_badge,
                    show_actions=False,
                    aria_when=str(rp.get("match_date", "")),
                ),
                unsafe_allow_html=True,
            )
    else:
        st.markdown(
            render_empty_state_html(
                "picks",
                "No unlocked predictions yet",
                "When you unlock a match on Picks or Match Predictor, it is saved here permanently (0 extra tokens to view again).",
            ),
            unsafe_allow_html=True,
        )

    with st.expander("Notification Settings", expanded=False):
        tg_state = load_telegram_state()
        cur_enabled = bool(tg_state.get("enabled", True))
        c_n1, c_n2, c_n3 = st.columns(3)
        with c_n1:
            daily_picks_on = st.toggle("Daily Top Picks (08:00 WAT)", value=cur_enabled, key="dash_notif_morning")
        with c_n2:
            evening_recap_on = st.toggle("Evening Results Recap (22:30 WAT)", value=cur_enabled, key="dash_notif_evening")
        with c_n3:
            live_alerts_on = st.toggle("Live Score Alerts", value=st.session_state.get("notif_live_pref", False), key="dash_notif_live")
            st.session_state["notif_live_pref"] = live_alerts_on
        if not is_online_readonly() and (daily_picks_on != cur_enabled or evening_recap_on != cur_enabled):
            if st.button("Save Notification Settings", type="primary", key="dash_save_notif_btn"):
                set_telegram_enabled(bool(daily_picks_on or evening_recap_on))
                st.success("Notification preferences saved cleanly.")

    with st.expander("Privacy Rights, Consent History & Export My Data (NDPA)"):
        st.caption(
            f"Active Policy Version: `{POLICY_VERSION}` · You can download a copy of everything stored for your account, "
            "withdraw optional marketing consent without losing service, or permanently erase your account."
        )
        cur_mkt_val = bool(getattr(user_ctx.get("user"), "marketing_consent_at", None) is not None)
        mkt_pref_dash = st.checkbox(
            "Optional: I consent to product & daily Telegram digest updates (declining or turning off costs nothing).",
            value=cur_mkt_val,
            key="dash_mkt_consent_toggle",
        )
        if mkt_pref_dash != cur_mkt_val:
            if st.button("Update Optional Marketing Preference", key="dash_save_mkt_consent_btn"):
                record_consent(
                    prof["email"],
                    "marketing_telegram",
                    accepted=mkt_pref_dash,
                    policy_version=POLICY_VERSION,
                    source_form="dashboard_privacy",
                )
                _invalidate_user_plan_cache()
                st.success("Marketing consent preference updated.")
                st.rerun()

        export_payload = json.dumps(to_json_safe(export_user_data(prof["email"])), indent=2)
        st.download_button(
            "Download a Copy of My Data (JSON)",
            data=export_payload,
            file_name="oddvault_my_data.json",
            mime="application/json",
            use_container_width=True,
            key="dash_export_data_btn",
        )
        consents_hist = get_user_consents(prof["email"], limit=15)
        if consents_hist:
            st.markdown("**Recorded Consent History**")
            st.dataframe(
                pd.DataFrame([
                    {
                        "Consent Type": c["consent_type"],
                        "Choice": "Accepted" if c["accepted"] else "Withdrawn/Declined",
                        "Policy Version": c["policy_version"],
                        "Source": c["source_form"],
                        "Date": c["created_at"],
                    }
                    for c in consents_hist
                ]),
                use_container_width=True,
                hide_index=True,
            )

    with st.expander("Delete My Account & Data (Privacy / NDPA)"):
        st.caption("Permanently erases your profile, token ledger, and saved picks from OddVault.")
        confirm_dash_del = st.text_input("Type DELETE to confirm", key="dash_delete_confirm_input")
        if st.button("Delete My Account Permanently", key="dash_delete_acct_btn"):
            if confirm_dash_del.strip() == "DELETE":
                delete_user_account(prof["email"])
                _invalidate_user_plan_cache()
                if user_ctx.get("is_dev_test"):
                    st.session_state.pop("dev_test_user_active", None)
                st.success("Your OddVault account, token ledger, and saved picks have been permanently deleted.")
                if not user_ctx.get("is_dev_test"):
                    st.logout()
                else:
                    st.rerun(scope="app")
            else:
                st.warning("Please type DELETE exactly to confirm.")


def render_dashboard_page():
    _dashboard_workspace_fragment()


@st.fragment
@safe_section
def _groups_workspace_fragment():
    from src.core.group_chat import GroupChatError, MAX_MESSAGE_LENGTH
    from src.core.group_chat_db import ALLOWED_REACTIONS, PersistentGroupChatStore
    from src.core.group_chat_ui import (
        format_date_divider,
        render_chat_header_html,
        render_chat_list_row_html,
        render_message_bubble_html,
        should_group_messages,
    )

    user_ctx = get_current_user_plan()
    if not user_ctx["logged_in"]:
        st.markdown(
            '<div class="page-head"><h1>Invite-Only Groups</h1>'
            '<p class="muted-sub">Private discussion rooms for verified members.</p></div>',
            unsafe_allow_html=True,
        )
        _render_signin_gate_card("join or create an invite-only group", key_suffix="groups_gate")
        return

    user_email = user_ctx["email"]
    store = PersistentGroupChatStore()

    if not store.has_consent(user_email):
        st.info("Before joining or creating a group, please confirm the rules below.")
        with st.form("group_chat_consent_form"):
            c_adult = st.checkbox("I confirm I am 18 years or older.", key="gc_c_adult")
            c_guide = st.checkbox("I agree to follow the Community Guidelines (no spam, abuse, or guaranteed-win claims).", key="gc_c_guide")
            c_terms = st.checkbox("I accept the Terms of Use.", key="gc_c_terms")
            c_priv = st.checkbox("I accept the Privacy Policy (messages are kept up to 90 days and removed if I delete my account).", key="gc_c_priv")
            if st.form_submit_button("Accept & Continue", type="primary"):
                try:
                    store.record_consent(
                        user_email,
                        {"adult": c_adult, "community_guidelines": c_guide, "terms": c_terms, "privacy": c_priv},
                    )
                    st.success("Preferences saved.")
                    st.rerun()
                except GroupChatError as exc:
                    st.warning(str(exc))
        return

    all_paused = store.is_all_chat_paused()
    if all_paused:
        st.warning("All group chat is temporarily paused by the site owner.")

    # Mobile view switcher: 'list' or 'chat'
    mob_view = st.session_state.setdefault("gc_mobile_view", "list")

    def _render_chat_list_pane():
        search_q = st.text_input("Search groups", placeholder="Search...", key="gc_list_search", label_visibility="collapsed")
        b1, b2 = st.columns(2)
        with b1:
            with st.expander("Join with code", expanded=False):
                with st.form("join_group_form"):
                    code_in = st.text_input("Invite code (OM-XXXX-XXXX)", key="gc_join_code")
                    if st.form_submit_button("Join", type="primary"):
                        try:
                            joined = store.join_group_by_code(code_in, user_email)
                            if joined.get("my_role") == "pending":
                                st.info(f"Request sent to {joined['name']}.")
                            else:
                                st.session_state["gc_selected_group_id"] = joined["id"]
                                st.session_state["gc_mobile_view"] = "chat"
                            st.rerun()
                        except GroupChatError as exc:
                            st.warning(str(exc))
        with b2:
            with st.expander("Create group", expanded=False):
                with st.form("create_group_form"):
                    g_name = st.text_input("Group name", max_chars=80, key="gc_new_name")
                    g_desc = st.text_input("Description", max_chars=200, key="gc_new_desc")
                    g_cap = st.number_input("Max members", min_value=2, max_value=200, value=50, key="gc_new_cap")
                    if st.form_submit_button("Create", type="primary"):
                        try:
                            created = store.create_group(user_email, g_name, g_desc, member_cap=int(g_cap))
                            st.session_state["gc_selected_group_id"] = created["id"]
                            st.session_state["gc_mobile_view"] = "chat"
                            st.rerun()
                        except GroupChatError as exc:
                            st.warning(str(exc))

        groups = store.get_groups_for_user(user_email, search_query=search_q)
        if not groups:
            st.markdown(
                '<div class="ov-empty-state"><h3>No conversations yet</h3>'
                '<p>Join a group with an invite code or create your own private room above.</p></div>',
                unsafe_allow_html=True,
            )
            return None

        sel_gid = st.session_state.get("gc_selected_group_id")
        if sel_gid not in {g["id"] for g in groups}:
            sel_gid = groups[0]["id"]
            st.session_state["gc_selected_group_id"] = sel_gid

        for g in groups:
            is_sel = g["id"] == sel_gid
            st.markdown(render_chat_list_row_html(g, is_selected=is_sel), unsafe_allow_html=True)
            if st.button(f"Open {g['name']}", key=f"gc_open_row_{g['id']}", use_container_width=True):
                st.session_state["gc_selected_group_id"] = g["id"]
                st.session_state["gc_mobile_view"] = "chat"
                st.rerun()
        return {g["id"]: g for g in groups}

    def _render_conversation_pane(group_map: Optional[dict]):
        if not group_map:
            return
        sel_gid = st.session_state.get("gc_selected_group_id")
        if sel_gid not in group_map:
            return
        active_g = group_map[sel_gid]
        is_mod = active_g["my_role"] in ("owner", "moderator")

        h1, h2, h3 = st.columns([0.75, 3.35, 1.1])
        with h1:
            if st.button("← Back", key="gc_mob_back_btn"):
                st.session_state["gc_mobile_view"] = "list"
                st.rerun()
        with h2:
            st.markdown(render_chat_header_html(active_g), unsafe_allow_html=True)
        with h3:
            show_info = st.toggle("Menu", value=st.session_state.get("gc_show_info", False), key="gc_show_info")

        if show_info:
            with st.container(border=True):
                st.caption(active_g["description"] or "Private OddVault discussion room")
                st.markdown(f"**Invite code:** `{active_g['invite_code']}`")
                st.caption("18+ Responsible Gambling: Group chat is for discussion only, never financial advice, and not encrypted.")
                ic1, ic2, ic3 = st.columns(3)
                with ic1:
                    m_lbl = "Unmute notifications" if active_g.get("group_muted") else "Mute notifications"
                    if st.button(m_lbl, key=f"gc_umute_{sel_gid}"):
                        store.set_user_group_muted(sel_gid, user_email, not active_g.get("group_muted"))
                        st.rerun()
                with ic2:
                    if active_g["my_role"] != "owner" and st.button("Leave group", key=f"gc_leave_{sel_gid}"):
                        store.leave_group(sel_gid, user_email)
                        st.session_state.pop("gc_selected_group_id", None)
                        st.session_state["gc_mobile_view"] = "list"
                        st.rerun()
                if is_mod:
                    mc1, mc2, mc3 = st.columns(3)
                    with mc1:
                        if st.button("Regenerate code", key=f"gc_regen_{sel_gid}"):
                            store.regenerate_invite_code(sel_gid, user_email)
                            st.rerun()
                    with mc2:
                        if st.button("Disable announce-only" if active_g.get("announce_only") else "Announce-only", key=f"gc_ann_{sel_gid}"):
                            store.set_announce_only(sel_gid, not active_g.get("announce_only"), user_email)
                            st.rerun()
                    with mc3:
                        if st.button("Resume chat" if active_g["paused"] else "Pause chat", key=f"gc_pause_{sel_gid}"):
                            store.set_group_paused(sel_gid, not active_g["paused"], user_email)
                            st.rerun()

                members = store.list_members(sel_gid, user_email)
                st.markdown("**Members**")
                for mem in members:
                    mc1, mc2, mc3 = st.columns([3, 1, 1])
                    mc1.write(f"{mem['user_id'].split('@', 1)[0]} · {mem['role'].title()}{' (muted)' if mem['muted'] else ''}")
                    if is_mod and mem["role"] != "owner":
                        if mc2.button("Unmute" if mem["muted"] else "Mute", key=f"gc_mmute_{sel_gid}_{mem['user_id']}"):
                            store.set_member_muted(sel_gid, mem["user_id"], not mem["muted"], user_email)
                            st.rerun()
                        if mc3.button("Ban", key=f"gc_mban_{sel_gid}_{mem['user_id']}"):
                            store.ban_user(sel_gid, mem["user_id"], user_email)
                            st.rerun()

        # Load messages (paginated with skeleton state)
        msg_limit = int(st.session_state.get(f"gc_limit_{sel_gid}", 30))
        if st.session_state.pop(f"gc_loading_older_{sel_gid}", False):
            st.markdown(render_skeleton_cards_html(1), unsafe_allow_html=True)
        messages = store.get_messages(sel_gid, user_email, limit=msg_limit)
        if len(messages) >= msg_limit:
            if st.button("Load older messages", key=f"gc_older_{sel_gid}"):
                st.session_state[f"gc_limit_{sel_gid}"] = msg_limit + 30
                st.session_state[f"gc_loading_older_{sel_gid}"] = True
                st.rerun()

        msg_by_id = {m["id"]: m for m in messages}
        pinned_id = active_g.get("pinned_message_id")
        if pinned_id and pinned_id in msg_by_id:
            pm = msg_by_id[pinned_id]
            st.markdown(f'<div class="gc-pinned-bar">📌 <strong>Pinned:</strong> {pm["safe_text"]}</div>', unsafe_allow_html=True)

        last_read_id = int(active_g.get("last_read_message_id") or 0)
        unread_count_in_feed = sum(
            1 for m in messages if m["id"] > last_read_id and m["sender_id"] != user_email and m["message_kind"] != "system"
        )
        unread_divider_shown = False
        prev_date_lbl = None
        prev_msg_obj = None

        # Summarized live region (never reads every incoming message aloud)
        if unread_count_in_feed > 0:
            st.markdown(
                f'<div class="sr-only" aria-live="polite">{unread_count_in_feed} unread message(s) in {html.escape(active_g["name"])}.</div>',
                unsafe_allow_html=True,
            )

        st.markdown('<div class="gc-shell" role="feed" aria-label="Chat messages">', unsafe_allow_html=True)
        if not messages:
            st.caption("No messages yet. Start the conversation below.")
        for msg in messages:
            d_lbl = format_date_divider(msg.get("created_at"))
            if d_lbl != prev_date_lbl:
                st.markdown(f'<div class="gc-date-div">{html.escape(d_lbl)}</div>', unsafe_allow_html=True)
                prev_date_lbl = d_lbl
                prev_msg_obj = None

            if not unread_divider_shown and msg["id"] > last_read_id and msg["sender_id"] != user_email and msg["message_kind"] != "system":
                st.markdown('<div class="gc-unread-div">New messages</div>', unsafe_allow_html=True)
                unread_divider_shown = True

            is_mine = (msg["sender_id"] == user_email)
            is_grouped = should_group_messages(prev_msg_obj, msg, window_seconds=120)
            show_sender = not is_grouped
            prev_msg_obj = msg if msg["message_kind"] != "system" else None
            rep_msg = msg_by_id.get(msg.get("reply_to_id"))
            st.markdown(render_message_bubble_html(msg, is_mine=is_mine, show_sender=show_sender, reply_msg=rep_msg), unsafe_allow_html=True)

            if msg["message_kind"] != "system" and not msg["deleted_for_everyone"]:
                with st.expander("Actions", expanded=False):
                    ac1, ac2, ac3, ac4 = st.columns(4)
                    if ac1.button("Reply", key=f"gc_rep_{msg['id']}"):
                        st.session_state[f"gc_reply_to_{sel_gid}"] = msg["id"]
                        st.rerun()
                    if ac2.button("Report", key=f"gc_rpt_{msg['id']}"):
                        store.report_message(sel_gid, msg["id"], user_email)
                        st.info("Message reported to moderators.")
                    if ac3.button("Delete for me", key=f"gc_dme_{msg['id']}"):
                        store.delete_message_for_me(sel_gid, msg["id"], user_email)
                        st.rerun()
                    if (is_mine or is_mod) and ac4.button("Delete all", key=f"gc_dall_{msg['id']}"):
                        try:
                            store.delete_message_for_everyone(sel_gid, msg["id"], user_email)
                            st.rerun()
                        except GroupChatError as exc:
                            st.warning(str(exc))
                    r_cols = st.columns(len(ALLOWED_REACTIONS) + (1 if is_mod else 0))
                    for ri, em in enumerate(ALLOWED_REACTIONS):
                        if r_cols[ri].button(em, key=f"gc_rx_{msg['id']}_{ri}"):
                            store.toggle_reaction(sel_gid, msg["id"], user_email, em)
                            st.rerun()
                    if is_mod and r_cols[-1].button("Pin", key=f"gc_pin_{msg['id']}"):
                        store.pin_message(sel_gid, msg["id"], user_email)
                        st.rerun()

        # Optimistic failed message retry card if last send failed
        failed_draft = st.session_state.get(f"gc_failed_{sel_gid}")
        if failed_draft:
            st.markdown(
                render_message_bubble_html(
                    {
                        "id": "failed",
                        "sender_id": user_email,
                        "message_kind": "text",
                        "safe_text": html.escape(failed_draft),
                        "text": failed_draft,
                        "created_at": datetime.now(timezone.utc),
                        "delivery_status": "failed",
                    },
                    is_mine=True,
                    show_sender=True,
                ),
                unsafe_allow_html=True,
            )
            if st.button("Tap to retry failed message", key=f"gc_retry_{sel_gid}"):
                try:
                    store.send_message(sel_gid, user_email, failed_draft, reply_to_id=st.session_state.get(f"gc_reply_to_{sel_gid}"))
                    st.session_state.pop(f"gc_failed_{sel_gid}", None)
                    st.session_state.pop(f"gc_reply_to_{sel_gid}", None)
                    st.rerun()
                except GroupChatError as exc:
                    st.warning(str(exc))

        latest_badge = f" ({unread_count_in_feed} new)" if unread_count_in_feed > 0 else ""
        st.markdown(
            f'<div id="gc-feed-bottom"></div>'
            f'<button type="button" class="gc-scroll-latest" '
            f'onclick="document.getElementById(\'gc-feed-bottom\')?.scrollIntoView({{behavior:\'smooth\'}});">'
            f'↓ Scroll to latest{latest_badge}</button></div>',
            unsafe_allow_html=True,
        )

        # Mark read when conversation is viewed
        store.mark_group_read(sel_gid, user_email)

        # Composer (sticky bottom bar)
        reply_id = st.session_state.get(f"gc_reply_to_{sel_gid}")
        if reply_id and reply_id in msg_by_id:
            rc1, rc2 = st.columns([4, 1])
            rc1.caption(f"Replying to {msg_by_id[reply_id]['sender_id'].split('@', 1)[0]}: {msg_by_id[reply_id]['text'][:60]}")
            if rc2.button("Cancel reply", key=f"gc_cancel_rep_{sel_gid}"):
                st.session_state.pop(f"gc_reply_to_{sel_gid}", None)
                st.rerun()

        disabled_reason = None
        if all_paused:
            disabled_reason = "All group chat is temporarily paused by the site owner."
        elif active_g["closed"]:
            disabled_reason = "This group is closed."
        elif active_g["paused"]:
            disabled_reason = "Chat is currently paused by a moderator."
        elif active_g["my_muted"]:
            disabled_reason = "You are currently muted in this group."
        elif active_g.get("announce_only") and not is_mod:
            disabled_reason = "Announce-only mode: only owners and moderators can post."

        if disabled_reason:
            st.info(disabled_reason)
        else:
            draft_key = f"gc_draft_{sel_gid}"
            st.markdown('<div class="gc-composer-bar">', unsafe_allow_html=True)
            if st.session_state.get(f"gc_show_emojis_{sel_gid}"):
                em_cols = st.columns(len(ALLOWED_REACTIONS))
                for ei, em in enumerate(ALLOWED_REACTIONS):
                    if em_cols[ei].button(em, key=f"gc_ins_em_{sel_gid}_{ei}"):
                        st.session_state[draft_key] = (st.session_state.get(draft_key, "") + " " + em).strip()
                        st.rerun()
            c_emj, c_inp, c_snd = st.columns([0.55, 4.2, 0.75])
            with c_emj:
                if st.button("☺", key=f"gc_emoji_toggle_{sel_gid}", help="Insert emoji"):
                    st.session_state[f"gc_show_emojis_{sel_gid}"] = not st.session_state.get(f"gc_show_emojis_{sel_gid}", False)
                    st.rerun()
            with c_inp:
                msg_in = st.text_area(
                    "Message",
                    max_chars=MAX_MESSAGE_LENGTH,
                    height=72,
                    placeholder="Type a message (text only, @mention members)...",
                    key=draft_key,
                    label_visibility="collapsed",
                )
            with c_snd:
                if (msg_in or "").strip():
                    if st.button("➤", type="primary", key=f"gc_send_btn_{sel_gid}", help="Send message"):
                        try:
                            store.send_message(sel_gid, user_email, msg_in, reply_to_id=reply_id)
                            st.session_state.pop(f"gc_reply_to_{sel_gid}", None)
                            st.session_state.pop(f"gc_failed_{sel_gid}", None)
                            st.session_state[draft_key] = ""
                            st.rerun()
                        except GroupChatError as exc:
                            st.session_state[f"gc_failed_{sel_gid}"] = msg_in
                            st.warning(str(exc))
            if len(msg_in or "") >= 400:
                st.caption(f"{len(msg_in)}/{MAX_MESSAGE_LENGTH} characters")
            st.markdown('</div>', unsafe_allow_html=True)

    left_col, right_col = st.columns([1.15, 2.15])
    with left_col:
        gmap = _render_chat_list_pane()
    with right_col:
        _render_conversation_pane(gmap)


def render_groups_page():
    _groups_workspace_fragment()


# ============================================================
# PAGE 6: ACCOUNT & TEST-MODE BILLING
# ============================================================
def render_account_page():
    user_ctx = get_current_user_plan()
    greeting = time_greeting_wat()
    if user_ctx["logged_in"]:
        u_obj = user_ctx["user"]
        u_init = email_initials(u_obj.email)
        u_name = u_obj.email
        u_plan_badge = _badge_html(user_ctx["caps"]["name"], "value" if user_ctx["caps"].get("allow_value_edges") else "reliable")
        tok_txt = "Unlimited tokens" if user_ctx["unlimited"] else f"{user_ctx['tokens_left']} token(s) remaining"
    else:
        u_init = "OV"
        u_name = f"Guest Preview ({FREE_STARTER_TOKENS} free tokens)"
        u_plan_badge = _badge_html("Free Preview", "neutral")
        tok_txt = f"{user_ctx['tokens_left']} of {FREE_STARTER_TOKENS} free tokens left"

    av_lg = render_initials_circle_html(u_init, variant="user", size=48)
    st.markdown(
        f"""
        <div class="card card-featured oddvault-enter" style="--stagger-i:0;display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:0.85rem;">
            <div style="display:flex;align-items:center;gap:0.85rem;">
                {av_lg}
                <div>
                    <div class="card-meta" style="margin-bottom:0.1rem;">{greeting}</div>
                    <div class="card-title" style="margin-bottom:0.15rem;">{u_name}</div>
                    <div class="card-meta" style="margin-bottom:0;">{u_plan_badge} · {tok_txt}</div>
                </div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # Quick actions row
    qa1, qa2, qa3 = st.columns(3)
    with qa1:
        st.button("Open Dashboard", use_container_width=True, key="qa_dash", on_click=_nav_to, args=("Dashboard", "dashboard"))
    with qa2:
        st.button("Match Predictor", use_container_width=True, key="qa_match", on_click=_nav_to, args=("Match", "match"))
    with qa3:
        if st.button("Manage Subscription", type="primary", use_container_width=True, key="qa_manage_sub"):
            open_plans_popup()

    # Notification Settings card
    with st.expander("Notification Settings", expanded=True):
        tg_state = load_telegram_state()
        cur_enabled = bool(tg_state.get("enabled", True))
        c_n1, c_n2, c_n3 = st.columns(3)
        with c_n1:
            daily_picks_on = st.toggle("Daily Top Picks (08:00 WAT)", value=cur_enabled, key="notif_morning")
        with c_n2:
            evening_recap_on = st.toggle("Evening Results Recap (22:30 WAT)", value=cur_enabled, key="notif_evening")
        with c_n3:
            live_alerts_on = st.toggle("Live Score Alerts", value=st.session_state.get("notif_live_pref", False), key="notif_live")
            st.session_state["notif_live_pref"] = live_alerts_on

        if not is_online_readonly() and (daily_picks_on != cur_enabled or evening_recap_on != cur_enabled):
            if st.button("Save Notification Settings", type="primary", key="save_notif_btn"):
                set_telegram_enabled(bool(daily_picks_on or evening_recap_on))
                st.success("Notification preferences saved cleanly.")
                st.rerun()
        st.caption("Bot tokens and chat IDs remain stored privately in environment secrets and never appear in the UI.")

    st.subheader("Plans & Billing")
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

    pc1, pc2 = st.columns(2)
    with pc1:
        if st.button("Open Plans Comparison (Free vs Premium)", type="primary", use_container_width=True, key="acct_open_plans_pop"):
            open_plans_popup()
    with pc2:
        if st.button("Terms of Use, Privacy & Refunds", use_container_width=True, key="acct_open_terms_pop"):
            _trigger_terms_popup("Terms of Use")

    if not user_ctx["logged_in"]:
        st.markdown("#### Sign in or Create Free Account (5 Tokens Included)")
        st.caption(
            "OddVault uses Google Login (OpenID Connect) so you never need another password. "
            "We store only your email, plan status, token balance, terms consent, and subscription dates."
        )
        agreed = st.checkbox(
            "Required: I am 18+, accept the Terms of Use, Privacy Policy, Cookie Policy, Refund Policy & Disclaimer, and understand picks aren't guaranteed.",
            value=False,
            key="signup_terms_check",
        )
        opt_signup_mkt = st.checkbox(
            "Optional: Send me daily match pick summaries & product updates (unticked by default; declining costs nothing).",
            value=False,
            key="signup_mkt_check",
        )
        st.session_state["pending_signup_marketing_opt_in"] = bool(opt_signup_mkt)
        st.caption("Age note: checking 18+ confirms eligibility by self-declaration and does not replace official ID verification.")
        s_l1, s_l2, s_l3, s_l4 = st.columns(4)
        with s_l1:
            if st.button("Terms of Use", use_container_width=True, key="acct_signup_tos"):
                _trigger_terms_popup("Terms of Use")
        with s_l2:
            if st.button("Privacy Policy", use_container_width=True, key="acct_signup_priv"):
                _trigger_terms_popup("Privacy Policy")
        with s_l3:
            if st.button("Refunds", use_container_width=True, key="acct_signup_ref"):
                _trigger_terms_popup("Refund and Cancellation")
        with s_l4:
            if st.button("Cookie Policy", use_container_width=True, key="acct_signup_ck"):
                _trigger_terms_popup("Cookie Policy")

        health = _auth_health()
        if not health["oidc_ready"]:
            st.warning(_format_missing_auth_message(health))
        elif not agreed:
            st.caption("Tick the required 18+ & Policies box above to enable Sign in.")

        can_login = health["oidc_ready"] and agreed
        login_lbl = "Sign in with Google" if health["oidc_ready"] else "Sign in with Google (Secrets Needed)"
        if st.button(login_lbl, type="primary", disabled=not can_login, key="google_login_btn"):
            _safe_start_login(health)

        if is_dev_login_allowed():
            if st.button("Continue as test user", use_container_width=True, key="acct_dev_test_login_btn"):
                get_or_create_dev_test_user()
                st.session_state["dev_test_user_active"] = True
                _invalidate_user_plan_cache()
                st.rerun()
    else:
        user = user_ctx["user"]
        eff_plan = user_ctx["plan"]
        caps = user_ctx["caps"]
        tok_txt = "Unlimited tokens" if user_ctx["unlimited"] else f"{user_ctx['tokens_left']} prediction token(s) left"
        badge_tone = "value" if caps.get("allow_value_edges") else ("reliable" if eff_plan != "free" else "neutral")
        badge = _badge_html(caps["name"], badge_tone)
        acct_role_lbl = f"Local Developer Test Account ({DEV_TEST_AUTH_PROVIDER})" if user_ctx.get("is_dev_test") else "Signed in account"
        st.markdown(
            f"""
            <div class="card">
                <div class="card-meta">{acct_role_lbl}</div>
                <div class="pick-line">{user.email} {badge}</div>
                <div class="card-meta">Tokens: <strong>{tok_txt}</strong> · Status: <strong>{user.status}</strong></div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        if user_ctx.get("is_dev_test"):
            st.info(
                "Developer test login is active on localhost only. Real payment records and Paystack webhooks "
                "are blocked for this account—use the two buttons below to inspect Free vs. Premium views."
            )
            dt1, dt2 = st.columns(2)
            with dt1:
                st.button(
                    "Use Free Plan",
                    disabled=(eff_plan == "free"),
                    use_container_width=True,
                    key="acct_dev_free_btn",
                    on_click=_set_dev_plan,
                    args=("free",),
                )
            with dt2:
                st.button(
                    "Use Premium Plan",
                    type="primary",
                    disabled=(eff_plan != "free"),
                    use_container_width=True,
                    key="acct_dev_prem_btn",
                    on_click=_set_dev_plan,
                    args=("premium",),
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

        if not user_ctx.get("is_dev_test"):
            st.markdown("#### Upgrade or Switch Plan (Paystack Test Mode)")
            st.caption(
                f"Before paying: cancel anytime from Account; unspent token packs and verified billing errors follow our "
                f"Refund Policy (processing: {BUSINESS_DETAILS['refund_processing_days']}). Picks are never guaranteed."
            )
            acct_health = _auth_health()
            if not acct_health["paystack_secret_ready"]:
                st.warning(
                    "Plan upgrades are disabled because Paystack's test secret key (`PAYSTACK_SECRET_KEY`) "
                    "is missing from `.env` (laptop) or Streamlit Cloud Secrets (online)."
                )
            u_cols = st.columns(len(PAID_TIERS))
            for col, t_key in zip(u_cols, PAID_TIERS):
                cfg = TIER_CONFIGS[t_key]
                is_cur = (eff_plan == t_key)
                btn_lbl = (
                    f"Current: {cfg['name']}"
                    if is_cur
                    else (
                        f"Upgrade: {cfg['name']} (${cfg['price_usd']})"
                        if acct_health["paystack_secret_ready"]
                        else f"{cfg['name']} (${cfg['price_usd']}) · Key Missing"
                    )
                )
                with col:
                    if st.button(
                        btn_lbl,
                        type="primary" if t_key == "pro" else "secondary",
                        disabled=(is_cur or not acct_health["paystack_secret_ready"]),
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

        sub_pop1, sub_pop2 = st.columns(2)
        with sub_pop1:
            if st.button("Compare Plans Popup", use_container_width=True, key="sub_compare_pop_btn"):
                open_plans_popup()
        with sub_pop2:
            if st.button("Read Terms & Refunds", use_container_width=True, key="sub_terms_pop_btn"):
                _trigger_terms_popup("Terms of Use")

        if eff_plan != "free" and not user_ctx.get("is_dev_test"):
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
            _invalidate_user_plan_cache()
            if user_ctx.get("is_dev_test"):
                st.session_state.pop("dev_test_user_active", None)
                st.rerun()
            else:
                st.logout()

        with st.expander("Delete My Account & Data (Privacy / NDPA)"):
            st.caption("This permanently deletes your account row and subscription metadata from OddVault.")
            confirm_del = st.text_input("Type DELETE to confirm", key="delete_confirm_input")
            if st.button("Delete My Account Permanently", key="delete_acct_btn"):
                if confirm_del.strip() == "DELETE":
                    delete_user_account(user.email)
                    _invalidate_user_plan_cache()
                    st.success("Your OddVault account data has been deleted.")
                    if user_ctx.get("is_dev_test"):
                        st.session_state.pop("dev_test_user_active", None)
                        st.rerun()
                    else:
                        st.logout()
                else:
                    st.warning("Please type DELETE exactly to confirm.")

    with st.expander("Legal Pages & Test Card Instructions"):
        st.markdown(PAYSTACK_TEST_MODE_GUIDE_MD)
        if st.button("Open Terms, Privacy & Refund Pages", key="open_legal_from_acct"):
            _trigger_terms_popup("Terms of Use")


# ============================================================
# FALLBACK: TERMS POPUP LAUNCHER (OLD BOOKMARKS)
# ============================================================
def render_legal_page():
    st.subheader("Terms, Privacy & Refunds")
    st.caption("OddVault now displays Terms of Use, Privacy Policy, and Refunds inside a quick popup so you never lose your place.")
    if st.button("Open Terms, Privacy & Refunds Popup", type="primary", key="legacy_open_legal_pop"):
        _trigger_terms_popup("Terms of Use")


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

    health = _auth_health()
    last_run = load_last_run_status() or {}
    try:
        from src.core.daily_log import check_fixtures_stale_alert
        stale_info = check_fixtures_stale_alert()
        if stale_info.get("is_stale"):
            st.warning(stale_info["message"])
    except Exception:
        pass
    st.markdown(
        f'<div class="caution-banner"><strong>Legal Draft Status (Admin Only):</strong> {ADMIN_DRAFT_LEGAL_MARKER}</div>',
        unsafe_allow_html=True,
    )
    missing_biz = get_missing_business_placeholders()
    if missing_biz:
        with st.expander(f"Business Details Placeholders Remaining ({len(missing_biz)} item(s))", expanded=True):
            st.caption("Edit src/core/business_config.py to replace every [PLACEHOLDER: ...] before taking real payments.")
            for m_item in missing_biz:
                st.markdown(f"- **{m_item['label']}** (`{m_item['field']}`): `{m_item['current_value']}`")

    yn = lambda b: "Yes" if b else "No"
    c1, c2, c3 = st.columns(3)
    with c1:
        st.metric("Google Login Ready", yn(health["oidc_ready"]))
    with c2:
        st.metric("Paystack Test Key", yn(health["paystack_secret_ready"]))
    with c3:
        st.metric("Last Daily Run", str(last_run.get("status", "N/A")).upper())

    missing_txt = ", ".join(health["missing_auth_keys"]) if health["missing_auth_keys"] else "None"
    st.markdown(
        f"""
        <div class="card">
            <div class="card-meta">Login &amp; Payment Health Check (Yes / No Only)</div>
            <div>Google Login Settings (<code>[auth]</code>): <strong>{yn(health['oidc_ready'])}</strong></div>
            <div>Redirect URI Ends with <code>/oauth2callback</code>: <strong>{yn(health['redirect_uri_valid'])}</strong></div>
            <div>Missing <code>[auth]</code> Keys: <strong>{missing_txt}</strong></div>
            <div>Paystack Secret Key (<code>PAYSTACK_SECRET_KEY</code>): <strong>{yn(health['paystack_secret_ready'])}</strong></div>
            <div>Paystack Public Key (<code>PAYSTACK_PUBLIC_KEY</code>): <strong>{yn(health['paystack_public_ready'])}</strong></div>
            <div>Admin Password Set (<code>ADMIN_PASSWORD</code>): <strong>{yn(health['admin_password_ready'])}</strong></div>
            <div>Last Refresh Timestamp: <strong>{last_run.get('timestamp', 'N/A')}</strong></div>
            <div>API Quota Used Last Run: <strong>{last_run.get('requests_today', 'N/A')}/{last_run.get('daily_limit', 90)}</strong></div>
            <div class="card-meta" style="margin-top:0.4rem;">Secret values, tokens, passwords, and customer emails are never shown here.</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    from src.core.group_chat_db import PersistentGroupChatStore
    _admin_gc = PersistentGroupChatStore()
    _gc_paused = _admin_gc.is_all_chat_paused()
    if st.toggle("Pause all group chat globally", value=_gc_paused, key="admin_pause_all_chat") != _gc_paused:
        _admin_gc.set_all_chat_paused(not _gc_paused)
        st.rerun()

    from src.core.league_registry import list_registry_leagues, sync_league_registry_from_cache, update_league_status
    from src.core.smart_scheduler import SmartScheduler

    db_path = get_db_path()
    st.markdown("### Sport Health Monitor")
    try:
        from src.core.sport_health import get_sport_health_summary
        _sh_rows = get_sport_health_summary(db_path)
        for _sh in _sh_rows:
            if _sh.get("is_stale_24h"):
                st.warning(f"{_sh['sport']}: {_sh['status_note']}")
        st.dataframe(
            [
                {
                    "Sport": r["sport"],
                    "Status": r["status"],
                    "Games": r["games_saved"],
                    "Next 36h WAT": r["upcoming_36h"],
                    "Latest Date": r["max_date"] or "None",
                    "Key Set": "Yes" if r["key_configured"] else "No",
                }
                for r in _sh_rows
            ],
            use_container_width=True,
            hide_index=True,
        )
    except Exception:
        st.caption("Sport health monitor unavailable.")

    st.markdown("### Odds Refresh & Budget Monitor")
    try:
        from datetime import date as _date_cls
        from src.core.odds_refresh import load_odds_refresh_state
        from src.core.settings import get_settings as _get_settings
        _oset = _get_settings()
        _ostate = load_odds_refresh_state()
        _today_k = _date_cls.today().isoformat()
        _oused = int(_ostate.get("daily_odds_requests", {}).get(_today_k, 0))
        _obudget = int(_oset.ODDS_DAILY_BUDGET)
        _orem = max(0, _obudget - _oused)
        _oruns = list(reversed((_ostate.get("runs") or [])[-10:]))
        _latest_run = _oruns[0] if _oruns else {}

        oc1, oc2, oc3 = st.columns(3)
        with oc1:
            st.metric("Odds Budget Left", f"{_orem}/{_obudget}")
        with oc2:
            st.metric("Target Interval", f"{_oset.ODDS_REFRESH_INTERVAL_MINUTES} min")
        with oc3:
            st.metric("Effective Interval", f"{_latest_run.get('effective_interval_minutes', _oset.ODDS_REFRESH_INTERVAL_MINUTES)} min")

        if _latest_run.get("interval_stretched"):
            st.warning(
                f"Odds refresh interval automatically stretched to {_latest_run.get('effective_interval_minutes')} min "
                "to protect today's remaining odds budget."
            )
        if _orem <= 0:
            st.warning("Today's daily odds budget is exhausted. Nearest kick-offs will resume after reset.")
        if _oruns:
            st.dataframe(
                [
                    {
                        "Time": r.get("timestamp", ""),
                        "Status": r.get("status", ""),
                        "Requests": r.get("requests_used", 0),
                        "Games Updated": r.get("games_updated", 0),
                        "Note": r.get("error") or ("Stretched" if r.get("interval_stretched") else "OK"),
                    }
                    for r in _oruns
                ],
                use_container_width=True,
                hide_index=True,
            )
        else:
            st.caption("No scheduled odds refreshes recorded yet.")
    except Exception:
        st.caption("Odds refresh monitor unavailable.")

    st.markdown("### Prediction Diversity Diagnostic")
    for sp_diag in ("Football", "Basketball"):
        v_diag = build_today_matches_view(db_path, sport=sp_diag, allow_log=False)
        cards_diag = v_diag.get("all_cards") or (v_diag.get("recommended", []) + v_diag.get("other", []))
        sigs = {
            tuple((p.get("bet_type"), p.get("pick"), p.get("confidence")) for p in (c.get("predictions") or []))
            for c in cards_diag if c.get("predictions")
        }
        with_preds = sum(1 for c in cards_diag if c.get("predictions"))
        if with_preds >= 3 and len(sigs) <= max(1, with_preds // 3):
            st.warning(f"{sp_diag}: Low prediction diversity ({len(sigs)} distinct outputs across {with_preds} games)!")
        else:
            st.caption(f"{sp_diag}: {len(sigs)} distinct prediction sets across {with_preds} games with data ({len(cards_diag)} total).")

    sched = SmartScheduler()
    st.markdown("### Smart Scheduler & League Registry")
    st.caption(sched.daily_progress_summary())
    if st.button("Sync League Registry from Coverage Cache", key="admin_sync_reg_btn"):
        sync_res = sync_league_registry_from_cache(db_path=db_path)
        st.success(f"Synced registry: {sync_res['added']} added, {sync_res['updated']} updated.")

    f_col1, f_col2 = st.columns([1, 1])
    with f_col1:
        reg_status_filter = st.selectbox("Filter status", ["All", "Active", "Scores only", "Pending", "Disabled"], key="admin_reg_status")
    with f_col2:
        show_excl = st.checkbox("Show excluded categories (youth/reserve/amateur/women)", value=False, key="admin_reg_excl")

    from src.core.global_football_sync import update_league_manual_priority
    reg_rows = list_registry_leagues(db_path=db_path, status_filter=reg_status_filter, include_excluded=show_excl)
    st.caption(f"Showing {min(len(reg_rows), 50)} of {len(reg_rows)} leagues.")
    for r in reg_rows[:50]:
        rc1, rc2, rc3, rc4, rc5 = st.columns([2.0, 1.1, 0.9, 1.1, 0.9])
        rc1.write(f"[{r['country_code']}] **{r['name']}** ({r['country']})")
        rc2.write(f"{r['quality_badge']} · {r['matches_saved']} matches")
        rc3.write(f"Season {r['current_season'] or '-'}")
        new_st = rc4.selectbox(
            "Status",
            ["Active", "Scores only", "Pending", "Disabled"],
            index=["Active", "Scores only", "Pending", "Disabled"].index(r["status"]),
            key=f"reg_st_{r['api_id']}",
            label_visibility="collapsed",
        )
        if new_st != r["status"]:
            update_league_status(r["api_id"], new_st, db_path=db_path)
            st.rerun()
        new_prio = rc5.number_input(
            "Prio",
            min_value=0,
            max_value=9,
            value=int(r.get("priority", 3)),
            key=f"reg_prio_{r['api_id']}",
            label_visibility="collapsed",
        )
        if int(new_prio) != int(r.get("priority", 3)):
            update_league_manual_priority(r["api_id"], int(new_prio), db_path=db_path)


# ============================================================
# MAIN
# ============================================================
EXTRA_CSS = """
""" + MATCH_POPUP_CSS + "\n" + GROUP_CHAT_CSS + """
/* Bet-type hero cards & paired bar visuals (redesigned match results) */
.bet-card { display:flex; gap:0.5rem; align-items:flex-start; background-color:#0E1512; border:1px solid #1F3329; border-radius:12px; padding:0.6rem; margin-bottom:0.5rem; }
.bet-card-icon { flex-shrink:0; }
.bet-card-body { flex:1; min-width:0; }
.bet-card-title { font-weight:700; color:#F1F5F2; margin-bottom:0.15rem; }
.bet-card-badge { margin-bottom:0.2rem; }
.bet-card-num { color:#C9D6D0; font-size:0.85rem; margin-bottom:0.15rem; }
.bet-progress-track { position:relative; height:6px; background-color:#1F3329; border-radius:3px; margin:0.3rem 0; overflow:hidden; }
.bet-progress-fill { height:100%; border-radius:3px; }
.bet-progress-marker { position:absolute; top:0; bottom:0; width:2px; background-color:#C9D6D0; }
.bet-card-why summary { cursor:pointer; color:#8FA39A; font-size:0.85rem; }
.bet-card-why-list { margin:0.3rem 0 0 1rem; }
.pair-bars { margin-top:0.25rem; }
.pair-bar-row { display:flex; align-items:center; gap:0.4rem; margin-bottom:0.25rem; }
.pair-bar-label { color:#C9D6D0; font-size:0.85rem; min-width:6rem; }
.pair-bar-track { flex:1; height:8px; background-color:#1F3329; border-radius:4px; overflow:hidden; }
.pair-bar-fill { height:100%; background-color:#4ADE80; }
.pair-bar-value { color:#F1F5F2; font-size:0.85rem; min-width:3rem; text-align:right; }
.expected-total-wrap { margin-top:0.5rem; }
.expected-total-num { font-size:1.6rem; font-weight:700; color:#F1F5F2; }
.expected-total-vs { color:#8FA39A; font-size:0.85rem; }
.sr-only { position:absolute; width:1px; height:1px; padding:0; margin:-1px; overflow:hidden; clip:rect(0,0,0,0); white-space:nowrap; border:0; }
"""


def main():
    _invalidate_user_plan_cache()
    st.markdown(f"<style>{EXTRA_CSS}</style>", unsafe_allow_html=True)
    db_path = get_db_path()
    _ensure_app_db_initialized(db_path)

    page = render_top_nav()
    if page == "Today":
        render_today_page()
    elif page == "Picks":
        render_picks_page()
    elif page == "Match":
        render_match_page()
    elif page == "Results":
        render_results_page()
    elif page == "Dashboard":
        render_dashboard_page()
    elif page == "Groups":
        render_groups_page()
    elif page == "Account":
        render_account_page()
    elif page == "Legal":
        render_legal_page()
    elif page == "Admin":
        render_admin_page()
    else:
        render_about_page()

    render_footer()
    components.html(COUNT_UP_JS_HTML + NAV_KEYBOARD_JS_HTML, height=1, width=1)


if __name__ == "__main__":
    main()

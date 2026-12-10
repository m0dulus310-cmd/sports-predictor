import streamlit as st
import os
import sys
import json
from datetime import date, timedelta
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

# Add project root and src directory to path
src_dir = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.dirname(src_dir)
for p in (project_root, src_dir):
    if p not in sys.path:
        sys.path.insert(0, p)

from src.core.daily_log import load_last_run_status
from src.core.weekly_report import (
    DRIFT_THRESHOLD,
    MIN_FORWARD_SAMPLES_TO_FLAG,
    build_weekly_report,
    set_bet_type_override,
)
from src.db.models import (
    Match,
    BasketballMatch,
    AmericanFootballMatch,
    TeamMatchStats,
    BasketballTeamGameStats,
    AmericanFootballTeamGameStats,
    PredictionLog,
    BasketballPredictionLog,
    AmericanFootballPredictionLog,
    get_session,
    init_db,
)
from sports.football.backtest.predict import BacktestEngine, get_calibrated_prob
from sports.football.picks.top_picks import (
    find_top_picks,
    load_backtest_results,
    load_ucl_backtest_results,
)
from sports.football.stats.compute_stats import TeamStatsCalculator
from sports.basketball.backtest.predict import (
    BasketballBacktestEngine,
    DEFAULT_SPREAD_LINE,
    DEFAULT_TOTAL_LINE,
)
from sports.basketball.picks.top_picks import (
    find_top_basketball_picks,
    load_basketball_backtest_results,
)
from sports.american_football.backtest.predict import (
    AmericanFootballBacktestEngine,
    DEFAULT_NFL_SPREAD_LINE,
    DEFAULT_NFL_TOTAL_LINE,
)
from sports.american_football.picks.top_picks import (
    find_top_nfl_picks,
    load_nfl_backtest_results,
)
from sports.football.value.analysis import (
    VALUE_THRESHOLD,
    get_pick_odds_and_bookmaker_prob,
    is_value_pick,
    value_edge,
)

# Page config
st.set_page_config(
    page_title="Sports Predictor",
    page_icon="⚽",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Custom CSS for clean mobile-friendly design
st.markdown("""
<style>
    .main-header {
        text-align: center;
        padding: 1rem 0;
        border-bottom: 2px solid #e0e0e0;
        margin-bottom: 1.5rem;
    }
    .disclaimer {
        background-color: #fff3cd;
        border: 1px solid #ffc107;
        border-radius: 0.5rem;
        padding: 0.75rem;
        margin: 1rem 0;
        font-size: 0.875rem;
        color: #856404;
    }
    .disclaimer strong {
        color: #856404;
        font-weight: 700;
    }
    .pick-card {
        background-color: #f8f9fa;
        border: 1px solid #dee2e6;
        border-radius: 0.5rem;
        padding: 1rem;
        margin: 0.5rem 0;
    }
    .pick-header {
        font-weight: 600;
        font-size: 1.1rem;
        margin-bottom: 0.5rem;
    }
    .pick-meta {
        color: #6c757d;
        font-size: 0.875rem;
        margin-bottom: 0.5rem;
    }
    .reason-list {
        margin: 0.5rem 0;
        padding-left: 1.25rem;
    }
    .stat-box {
        background: white;
        border: 1px solid #e0e0e0;
        border-radius: 0.5rem;
        padding: 1rem;
        text-align: center;
    }
    .stat-value {
        font-size: 1.5rem;
        font-weight: 700;
        color: #212529;
    }
    .stat-label {
        font-size: 0.75rem;
        color: #6c757d;
        text-transform: uppercase;
    }
    .qualified-badge {
        background-color: #28a745;
        color: white;
        padding: 0.25rem 0.5rem;
        border-radius: 0.25rem;
        font-size: 0.75rem;
        font-weight: 600;
    }
    .not-qualified-badge {
        background-color: #dc3545;
        color: white;
        padding: 0.25rem 0.5rem;
        border-radius: 0.25rem;
        font-size: 0.75rem;
        font-weight: 600;
    }
    .diagnostic-box {
        background-color: #f8f9fa;
        border: 1px solid #dee2e6;
        border-radius: 0.5rem;
        padding: 1rem;
        margin: 0.5rem 0;
    }
</style>
""", unsafe_allow_html=True)

DISCLAIMER = """
⚠️ **Disclaimer**: Picks are based on historical backtesting patterns, not guarantees. 
Past performance does not predict future results. Only bet what you can afford to lose.
This is a research tool, not financial advice.
"""

def is_online_readonly() -> bool:
    """Detect whether the app is running online (Streamlit Cloud / snapshot-only mode)."""
    if os.getenv("STREAMLIT_CLOUD") == "1" or os.getenv("STREAMLIT_SHARING_MODE") or os.path.exists("/mount/src"):
        return True
    full_db = os.path.join(project_root, 'data', 'matches.db')
    return not os.path.exists(full_db)


def get_db_path():
    full_db = os.path.join(project_root, 'data', 'matches.db')
    snapshot_db = os.path.join(project_root, 'data', 'snapshot.db')
    if is_online_readonly() and os.path.exists(snapshot_db):
        return snapshot_db
    if os.path.exists(full_db):
        return full_db
    return snapshot_db if os.path.exists(snapshot_db) else full_db

def load_data():
    """Load matches and stats from database."""
    db_path = get_db_path()
    session = get_session(db_path)
    return session

def get_upcoming_matches(days_ahead=7):
    """Get upcoming matches."""
    session = get_session(get_db_path())
    today = date.today()
    future = today + timedelta(days=days_ahead)
    
    matches = session.query(Match).filter(
        Match.match_date >= today,
        Match.match_date <= future,
        Match.home_score.is_(None),
        Match.away_score.is_(None)
    ).order_by(Match.match_date).all()
    
    session.close()
    return matches

def render_disclaimer():
    st.markdown(f'<div class="disclaimer">{DISCLAIMER}</div>', unsafe_allow_html=True)

def render_header():
    st.markdown('<div class="main-header"><h1>🏆 Sports Predictor</h1><p>Data-driven predictions across Football, Basketball & NFL with verified accuracy</p></div>', unsafe_allow_html=True)

def render_sidebar():
    online_mode = is_online_readonly()
    nav_options = [
        "🏠 Home - Top Picks",
        "📊 Results",
        "🏟️ Team Stats",
        "📈 Accuracy Report",
        "📋 Predictions Log",
        "🎯 Match Predictor",
    ]
    if not online_mode:
        nav_options.append("🔄 Refresh Data")

    page_aliases = {
        "top5": "🏠 Home - Top Picks",
        "home": "🏠 Home - Top Picks",
        "results": "📊 Results",
        "stats": "🏟️ Team Stats",
        "team_stats": "🏟️ Team Stats",
        "accuracy": "📈 Accuracy Report",
        "log": "📋 Predictions Log",
        "predictor": "🎯 Match Predictor",
    }
    qp = st.query_params.get("page", "")
    default_index = 0
    if isinstance(qp, list):
        qp = qp[0] if qp else ""
    target_label = page_aliases.get(str(qp).strip().lower())
    if target_label in nav_options:
        default_index = nav_options.index(target_label)

    with st.sidebar:
        st.header("📊 Navigation")
        page = st.radio("Go to", nav_options, index=default_index)
        
        st.markdown("---")
        st.subheader("ℹ️ About")
        st.markdown("""
        This app uses historical match data to:
        - Compute team stats (form, shots, goals)
        - Backtest accuracy & profit against bookmaker odds
        - Highlight value picks where our model sees a higher chance
        - Track real forward-test predictions over time
        """)
        
        st.markdown("---")
        st.caption("Mode: 🌐 Online (read-only snapshot)" if online_mode else "Mode: 💻 Local (full database)")
        st.caption(f"Last updated: {date.today()}")
    
    return page

# ============================================================
# PAGE: RESULTS (WEEKLY FORWARD-TEST REPORT)
# ============================================================
def render_results_page():
    st.header("📊 Results — Forward-Test & Weekly Report")
    st.markdown(
        "This page shows **only real forward predictions** (picks saved **before** kickoff/tipoff and checked **after** the final score). "
        "It compares your real-world accuracy against the historical backtest so you can spot quickly if something stopped working."
    )

    last_run = load_last_run_status()
    if last_run:
        run_status = last_run.get("status", "unknown")
        run_ts = last_run.get("timestamp", "Unknown time")
        summary_line = (
            f"**Last Daily Run:** {run_ts} | "
            f"Requests: {last_run.get('requests_used', 0)} "
            f"({last_run.get('requests_today', 0)}/{last_run.get('daily_limit', 90)} today) | "
            f"New matches: {last_run.get('matches_added', 0)} | "
            f"Scores updated: {last_run.get('scores_updated', 0)} | "
            f"New picks saved: {last_run.get('picks_saved', 0)}"
        )
        if run_status == "failed":
            st.error(f"❌ Last daily run failed ({run_ts}) — {last_run.get('error') or 'Unknown error'}")
            st.caption(summary_line)
        elif run_status == "stopped_limit":
            st.warning(f"⚠️ Last daily run stopped politely at the 90/day API request limit ({run_ts}).")
            st.caption(summary_line)
        else:
            st.success(f"✅ Last daily run succeeded ({run_ts}).")
            st.caption(summary_line)
        if last_run.get("ucl_progress"):
            st.info(f"🏆 Champions League Download: {last_run['ucl_progress']}")
    else:
        st.info("No automated daily run recorded yet. Run `python src/daily_refresh.py` to start tracking runs.")

    period = st.radio(
        "Timeframe",
        ["All Time", "Last 7 Days (Weekly)", "Last 30 Days"],
        horizontal=True,
        key="results_period",
    )
    days_back = 7 if "7 Days" in period else (30 if "30 Days" in period else None)

    db_path = get_db_path()
    report = build_weekly_report(db_path=db_path, days_back=days_back)
    ov = report["overall"]

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        st.metric("Forward Picks Resolved", ov["resolved"])
    with c2:
        st.metric("Right Picks", ov["correct"])
    with c3:
        st.metric("Real Accuracy", f"{ov['accuracy']:.1%}" if ov["resolved"] else "N/A")
    with c4:
        st.metric("Pending Results", ov["pending"])

    # Real Accuracy vs Backtest table
    st.subheader("Real Accuracy vs. Backtest Accuracy")
    rows = []
    for item in report["by_sport_bet"]:
        if item["resolved"] == 0 and item["pending"] == 0 and not item["backtest_qualified"]:
            continue
        real_str = f"{item['real_accuracy']:.1%}" if item["real_accuracy"] is not None else "—"
        bt_str = f"{item['backtest_accuracy']:.1%}" if item["backtest_accuracy"] is not None else "—"
        diff_str = f"{item['diff']:+.1%}" if item["diff"] is not None else "—"
        rows.append({
            "Sport": item["sport"].replace("_", " ").title(),
            "Bet Type": item["bet_type"].replace("_", " ").title(),
            "Picks": item["resolved"],
            "Right": item["correct"],
            "Real Accuracy": real_str,
            "Backtest Accuracy": bt_str,
            "Difference": diff_str,
            "Top 5 Status": item["control_status"],
        })

    if rows:
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
    else:
        st.info("No forward predictions resolved yet in this timeframe.")

    # Value Picks Profit/Loss & Running Line Chart
    st.markdown("---")
    st.subheader("💰 Value Picks Profit / Loss (1 Unit Flat Stake at Pre-Match Odds)")
    vp = report["value_pnl"]
    v1, v2, v3, v4 = st.columns(4)
    with v1:
        st.metric("Value Bets Resolved", vp["bets"])
    with v2:
        st.metric("Wins (Win Rate)", f"{vp['wins']} ({vp['win_rate']:.1%})" if vp["bets"] else "0")
    with v3:
        st.metric("Profit / Loss", f"{vp['total_profit']:+.2f} u", delta=f"{vp['roi']:+.1%} ROI" if vp["bets"] else None)
    with v4:
        all_p = report["all_odds_pnl"]
        st.metric("All Picks w/ Odds P&L", f"{all_p['total_profit']:+.2f} u" if all_p["bets"] else "N/A")

    if vp["curve"]:
        curve_df = pd.DataFrame(vp["curve"])
        fig = go.Figure()
        fig.add_trace(
            go.Scatter(
                x=curve_df["bet_number"],
                y=curve_df["cumulative_profit"],
                mode="lines+markers",
                name="Cumulative P&L (units)",
                hovertext=[
                    f"{r['date']} | {r['match']} ({r['pick']} @ {r['odds']:.2f}) -> {r['status']} ({r['profit']:+.2f}u)"
                    for _, r in curve_df.iterrows()
                ],
                hoverinfo="text+y",
            )
        )
        fig.add_hline(y=0, line_dash="dash", line_color="gray", annotation_text="Break-even (0u)")
        fig.update_layout(
            height=360,
            xaxis_title="Resolved Value Bet #",
            yaxis_title="Cumulative Profit / Loss (units)",
        )
        st.plotly_chart(fig, use_container_width=True)
    else:
        st.info(
            "No resolved value picks with pre-match saved odds yet. "
            "Once upcoming value picks are logged before kickoff and finish, the running profit/loss chart will plot here automatically."
        )

    # Flagged / Underperforming Bet Types & Manual Controls
    st.markdown("---")
    st.subheader("🚦 Performance Guardrails (Auto-Pause Underperforming Bet Types)")
    st.caption(
        f"Any bet type with at least {MIN_FORWARD_SAMPLES_TO_FLAG} resolved forward picks whose real accuracy falls "
        f"{DRIFT_THRESHOLD:.0%} or more below its backtest accuracy is automatically flagged and excluded from Top 5 "
        "until it recovers or you manually turn it back on."
    )

    if report["flagged"]:
        for item in report["flagged"]:
            label = f"{item['sport'].replace('_', ' ').title()} — {item['bet_type'].replace('_', ' ').title()}"
            real_s = f"{item['full_real_accuracy']:.1%}" if item["full_real_accuracy"] is not None else "N/A"
            bt_s = f"{item['backtest_accuracy']:.1%}" if item["backtest_accuracy"] is not None else "N/A"
            st.warning(
                f"**{label}**: Status = **{item['control_status']}** "
                f"(Real: {real_s} over {item['full_resolved']} picks vs Backtest: {bt_s})."
            )
    else:
        st.success("No bet types are currently flagged or paused for underperformance.")

    if not is_online_readonly():
        qualified_rows = [r for r in report["by_sport_bet"] if r["backtest_qualified"] or r["override"] != "auto" or r["flagged"]]
        if qualified_rows:
            st.markdown("**Manage Top 5 Bet Types (Local Only):**")
            for item in qualified_rows:
                sport_lbl = item["sport"].replace("_", " ").title()
                bt_lbl = item["bet_type"].replace("_", " ").title()
                c_name, c_state, c_btn1, c_btn2 = st.columns([3, 2, 1.5, 1.5])
                with c_name:
                    st.write(f"**{sport_lbl} — {bt_lbl}**")
                with c_state:
                    st.write(item["control_status"])
                with c_btn1:
                    if not item["allowed_in_top5"]:
                        if st.button("Turn Back On", key=f"on_{item['sport']}_{item['bet_type']}"):
                            set_bet_type_override(item["sport"], item["bet_type"], "force_on")
                            st.rerun()
                    else:
                        if st.button("Pause", key=f"off_{item['sport']}_{item['bet_type']}"):
                            set_bet_type_override(item["sport"], item["bet_type"], "force_off")
                            st.rerun()
                with c_btn2:
                    if item["override"] != "auto":
                        if st.button("Reset Auto", key=f"auto_{item['sport']}_{item['bet_type']}"):
                            set_bet_type_override(item["sport"], item["bet_type"], "auto")
                            st.rerun()
    else:
        st.caption("Online read-only mode: bet-type toggles can be changed locally and pushed via `python src/daily_refresh.py`.")

    render_disclaimer()


# ============================================================
# PAGE: HOME - TOP PICKS
# ============================================================
def render_home_page():
    st.header("🏠 Top 5 Qualified Picks (Ranked by Value)")

    st.info(
        "**How Value Picks work (in plain English):** Winning a lot of bets isn't enough if the bookmaker's odds are too short. "
        "We remove the bookmaker's profit margin to get their implied probability, then compare it with our model's calibrated chance. "
        "A pick is marked as a **Value Pick** only if our model's chance is at least **5 percentage points higher** than the bookmaker's."
    )

    backtest_data = load_backtest_results()
    if not backtest_data:
        st.warning("No backtest results found. Run the backtest first:")
        st.code("python src/sports/football/backtest/predict.py --test-start 2024-01-01")
        render_disclaimer()
        return

    results = backtest_data.get("results", {})
    qualified_types = {k for k, v in results.items() if v.get("qualified", False)}

    if not qualified_types:
        st.info("No bet types currently qualify at 60%+ accuracy with edge over baseline.")
        st.markdown("Run the backtest to update qualifications.")
        render_disclaimer()
        return

    value_only = st.checkbox("Show only Value Picks (model chance 5%+ higher than bookmaker)", value=False)

    db_path = get_db_path()
    picks = find_top_picks(
        db_path,
        days_ahead=7,
        log_predictions=not is_online_readonly(),
        value_only=value_only,
    )

    if not picks:
        if value_only:
            st.warning("No upcoming qualified picks currently beat the bookmaker's probability by 5% or more.")
        else:
            st.info("No upcoming matches with enough data for qualified bet types.")
            render_diagnostic_info(db_path, backtest_data)
        render_disclaimer()
        return

    for i, pick in enumerate(picks, 1):
        with st.container():
            st.markdown('<div class="pick-card">', unsafe_allow_html=True)

            col1, col2 = st.columns([3, 1])
            with col1:
                time_str = f" {pick['time']}" if pick.get("time") else ""
                league_str = f" · {pick['league']}" if pick.get("league") else ""
                st.markdown(f'<div class="pick-header">{i}. {pick["date"]}{time_str} — {pick["match"]}{league_str}</div>', unsafe_allow_html=True)
                st.markdown(f'<div class="pick-meta"><strong>Pick:</strong> {pick["pick"]} ({pick["type"].replace("_", " ").title()})</div>', unsafe_allow_html=True)
            with col2:
                if pick.get("is_value"):
                    st.markdown('<span class="qualified-badge">💎 VALUE PICK</span>', unsafe_allow_html=True)
                elif pick.get("bookmaker_prob") is not None:
                    st.markdown('<span class="not-qualified-badge">⚠️ NO VALUE EDGE</span>', unsafe_allow_html=True)
                else:
                    st.caption("Odds not fetched yet")

            m1, m2, m3, m4 = st.columns(4)
            with m1:
                st.metric("Bookmaker Odds", f"{pick['odds']:.2f}" if pick.get("odds") else "N/A")
            with m2:
                st.metric("Model Chance", f"{pick.get('model_prob', pick['confidence']):.1%}")
            with m3:
                bm_p = pick.get("bookmaker_prob")
                st.metric("Bookmaker Chance", f"{bm_p:.1%}" if bm_p is not None else "N/A")
            with m4:
                edge = pick.get("value_edge")
                st.metric("Value Edge", f"{edge:+.1%}" if edge is not None else "N/A")

            st.markdown(
                f'<div class="pick-meta"><strong>Tested Accuracy:</strong> {pick["tested_accuracy"]:.1%} ({pick["sample_size"]} historical matches)</div>',
                unsafe_allow_html=True,
            )

            st.markdown("**Why this pick:**")
            for reason in pick["reasons"]:
                st.markdown(f"• {reason}")

            st.markdown('</div>', unsafe_allow_html=True)

    st.caption("Picks shown above are automatically saved to the Predictions Log before kickoff for honest forward testing.")
    render_disclaimer()

def render_diagnostic_info(db_path, backtest_data):
    """Show why no picks are available."""
    session = get_session(db_path)
    
    total_matches = session.query(Match).count()
    completed_matches = session.query(Match).filter(Match.home_score.isnot(None)).count()
    upcoming_matches = session.query(Match).filter(
        Match.match_date >= date.today(),
        Match.home_score.is_(None)
    ).count()
    session.close()
    
    results = backtest_data.get("results", {})
    
    st.markdown('<div class="diagnostic-box">', unsafe_allow_html=True)
    st.markdown("### Why no picks?")
    
    col1, col2, col3 = st.columns(3)
    with col1:
        st.metric("Total Matches Saved", total_matches)
    with col2:
        st.metric("Completed Matches", completed_matches)
    with col3:
        st.metric("Upcoming Matches (next 7 days)", upcoming_matches)
    
    st.markdown("**Bet Type Accuracy (from backtest):**")
    diag_rows = []
    for bet_type, res in results.items():
        qualified = "✅ Qualified" if res.get("qualified") else "❌ Not qualified"
        diag_rows.append({
            "Bet Type": bet_type.replace("_", " ").title(),
            "Accuracy": f"{res['accuracy']:.1%}",
            "Sample": f"{res['correct']}/{res['total']}",
            "Baseline": f"{backtest_data.get('baselines', {}).get(bet_type, {}).get('accuracy', 0):.1%}",
            "Edge": f"{res.get('edge_over_baseline', 0):+.1%}",
            "Status": qualified
        })
    
    if diag_rows:
        st.dataframe(pd.DataFrame(diag_rows), use_container_width=True, hide_index=True)
    
    st.markdown("""
    **Common reasons for no picks:**
    - No upcoming matches in the database yet (fixtures need to be downloaded)
    - Upcoming matches don't have enough historical data for both teams
    - No bet types qualified at 60%+ with edge over baseline
    - Match date filtering - only shows next 7 days
    """)
    st.markdown('</div>', unsafe_allow_html=True)

# ============================================================
# PAGE: TEAM STATS
# ============================================================
def render_team_page():
    st.header("🏟️ Team Statistics")
    
    db_path = get_db_path()
    session = get_session(db_path)
    
    # Get all teams with stats
    teams = session.query(TeamMatchStats.team_name).distinct().all()
    team_names = sorted([t[0] for t in teams])
    session.close()
    
    if not team_names:
        st.warning("No team stats computed yet. Run:")
        st.code("python -m src.sports.football.stats.compute_stats --compute-all")
        render_disclaimer()
        return
    
    # Team selector
    selected_team = st.selectbox("Select a team", team_names, index=0 if "Arsenal" in team_names else 0)
    
    # Get latest stats for team
    session = get_session(db_path)
    latest_match = session.query(Match).filter(
        (Match.home_team == selected_team) | (Match.away_team == selected_team),
        Match.home_score.isnot(None)
    ).order_by(Match.match_date.desc()).first()
    
    if not latest_match:
        st.warning(f"No completed matches found for {selected_team}")
        session.close()
        render_disclaimer()
        return
    
    is_home = latest_match.home_team == selected_team
    opponent = latest_match.away_team if is_home else latest_match.home_team
    venue = "Home" if is_home else "Away"
    
    stats = session.query(TeamMatchStats).filter(
        TeamMatchStats.match_id == latest_match.id,
        TeamMatchStats.team_name == selected_team
    ).first()
    session.close()
    
    if not stats:
        st.warning(f"No stats computed for {selected_team}'s latest match")
        render_disclaimer()
        return
    
    # Match info
    col1, col2, col3 = st.columns(3)
    with col1:
        st.metric("Match", f"{latest_match.home_team} {latest_match.home_score}-{latest_match.away_score} {latest_match.away_team}")
    with col2:
        st.metric("Date", str(latest_match.match_date))
    with col3:
        st.metric(f"{selected_team} Venue", venue)
    
    # Stats tabs
    tab1, tab2, tab3, tab4 = st.tabs(["📊 Last 5", "📊 Last 10", "🏠 Home/Away", "📋 Data Quality"])
    
    def fmt(val, decimals=2):
        if val is None:
            return "N/A"
        return f"{val:.{decimals}f}"
    
    with tab1:
        st.subheader("Last 5 Matches")
        col1, col2, col3 = st.columns(3)
        with col1:
            st.markdown(f'<div class="stat-box"><div class="stat-value">{stats.l5_wins}W-{stats.l5_draws}D-{stats.l5_losses}L</div><div class="stat-label">Record</div></div>', unsafe_allow_html=True)
        with col2:
            st.markdown(f'<div class="stat-box"><div class="stat-value">{fmt(stats.l5_shots_on_target_for)}</div><div class="stat-label">Avg Shots on Target (For)</div></div>', unsafe_allow_html=True)
        with col3:
            st.markdown(f'<div class="stat-box"><div class="stat-value">{fmt(stats.l5_shots_on_target_against)}</div><div class="stat-label">Avg Shots on Target (Against)</div></div>', unsafe_allow_html=True)
        
        col1, col2, col3 = st.columns(3)
        with col1:
            st.markdown(f'<div class="stat-box"><div class="stat-value">{fmt(stats.l5_goals_for)}</div><div class="stat-label">Avg Goals For</div></div>', unsafe_allow_html=True)
        with col2:
            st.markdown(f'<div class="stat-box"><div class="stat-value">{fmt(stats.l5_goals_against)}</div><div class="stat-label">Avg Goals Against</div></div>', unsafe_allow_html=True)
        with col3:
            st.markdown(f'<div class="stat-box"><div class="stat-value">{stats.l5_over_25}/5</div><div class="stat-label">Over 2.5 Goals</div></div>', unsafe_allow_html=True)
        
        col1, col2 = st.columns(2)
        with col1:
            st.markdown(f'<div class="stat-box"><div class="stat-value">{stats.l5_btts}/5</div><div class="stat-label">Both Teams Score</div></div>', unsafe_allow_html=True)
        with col2:
            st.markdown(f'<div class="stat-box"><div class="stat-value">{fmt(stats.l5_corners_for)}</div><div class="stat-label">Avg Corners For</div></div>', unsafe_allow_html=True)
        
        # Chart - Last 5 matches SOT
        st.subheader("Shots on Target Trend (Last 5)")
        fig = go.Figure()
        fig.add_trace(go.Bar(x=['For', 'Against'], y=[stats.l5_shots_on_target_for or 0, stats.l5_shots_on_target_against or 0], 
                            marker_color=['#28a745', '#dc3545'], name='Last 5 Avg'))
        fig.update_layout(height=300, showlegend=False, yaxis_title="Avg Shots on Target")
        st.plotly_chart(fig, use_container_width=True)
    
    with tab2:
        st.subheader("Last 10 Matches")
        col1, col2, col3 = st.columns(3)
        with col1:
            st.markdown(f'<div class="stat-box"><div class="stat-value">{stats.l10_wins}W-{stats.l10_draws}D-{stats.l10_losses}L</div><div class="stat-label">Record</div></div>', unsafe_allow_html=True)
        with col2:
            st.markdown(f'<div class="stat-box"><div class="stat-value">{fmt(stats.l10_shots_on_target_for)}</div><div class="stat-label">Avg SOT For</div></div>', unsafe_allow_html=True)
        with col3:
            st.markdown(f'<div class="stat-box"><div class="stat-value">{fmt(stats.l10_shots_on_target_against)}</div><div class="stat-label">Avg SOT Against</div></div>', unsafe_allow_html=True)
        
        col1, col2, col3 = st.columns(3)
        with col1:
            st.markdown(f'<div class="stat-box"><div class="stat-value">{fmt(stats.l10_goals_for)}</div><div class="stat-label">Avg Goals For</div></div>', unsafe_allow_html=True)
        with col2:
            st.markdown(f'<div class="stat-box"><div class="stat-value">{fmt(stats.l10_goals_against)}</div><div class="stat-label">Avg Goals Against</div></div>', unsafe_allow_html=True)
        with col3:
            st.markdown(f'<div class="stat-box"><div class="stat-value">{stats.l10_over_25}/10</div><div class="stat-label">Over 2.5 Goals</div></div>', unsafe_allow_html=True)
        
        col1, col2 = st.columns(2)
        with col1:
            st.markdown(f'<div class="stat-box"><div class="stat-value">{stats.l10_btts}/10</div><div class="stat-label">Both Teams Score</div></div>', unsafe_allow_html=True)
        with col2:
            st.markdown(f'<div class="stat-box"><div class="stat-value">{fmt(stats.l10_corners_for)}</div><div class="stat-label">Avg Corners For</div></div>', unsafe_allow_html=True)
        
        # Chart - Last 10 vs Last 5 comparison
        fig = go.Figure()
        fig.add_trace(go.Bar(x=['SOT For', 'SOT Against', 'Goals For', 'Goals Against'], 
                            y=[stats.l5_shots_on_target_for or 0, stats.l5_shots_on_target_against or 0, 
                               stats.l5_goals_for or 0, stats.l5_goals_against or 0],
                            name='Last 5', marker_color='#007bff'))
        fig.add_trace(go.Bar(x=['SOT For', 'SOT Against', 'Goals For', 'Goals Against'], 
                            y=[stats.l10_shots_on_target_for or 0, stats.l10_shots_on_target_against or 0,
                               stats.l10_goals_for or 0, stats.l10_goals_against or 0],
                            name='Last 10', marker_color='#6c757d'))
        fig.update_layout(height=350, barmode='group', yaxis_title="Average")
        st.plotly_chart(fig, use_container_width=True)
    
    with tab3:
        st.subheader("Home vs Away Form (Last 10)")
        col1, col2 = st.columns(2)
        
        with col1:
            st.markdown("**Home Form**")
            st.markdown(f'<div class="stat-box"><div class="stat-value">{stats.home_l10_wins}W-{stats.home_l10_draws}D-{stats.home_l10_losses}L</div><div class="stat-label">Record</div></div>', unsafe_allow_html=True)
            st.markdown(f'<div class="stat-box"><div class="stat-value">{fmt(stats.home_l10_shots_on_target_for)}</div><div class="stat-label">Avg SOT For</div></div>', unsafe_allow_html=True)
            st.markdown(f'<div class="stat-box"><div class="stat-value">{fmt(stats.home_l10_shots_on_target_against)}</div><div class="stat-label">Avg SOT Against</div></div>', unsafe_allow_html=True)
            st.markdown(f'<div class="stat-box"><div class="stat-value">{fmt(stats.home_l10_goals_for)}</div><div class="stat-label">Avg Goals For</div></div>', unsafe_allow_html=True)
            st.markdown(f'<div class="stat-box"><div class="stat-value">{fmt(stats.home_l10_goals_against)}</div><div class="stat-label">Avg Goals Against</div></div>', unsafe_allow_html=True)
        
        with col2:
            st.markdown("**Away Form**")
            st.markdown(f'<div class="stat-box"><div class="stat-value">{stats.away_l10_wins}W-{stats.away_l10_draws}D-{stats.away_l10_losses}L</div><div class="stat-label">Record</div></div>', unsafe_allow_html=True)
            st.markdown(f'<div class="stat-box"><div class="stat-value">{fmt(stats.away_l10_shots_on_target_for)}</div><div class="stat-label">Avg SOT For</div></div>', unsafe_allow_html=True)
            st.markdown(f'<div class="stat-box"><div class="stat-value">{fmt(stats.away_l10_shots_on_target_against)}</div><div class="stat-label">Avg SOT Against</div></div>', unsafe_allow_html=True)
            st.markdown(f'<div class="stat-box"><div class="stat-value">{fmt(stats.away_l10_goals_for)}</div><div class="stat-label">Avg Goals For</div></div>', unsafe_allow_html=True)
            st.markdown(f'<div class="stat-box"><div class="stat-value">{fmt(stats.away_l10_goals_against)}</div><div class="stat-label">Avg Goals Against</div></div>', unsafe_allow_html=True)
        
        # Home vs Away chart
        fig = go.Figure()
        fig.add_trace(go.Bar(x=['Wins', 'Draws', 'Losses', 'SOT For', 'SOT Against', 'Goals For', 'Goals Against'],
                            y=[stats.home_l10_wins, stats.home_l10_draws, stats.home_l10_losses,
                               stats.home_l10_shots_on_target_for or 0, stats.home_l10_shots_on_target_against or 0,
                               stats.home_l10_goals_for or 0, stats.home_l10_goals_against or 0],
                            name='Home', marker_color='#28a745'))
        fig.add_trace(go.Bar(x=['Wins', 'Draws', 'Losses', 'SOT For', 'SOT Against', 'Goals For', 'Goals Against'],
                            y=[stats.away_l10_wins, stats.away_l10_draws, stats.away_l10_losses,
                               stats.away_l10_shots_on_target_for or 0, stats.away_l10_shots_on_target_against or 0,
                               stats.away_l10_goals_for or 0, stats.away_l10_goals_against or 0],
                            name='Away', marker_color='#ffc107'))
        fig.update_layout(height=400, barmode='group')
        st.plotly_chart(fig, use_container_width=True)
    
    with tab4:
        st.subheader("Data Quality")
        col1, col2, col3 = st.columns(3)
        with col1:
            st.metric("Prior Matches Available", stats.prior_matches_count)
        with col2:
            has_l5 = "✅ Yes" if stats.has_enough_data_l5 else "❌ No"
            st.metric("Enough for 5-match stats", has_l5)
        with col3:
            has_l10 = "✅ Yes" if stats.has_enough_data_l10 else "❌ No"
            st.metric("Enough for 10-match stats", has_l10)
        
        st.info(f"Stats computed using only matches before {latest_match.match_date}. No future data used.")
    
    render_disclaimer()

# ============================================================
# PAGE: ACCURACY REPORT
# ============================================================
def render_accuracy_page():
    st.header("📈 Accuracy Report")

    sport = st.selectbox("🏅 Sport", ["Football", "Basketball", "American Football"], key="acc_sport")
    if sport == "Basketball":
        backtest_data = load_basketball_backtest_results()
        if not backtest_data:
            st.warning("No basketball backtest results found. Run:")
            st.code("python src/sports/basketball/backtest/predict.py --test-start 2023-10-24")
            render_disclaimer()
            return
    elif sport == "American Football":
        backtest_data = load_nfl_backtest_results()
        if not backtest_data:
            st.warning("No American football backtest results found. Run:")
            st.code("python src/sports/american_football/backtest/predict.py --test-start 2024-08-01")
            render_disclaimer()
            return
    else:
        fb_scope = st.radio(
            "Football Competition",
            ["Domestic Leagues", "UEFA Champions League (Separate Test)"],
            horizontal=True,
            key="acc_fb_scope",
        )
        if "Champions League" in fb_scope:
            backtest_data = load_ucl_backtest_results()
            if not backtest_data:
                st.warning("No Champions League accuracy results yet. Download UCL data and run:")
                st.code("python src/sports/football/backtest/predict.py --ucl")
                render_disclaimer()
                return
            if backtest_data.get("status_message") and not backtest_data.get("qualified_types"):
                st.info(backtest_data["status_message"])
        else:
            backtest_data = load_backtest_results()
            if not backtest_data:
                st.warning("No backtest results found. Run the backtest first:")
                st.code("python src/sports/football/backtest/predict.py --test-start 2024-01-01")
                render_disclaimer()
                return
    
    results = backtest_data.get("results", {})
    baselines = backtest_data.get("baselines", {})
    
    # Summary table
    st.subheader("Backtest Results")
    
    rows = []
    for bet_type, res in results.items():
        baseline = baselines.get(bet_type, {}).get("accuracy", 0)
        edge = res["accuracy"] - baseline
        qualified = res.get("qualified", False)
        
        rows.append({
            "Bet Type": bet_type.replace("_", " ").title(),
            "Accuracy": f"{res['accuracy']:.1%}",
            "Correct/Total": f"{res['correct']}/{res['total']}",
            "Baseline": f"{baseline:.1%}",
            "Edge": f"{edge:+.1%}",
            "Min Matches": "✅" if res.get("min_matches_met") else "❌",
            "Edge ≥3%": "✅" if res.get("edge_met") else "❌",
            "Qualified": "✅ YES" if qualified else "❌ No"
        })
    
    df = pd.DataFrame(rows)
    st.dataframe(df, use_container_width=True, hide_index=True)
    
    # Visual comparison
    st.subheader("Accuracy vs Baseline")
    
    chart_data = []
    for bet_type, res in results.items():
        baseline = baselines.get(bet_type, {}).get("accuracy", 0)
        chart_data.append({"Bet Type": bet_type.replace("_", " ").title(), "Type": "Model", "Accuracy": res["accuracy"]})
        chart_data.append({"Bet Type": bet_type.replace("_", " ").title(), "Type": "Baseline", "Accuracy": baseline})
    
    if chart_data:
        chart_df = pd.DataFrame(chart_data)
        fig = px.bar(chart_df, x="Bet Type", y="Accuracy", color="Type", barmode="group",
                     color_discrete_map={"Model": "#007bff", "Baseline": "#6c757d"})
        fig.add_hline(y=0.60, line_dash="dash", line_color="red", annotation_text="60% threshold")
        fig.update_layout(height=400, yaxis_tickformat=".0%")
        st.plotly_chart(fig, use_container_width=True)
    
    # Details
    st.subheader("Details")
    test_start = backtest_data.get("test_start_date", "N/A")
    st.markdown(f"**Test Period:** Matches from {test_start} onwards")
    st.markdown(f"**Qualification Criteria:** ≥60% accuracy, ≥50 test matches, ≥3% edge over baseline")
    
    qualified = [bt for bt, res in results.items() if res.get("qualified")]
    if qualified:
        st.success(f"✅ **Qualified bet types:** {', '.join(q.replace('_', ' ').title() for q in qualified)}")
    else:
        st.error("❌ No bet types currently qualify")

    if sport == "Basketball":
        st.info(
            "Note: In Stage 2 (before bookmaker odds), **Point Spread** (`Home -3.5`) and **Total Points** "
            f"(`{backtest_data.get('total_line', 225.5)}`) were tested against a single fixed line for every game. "
            "Real bookmakers adjust lines per matchup, so wait for Stage 3 (real odds) before treating spread/total accuracy as profit proof."
        )
    elif sport == "American Football":
        st.info(
            "Note: NFL **Point Spread** and **Total Points** were tested against real closing lines from `nflverse` "
            "(Weeks 4+ only, same-season stats). As expected, simple box-score averages do not beat the market spread or total."
        )

    # Value & Profit Backtest Section
    value_bt = backtest_data.get("value_backtest")
    if value_bt:
        st.markdown("---")
        st.subheader("💰 Value & Profit Backtest (Does It Beat Bookmaker Odds?)")
        st.markdown(
            "Tested on past matches that had real CSV bookmaker odds, using **only earlier matches** to estimate our model's probabilities "
            "(1 unit flat bet per pick, value threshold = +5% above margin-free bookmaker probability):"
        )

        vb_summary = value_bt.get("summary", {})
        c1, c2, c3, c4 = st.columns(4)
        cards = [
            (c1, "Qualified Value Picks", vb_summary.get("qualified_value_picks", {})),
            (c2, "All Qualified Picks", vb_summary.get("qualified_all_picks", {})),
            (c3, "All Value Picks", vb_summary.get("all_value_picks", {})),
            (c4, "Betting on Everything", vb_summary.get("betting_on_everything", {})),
        ]
        for col, title, stats in cards:
            with col:
                bets = stats.get("bets", 0)
                wr = stats.get("win_rate", 0.0)
                prof = stats.get("profit", 0.0)
                roi = stats.get("roi", 0.0)
                st.markdown(f"**{title}**")
                st.metric("Bets / Win Rate", f"{bets} ({wr:.1%})")
                st.metric("Profit / Loss", f"{prof:+.2f} u", delta=f"{roi:+.1%} ROI")

        qv = vb_summary.get("qualified_value_picks", {})
        ev = vb_summary.get("betting_on_everything", {})
        if qv.get("bets", 0) == 0:
            st.info("No qualified value picks were triggered in this test period.")
        elif qv.get("profit", 0) > 0:
            st.success(
                f"In this backtest, **Qualified Value Picks** returned **{qv['profit']:+.2f} units** "
                f"({qv['roi']:+.1%} ROI) across {qv['bets']} bets, vs **{ev.get('profit', 0):+.2f} units** "
                f"when betting on everything. Still, treat past results cautiously and wait for forward-test proof."
            )
        else:
            st.warning(
                f"**Honest result:** Even **Qualified Value Picks** lost **{abs(qv.get('profit', 0)):.2f} units** "
                f"({qv.get('roi', 0):+.1%} ROI, {qv.get('win_rate', 0):.1%} win rate over {qv.get('bets', 0)} bets) — "
                f"compared with **{ev.get('profit', 0):+.2f} units** ({ev.get('roi', 0):+.1%} ROI) when betting on everything. "
                "Bookmaker odds are already very sharp, so this simple model does **not** beat them yet."
            )

        by_type = value_bt.get("by_type", {})
        bt_rows = []
        for bt, info in by_type.items():
            if info.get("odds_available", 0) == 0:
                bt_rows.append({
                    "Bet Type": bt.replace("_", " ").title(),
                    "Odds Coverage": "0 (no CSV odds)",
                    "All Bets": "—",
                    "All P&L (ROI)": "—",
                    "Value Bets": "—",
                    "Value P&L (ROI)": "—",
                })
            else:
                ab = info["all_bets"]
                vb = info["value_bets"]
                bt_rows.append({
                    "Bet Type": bt.replace("_", " ").title(),
                    "Odds Coverage": str(info["odds_available"]),
                    "All Bets": f"{ab['bets']} ({ab['win_rate']:.1%})",
                    "All P&L (ROI)": f"{ab['profit']:+.2f}u ({ab['roi']:+.1%})",
                    "Value Bets": f"{vb['bets']} ({vb['win_rate']:.1%})" if vb["bets"] else "0",
                    "Value P&L (ROI)": f"{vb['profit']:+.2f}u ({vb['roi']:+.1%})" if vb["bets"] else "—",
                })
        if bt_rows:
            st.markdown("**Breakdown by Bet Type:**")
            st.dataframe(pd.DataFrame(bt_rows), use_container_width=True, hide_index=True)

    render_disclaimer()


# ============================================================
# PAGE: PREDICTIONS LOG (FORWARD TEST)
# ============================================================
def render_predictions_log_page():
    st.header("📋 Predictions Log (Forward Test)")
    st.markdown(
        "Every time the app generates picks for upcoming matches, they are saved here **before the match is played**. "
        "Checking them against real final scores afterwards gives honest proof of real-world accuracy."
    )

    sport = st.selectbox("🏅 Sport", ["Football", "Basketball", "American Football"], key="log_sport")
    db_path = get_db_path()

    if sport == "American Football":
        nfl_engine = AmericanFootballBacktestEngine(db_path)
        if is_online_readonly():
            st.caption("Read-only online snapshot. Run `python src/daily_refresh.py` on your laptop to check results and refresh.")
        elif st.button("🔍 Check Pending NFL Predictions Against Results", type="primary"):
            check_res = nfl_engine.check_predictions()
            st.success(
                f"Checked pending NFL predictions: **{check_res['checked']}** newly resolved "
                f"({check_res['correct']} correct, accuracy {check_res['accuracy']:.1%})."
            )

        summary = nfl_engine.get_forward_test_summary()
        c1, c2, c3 = st.columns(3)
        with c1:
            st.metric("Resolved Predictions", summary["total_predictions"])
        with c2:
            st.metric("Running Accuracy", f"{summary['overall_accuracy']:.1%}" if summary["total_predictions"] else "N/A")
        with c3:
            st.metric("Pending Games", summary["pending"])

        if summary["by_type"]:
            st.subheader("Accuracy by Bet Type")
            type_rows = [
                {
                    "Bet Type": bt.replace("_", " ").title(),
                    "Resolved": info["total"],
                    "Correct": info["correct"],
                    "Accuracy": f"{info['accuracy']:.1%}",
                }
                for bt, info in summary["by_type"].items()
            ]
            st.dataframe(pd.DataFrame(type_rows), use_container_width=True, hide_index=True)

        logs = (
            nfl_engine.session.query(AmericanFootballPredictionLog)
            .order_by(AmericanFootballPredictionLog.prediction_date.desc(), AmericanFootballPredictionLog.id.desc())
            .limit(100)
            .all()
        )
        if logs:
            st.subheader("Logged NFL Predictions")
            rows = []
            for entry in logs:
                match = entry.match
                match_label = f"{match.home_team} vs {match.away_team}" if match else f"Game #{entry.match_id}"
                match_date_str = str(match.match_date) if match else ""
                rows.append({
                    "Logged": str(entry.prediction_date),
                    "Game Date": match_date_str,
                    "Matchup": match_label,
                    "Bet Type": entry.bet_type.replace("_", " ").title(),
                    "Pick": entry.pick,
                    "Confidence": f"{entry.confidence:.0%}" if entry.confidence is not None else "N/A",
                    "Status": entry.status.upper(),
                    "Result": entry.result or "Pending",
                })
            st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
        else:
            st.info(
                "No NFL predictions logged yet. Once upcoming NFL games are scheduled, "
                "picks generated before kickoff are saved here automatically."
            )

        nfl_engine.close()
        st.caption("CLI command: `python src/sports/american_football/backtest/predict.py --check-predictions`")
        render_disclaimer()
        return

    if sport == "Basketball":
        b_engine = BasketballBacktestEngine(db_path)
        if is_online_readonly():
            st.caption("Read-only online snapshot. Run `python src/daily_refresh.py` on your laptop to check results and refresh.")
        elif st.button("🔍 Check Pending Basketball Predictions Against Results", type="primary"):
            check_res = b_engine.check_predictions()
            st.success(
                f"Checked pending basketball predictions: **{check_res['checked']}** newly resolved "
                f"({check_res['correct']} correct, accuracy {check_res['accuracy']:.1%})."
            )

        summary = b_engine.get_forward_test_summary()
        c1, c2, c3 = st.columns(3)
        with c1:
            st.metric("Resolved Predictions", summary["total_predictions"])
        with c2:
            st.metric("Running Accuracy", f"{summary['overall_accuracy']:.1%}" if summary["total_predictions"] else "N/A")
        with c3:
            st.metric("Pending Games", summary["pending"])

        if summary["by_type"]:
            st.subheader("Accuracy by Bet Type")
            type_rows = [
                {
                    "Bet Type": bt.replace("_", " ").title(),
                    "Resolved": info["total"],
                    "Correct": info["correct"],
                    "Accuracy": f"{info['accuracy']:.1%}",
                }
                for bt, info in summary["by_type"].items()
            ]
            st.dataframe(pd.DataFrame(type_rows), use_container_width=True, hide_index=True)

        logs = (
            b_engine.session.query(BasketballPredictionLog)
            .order_by(BasketballPredictionLog.prediction_date.desc(), BasketballPredictionLog.id.desc())
            .limit(100)
            .all()
        )
        if logs:
            st.subheader("Logged Basketball Predictions")
            rows = []
            for entry in logs:
                match = entry.match
                match_label = f"{match.home_team} vs {match.away_team}" if match else f"Game #{entry.match_id}"
                match_date_str = str(match.match_date) if match else ""
                rows.append({
                    "Logged": str(entry.prediction_date),
                    "Game Date": match_date_str,
                    "Matchup": match_label,
                    "Bet Type": entry.bet_type.replace("_", " ").title(),
                    "Pick": entry.pick,
                    "Confidence": f"{entry.confidence:.0%}" if entry.confidence is not None else "N/A",
                    "Status": entry.status.upper(),
                    "Result": entry.result or "Pending",
                })
            st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
        else:
            st.info(
                "No basketball predictions logged yet. Once upcoming NBA games are downloaded, "
                "picks generated before tipoff are saved here automatically."
            )

        b_engine.close()
        st.caption("CLI command: `python src/sports/basketball/backtest/predict.py --check-predictions`")
        render_disclaimer()
        return

    engine = BacktestEngine(db_path)

    if is_online_readonly():
        st.caption("Read-only online snapshot. Run `python src/daily_refresh.py` on your laptop to check results and refresh.")
    elif st.button("🔍 Check Pending Predictions Against Results", type="primary"):
        check_res = engine.check_predictions()
        st.success(
            f"Checked pending predictions: **{check_res['checked']}** newly resolved "
            f"({check_res['correct']} correct, accuracy {check_res['accuracy']:.1%})."
        )

    summary = engine.get_forward_test_summary()

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        st.metric("Resolved Predictions", summary["total_predictions"])
    with c2:
        st.metric("Running Accuracy", f"{summary['overall_accuracy']:.1%}" if summary["total_predictions"] else "N/A")
    with c3:
        st.metric("Pending Matches", summary["pending"])
    with c4:
        if summary["resolved_with_odds"] > 0:
            st.metric("Real P&L (1u stake)", f"{summary['total_profit']:+.2f}u", delta=f"{summary['roi']:+.1%} ROI")
        else:
            st.metric("Real P&L", "N/A")

    if summary["by_type"]:
        st.subheader("Accuracy by Bet Type")
        type_rows = [
            {
                "Bet Type": bt.replace("_", " ").title(),
                "Resolved": info["total"],
                "Correct": info["correct"],
                "Accuracy": f"{info['accuracy']:.1%}",
            }
            for bt, info in summary["by_type"].items()
        ]
        st.dataframe(pd.DataFrame(type_rows), use_container_width=True, hide_index=True)

    logs = (
        engine.session.query(PredictionLog)
        .order_by(PredictionLog.prediction_date.desc(), PredictionLog.id.desc())
        .limit(100)
        .all()
    )
    if logs:
        st.subheader("Logged Predictions")
        rows = []
        for entry in logs:
            match = entry.match
            match_label = f"{match.home_team} vs {match.away_team}" if match else f"Match #{entry.match_id}"
            match_date_str = str(match.match_date) if match else ""
            rows.append({
                "Logged": str(entry.prediction_date),
                "Match Date": match_date_str,
                "Match": match_label,
                "Bet Type": entry.bet_type.replace("_", " ").title(),
                "Pick": entry.pick,
                "Odds": f"{entry.odds:.2f}" if entry.odds else "N/A",
                "Model %": f"{entry.model_prob:.1%}" if entry.model_prob is not None else f"{entry.confidence:.0%}",
                "Bookie %": f"{entry.bookmaker_prob:.1%}" if entry.bookmaker_prob is not None else "N/A",
                "Edge": f"{entry.value_edge:+.1%}" if entry.value_edge is not None else "N/A",
                "Value": "✅" if entry.is_value else "—",
                "Status": entry.status.upper(),
                "Result": entry.result or "Pending",
                "P&L": f"{entry.profit:+.2f}u" if entry.profit is not None else "—",
            })
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
    else:
        st.info(
            "No predictions logged yet. Download upcoming fixtures (`python src/download_upcoming.py`) "
            "and visit the Home - Top Picks page to start logging predictions before kickoff."
        )

    engine.close()
    st.caption("CLI command: `python src/sports/football/backtest/predict.py --check-predictions`")
    render_disclaimer()

# ============================================================
# PAGE: MATCH PREDICTOR
# ============================================================
def render_match_predictor_page():
    st.header("🎯 Match Predictor")
    
    st.markdown("""
    Choose a sport, league, and two teams to see predictions for that match.
    Only leagues with downloaded data are available.
    """)
    
    # Sport dropdown
    sport = st.selectbox("🏅 Sport", ["Football", "Basketball", "American Football"])
    
    if sport == "Football":
        render_football_match_predictor()
    elif sport == "Basketball":
        render_basketball_match_predictor()
    elif sport == "American Football":
        render_american_football_match_predictor()
    
    render_disclaimer()


def render_american_football_match_predictor():
    db_path = get_db_path()
    session = get_session(db_path)

    leagues = session.query(AmericanFootballMatch.league).distinct().all()
    league_names = sorted([l[0] for l in leagues if l[0]])

    if not league_names:
        st.warning("No American football data downloaded yet. Run `python src/download_american_football.py --import-csv`.")
        session.close()
        return

    selected_league = st.selectbox("🏆 League", league_names, key="nfl_league")

    home_q = session.query(AmericanFootballMatch.home_team).filter(AmericanFootballMatch.league == selected_league).distinct().all()
    away_q = session.query(AmericanFootballMatch.away_team).filter(AmericanFootballMatch.league == selected_league).distinct().all()
    team_names = sorted({t[0] for t in home_q} | {t[0] for t in away_q})

    if not team_names:
        st.warning(f"No teams found for {selected_league}")
        session.close()
        return

    col1, col2 = st.columns(2)
    with col1:
        home_team = st.selectbox("🏠 Home Team", team_names, key="nfl_home")
    with col2:
        available_away = [t for t in team_names if t != home_team]
        away_team = st.selectbox("✈️ Away Team", available_away, key="nfl_away")

    home_latest = (
        session.query(AmericanFootballMatch)
        .filter(
            AmericanFootballMatch.league == selected_league,
            (AmericanFootballMatch.home_team == home_team) | (AmericanFootballMatch.away_team == home_team),
            AmericanFootballMatch.home_score.isnot(None),
        )
        .order_by(AmericanFootballMatch.match_date.desc(), AmericanFootballMatch.id.desc())
        .first()
    )
    away_latest = (
        session.query(AmericanFootballMatch)
        .filter(
            AmericanFootballMatch.league == selected_league,
            (AmericanFootballMatch.home_team == away_team) | (AmericanFootballMatch.away_team == away_team),
            AmericanFootballMatch.home_score.isnot(None),
        )
        .order_by(AmericanFootballMatch.match_date.desc(), AmericanFootballMatch.id.desc())
        .first()
    )

    if not home_latest or not away_latest:
        st.warning("One or both teams don't have completed games yet.")
        session.close()
        return

    home_stats = (
        session.query(AmericanFootballTeamGameStats)
        .filter(
            AmericanFootballTeamGameStats.match_id == home_latest.id,
            AmericanFootballTeamGameStats.team_name == home_team,
        )
        .first()
    )
    away_stats = (
        session.query(AmericanFootballTeamGameStats)
        .filter(
            AmericanFootballTeamGameStats.match_id == away_latest.id,
            AmericanFootballTeamGameStats.team_name == away_team,
        )
        .first()
    )

    st.markdown("---")
    st.subheader(f"🏈 {home_team} (Home) vs {away_team} (Away) — {selected_league}")

    def _fmt(val, decimals=1):
        return "N/A" if val is None else f"{val:.{decimals}f}"

    def _render_nfl_last5(team_name: str):
        games = (
            session.query(AmericanFootballMatch)
            .filter(
                AmericanFootballMatch.league == selected_league,
                (AmericanFootballMatch.home_team == team_name) | (AmericanFootballMatch.away_team == team_name),
                AmericanFootballMatch.home_score.isnot(None),
            )
            .order_by(AmericanFootballMatch.match_date.desc(), AmericanFootballMatch.id.desc())
            .limit(5)
            .all()
        )
        rows = []
        for g in games:
            is_h = g.home_team == team_name
            opp = g.away_team if is_h else g.home_team
            pf = g.home_score if is_h else g.away_score
            pa = g.away_score if is_h else g.home_score
            wl = "W" if pf > pa else ("L" if pf < pa else "T")
            rows.append({
                "Date": str(g.match_date),
                "Season/Wk": f"{g.season} W{g.week}",
                "Venue": "Home" if is_h else "Away",
                "Opponent": opp,
                "Score": f"{pf}-{pa} ({wl})",
                "Tot Yds": g.home_total_yards if is_h else g.away_total_yards,
                "Pass Yds": g.home_passing_yards if is_h else g.away_passing_yards,
                "Rush Yds": g.home_rushing_yards if is_h else g.away_rushing_yards,
                "TO": g.home_turnovers if is_h else g.away_turnovers,
                "Sacks": g.home_sacks if is_h else g.away_sacks,
                "Pen": g.home_penalties if is_h else g.away_penalties,
            })
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

    tab1, tab2, tab3, tab4 = st.tabs(["📊 L3 / L5 / Season", "🏠 Home/Away Split", "🏈 Last 5 Games", "📋 Data Quality"])

    with tab1:
        if not home_stats or not away_stats:
            st.warning("NFL team stats not computed yet. Run `python -m src.sports.american_football.stats.compute_stats --compute-all`.")
        else:
            c1, c2 = st.columns(2)
            for col, tname, st_obj in ((c1, home_team, home_stats), (c2, away_team, away_stats)):
                with col:
                    st.markdown(f"#### {tname}")
                    if st_obj.has_enough_data_l3 != 1:
                        st.warning("Not enough data (fewer than 3 same-season prior games).")
                    else:
                        st.metric("Season So Far", f"{st_obj.season_wins}W-{st_obj.season_losses}L-{st_obj.season_ties}T")
                        st.metric("L3 PTS For / Against", f"{_fmt(st_obj.l3_pts_for)} / {_fmt(st_obj.l3_pts_against)}")
                        st.metric("L5 PTS For / Against", f"{_fmt(st_obj.l5_pts_for)} / {_fmt(st_obj.l5_pts_against)}")
                        st.metric("L5 Yards (Tot / Pass / Rush)", f"{_fmt(st_obj.l5_total_yards, 0)} / {_fmt(st_obj.l5_passing_yards, 0)} / {_fmt(st_obj.l5_rushing_yards, 0)}")
                        st.metric("L5 TO / Sacks / Pen", f"{_fmt(st_obj.l5_turnovers)} / {_fmt(st_obj.l5_sacks)} / {_fmt(st_obj.l5_penalties)}")
                        st.metric("Days of Rest", f"{st_obj.rest_days}d" if st_obj.rest_days is not None else "N/A")

    with tab2:
        if home_stats and away_stats:
            c1, c2 = st.columns(2)
            with c1:
                st.markdown(f"#### {home_team} at Home (Same Season)")
                st.metric("Home Record", f"{home_stats.home_season_wins}W-{home_stats.home_season_losses}L")
                st.metric("Home PTS For / Against", f"{_fmt(home_stats.home_season_pts_for)} / {_fmt(home_stats.home_season_pts_against)}")
                if home_stats.prev_season_wins is not None:
                    st.caption(f"Previous season (separate): {home_stats.prev_season_wins}W-{home_stats.prev_season_losses}L")
            with c2:
                st.markdown(f"#### {away_team} Away (Same Season)")
                st.metric("Away Record", f"{away_stats.away_season_wins}W-{away_stats.away_season_losses}L")
                st.metric("Away PTS For / Against", f"{_fmt(away_stats.away_season_pts_for)} / {_fmt(away_stats.away_season_pts_against)}")
                if away_stats.prev_season_wins is not None:
                    st.caption(f"Previous season (separate): {away_stats.prev_season_wins}W-{away_stats.prev_season_losses}L")

    with tab3:
        st.markdown(f"#### {home_team} — Last 5 Completed Games")
        _render_nfl_last5(home_team)
        st.markdown(f"#### {away_team} — Last 5 Completed Games")
        _render_nfl_last5(away_team)

    with tab4:
        if home_stats and away_stats:
            c1, c2 = st.columns(2)
            with c1:
                st.metric(f"{home_team} Same-Season Games", home_stats.prior_season_games_count)
                st.metric("L3 / L5 Data", f"{'✅' if home_stats.has_enough_data_l3 else '❌'} / {'✅' if home_stats.has_enough_data_l5 else '❌'}")
            with c2:
                st.metric(f"{away_team} Same-Season Games", away_stats.prior_season_games_count)
                st.metric("L3 / L5 Data", f"{'✅' if away_stats.has_enough_data_l3 else '❌'} / {'✅' if away_stats.has_enough_data_l5 else '❌'}")
            st.info("Stats use only earlier games in the same season (never carried across seasons silently).")

    session.close()

    # Predictions section
    st.markdown("---")
    st.subheader("🔮 NFL Predictions for This Matchup")
    if not home_stats or not away_stats or home_stats.has_enough_data_l3 != 1 or away_stats.has_enough_data_l3 != 1:
        st.warning("Not enough data (both teams need at least 3 earlier games in the same season).")
        return

    backtest_data = load_nfl_backtest_results()
    results = backtest_data.get("results", {}) if backtest_data else {}
    baselines = backtest_data.get("baselines", {}) if backtest_data else {}

    nfl_engine = AmericanFootballBacktestEngine(db_path)
    preds = nfl_engine.predictor.make_all_predictions(
        home_stats,
        away_stats,
        spread_line=DEFAULT_NFL_SPREAD_LINE,
        total_line=DEFAULT_NFL_TOTAL_LINE,
    )
    nfl_engine.close()

    for pred in preds:
        bt = pred["type"]
        res = results.get(bt, {})
        baseline = baselines.get(bt, {}).get("accuracy", 0)
        edge = res.get("edge_over_baseline", 0)
        qualified = res.get("qualified", False)

        col1, col2, col3 = st.columns([3, 1, 1])
        with col1:
            st.markdown(f"**{bt.replace('_', ' ').title()}**: {pred['pick']}")
        with col2:
            st.metric("Confidence", f"{pred['confidence']:.0%}")
        with col3:
            if qualified:
                st.markdown('<span class="qualified-badge">QUALIFIED ✅</span>', unsafe_allow_html=True)
            else:
                st.markdown('<span class="not-qualified-badge">NOT RELIABLE YET ⚠️</span>', unsafe_allow_html=True)

        st.markdown(
            f"Tested accuracy: {res.get('accuracy', 0):.1%} ({res.get('total', 0)} games) | "
            f"Baseline: {baseline:.1%} | Edge: {edge:+.1%}"
        )
        st.markdown("**Reasons:**")
        for r in pred["reasons"]:
            st.markdown(f"• {r}")
        st.markdown("")


def render_basketball_match_predictor():
    db_path = get_db_path()
    session = get_session(db_path)

    leagues = session.query(BasketballMatch.league).distinct().all()
    league_names = sorted([l[0] for l in leagues if l[0]])

    if not league_names:
        st.warning("No basketball data downloaded yet. Run `python src/download_basketball.py --import-csv`.")
        session.close()
        return

    selected_league = st.selectbox("🏆 League", league_names, key="bball_league")

    home_q = session.query(BasketballMatch.home_team).filter(BasketballMatch.league == selected_league).distinct().all()
    away_q = session.query(BasketballMatch.away_team).filter(BasketballMatch.league == selected_league).distinct().all()
    team_names = sorted({t[0] for t in home_q} | {t[0] for t in away_q})

    if not team_names:
        st.warning(f"No teams found for {selected_league}")
        session.close()
        return

    col1, col2 = st.columns(2)
    with col1:
        home_team = st.selectbox("🏠 Home Team", team_names, key="bball_home")
    with col2:
        available_away = [t for t in team_names if t != home_team]
        away_team = st.selectbox("✈️ Away Team", available_away, key="bball_away")

    home_latest = (
        session.query(BasketballMatch)
        .filter(
            BasketballMatch.league == selected_league,
            (BasketballMatch.home_team == home_team) | (BasketballMatch.away_team == home_team),
            BasketballMatch.home_score.isnot(None),
        )
        .order_by(BasketballMatch.match_date.desc(), BasketballMatch.id.desc())
        .first()
    )
    away_latest = (
        session.query(BasketballMatch)
        .filter(
            BasketballMatch.league == selected_league,
            (BasketballMatch.home_team == away_team) | (BasketballMatch.away_team == away_team),
            BasketballMatch.home_score.isnot(None),
        )
        .order_by(BasketballMatch.match_date.desc(), BasketballMatch.id.desc())
        .first()
    )

    if not home_latest or not away_latest:
        st.warning("One or both teams don't have completed games yet.")
        session.close()
        return

    home_stats = (
        session.query(BasketballTeamGameStats)
        .filter(BasketballTeamGameStats.match_id == home_latest.id, BasketballTeamGameStats.team_name == home_team)
        .first()
    )
    away_stats = (
        session.query(BasketballTeamGameStats)
        .filter(BasketballTeamGameStats.match_id == away_latest.id, BasketballTeamGameStats.team_name == away_team)
        .first()
    )

    st.markdown("---")
    st.subheader(f"🏀 {home_team} (Home) vs {away_team} (Away) — {selected_league}")

    def _fmt(val, decimals=1, pct=False):
        if val is None:
            return "N/A"
        return f"{val:.1%}" if pct else f"{val:.{decimals}f}"

    def _render_last5_df(team_name: str):
        games = (
            session.query(BasketballMatch)
            .filter(
                BasketballMatch.league == selected_league,
                (BasketballMatch.home_team == team_name) | (BasketballMatch.away_team == team_name),
                BasketballMatch.home_score.isnot(None),
            )
            .order_by(BasketballMatch.match_date.desc(), BasketballMatch.id.desc())
            .limit(5)
            .all()
        )
        rows = []
        for g in games:
            is_h = g.home_team == team_name
            opp = g.away_team if is_h else g.home_team
            pts_for = g.home_score if is_h else g.away_score
            pts_ag = g.away_score if is_h else g.home_score
            wl = "W" if pts_for > pts_ag else "L"
            q_str = (
                f"{g.home_q1}-{g.home_q2}-{g.home_q3}-{g.home_q4}"
                if is_h and g.home_q1 is not None
                else (f"{g.away_q1}-{g.away_q2}-{g.away_q3}-{g.away_q4}" if not is_h and g.away_q1 is not None else "N/A")
            )
            fg = g.home_fg_pct if is_h else g.away_fg_pct
            reb = g.home_rebounds if is_h else g.away_rebounds
            ast = g.home_assists if is_h else g.away_assists
            tov = g.home_turnovers if is_h else g.away_turnovers
            rows.append({
                "Date": str(g.match_date),
                "Season": g.season,
                "Venue": "Home" if is_h else "Away",
                "Opponent": opp,
                "Score": f"{pts_for}-{pts_ag} ({wl})",
                "Quarters": q_str,
                "FG%": f"{fg:.1%}" if fg is not None else "N/A",
                "REB": reb if reb is not None else "N/A",
                "AST": ast if ast is not None else "N/A",
                "TOV": tov if tov is not None else "N/A",
            })
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

    tab1, tab2, tab3, tab4 = st.tabs(["📊 Form & Box Scores", "🏠 Home/Away Split", "🏀 Last 5 Games", "📋 Data Quality"])

    with tab1:
        if not home_stats or not away_stats:
            st.warning("Basketball team stats not computed yet. Run `python -m src.sports.basketball.stats.compute_stats --compute-all`.")
        else:
            c1, c2 = st.columns(2)
            for col, tname, st_obj in ((c1, home_team, home_stats), (c2, away_team, away_stats)):
                with col:
                    st.markdown(f"#### {tname}")
                    if st_obj.has_enough_data_l5 != 1:
                        st.warning("Not enough data (fewer than 5 prior games).")
                    else:
                        st.metric("Last 5 Record", f"{st_obj.l5_wins}W-{st_obj.l5_losses}L")
                        st.metric("L5 Avg PTS For / Against", f"{_fmt(st_obj.l5_pts_for)} / {_fmt(st_obj.l5_pts_against)}")
                        st.metric("L10 Record", f"{st_obj.l10_wins}W-{st_obj.l10_losses}L")
                        st.metric("L5 FG% / 3P%", f"{_fmt(st_obj.l5_fg_pct, pct=True)} / {_fmt(st_obj.l5_3p_pct, pct=True)}")
                        st.metric("L5 REB / AST / TOV", f"{_fmt(st_obj.l5_rebounds)} / {_fmt(st_obj.l5_assists)} / {_fmt(st_obj.l5_turnovers)}")
                        st.metric("Days of Rest (before latest game)", f"{st_obj.rest_days}d" if st_obj.rest_days is not None else "N/A")

    with tab2:
        if home_stats and away_stats:
            c1, c2 = st.columns(2)
            with c1:
                st.markdown(f"#### {home_team} at Home (L10)")
                st.metric("Home Record", f"{home_stats.home_l10_wins}W-{home_stats.home_l10_losses}L")
                st.metric("Home PTS For / Against", f"{_fmt(home_stats.home_l10_pts_for)} / {_fmt(home_stats.home_l10_pts_against)}")
            with c2:
                st.markdown(f"#### {away_team} Away (L10)")
                st.metric("Away Record", f"{away_stats.away_l10_wins}W-{away_stats.away_l10_losses}L")
                st.metric("Away PTS For / Against", f"{_fmt(away_stats.away_l10_pts_for)} / {_fmt(away_stats.away_l10_pts_against)}")

    with tab3:
        st.markdown(f"#### {home_team} — Last 5 Completed Games")
        _render_last5_df(home_team)
        st.markdown(f"#### {away_team} — Last 5 Completed Games")
        _render_last5_df(away_team)

    with tab4:
        if home_stats and away_stats:
            c1, c2 = st.columns(2)
            with c1:
                st.metric(f"{home_team} Prior Games", home_stats.prior_matches_count)
                st.metric("L5 / L10 Data", f"{'✅' if home_stats.has_enough_data_l5 else '❌'} / {'✅' if home_stats.has_enough_data_l10 else '❌'}")
            with c2:
                st.metric(f"{away_team} Prior Games", away_stats.prior_matches_count)
                st.metric("L5 / L10 Data", f"{'✅' if away_stats.has_enough_data_l5 else '❌'} / {'✅' if away_stats.has_enough_data_l10 else '❌'}")

    session.close()

    # Predictions section
    st.markdown("---")
    st.subheader("🔮 Basketball Predictions for This Matchup")
    if not home_stats or not away_stats or home_stats.has_enough_data_l5 != 1 or away_stats.has_enough_data_l5 != 1:
        st.warning("Not enough data (both teams need at least 5 prior games).")
        return

    backtest_data = load_basketball_backtest_results()
    results = backtest_data.get("results", {}) if backtest_data else {}
    baselines = backtest_data.get("baselines", {}) if backtest_data else {}
    spread_line = backtest_data.get("spread_line", DEFAULT_SPREAD_LINE) if backtest_data else DEFAULT_SPREAD_LINE
    total_line = backtest_data.get("total_line", DEFAULT_TOTAL_LINE) if backtest_data else DEFAULT_TOTAL_LINE

    b_engine = BasketballBacktestEngine(db_path)
    preds = b_engine.predictor.make_all_predictions(
        home_stats, away_stats, spread_line=spread_line, total_line=total_line
    )
    b_engine.close()

    for pred in preds:
        bt = pred["type"]
        res = results.get(bt, {})
        baseline = baselines.get(bt, {}).get("accuracy", 0)
        edge = res.get("edge_over_baseline", 0)
        qualified = res.get("qualified", False)

        col1, col2, col3 = st.columns([3, 1, 1])
        with col1:
            st.markdown(f"**{bt.replace('_', ' ').title()}**: {pred['pick']}")
        with col2:
            st.metric("Confidence", f"{pred['confidence']:.0%}")
        with col3:
            if qualified:
                st.markdown('<span class="qualified-badge">QUALIFIED ✅</span>', unsafe_allow_html=True)
            else:
                st.markdown('<span class="not-qualified-badge">NOT RELIABLE YET ⚠️</span>', unsafe_allow_html=True)

        st.markdown(
            f"Tested accuracy: {res.get('accuracy', 0):.1%} ({res.get('total', 0)} games) | "
            f"Baseline: {baseline:.1%} | Edge: {edge:+.1%}"
        )
        st.markdown("**Reasons:**")
        for r in pred["reasons"]:
            st.markdown(f"• {r}")
        st.markdown("")

def render_football_match_predictor():
    db_path = get_db_path()
    session = get_session(db_path)
    
    # Get leagues with data
    leagues = session.query(Match.league).distinct().all()
    league_names = sorted([l[0] for l in leagues])
    
    if not league_names:
        st.warning("No football data downloaded yet. Use the Refresh Data page to download a league.")
        session.close()
        return
    
    # League dropdown
    selected_league = st.selectbox("🏆 League", league_names)
    
    # Get teams in this league
    teams = session.query(Match.home_team).filter(Match.league == selected_league).distinct().all()
    away_teams_query = session.query(Match.away_team).filter(Match.league == selected_league).distinct().all()
    all_teams = set([t[0] for t in teams] + [t[0] for t in away_teams_query])
    team_names = sorted(all_teams)
    
    if not team_names:
        st.warning(f"No teams found for {selected_league}")
        session.close()
        return
    
    col1, col2 = st.columns(2)
    with col1:
        home_team = st.selectbox("🏠 Home Team", team_names)
    with col2:
        available_away = [t for t in team_names if t != home_team]
        away_team = st.selectbox("✈️ Away Team", available_away)
    
    session.close()
    
    if home_team == away_team:
        st.warning("Please select different teams for home and away.")
        return
    
    # Get latest stats for both teams
    render_match_prediction(home_team, away_team, selected_league)

def render_match_prediction(home_team, away_team, league):
    st.markdown("---")
    st.subheader(f"📊 {home_team} (Home) vs {away_team} (Away) — {league}")
    
    db_path = get_db_path()
    session = get_session(db_path)

    upcoming_match = session.query(Match).filter(
        Match.home_team == home_team,
        Match.away_team == away_team,
        Match.home_score.is_(None),
    ).order_by(Match.match_date.asc()).first()

    # Compute up-to-date stats across all competitions (domestic + European) before match date
    ref_date = upcoming_match.match_date if upcoming_match and upcoming_match.match_date else date.today() + timedelta(days=1)
    probe_match = upcoming_match or Match(
        league=league,
        season=str(date.today().year),
        match_date=ref_date,
        home_team=home_team,
        away_team=away_team,
    )
    calc = TeamStatsCalculator(db_path)
    home_stats, away_stats = calc.compute_team_stats_for_match(probe_match)
    calc.close()

    # Get head-to-head
    h2h = session.query(Match).filter(
        ((Match.home_team == home_team) & (Match.away_team == away_team)) |
        ((Match.home_team == away_team) & (Match.away_team == home_team)),
        Match.home_score.isnot(None)
    ).order_by(Match.match_date.desc()).limit(5).all()

    session.close()

    if not home_stats or not away_stats:
        st.warning("One or both teams don't have computed stats yet ('not enough data').")
        return

    if home_stats.has_enough_data_l5 != 1 or away_stats.has_enough_data_l5 != 1:
        st.warning(
            f"Not enough data yet ({home_team}: {home_stats.prior_matches_count} prior matches, "
            f"{away_team}: {away_stats.prior_matches_count} prior matches; need at least 5 across all competitions)."
        )
        return
    
    # Display team comparison
    st.markdown("### Team Comparison")
    
    tab1, tab2, tab3, tab4 = st.tabs(["📊 Form & Stats", "🏠 Home/Away", "🤝 Head-to-Head", "📋 Data Quality"])
    
    def fmt(val, decimals=2):
        if val is None:
            return "N/A"
        return f"{val:.{decimals}f}"
    
    with tab1:
        col1, col2 = st.columns(2)
        
        with col1:
            st.markdown(f"#### {home_team} (Home)")
            st.metric("Last 5 Record", f"{home_stats.l5_wins}W-{home_stats.l5_draws}D-{home_stats.l5_losses}L")
            st.metric("Avg SOT For", fmt(home_stats.l5_shots_on_target_for))
            st.metric("Avg SOT Against", fmt(home_stats.l5_shots_on_target_against))
            st.metric("Avg Goals For", fmt(home_stats.l5_goals_for))
            st.metric("Avg Goals Against", fmt(home_stats.l5_goals_against))
            st.metric("Over 2.5 Rate", f"{home_stats.l5_over_25}/5")
            st.metric("BTTS Rate", f"{home_stats.l5_btts}/5")
        
        with col2:
            st.markdown(f"#### {away_team} (Away)")
            st.metric("Last 5 Record", f"{away_stats.l5_wins}W-{away_stats.l5_draws}D-{away_stats.l5_losses}L")
            st.metric("Avg SOT For", fmt(away_stats.l5_shots_on_target_for))
            st.metric("Avg SOT Against", fmt(away_stats.l5_shots_on_target_against))
            st.metric("Avg Goals For", fmt(away_stats.l5_goals_for))
            st.metric("Avg Goals Against", fmt(away_stats.l5_goals_against))
            st.metric("Over 2.5 Rate", f"{away_stats.l5_over_25}/5")
            st.metric("BTTS Rate", f"{away_stats.l5_btts}/5")
        
        # Last 10 comparison
        st.markdown("**Last 10 Matches**")
        col1, col2 = st.columns(2)
        with col1:
            st.metric(f"{home_team} Record", f"{home_stats.l10_wins}W-{home_stats.l10_draws}D-{home_stats.l10_losses}L")
            st.metric("SOT For", fmt(home_stats.l10_shots_on_target_for))
            st.metric("Goals For", fmt(home_stats.l10_goals_for))
        with col2:
            st.metric(f"{away_team} Record", f"{away_stats.l10_wins}W-{away_stats.l10_draws}D-{away_stats.l10_losses}L")
            st.metric("SOT For", fmt(away_stats.l10_shots_on_target_for))
            st.metric("Goals For", fmt(away_stats.l10_goals_for))
    
    with tab2:
        st.markdown(f"#### {home_team} Home Form (Last 10)")
        col1, col2 = st.columns(2)
        with col1:
            st.metric("Record", f"{home_stats.home_l10_wins}W-{home_stats.home_l10_draws}D-{home_stats.home_l10_losses}L")
            st.metric("Avg SOT For", fmt(home_stats.home_l10_shots_on_target_for))
            st.metric("Avg Goals For", fmt(home_stats.home_l10_goals_for))
        with col2:
            st.metric("SOT Against", fmt(home_stats.home_l10_shots_on_target_against))
            st.metric("Goals Against", fmt(home_stats.home_l10_goals_against))
        
        st.markdown(f"#### {away_team} Away Form (Last 10)")
        col1, col2 = st.columns(2)
        with col1:
            st.metric("Record", f"{away_stats.away_l10_wins}W-{away_stats.away_l10_draws}D-{away_stats.away_l10_losses}L")
            st.metric("Avg SOT For", fmt(away_stats.away_l10_shots_on_target_for))
            st.metric("Avg Goals For", fmt(away_stats.away_l10_goals_for))
        with col2:
            st.metric("SOT Against", fmt(away_stats.away_l10_shots_on_target_against))
            st.metric("Goals Against", fmt(away_stats.away_l10_goals_against))
    
    with tab3:
        st.markdown("#### Last 5 Head-to-Head")
        if h2h:
            for match in h2h:
                h2h_home = match.home_team
                h2h_away = match.away_team
                h2h_score = f"{match.home_score}-{match.away_score}"
                winner = h2h_home if match.result == "H" else h2h_away if match.result == "A" else "Draw"
                st.markdown(f"• {match.match_date}: {h2h_home} **{h2h_score}** {h2h_away} — Winner: {winner}")
        else:
            st.info("No head-to-head matches found in database.")
    
    with tab4:
        st.markdown("#### Data Quality")
        col1, col2 = st.columns(2)
        with col1:
            st.metric(f"{home_team} Prior Matches", home_stats.prior_matches_count)
            home_l5 = "✅" if home_stats.has_enough_data_l5 else "❌"
            home_l10 = "✅" if home_stats.has_enough_data_l10 else "❌"
            st.metric("L5/L10 Data", f"{home_l5} / {home_l10}")
            if getattr(home_stats, "days_rest", None) is not None:
                st.metric("Days Rest", home_stats.days_rest)
        with col2:
            st.metric(f"{away_team} Prior Matches", away_stats.prior_matches_count)
            away_l5 = "✅" if away_stats.has_enough_data_l5 else "❌"
            away_l10 = "✅" if away_stats.has_enough_data_l10 else "❌"
            st.metric("L5/L10 Data", f"{away_l5} / {away_l10}")
            if getattr(away_stats, "days_rest", None) is not None:
                st.metric("Days Rest", away_stats.days_rest)
    
    # Predictions
    st.markdown("---")
    st.subheader("🔮 Predictions for This Match")
    
    # Load separate UCL backtest when league is Champions League
    is_ucl = (league == "Champions League")
    backtest_data = load_ucl_backtest_results() if is_ucl else load_backtest_results()
    results = backtest_data.get("results", {}) if backtest_data else {}
    baselines = backtest_data.get("baselines", {}) if backtest_data else {}
    calibration = backtest_data.get("calibration", {}) if backtest_data else {}
    if is_ucl and not (backtest_data and backtest_data.get("qualified_types")):
        st.info(
            "Champions League is tested separately from domestic leagues and does not have enough qualifying data yet — "
            "picks below are marked 'Not reliable yet'."
        )

    # Check if there is an upcoming match in DB between these teams (for live odds & leg context)
    check_sess = get_session(db_path)
    upcoming_match = check_sess.query(Match).filter(
        Match.home_team == home_team,
        Match.away_team == away_team,
        Match.home_score.is_(None),
    ).order_by(Match.match_date.asc()).first()

    # Create prediction engine
    engine = BacktestEngine(db_path)
    ctx = engine.predictor.get_match_context(upcoming_match or probe_match, home_stats, away_stats)

    predictions = engine.predictor.make_all_predictions(home_stats, away_stats, match_context=ctx)

    for pred in predictions:
        bet_type = pred["type"]
        res = results.get(bet_type, {})
        baseline = baselines.get(bet_type, {}).get("accuracy", 0)
        model_prob = get_calibrated_prob(bet_type, pred["confidence"], calibration)
        edge = pred["confidence"] - baseline if baseline else 0
        qualified = res.get("qualified", False)

        odds, bm_prob = get_pick_odds_and_bookmaker_prob(upcoming_match, bet_type, pred["pick"])
        val_edge = value_edge(model_prob, bm_prob) if bm_prob is not None else None
        is_val = is_value_pick(model_prob, bm_prob, VALUE_THRESHOLD)

        with st.container():
            col1, col2, col3 = st.columns([3, 1, 1])

            with col1:
                st.markdown(f"**{bet_type.replace('_', ' ').title()}**: {pred['pick']}")

            with col2:
                st.metric("Model Chance", f"{model_prob:.1%}")

            with col3:
                if qualified and is_val:
                    st.markdown('<span class="qualified-badge">QUALIFIED + VALUE 💎</span>', unsafe_allow_html=True)
                elif qualified:
                    st.markdown('<span class="qualified-badge">QUALIFIED ✅</span>', unsafe_allow_html=True)
                else:
                    st.markdown('<span class="not-qualified-badge">NOT RELIABLE YET ⚠️</span>', unsafe_allow_html=True)

            details = f"Tested accuracy: {res.get('accuracy', 0):.1%} ({res.get('total', 0)} matches) | Baseline: {baseline:.1%} | Edge vs baseline: {edge:+.1%}"
            if odds is not None and bm_prob is not None:
                details += f" | Odds: {odds:.2f} | Bookmaker Chance: {bm_prob:.1%} | Value Edge: {val_edge:+.1%}"
            st.markdown(details)
            st.markdown("**Reasons:**")
            for reason in pred["reasons"]:
                st.markdown(f"• {reason}")

            st.markdown("")

    check_sess.close()
    engine.close()

# ============================================================
# PAGE: REFRESH DATA
# ============================================================
def render_refresh_page():
    st.header("🔄 Refresh Data")
    if is_online_readonly():
        st.info("Data updates are disabled in online mode. Run `python src/daily_refresh.py` on your laptop to update data and push a fresh snapshot.")
        render_disclaimer()
        return
    
    st.markdown("""
    Update data from your laptop (respecting the 90 requests/day API limit), build a fresh snapshot,
    and push to GitHub so the online app updates automatically.
    """)
    st.code("python src/daily_refresh.py")
    
    # Show current usage
    usage_file = os.path.join(project_root, 'data', 'api_usage.json')
    if os.path.exists(usage_file):
        with open(usage_file) as f:
            usage = json.load(f)
        today = date.today().isoformat()
        used = usage.get("daily_usage", {}).get(today, 0)
        remaining = max(0, 90 - used)
        
        col1, col2, col3 = st.columns(3)
        with col1:
            st.metric("Used Today", f"{used}/90")
        with col2:
            st.metric("Remaining", remaining)
        with col3:
            status = "🟢 Available" if remaining > 10 else "🟡 Low" if remaining > 0 else "🔴 Exhausted"
            st.metric("Status", status)
    
    st.markdown("---")
    
    # Check for upcoming matches that need stats
    db_path = get_db_path()
    session = get_session(db_path)
    today = date.today()
    upcoming = session.query(Match).filter(
        Match.match_date >= today,
        Match.match_date <= today + timedelta(days=14),
        Match.home_score.is_(None)
    ).count()
    session.close()
    
    if upcoming > 0:
        st.info(f"📅 {upcoming} upcoming matches in the next 14 days need stats after they're played.")
    
    st.markdown("### Actions")
    
    col1, col2 = st.columns(2)
    
    with col1:
        if st.button("📥 Download Upcoming Fixtures & Odds", type="primary", use_container_width=True):
            st.info("Run this command in your terminal:")
            st.code("python src/download_upcoming.py")
            st.markdown("Fetches upcoming matches + bookmaker odds using minimal API requests (max 90/day).")
    
    with col2:
        if st.button("🔍 Check Logged Predictions", use_container_width=True):
            st.info("Run this command in your terminal:")
            st.code("python src/sports/football/backtest/predict.py --check-predictions")
            st.markdown("Checks pending predictions against final results and updates your forward-test accuracy.")
    
    st.markdown("---")
    
    st.markdown("### Add New League")
    st.markdown("""
    To add a new league, you need to:
    1. Find the league ID in API-Football
    2. Run a custom download script (coming soon)
    3. Each league costs ~380 requests for a full season
    """)
    
    st.markdown("---")
    
    st.markdown("### What Happens")
    st.markdown("""
    1. **Download** fetches finished matches (1 API call per match for stats)
    2. **Stats computation** calculates rolling averages for all teams
    3. **Backtest** re-runs accuracy tests on updated data
    4. **Picks** update automatically on the Home page
    """)
    
    st.warning("⚠️ API-Football free tier: 100 requests/day. This app uses max 90/day to keep a buffer. "
               "If the limit is reached, it stops politely and resumes tomorrow.")
    
    render_disclaimer()

# ============================================================
# MAIN
# ============================================================
def main():
    # Initialize database
    db_path = get_db_path()
    init_db(db_path)
    
    render_header()
    page = render_sidebar()
    
    if page == "🏠 Home - Top Picks":
        render_home_page()
    elif page == "📊 Results":
        render_results_page()
    elif page == "🏟️ Team Stats":
        render_team_page()
    elif page == "📈 Accuracy Report":
        render_accuracy_page()
    elif page == "📋 Predictions Log":
        render_predictions_log_page()
    elif page == "🎯 Match Predictor":
        render_match_predictor_page()
    elif page == "🔄 Refresh Data":
        render_refresh_page()

if __name__ == "__main__":
    main()
import streamlit as st
import os
import sys
import json
from datetime import date, timedelta
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

# Add project root to path
project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, project_root)

from src.db.models import Match, TeamMatchStats, get_session, init_db
from sports.football.backtest.predict import BacktestEngine
from sports.football.picks.top_picks import find_top_picks, load_backtest_results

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
</style>
""", unsafe_allow_html=True)

DISCLAIMER = """
⚠️ **Disclaimer**: Picks are based on historical backtesting patterns, not guarantees. 
Past performance does not predict future results. Only bet what you can afford to lose.
This is a research tool, not financial advice.
"""

def get_db_path():
    return os.path.join(project_root, 'data', 'matches.db')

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
    st.markdown('<div class="main-header"><h1>⚽ Sports Predictor</h1><p>Data-driven football predictions with verified accuracy</p></div>', unsafe_allow_html=True)

def render_sidebar():
    with st.sidebar:
        st.header("📊 Navigation")
        page = st.radio("Go to", ["🏠 Home - Top Picks", "🏟️ Team Stats", "📈 Accuracy Report", "🔄 Refresh Data"])
        
        st.markdown("---")
        st.subheader("ℹ️ About")
        st.markdown("""
        This app uses historical match data to:
        - Compute team stats (form, shots, goals)
        - Backtest prediction accuracy
        - Show only picks that beat the baseline
        """)
        
        st.markdown("---")
        st.caption("Data source: API-Football")
        st.caption(f"Last updated: {date.today()}")
    
    return page

# ============================================================
# PAGE: HOME - TOP PICKS
# ============================================================
def render_home_page():
    st.header("🏠 Top 5 Qualified Picks")
    
    backtest_data = load_backtest_results()
    if not backtest_data:
        st.warning("No backtest results found. Run the backtest first:")
        st.code("python src/sports/football/backtest/predict.py --test-start 2024-12-01")
        render_disclaimer()
        return
    
    # Get qualified bet types
    results = backtest_data.get("results", {})
    qualified_types = {k for k, v in results.items() if v.get("qualified", False)}
    
    if not qualified_types:
        st.info("No bet types currently qualify at 60%+ accuracy with edge over baseline.")
        st.markdown("Run the backtest to update qualifications.")
        render_disclaimer()
        return
    
    # Get picks
    db_path = get_db_path()
    picks = find_top_picks(db_path, days_ahead=7)
    
    if not picks:
        st.info("No upcoming matches with enough data for qualified bet types.")
        st.markdown("Try again closer to match days.")
        render_disclaimer()
        return
    
    # Display picks
    for i, pick in enumerate(picks, 1):
        with st.container():
            st.markdown(f'<div class="pick-card">', unsafe_allow_html=True)
            
            col1, col2 = st.columns([3, 1])
            with col1:
                st.markdown(f'<div class="pick-header">{i}. {pick["date"]} — {pick["match"]}</div>', unsafe_allow_html=True)
                st.markdown(f'<div class="pick-meta"><strong>Pick:</strong> {pick["pick"]} ({pick["type"].replace("_", " ").title()})</div>', unsafe_allow_html=True)
            with col2:
                st.metric("Confidence", f"{pick['confidence']:.0%}")
            
            st.markdown(f'<div class="pick-meta"><strong>Tested Accuracy:</strong> {pick["tested_accuracy"]:.1%} ({pick["sample_size"]} matches)</div>', unsafe_allow_html=True)
            
            st.markdown("**Why this pick:**")
            st.markdown('<div class="reason-list">', unsafe_allow_html=True)
            for reason in pick["reasons"]:
                st.markdown(f"• {reason}")
            st.markdown('</div>', unsafe_allow_html=True)
            
            st.markdown('</div>', unsafe_allow_html=True)
    
    render_disclaimer()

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
        # We'd need individual match data for this - showing average for now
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
    
    backtest_data = load_backtest_results()
    if not backtest_data:
        st.warning("No backtest results found. Run the backtest first:")
        st.code("python src/sports/football/backtest/predict.py --test-start 2024-12-01")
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
    
    render_disclaimer()

# ============================================================
# PAGE: REFRESH DATA
# ============================================================
def render_refresh_page():
    st.header("🔄 Refresh Data")
    
    st.markdown("""
    Download new matches from API-Football. The app respects the daily API limit (90 requests/day, 
    keeping 10 spare) and will resume automatically from where it stopped.
    """)
    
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
        if st.button("📥 Download New Matches", type="primary", use_container_width=True):
            with st.spinner("Downloading... Check terminal for progress."):
                st.info("Run this command in your terminal:")
                st.code("python src/download_data.py")
                st.markdown("The script will show progress and respect the daily API limit.")
    
    with col2:
        if st.button("📊 Recompute Team Stats", use_container_width=True):
            st.info("Run this command in your terminal:")
            st.code("python -m src.sports.football.stats.compute_stats --compute-all")
    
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
    elif page == "🏟️ Team Stats":
        render_team_page()
    elif page == "📈 Accuracy Report":
        render_accuracy_page()
    elif page == "🔄 Refresh Data":
        render_refresh_page()

if __name__ == "__main__":
    main()
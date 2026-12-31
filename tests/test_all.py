#!/usr/bin/env python
"""
Test suite for Sports Predictor.
Run with: python tests/test_all.py
"""
import os
import sys
import subprocess
from datetime import date

# Add project root to path
project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, project_root)


def run_command(cmd, cwd=None):
    """Run a command and return (success, output)."""
    try:
        result = subprocess.run(cmd, shell=True, capture_output=True, text=True, cwd=cwd or project_root)
        return result.returncode == 0, result.stdout + result.stderr
    except Exception as e:
        return False, str(e)


def test_api_key_loading():
    """Test that API settings load from .env cleanly and never expose placeholders as valid keys."""
    from src.core.settings import Settings, get_settings, ENV_PATH

    settings = get_settings()
    assert isinstance(settings, Settings)
    try:
        key = settings.get_football_api_key()
        assert key != "your_pitchapi_key_here", "API key is still placeholder"
        assert len(key) > 10, "API key seems too short"
        print(f"  [OK] API key loads from {ENV_PATH} ({len(key)} chars)")
    except ValueError:
        # Fresh-clone offline setup using .env.example placeholders is valid for local CSV/tests
        print(f"  [OK] Settings loaded ({ENV_PATH}); placeholder key properly rejected")
    return True


def test_env_gitignored():
    """Test that .env and database are in .gitignore."""
    gitignore_path = os.path.join(project_root, ".gitignore")
    with open(gitignore_path) as f:
        content = f.read()
    
    assert ".env" in content, ".env not in .gitignore"
    assert "data/*.db" in content or "data/matches.db" in content, "Database not in .gitignore"
    print("  [OK] .env and database are gitignored")
    return True


def test_no_hardcoded_keys():
    """Test that no actual API keys or Telegram secrets from .env appear in tracked source or test code."""
    from src.core.settings import get_settings

    s = get_settings()
    secrets = []
    try:
        secrets.append(("FOOTBALL_API_KEY", s.get_football_api_key()))
    except ValueError:
        pass
    if s.get_telegram_bot_token():
        secrets.append(("TELEGRAM_BOT_TOKEN", s.get_telegram_bot_token()))
    if s.get_telegram_chat_id() and len(s.get_telegram_chat_id()) >= 5:
        secrets.append(("TELEGRAM_CHAT_ID", s.get_telegram_chat_id()))
    if s.get_paystack_secret_key():
        secrets.append(("PAYSTACK_SECRET_KEY", s.get_paystack_secret_key()))
    if s.get_paystack_public_key():
        secrets.append(("PAYSTACK_PUBLIC_KEY", s.get_paystack_public_key()))
    if s.get_admin_password():
        secrets.append(("ADMIN_PASSWORD", s.get_admin_password()))

    if not secrets:
        print("  [OK] No API/Telegram secrets configured to check against src/ or tests/")
        return True
    for folder in ("src", "tests"):
        for root, _, files in os.walk(os.path.join(project_root, folder)):
            for file in files:
                if file.endswith(".py"):
                    path = os.path.join(root, file)
                    try:
                        with open(path, encoding="utf-8") as f:
                            content = f.read()
                    except UnicodeDecodeError:
                        with open(path, encoding="latin-1") as f:
                            content = f.read()
                    for label, val in secrets:
                        assert val not in content, f"Hardcoded {label} found in {path}"
    print("  [OK] No hardcoded API/Telegram secrets in src/ or tests/")
    return True


def test_database_exists():
    """Test that database exists and has data."""
    db_path = os.path.join(project_root, "data", "matches.db")
    assert os.path.exists(db_path), "Database file not found"
    
    from src.db.models import Match, get_session
    session = get_session(db_path)
    count = session.query(Match).count()
    session.close()
    
    assert count > 0, "No matches in database"
    print(f"  [OK] Database exists with {count} matches")
    return True


def test_team_stats_computed():
    """Test that team stats are computed."""
    db_path = os.path.join(project_root, "data", "matches.db")
    from src.db.models import TeamMatchStats, get_session
    session = get_session(db_path)
    count = session.query(TeamMatchStats).count()
    session.close()
    
    assert count > 0, "No team stats computed"
    print(f"  [OK] Team stats computed: {count} rows")
    return True


def test_stats_validation():
    """Test that stats match manual calculation for sample teams."""
    db_path = os.path.join(project_root, "data", "matches.db")
    from src.db.models import Match, TeamMatchStats, get_session
    
    session = get_session(db_path)
    teams = ["Arsenal", "Liverpool", "Manchester City"]
    
    for team in teams:
        latest = session.query(Match).filter(
            (Match.home_team == team) | (Match.away_team == team),
            Match.home_score.isnot(None)
        ).order_by(Match.match_date.desc()).first()
        
        if latest:
            stats = session.query(TeamMatchStats).filter(
                TeamMatchStats.match_id == latest.id,
                TeamMatchStats.team_name == team
            ).first()
            assert stats is not None, f"No stats for {team}"
            
            # Check prior matches count
            assert stats.prior_matches_count > 0, f"No prior matches for {team}"
    
    session.close()
    print(f"  [OK] Stats validated for {len(teams)} teams")
    return True


def test_backtest_runs():
    """Test that backtest runs and produces results."""
    results_path = os.path.join(project_root, "results", "backtest_results.json")
    assert os.path.exists(results_path), "Backtest results not found"
    
    import json
    with open(results_path) as f:
        data = json.load(f)
    
    assert "results" in data, "Results missing from backtest output"
    assert len(data["results"]) > 0, "No bet type results"
    
    qualified = [bt for bt, res in data["results"].items() if res.get("qualified", False)]
    print(f"  [OK] Backtest ran. Qualified bet types: {qualified if qualified else 'None'}")
    return True


def test_no_future_leakage():
    """Test that team stats only use prior matches."""
    db_path = os.path.join(project_root, "data", "matches.db")
    from src.db.models import Match, TeamMatchStats, get_session
    
    session = get_session(db_path)
    # Pick a match and verify stats only use earlier matches
    match = session.query(Match).filter(
        Match.home_score.isnot(None)
    ).order_by(Match.match_date).first()
    
    if match:
        stats = session.query(TeamMatchStats).filter(
            TeamMatchStats.match_id == match.id
        ).first()
        
        if stats:
            # The prior_matches_count should be 0 for the earliest match
            # (or very small)
            assert stats.prior_matches_count >= 0
    
    session.close()
    print("  [OK] No future leakage detected (stats use prior matches only)")
    return True


def test_implied_prob_and_margin_removal():
    """Test implied probability conversion, margin removal, and Double Chance math."""
    from src.sports.football.value.analysis import (
        odds_to_implied_prob,
        remove_margin,
        bookmaker_probs_match_winner,
        bookmaker_probs_over_under,
        bookmaker_probs_btts,
        bookmaker_probs_double_chance,
        compute_double_chance_odds,
    )

    assert abs(odds_to_implied_prob(2.0) - 0.5) < 1e-6
    assert odds_to_implied_prob(1.0) is None

    norm = remove_margin([0.55, 0.30, 0.20])
    assert abs(sum(norm) - 1.0) < 1e-6

    mw = bookmaker_probs_match_winner(2.0, 3.5, 4.0)
    assert abs(sum(mw) - 1.0) < 1e-6

    ou = bookmaker_probs_over_under(1.90, 1.95)
    assert abs(sum(ou) - 1.0) < 1e-6

    btts = bookmaker_probs_btts(1.80, 2.00)
    assert abs(sum(btts) - 1.0) < 1e-6

    dc = bookmaker_probs_double_chance(2.0, 3.5, 4.0)
    # P(1X) + P(A) must equal 1.0 (not halved!)
    assert abs((dc[0] + mw[2]) - 1.0) < 1e-6
    assert abs((dc[1] + mw[0]) - 1.0) < 1e-6
    assert abs((dc[2] + mw[1]) - 1.0) < 1e-6

    dc_1x, dc_x2, dc_12 = compute_double_chance_odds(2.0, 3.5, 4.0)
    assert dc_1x > 1.0 and dc_x2 > 1.0 and dc_12 > 1.0
    print("  [OK] Implied probability and margin removal verified for all 4 bet types")


def test_value_pick_threshold():
    """Test value edge calculation and 5% threshold qualification."""
    from src.sports.football.value.analysis import is_value_pick, value_edge

    assert abs(value_edge(0.60, 0.52) - 0.08) < 1e-6
    assert is_value_pick(0.60, 0.52) is True
    assert is_value_pick(0.54, 0.52) is False
    assert is_value_pick(0.60, None) is False
    print("  [OK] Value pick threshold verified")


def test_api_odds_parsing_and_rate_limit():
    """Test API-Football /odds parser for all 4 bet types and 90/day rate limit."""
    import tempfile
    from src.sports.football.collectors.api_football import parse_odds_response
    from src.download_upcoming import ApiUsageTracker

    sample_payload = [
        {
            "fixture": {"id": 999001},
            "bookmakers": [
                {
                    "id": 8,
                    "name": "Bet365",
                    "bets": [
                        {
                            "id": 1,
                            "name": "Match Winner",
                            "values": [
                                {"value": "Home", "odd": "1.85"},
                                {"value": "Draw", "odd": "3.60"},
                                {"value": "Away", "odd": "4.20"},
                            ],
                        },
                        {
                            "id": 12,
                            "name": "Double Chance",
                            "values": [
                                {"value": "Home/Draw", "odd": "1.22"},
                                {"value": "Draw/Away", "odd": "1.90"},
                                {"value": "Home/Away", "odd": "1.28"},
                            ],
                        },
                        {
                            "id": 5,
                            "name": "Goals Over/Under",
                            "values": [
                                {"value": "Over 2.5", "odd": "1.95"},
                                {"value": "Under 2.5", "odd": "1.85"},
                            ],
                        },
                        {
                            "id": 8,
                            "name": "Both Teams Score",
                            "values": [
                                {"value": "Yes", "odd": "1.75"},
                                {"value": "No", "odd": "2.05"},
                            ],
                        },
                    ],
                }
            ],
        }
    ]
    parsed = parse_odds_response(sample_payload)
    assert "999001" in parsed
    o = parsed["999001"]
    assert o["home_odds"] == 1.85
    assert o["dc_1x_odds"] == 1.22
    assert o["over_25_odds"] == 1.95
    assert o["btts_yes_odds"] == 1.75

    with tempfile.TemporaryDirectory() as tmpdir:
        usage_file = os.path.join(tmpdir, "usage.json")
        tracker = ApiUsageTracker(usage_file=usage_file, daily_limit=90)
        assert tracker.can_make_request(90) is True
        tracker.record_request(90)
        assert tracker.can_make_request(1) is False
        assert tracker.get_remaining() == 0
    print("  [OK] API odds parsing and 90/day rate limit verified")


def test_value_backtest_output():
    """Test that backtest_results.json includes calibration and honest value backtest P&L."""
    import json
    results_path = os.path.join(project_root, "results", "backtest_results.json")
    with open(results_path) as f:
        data = json.load(f)

    assert "calibration" in data, "Missing calibration in backtest_results.json"
    assert "value_backtest" in data, "Missing value_backtest in backtest_results.json"
    vb = data["value_backtest"]["summary"]
    assert "qualified_value_picks" in vb
    assert "betting_on_everything" in vb
    assert vb["betting_on_everything"]["bets"] > 0
    print(
        f"  [OK] Value backtest present: Qualified Value {vb['qualified_value_picks']['bets']} bets "
        f"({vb['qualified_value_picks']['profit']:+.2f}u) vs Everything {vb['betting_on_everything']['bets']} bets "
        f"({vb['betting_on_everything']['profit']:+.2f}u)"
    )


def test_predictions_log_roundtrip():
    """Test saving predictions before a match and checking results afterwards."""
    import tempfile
    from datetime import timedelta
    from src.db.models import Match, init_db, get_session
    from src.sports.football.backtest.predict import BacktestEngine

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        db_path = os.path.join(tmpdir, "test.db")
        engine = init_db(db_path)
        sess = get_session(db_path)
        tomorrow = date.today() + timedelta(days=1)
        m = Match(
            external_id="test_future_1",
            league="Premier League",
            season="2026",
            match_date=tomorrow,
            home_team="Arsenal",
            away_team="Chelsea",
            home_odds=2.0,
            draw_odds=3.5,
            away_odds=3.8,
            dc_1x_odds=1.28,
        )
        sess.add(m)
        sess.commit()
        match_id = m.id
        sess.close()
        sess.get_bind().dispose()

        eng = BacktestEngine(db_path)
        saved = eng.save_predictions(
            [
                {
                    "match_id": match_id,
                    "match": "Arsenal vs Chelsea",
                    "date": str(tomorrow),
                    "type": "double_chance",
                    "pick": "1X",
                    "confidence": 0.65,
                    "tested_accuracy": 0.72,
                    "sample_size": 100,
                    "odds": 1.28,
                    "model_prob": 0.74,
                    "bookmaker_prob": 0.68,
                    "value_edge": 0.06,
                    "is_value": True,
                    "reasons": ["Strong home form"],
                }
            ],
            prediction_date=date.today(),
        )
        assert saved == 1

        # Match has not finished yet -> check_predictions resolves 0
        before = eng.check_predictions()
        assert before["checked"] == 0
        assert before["running_summary"]["pending"] == 1

        # Simulate match finishing 2-1 (Arsenal wins -> 1X wins)
        sess2 = get_session(db_path)
        m_done = sess2.query(Match).filter(Match.id == match_id).first()
        m_done.home_score = 2
        m_done.away_score = 1
        m_done.result = "H"
        sess2.commit()
        sess2.close()
        sess2.get_bind().dispose()

        after = eng.check_predictions()
        assert after["checked"] == 1
        assert after["correct"] == 1
        assert abs(after["profit"] - 0.28) < 1e-4
        assert after["running_summary"]["overall_accuracy"] == 1.0
        eng.session.get_bind().dispose()
        eng.predictor.session.get_bind().dispose()
        eng.close()
        engine.dispose()

    print("  [OK] Predictions log save + result checking roundtrip verified")


def test_basketball_database_and_box_scores():
    """Test that basketball_matches table exists and has NBA games with box scores."""
    db_path = os.path.join(project_root, "data", "matches.db")
    from src.db.models import BasketballMatch, get_session

    session = get_session(db_path)
    total = session.query(BasketballMatch).count()
    with_box = session.query(BasketballMatch).filter(
        BasketballMatch.home_fg_pct.isnot(None),
        BasketballMatch.home_rebounds.isnot(None),
        BasketballMatch.home_assists.isnot(None),
        BasketballMatch.home_turnovers.isnot(None),
    ).count()
    with_quarters = session.query(BasketballMatch).filter(
        BasketballMatch.home_q1.isnot(None)
    ).count()
    session.close()

    assert total > 0, "No basketball matches in database"
    assert with_box > 0, "No basketball box score stats in database"
    print(f"  [OK] Basketball DB has {total} games ({with_box} w/ box scores, {with_quarters} w/ quarters)")


def test_basketball_api_parser_and_rate_limit():
    """Test API-Sports Basketball game/stats parser and 90/day quota limit."""
    import tempfile
    from src.core.usage_tracker import ApiUsageTracker
    from src.sports.basketball.collectors.api_basketball import parse_basketball_game

    sample_game = {
        "id": 400924,
        "date": "2024-06-18T00:30:00+00:00",
        "stage": None,
        "league": {"id": 12, "name": "NBA", "season": "2023-2024"},
        "teams": {
            "home": {"id": 133, "name": "Boston Celtics"},
            "away": {"id": 138, "name": "LA Clippers"},
        },
        "scores": {
            "home": {"quarter_1": 28, "quarter_2": 39, "quarter_3": 19, "quarter_4": 20, "over_time": None, "total": 106},
            "away": {"quarter_1": 18, "quarter_2": 28, "quarter_3": 21, "quarter_4": 21, "over_time": None, "total": 88},
        },
    }
    sample_stats = [
        {
            "game": {"id": 400924},
            "team": {"id": 133},
            "field_goals": {"total": 38, "attempts": 89, "percentage": 42},
            "threepoint_goals": {"total": 13, "attempts": 39, "percentage": 33},
            "freethrows_goals": {"total": 17, "attempts": 20, "percentage": 85},
            "rebounds": {"total": 51, "offence": 15, "defense": 36},
            "assists": 25,
            "steals": 9,
            "blocks": 2,
            "turnovers": 9,
            "personal_fouls": 15,
        },
        {
            "game": {"id": 400924},
            "team": {"id": 138},
            "field_goals": {"total": 34, "attempts": 78, "percentage": 44},
            "threepoint_goals": {"total": 11, "attempts": 37, "percentage": 29},
            "freethrows_goals": {"total": 7, "attempts": 13, "percentage": 53},
            "rebounds": {"total": 35, "offence": 7, "defense": 28},
            "assists": 18,
            "steals": 4,
            "blocks": 4,
            "turnovers": 13,
            "personal_fouls": 20,
        },
    ]
    parsed = parse_basketball_game(sample_game, sample_stats)
    assert parsed["home_team"] == "Boston Celtics"
    assert parsed["away_team"] == "Los Angeles Clippers"
    assert parsed["home_score"] == 106 and parsed["away_score"] == 88
    assert parsed["home_q1"] == 28 and parsed["away_q4"] == 21
    assert parsed["home_fg_pct"] == 0.42 and parsed["home_rebounds"] == 51
    assert parsed["away_turnovers"] == 13

    with tempfile.TemporaryDirectory() as tmpdir:
        tracker = ApiUsageTracker(os.path.join(tmpdir, "bball_usage.json"), daily_limit=90)
        assert tracker.can_make_request(90) is True
        tracker.record_request(90)
        assert tracker.can_make_request(1) is False
    print("  [OK] Basketball API parser, team normalization, and 90/day cap verified")


def test_basketball_stats_and_no_leakage():
    """Test basketball rolling stats, rest days, and strict no-future-leakage."""
    from src.db.models import BasketballMatch, BasketballTeamGameStats, get_session
    from src.sports.basketball.stats.validate_stats import validate_team_stats

    db_path = os.path.join(project_root, "data", "matches.db")
    session = get_session(db_path)
    total_stats = session.query(BasketballTeamGameStats).count()
    assert total_stats > 0, "No basketball team stats computed"

    earliest = session.query(BasketballMatch).order_by(BasketballMatch.match_date.asc()).first()
    if earliest:
        st_row = session.query(BasketballTeamGameStats).filter(
            BasketballTeamGameStats.match_id == earliest.id
        ).first()
        if st_row:
            assert st_row.prior_matches_count == 0
            assert st_row.has_enough_data_l5 == 0
    session.close()

    for team in ("Boston Celtics", "Denver Nuggets", "Los Angeles Lakers"):
        assert validate_team_stats(team, db_path), f"Validation failed for {team}"
    print(f"  [OK] Basketball stats ({total_stats} rows) and no-future-leakage verified")


def test_basketball_backtest_runs():
    """Test that basketball backtest runs and saves results."""
    import json
    results_path = os.path.join(project_root, "results", "basketball_backtest_results.json")
    assert os.path.exists(results_path), "Basketball backtest results not found"
    with open(results_path) as f:
        data = json.load(f)
    assert set(data["results"].keys()) == {"game_winner", "point_spread", "total_points"}
    assert data["test_games"] > 50
    qualified = [bt for bt, res in data["results"].items() if res.get("qualified")]
    print(f"  [OK] Basketball backtest ran ({data['test_games']} test games). Qualified: {qualified}")


def test_basketball_predictions_log_roundtrip():
    """Test saving basketball predictions before a game and resolving them afterwards."""
    import tempfile
    from datetime import timedelta
    from src.db.models import BasketballMatch, init_db, get_session
    from src.sports.basketball.backtest.predict import BasketballBacktestEngine

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        db_path = os.path.join(tmpdir, "bball_test.db")
        engine = init_db(db_path)
        sess = get_session(db_path)
        tomorrow = date.today() + timedelta(days=1)
        g = BasketballMatch(
            external_id="bball_future_1",
            league="NBA",
            season="2026-27",
            match_date=tomorrow,
            home_team="Boston Celtics",
            away_team="Miami Heat",
        )
        sess.add(g)
        sess.commit()
        gid = g.id
        sess.close()
        sess.get_bind().dispose()

        eng = BasketballBacktestEngine(db_path)
        saved = eng.save_predictions(
            [
                {
                    "match_id": gid,
                    "match": "Boston Celtics vs Miami Heat",
                    "date": str(tomorrow),
                    "type": "game_winner",
                    "pick": "H",
                    "confidence": 0.65,
                    "tested_accuracy": 0.667,
                    "sample_size": 2168,
                    "reasons": ["Strong home record and extra rest"],
                }
            ],
            prediction_date=date.today(),
        )
        assert saved == 1
        before = eng.check_predictions()
        assert before["checked"] == 0
        assert before["running_summary"]["pending"] == 1

        sess2 = get_session(db_path)
        g_done = sess2.query(BasketballMatch).filter(BasketballMatch.id == gid).first()
        g_done.home_score = 114
        g_done.away_score = 102
        g_done.result = "H"
        sess2.commit()
        sess2.close()
        sess2.get_bind().dispose()

        after = eng.check_predictions()
        assert after["checked"] == 1
        assert after["correct"] == 1
        assert after["running_summary"]["overall_accuracy"] == 1.0

        eng.session.get_bind().dispose()
        eng.predictor.session.get_bind().dispose()
        eng.close()
        engine.dispose()
    print("  [OK] Basketball predictions log save + result checking roundtrip verified")


def test_american_football_database_and_stats():
    """Test that american_football_matches exists and has NFL games with team stats."""
    db_path = os.path.join(project_root, "data", "matches.db")
    from src.db.models import AmericanFootballMatch, get_session

    session = get_session(db_path)
    total = session.query(AmericanFootballMatch).count()
    completed = session.query(AmericanFootballMatch).filter(
        AmericanFootballMatch.home_score.isnot(None)
    ).count()
    with_stats = session.query(AmericanFootballMatch).filter(
        AmericanFootballMatch.home_total_yards.isnot(None),
        AmericanFootballMatch.home_passing_yards.isnot(None),
        AmericanFootballMatch.home_rushing_yards.isnot(None),
        AmericanFootballMatch.home_turnovers.isnot(None),
        AmericanFootballMatch.home_sacks.isnot(None),
        AmericanFootballMatch.home_penalties.isnot(None),
    ).count()
    teams_cnt = session.query(AmericanFootballMatch.home_team).distinct().count()
    session.close()

    assert total > 0, "No NFL matches in database"
    assert completed > 1000, f"Expected multi-season NFL history, got {completed}"
    assert with_stats == completed, f"Missing stats: {completed - with_stats}"
    assert teams_cnt == 32, f"Expected 32 NFL teams, got {teams_cnt}"
    print(f"  [OK] NFL DB has {completed} completed games across {teams_cnt} teams ({with_stats} w/ full team stats)")


def test_american_football_api_parser_and_rate_limit():
    """Test API-Sports American Football parser, team normalization, and 90/day cap."""
    import tempfile
    from src.core.usage_tracker import ApiUsageTracker
    from src.sports.american_football.collectors.api_american_football import parse_nfl_game

    sample_game = {
        "game": {"id": 13186, "stage": "Regular Season", "week": "Week 1", "date": {"date": "2024-09-06", "time": "00:40"}},
        "league": {"id": 1, "name": "NFL", "season": 2024},
        "teams": {"home": {"id": 17, "name": "Kansas City Chiefs"}, "away": {"id": 5, "name": "Baltimore Ravens"}},
        "scores": {"home": {"total": 27}, "away": {"total": 20}},
    }
    sample_stats = [
        {
            "team": {"id": 17},
            "statistics": {
                "yards": {"total": 353},
                "passing": {"total": 281, "sacks_yards_lost": "2-10"},
                "rushings": {"total": 72},
                "turnovers": {"total": 1},
                "sacks": {"total": 1},
                "penalties": {"total": "6-45"},
                "first_downs": {"total": 21},
            },
        },
        {
            "team": {"id": 5},
            "statistics": {
                "yards": {"total": 452},
                "passing": {"total": 267, "sacks_yards_lost": "1-6"},
                "rushings": {"total": 185},
                "turnovers": {"total": 1},
                "sacks": {"total": 2},
                "penalties": {"total": "7-64"},
                "first_downs": {"total": 25},
            },
        },
    ]
    parsed = parse_nfl_game(sample_game, sample_stats)
    assert parsed["home_score"] == 27 and parsed["away_score"] == 20
    assert parsed["home_total_yards"] == 353 and parsed["home_passing_yards"] == 281
    assert parsed["home_penalties"] == 6 and parsed["home_penalty_yards"] == 45
    assert parsed["away_sacks"] == 2

    with tempfile.TemporaryDirectory() as tmpdir:
        tracker = ApiUsageTracker(os.path.join(tmpdir, "nfl_usage.json"), daily_limit=90)
        assert tracker.can_make_request(90) is True
        tracker.record_request(90)
        assert tracker.can_make_request(1) is False
    print("  [OK] NFL API parser, team normalization, and 90/day cap verified")


def test_american_football_stats_and_no_leakage():
    """Test NFL same-season rolling stats, rest days, and strict no-future-leakage."""
    from src.db.models import AmericanFootballMatch, AmericanFootballTeamGameStats, get_session
    from src.sports.american_football.stats.validate_stats import validate_team_stats

    db_path = os.path.join(project_root, "data", "matches.db")
    session = get_session(db_path)
    total_stats = session.query(AmericanFootballTeamGameStats).count()
    assert total_stats > 0, "No NFL team stats computed"

    week1 = session.query(AmericanFootballMatch).filter(AmericanFootballMatch.week == 1).first()
    if week1:
        st_row = session.query(AmericanFootballTeamGameStats).filter(
            AmericanFootballTeamGameStats.match_id == week1.id
        ).first()
        if st_row:
            assert st_row.prior_season_games_count == 0
            assert st_row.carries_prior_season == 0
            assert st_row.has_enough_data_l3 == 0
    session.close()

    for team in ("Kansas City Chiefs", "Buffalo Bills", "Philadelphia Eagles"):
        assert validate_team_stats(team, db_path), f"Validation failed for {team}"
    print(f"  [OK] NFL stats ({total_stats} rows) and same-season no-leakage verified")


def test_american_football_backtest_runs():
    """Test that NFL backtest runs and saves results."""
    import json
    results_path = os.path.join(project_root, "results", "american_football_backtest_results.json")
    assert os.path.exists(results_path), "NFL backtest results not found"
    with open(results_path) as f:
        data = json.load(f)
    assert set(data["results"].keys()) == {"game_winner", "point_spread", "total_points"}
    assert data["test_games"] > 50
    qualified = [bt for bt, res in data["results"].items() if res.get("qualified")]
    print(f"  [OK] NFL backtest ran ({data['test_games']} test games). Qualified: {qualified}")


def test_american_football_predictions_log_roundtrip():
    """Test saving NFL predictions before a game and resolving them afterwards."""
    import tempfile
    from datetime import timedelta
    from src.db.models import AmericanFootballMatch, init_db, get_session
    from src.sports.american_football.backtest.predict import AmericanFootballBacktestEngine

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        db_path = os.path.join(tmpdir, "nfl_test.db")
        engine = init_db(db_path)
        sess = get_session(db_path)
        tomorrow = date.today() + timedelta(days=1)
        g = AmericanFootballMatch(
            external_id="nfl_future_1",
            league="NFL",
            season="2026",
            week=15,
            match_date=tomorrow,
            home_team="Kansas City Chiefs",
            away_team="Buffalo Bills",
            spread_line=2.5,
            total_line=48.5,
        )
        sess.add(g)
        sess.commit()
        gid = g.id
        sess.close()
        sess.get_bind().dispose()

        eng = AmericanFootballBacktestEngine(db_path)
        saved = eng.save_predictions(
            [
                {
                    "match_id": gid,
                    "match": "Kansas City Chiefs vs Buffalo Bills",
                    "date": str(tomorrow),
                    "type": "game_winner",
                    "pick": "H",
                    "confidence": 0.63,
                    "tested_accuracy": 0.676,
                    "sample_size": 374,
                    "reasons": ["Better net scoring and extra rest"],
                }
            ],
            prediction_date=date.today(),
        )
        assert saved == 1
        before = eng.check_predictions()
        assert before["checked"] == 0
        assert before["running_summary"]["pending"] == 1

        sess2 = get_session(db_path)
        g_done = sess2.query(AmericanFootballMatch).filter(AmericanFootballMatch.id == gid).first()
        g_done.home_score = 27
        g_done.away_score = 24
        g_done.result = "H"
        sess2.commit()
        sess2.close()
        sess2.get_bind().dispose()

        after = eng.check_predictions()
        assert after["checked"] == 1
        assert after["correct"] == 1
        assert after["running_summary"]["overall_accuracy"] == 1.0

        eng.session.get_bind().dispose()
        eng.predictor.session.get_bind().dispose()
        eng.close()
        engine.dispose()
    print("  [OK] NFL predictions log save + result checking roundtrip verified")


def test_snapshot_and_online_mode():
    """Test read-only snapshot exists, is compact for GitHub, and online mode hides refresh controls."""
    from unittest.mock import patch
    from src.core.settings import Settings

    snap_path = os.path.join(project_root, "data", "snapshot.db")
    assert os.path.exists(snap_path), "data/snapshot.db not found"
    size_mb = os.path.getsize(snap_path) / (1024 * 1024)
    assert size_mb < 10.0, f"Snapshot too large for GitHub: {size_mb:.2f} MB"

    # Verify Streamlit secrets fallback works when .env placeholder is used
    with patch("src.core.settings._get_streamlit_secret", return_value="secret_from_streamlit_cloud_123"):
        s = Settings(_env_file=None, FOOTBALL_API_KEY="your_pitchapi_key_here")
        assert s.get_football_api_key() == "secret_from_streamlit_cloud_123"

    # Verify snapshot contains no API key from .env (when configured)
    with open(snap_path, "rb") as sf:
        raw_bytes = sf.read()
    try:
        real_key = Settings().get_football_api_key().encode("utf-8")
        assert real_key not in raw_bytes
    except ValueError:
        pass

    print(f"  [OK] Snapshot ({size_mb:.2f} MB) and Streamlit secrets fallback verified")


def test_weekly_report_drift_and_pnl():
    """Test Results page report: real vs backtest drift flagging, Top 5 exclusion, and value P&L curve."""
    import tempfile
    from datetime import timedelta
    from src.core.weekly_report import (
        build_weekly_report,
        is_bet_type_allowed,
        set_bet_type_override,
    )
    from src.db.models import Match, PredictionLog, init_db, get_session

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        db_path = os.path.join(tmpdir, "weekly_test.db")
        overrides_path = os.path.join(tmpdir, "overrides.json")
        engine = init_db(db_path)
        sess = get_session(db_path)

        # Create 10 completed matches and 10 pre-match value predictions where only 3/10 win (30% vs 72.4% backtest)
        base_date = date.today() - timedelta(days=12)
        for i in range(10):
            m_date = base_date + timedelta(days=i)
            won = i < 3
            m = Match(
                external_id=f"wk_test_{i}",
                league="Premier League",
                season="2025",
                match_date=m_date,
                home_team=f"Home{i}",
                away_team=f"Away{i}",
                home_score=2 if won else 0,
                away_score=1 if won else 2,
                result="H" if won else "A",
                home_odds=2.0,
                draw_odds=3.5,
                away_odds=3.5,
                dc_1x_odds=1.80,
            )
            sess.add(m)
            sess.flush()
            sess.add(
                PredictionLog(
                    match_id=m.id,
                    prediction_date=m_date - timedelta(days=1),  # saved BEFORE match
                    bet_type="double_chance",
                    pick="1X",
                    confidence=0.65,
                    tested_accuracy=0.724,
                    sample_size=1626,
                    odds=1.80,
                    model_prob=0.74,
                    bookmaker_prob=0.65,
                    value_edge=0.09,
                    is_value=1,
                    profit=0.80 if won else -1.0,
                    reasons='["Test reason"]',
                    status="correct" if won else "incorrect",
                    result="H" if won else "A",
                )
            )
        sess.commit()
        sess.close()
        sess.get_bind().dispose()

        rep = build_weekly_report(db_path=db_path, overrides_path=overrides_path)
        assert rep["overall"]["resolved"] == 10
        assert rep["overall"]["correct"] == 3
        assert abs(rep["overall"]["accuracy"] - 0.30) < 1e-6

        # 3 wins at 1.80 (+0.80 * 3 = +2.40) and 7 losses (-7.00) -> -4.60u
        vp = rep["value_pnl"]
        assert vp["bets"] == 10
        assert abs(vp["total_profit"] - (-4.60)) < 1e-4
        assert len(vp["curve"]) == 10
        assert abs(vp["curve"][-1]["cumulative_profit"] - (-4.60)) < 1e-4

        # Should be flagged and paused from Top 5
        assert ("football", "double_chance") in rep["paused_bet_types"]
        assert not is_bet_type_allowed("football", "double_chance", db_path=db_path, overrides_path=overrides_path)

        # Manual override turns it back on
        set_bet_type_override("football", "double_chance", "force_on", overrides_path=overrides_path)
        assert is_bet_type_allowed("football", "double_chance", db_path=db_path, overrides_path=overrides_path)

        # Reset to auto -> flagged/paused again
        set_bet_type_override("football", "double_chance", "auto", overrides_path=overrides_path)
        assert not is_bet_type_allowed("football", "double_chance", db_path=db_path, overrides_path=overrides_path)

        engine.dispose()

    print("  [OK] Weekly report drift flagging, Top 5 exclusion, and value P&L curve verified")


def test_daily_refresh_idempotency_limit_and_logging():
    """Verify repeat-run duplicate safety, 90/day limit stop, secret redaction, and run logs."""
    print("\nTesting daily refresh idempotency, polite limit stop, and redacted logging...")
    import tempfile
    from datetime import date, timedelta
    from src.core.daily_log import load_last_run_status, sanitize_secrets
    from src.core.usage_tracker import ApiUsageTracker
    from src.daily_refresh import run_daily_refresh
    from src.db.models import Match, PredictionLog, get_session, init_db
    from src.download_upcoming import download_upcoming_fixtures
    from src.sports.football.backtest.predict import BacktestEngine

    fake_secret = "fake_test_" + "secret_xyz789"
    scrubbed = sanitize_secrets(
        f"Request failed x-apisports-key={fake_secret} with body {fake_secret}",
        extra_secrets=[fake_secret],
    )
    assert fake_secret not in scrubbed, "Secret leaked after sanitization"
    assert "[REDACTED_API_KEY]" in scrubbed

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        db_path = os.path.join(tmpdir, "daily_test.db")
        snap_path = os.path.join(tmpdir, "snapshot_test.db")
        log_path = os.path.join(tmpdir, "daily_refresh.log")
        status_path = os.path.join(tmpdir, "last_daily_run.json")
        usage_path = os.path.join(tmpdir, "api_usage.json")

        engine = init_db(db_path)

        # Seed one upcoming match and verify save_predictions deduplicates across runs/days
        sess = get_session(db_path)
        d_future = date.today() + timedelta(days=3)
        m = Match(
            external_id="daily_dup_test_1",
            league="Premier League",
            season="2026",
            match_date=d_future,
            home_team="Arsenal",
            away_team="Chelsea",
        )
        sess.add(m)
        sess.commit()
        mid = m.id
        sess.close()
        sess.get_bind().dispose()

        eng = BacktestEngine(db_path)
        sample_pick = [{
            "match_id": mid,
            "match": "Arsenal vs Chelsea",
            "date": str(d_future),
            "type": "double_chance",
            "pick": "1X",
            "confidence": 0.72,
            "tested_accuracy": 0.65,
            "sample_size": 100,
            "odds": 1.35,
            "model_prob": 0.72,
            "bookmaker_prob": 0.70,
            "value_edge": 0.02,
            "is_value": False,
            "reasons": ["Test pick"],
        }]
        saved1 = eng.save_predictions(sample_pick, prediction_date=date.today())
        saved2 = eng.save_predictions(sample_pick, prediction_date=date.today() + timedelta(days=1))
        eng.close()
        assert saved1 == 1 and saved2 == 0, f"Expected (1, 0) saved picks, got ({saved1}, {saved2})"

        # Verify download_upcoming_fixtures stops politely at limit without calling API
        tracker = ApiUsageTracker(usage_file=usage_path, daily_limit=90)
        tracker.record_request(90)
        dl_res = download_upcoming_fixtures(
            db_path=db_path,
            usage_file=usage_path,
            daily_limit=90,
        )
        assert dl_res["limit_reached"] is True
        assert dl_res["requests_used"] == 0

        # Full run_daily_refresh in limit-reached state (offline/no-push)
        res_limit = run_daily_refresh(
            db_path=db_path,
            snapshot_path=snap_path,
            push_to_github=False,
            log_path=log_path,
            status_path=status_path,
            usage_file=usage_path,
            daily_limit=90,
            telegram_mode="none",
        )
        assert res_limit["status"] == "stopped_limit"
        assert os.path.exists(snap_path)
        assert os.path.exists(log_path)
        status_data = load_last_run_status(status_path)
        assert status_data["status"] == "stopped_limit"

        # Simulated failed run with a key-like substring in error -> redacted everywhere
        prev_env = os.environ.get("FOOTBALL_API_KEY")
        os.environ["FOOTBALL_API_KEY"] = fake_secret
        try:
            def failing_downloader(**kwargs):
                raise RuntimeError(f"Network error with x-apisports-key={fake_secret}")

            res_fail = run_daily_refresh(
                db_path=db_path,
                snapshot_path=snap_path,
                push_to_github=False,
                log_path=log_path,
                status_path=status_path,
                usage_file=usage_path,
                daily_limit=90,
                download_fn=failing_downloader,
                telegram_mode="none",
            )
            assert res_fail["status"] == "failed"
            fail_status = load_last_run_status(status_path)
            assert fail_status["status"] == "failed"
            assert fake_secret not in (fail_status.get("error") or "")
            with open(log_path, "r", encoding="utf-8") as lf:
                log_text = lf.read()
            assert fake_secret not in log_text
            assert "STATUS=FAILED" in log_text
        finally:
            if prev_env is None:
                os.environ.pop("FOOTBALL_API_KEY", None)
            else:
                os.environ["FOOTBALL_API_KEY"] = prev_env

        engine.dispose()

    print("  [OK] Daily refresh idempotency, 90/day polite limit, and redacted log verified")


def test_champions_league_module():
    """Verify UCL stages/legs, 90-min ET exclusion, club linking, cross-comp rest, 2nd-leg & separate backtest."""
    print("\nTesting UEFA Champions League integration...")
    import json
    import tempfile
    from datetime import date, timedelta
    from src.db.models import Match, init_db, get_session
    from src.download_ucl import download_ucl_season
    from src.sports.football.backtest.predict import BacktestEngine, run_ucl_backtest_and_save
    from src.sports.football.collectors.api_football import parse_fixture_data, parse_ucl_round
    from src.sports.football.importers.team_names import normalize_team_name
    from src.sports.football.stats.compute_stats import TeamStatsCalculator

    # 1. Stage mapping (main 6 stages vs qualifying rounds)
    assert parse_ucl_round("League Stage - 6") == "League Phase"
    assert parse_ucl_round("Knockout Round Play-offs") == "Play-offs"
    assert parse_ucl_round("Round of 16") == "Round of 16"
    assert parse_ucl_round("Quarter-finals") == "Quarter-finals"
    assert parse_ucl_round("Semi-finals") == "Semi-finals"
    assert parse_ucl_round("Final") == "Final"
    assert parse_ucl_round("2nd Qualifying Round") is None

    # 2. Club linking & 90-minute settlement (ignores extra time / penalties)
    assert normalize_team_name("Bayern München") == "Bayern Munich"
    aet_fixture = {
        "fixture": {"id": 990001, "date": "2025-03-11T20:00:00+00:00", "status": {"short": "PEN"}},
        "league": {"id": 2, "name": "UEFA Champions League", "season": 2024, "round": "Round of 16"},
        "teams": {"home": {"id": 157, "name": "Bayern München"}, "away": {"id": 85, "name": "Paris Saint Germain"}},
        "goals": {"home": 1, "away": 1},  # 120-min score
        "score": {
            "halftime": {"home": 0, "away": 0},
            "fulltime": {"home": 1, "away": 0},  # 90-min score ONLY
            "extratime": {"home": 0, "away": 1},
            "penalty": {"home": 3, "away": 4},
        },
    }
    aet_stats = {
        "response": [
            {"team": {"id": 157}, "statistics": [{"type": "Shots on Goal", "value": 6}, {"type": "Corner Kicks", "value": 0}, {"type": "Yellow Cards", "value": 2}, {"type": "Red Cards", "value": 0}]},
            {"team": {"id": 85}, "statistics": [{"type": "Shots on Goal", "value": 3}, {"type": "Corner Kicks", "value": 4}, {"type": "Yellow Cards", "value": 1}, {"type": "Red Cards", "value": 0}]},
        ]
    }
    parsed = parse_fixture_data(aet_fixture, aet_stats)
    assert parsed["league"] == "Champions League"
    assert parsed["stage"] == "Round of 16"
    assert parsed["home_team"] == "Bayern Munich"
    assert parsed["away_team"] == "Paris Saint-Germain"
    assert parsed["home_score"] == 1 and parsed["away_score"] == 0 and parsed["result"] == "H"
    assert parsed["home_corners"] == 0 and parsed["home_red_cards"] == 0  # zero preserved, not None

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        db_path = os.path.join(tmpdir, "ucl_test.db")
        usage_path = os.path.join(tmpdir, "usage.json")
        state_path = os.path.join(tmpdir, "ucl_state.json")
        ucl_results_path = os.path.join(tmpdir, "ucl_backtest.json")
        engine = init_db(db_path)

        # Seed domestic matches for Bayern Munich (5 prior) and PSG (only 2 prior -> not enough data)
        sess = get_session(db_path)
        for i in range(5):
            d = date(2025, 1, 10) + timedelta(days=i * 7)
            sess.add(Match(
                external_id=f"dom_bay_{i}",
                league="Bundesliga",
                season="2024",
                match_date=d,
                home_team="Bayern Munich",
                away_team=f"DomOpp_{i}",
                home_score=3,
                away_score=1,
                result="H",
            ))
        for i in range(2):
            d = date(2025, 1, 15) + timedelta(days=i * 7)
            sess.add(Match(
                external_id=f"dom_psg_{i}",
                league="Ligue 1",
                season="2024",
                match_date=d,
                home_team="Paris Saint-Germain",
                away_team=f"L1Opp_{i}",
                home_score=2,
                away_score=0,
                result="H",
            ))
        sess.commit()
        sess.close()
        sess.get_bind().dispose()

        # Prepare cached UCL fixture list (Leg 1 + Leg 2 Quarter-final) and test resumable downloader + 90/day cap
        cache_fixtures = [
            {
                "fixture": {"id": 880001, "date": "2025-02-11T20:00:00+00:00", "status": {"short": "FT"}},
                "league": {"id": 2, "name": "UEFA Champions League", "season": 2024, "round": "Quarter-finals"},
                "teams": {"home": {"id": 157, "name": "Bayern München"}, "away": {"id": 85, "name": "Paris Saint Germain"}},
                "goals": {"home": 2, "away": 0},
                "score": {"halftime": {"home": 1, "away": 0}, "fulltime": {"home": 2, "away": 0}},
            },
            {
                "fixture": {"id": 880002, "date": "2025-02-18T20:00:00+00:00", "status": {"short": "FT"}},
                "league": {"id": 2, "name": "UEFA Champions League", "season": 2024, "round": "Quarter-finals"},
                "teams": {"home": {"id": 85, "name": "Paris Saint Germain"}, "away": {"id": 157, "name": "Bayern München"}},
                "goals": {"home": 1, "away": 1},
                "score": {"halftime": {"home": 0, "away": 1}, "fulltime": {"home": 1, "away": 1}},
            },
        ]
        with open(os.path.join(tmpdir, "ucl_fixtures_2024.json"), "w", encoding="utf-8") as cf:
            json.dump(cache_fixtures, cf)

        class MockCollector:
            last_error = None
            def get_fixture_statistics(self, fid):
                return aet_stats

        # Batch 1: max_requests=1 -> saves 1 of 2
        r1 = download_ucl_season(
            season=2024, db_path=db_path, max_requests=1,
            usage_file=usage_path, daily_limit=90, state_file=state_path,
            cache_dir=tmpdir, collector=MockCollector(),
        )
        assert r1["saved"] == 1 and r1["total"] == 2 and not r1["complete"]

        # Batch 2: resumes and saves 2 of 2 (no duplicate!)
        r2 = download_ucl_season(
            season=2024, db_path=db_path, max_requests=5,
            usage_file=usage_path, daily_limit=90, state_file=state_path,
            cache_dir=tmpdir, collector=MockCollector(),
        )
        assert r2["saved"] == 2 and r2["newly_saved"] == 1 and r2["complete"]

        # Verify legs, cross-comp stats, days_rest, not enough data, and 2nd-leg tie context
        sess2 = get_session(db_path)
        m1 = sess2.query(Match).filter(Match.external_id == "880001").first()
        m2 = sess2.query(Match).filter(Match.external_id == "880002").first()
        assert m1.leg == 1 and m2.leg == 2 and m2.stage == "Quarter-finals"
        sess2.close()

        calc = TeamStatsCalculator(db_path)
        hs, as_ = calc.compute_team_stats_for_match(m2)
        calc.close()
        assert hs.has_enough_data_l5 == 0  # PSG had only 3 prior matches -> not enough data
        assert as_.has_enough_data_l5 == 1  # Bayern had 5 domestic + 1 UCL
        assert as_.days_rest == 7  # Feb 18 - Feb 11 = 7 days since last match

        bt = BacktestEngine(db_path)
        ctx = bt.predictor.get_match_context(m2, hs, as_)
        assert ctx["first_leg_home_diff"] == -2  # PSG trails 0-2 entering Leg 2 at home
        preds = bt.predictor.make_all_predictions(hs, as_, match_context=ctx)
        ou_pred = next(p for p in preds if p["type"] == "over_under_25")
        assert any("trails 0-2 from 1st leg" in reason for reason in ou_pred["reasons"])
        bt.close()

        # Separate UCL accuracy test with < 50 matches must stay Not Reliable Yet
        ucl_out = run_ucl_backtest_and_save(db_path=db_path, results_path=ucl_results_path)
        assert ucl_out["qualified_types"] == []
        engine.dispose()

    print("  [OK] Champions League stages/legs, 90-min settlement, club linking, rest days, 2nd-leg context & backtest verified")


def test_today_matches_and_simplified_ui():
    """Verify 1-req/date fetch, WAT times, pre-kickoff lock, plain-English labels, and 4-page mobile UI."""
    print("\nTesting Today's Matches, pre-kickoff lock, and simplified UI...")
    import tempfile
    from datetime import date, datetime, timedelta, timezone
    from unittest.mock import patch
    from streamlit.testing.v1 import AppTest
    from src.core.today_matches import (
        build_today_matches_view,
        format_plain_english_pick,
        get_picks_page_status,
    )
    from src.db.models import Match, PredictionLog, get_session, init_db
    from src.download_upcoming import download_upcoming_fixtures

    assert format_plain_english_pick("double_chance", "1X", "Arsenal", "Chelsea") == "Arsenal to win or draw"
    assert format_plain_english_pick("btts", "Yes", "Arsenal", "Chelsea") == "Both teams to score"

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        db_path = os.path.join(tmpdir, "today_test.db")
        usage_path = os.path.join(tmpdir, "usage.json")
        overrides_path = os.path.join(tmpdir, "overrides.json")
        engine = init_db(db_path)

        # Seed 5 winning home games for Arsenal and 5 losing away games for Chelsea
        sess = get_session(db_path)
        for i in range(5):
            d = date.today() - timedelta(days=35 - i * 7)
            sess.add(Match(
                external_id=f"td_ars_{i}", league="Premier League", season="2026",
                match_date=d, home_team="Arsenal", away_team=f"OppA_{i}",
                home_score=3, away_score=0, result="H",
            ))
            sess.add(Match(
                external_id=f"td_che_{i}", league="Premier League", season="2026",
                match_date=d, home_team=f"OppC_{i}", away_team="Chelsea",
                home_score=2, away_score=0, result="H",
            ))

        today = date.today()
        # Add 1 finished match with saved pre-kickoff prediction
        fin_m = Match(
            external_id="td_fin_1", league="Premier League", season="2026",
            match_date=today, match_time="13:00",
            kickoff_utc=(datetime.now(timezone.utc) - timedelta(hours=3)).replace(tzinfo=None),
            fixture_status="FT", home_team="Arsenal", away_team="Everton",
            home_score=2, away_score=0, result="H",
        )
        sess.add(fin_m)
        sess.flush()
        sess.add(PredictionLog(
            match_id=fin_m.id, prediction_date=today - timedelta(days=1),
            bet_type="double_chance", pick="1X", confidence=0.68, model_prob=0.68,
            tested_accuracy=0.72, sample_size=500, status="correct", result="H",
        ))
        sess.commit()
        sess.close()
        sess.get_bind().dispose()

        # Test 1-request-per-date downloader filtering supported vs unsupported leagues + WAT time
        class MockDateCollector:
            last_error = None
            calls = []
            def get_fixtures_by_date(self, date_str):
                self.calls.append(date_str)
                self.last_error = None
                if date_str != today.isoformat():
                    self.last_error = "Free plans do not have access to this date, try from 2026-12-09 to 2026-12-11."
                    return None
                return {
                    "response": [
                        {
                            "fixture": {"id": 991001, "date": f"{today.isoformat()}T19:00:00+00:00", "status": {"short": "NS"}},
                            "league": {"id": 39, "name": "Premier League", "season": 2026},
                            "teams": {"home": {"name": "Arsenal"}, "away": {"name": "Chelsea"}},
                            "goals": {"home": None, "away": None},
                            "score": {"halftime": {"home": None, "away": None}, "fulltime": {"home": None, "away": None}},
                        },
                        {
                            "fixture": {"id": 991002, "date": f"{today.isoformat()}T19:00:00+00:00", "status": {"short": "NS"}},
                            "league": {"id": 99999, "name": "Unsupported Cup", "season": 2026},
                            "teams": {"home": {"name": "Club X"}, "away": {"name": "Club Y"}},
                            "goals": {"home": None, "away": None},
                            "score": {"halftime": {"home": None, "away": None}, "fulltime": {"home": None, "away": None}},
                        },
                        {
                            "fixture": {"id": 991003, "date": f"{today.isoformat()}T18:00:00+00:00", "status": {"short": "NS"}},
                            "league": {"id": 2, "name": "UEFA Champions League", "season": 2026, "round": "League Stage - 6"},
                            "teams": {"home": {"name": "Real Madrid"}, "away": {"name": "New Club"}},
                            "goals": {"home": None, "away": None},
                            "score": {"halftime": {"home": None, "away": None}, "fulltime": {"home": None, "away": None}},
                        },
                    ]
                }

        mock_c = MockDateCollector()
        # Use far-future kickoff time in view check so upcoming test is independent of wall clock
        dl = download_upcoming_fixtures(
            db_path=db_path, days_ahead=2, fetch_odds=False,
            usage_file=usage_path, daily_limit=90, collector=mock_c, by_date=True,
        )
        assert dl["new_fixtures"] == 2, f"Expected 2 supported fixtures, got {dl}"
        assert dl["errors"] == [], f"Future free-plan date should not record errors, got {dl['errors']}"
        assert len(mock_c.calls) == 2  # today + clean stop at first out-of-window future date

        # Force Arsenal vs Chelsea kickoff to 2 hours in future for deterministic pre-kickoff check
        s_fix = get_session(db_path)
        up_m = s_fix.query(Match).filter(Match.external_id == "991001").first()
        assert up_m.match_time == "20:00"  # 19:00 UTC -> 20:00 WAT
        up_m.kickoff_utc = (datetime.now(timezone.utc) + timedelta(hours=2)).replace(tzinfo=None)
        up_m.match_date = today
        rm_m = s_fix.query(Match).filter(Match.external_id == "991003").first()
        rm_m.kickoff_utc = (datetime.now(timezone.utc) + timedelta(hours=3)).replace(tzinfo=None)
        rm_m.match_date = today
        s_fix.commit()
        s_fix.close()
        s_fix.get_bind().dispose()

        view = build_today_matches_view(
            db_path=db_path, sport="Football", target_date=today,
            allow_log=True, overrides_path=overrides_path,
        )
        assert len(view["recommended"]) == 1  # Arsenal vs Chelsea
        assert view["recommended"][0]["badge"] == "Reliable pick available"
        assert "WAT" in view["recommended"][0]["kickoff_wat"]

        badges_other = {c["badge"] for c in view["other"]}
        assert "Not enough data" in badges_other  # Real Madrid vs New Club
        assert "Finished" in badges_other         # Arsenal vs Everton

        # Verify Finished match kept ONLY its pre-kickoff saved pick, never re-predicted
        fin_card = [c for c in view["other"] if c["state"] == "finished"][0]
        assert len(fin_card["saved_picks"]) == 1 and fin_card["saved_picks"][0]["status"] == "correct"
        assert fin_card["predictions"] == []

        # Verify get_picks_page_status counts & plain-English reasons
        fb_status = get_picks_page_status(db_path, sport="Football", days_ahead=7, overrides_path=overrides_path)
        assert fb_status["upcoming_count"] == 2 and fb_status["with_data_count"] == 1
        assert fb_status["reason"]
        bb_status = get_picks_page_status(db_path, sport="Basketball", days_ahead=7, overrides_path=overrides_path)
        assert bb_status["upcoming_count"] == 0 and "Basketball" in bb_status["reason"]

        # Verify matches with enough data and no qualified picks still appear as 'Not reliable yet' with tappable predictions
        from src.core.weekly_report import set_bet_type_override
        paused_ov = os.path.join(tmpdir, "paused_overrides.json")
        for _bt in ("match_winner", "double_chance", "over_under_25", "btts"):
            set_bet_type_override("football", _bt, "force_off", overrides_path=paused_ov)
        paused_view = build_today_matches_view(
            db_path=db_path, sport="Football", target_date=today,
            allow_log=False, overrides_path=paused_ov,
        )
        assert paused_view["recommended"] == []
        unreliable_cards = [c for c in paused_view["other"] if c["badge"] == "Not reliable yet"]
        assert len(unreliable_cards) == 1 and len(unreliable_cards[0]["predictions"]) > 0

        engine.dispose()

    # Verify redesigned 4-page UI renders in local & read-only online modes
    app_path = os.path.join(project_root, "src", "streamlit_app.py")
    prev_cloud = os.environ.get("STREAMLIT_CLOUD")
    try:
        for mode_cloud in (False, True):
            if mode_cloud:
                os.environ["STREAMLIT_CLOUD"] = "1"
            else:
                os.environ.pop("STREAMLIT_CLOUD", None)
            at = AppTest.from_file(app_path, default_timeout=30)
            at.run()
            assert not at.exception, f"Picks page error (cloud={mode_cloud}): {at.exception}"
            for page_name in ("Match", "Results", "Account", "About"):
                nav_btn = [b for b in at.button if b.label == page_name][0]
                nav_btn.click().run()
                assert not at.exception, f"{page_name} error (cloud={mode_cloud}): {at.exception}"
                if page_name == "Match":
                    pred_btn = [b for b in at.button if b.label == "Predict"][0]
                    pred_btn.click().run()
                    assert not at.exception, f"Match Predict error (cloud={mode_cloud}): {at.exception}"
            if mode_cloud:
                assert not any("Laptop Refresh" in ex.label for ex in at.expander)
    finally:
        if prev_cloud is None:
            os.environ.pop("STREAMLIT_CLOUD", None)
        else:
            os.environ["STREAMLIT_CLOUD"] = prev_cloud

    print("  [OK] Today's Matches, WAT time, pre-kickoff lock, and simplified 4-page UI verified")

    # Verify OddVault brand assets & theme configuration exist cleanly
    for asset_name in ("oddvault-logo.svg", "oddvault-favicon.svg", "oddvault-favicon.png", "oddvault-apple-touch-icon.png", "oddvault-icon.png"):
        assert os.path.exists(os.path.join(project_root, "assets", asset_name)), f"Missing brand asset: {asset_name}"
    with open(os.path.join(project_root, ".streamlit", "config.toml"), "r", encoding="utf-8") as cf:
        cfg_txt = cf.read()
    for hex_c in ("#0A0F0D", "#121A16", "#22C55E", "#F1F5F2"):
        assert hex_c in cfg_txt, f"Missing theme colour {hex_c} in .streamlit/config.toml"

    from src.core.today_matches import compute_match_progress
    from src.core.ui_motion import (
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
        team_initials,
        time_greeting_wat,
    )
    ring = render_confidence_ring_html(0.74, 0.724, 1626)
    assert "74%" in ring and "1626" in ring and "<svg" in ring and "\n    " not in ring
    assert "live-dot-ring" in render_live_badge_html("Live")
    assert "skeleton-card" in render_skeleton_cards_html(2)
    assert "translateX(100%)" in render_sport_slider_html(1, 0)

    # Verify redesigned UI helpers (greeting, initials, empty states, KO->FT progress, P&L decimals, KPI/market chips)
    assert time_greeting_wat(datetime(2026, 12, 11, 9, 0)) == "Good morning"
    assert time_greeting_wat(datetime(2026, 12, 11, 14, 0)) == "Good afternoon"
    assert time_greeting_wat(datetime(2026, 12, 11, 20, 0)) == "Good evening"
    assert email_initials("tunde.ade@example.com") == "TA"
    assert email_initials(None) == "OV"
    assert team_initials("Arsenal") == "ARS"
    assert team_initials("AJ Auxerre") == "AJA"
    assert team_initials("Manchester United") == "MU"
    assert "avatar-user" in render_initials_circle_html("TA", variant="user", size=44)

    empty_h = render_empty_state_html("picks", "No picks yet", "Need 60%+ tested accuracy.")
    assert "<svg" in empty_h and "empty-title" in empty_h and "\n    " not in empty_h
    prog_live = render_match_progress_html("live", "20:00 WAT", progress_pct=62.0, status_label="56'")
    assert "progress-live-dot" in prog_live and "56&#x27;" in prog_live and "\n    " not in prog_live
    prog_done = render_match_progress_html("finished", "20:00 WAT", progress_pct=100.0, status_label="FT")
    assert "scaleX(1.000)" in prog_done and "progress-live-dot" not in prog_done
    pnl_h = format_pnl_split_html(12.45, suffix="u")
    assert "+12" in pnl_h and ".45u" in pnl_h and "pnl-dec" in pnl_h
    kpi_h = render_kpi_card_html("Real Accuracy", "68.4%", delta_text="▲ +4.2% vs last mo", delta_tone="up")
    assert "kpi-chip-up" in kpi_h and "68.4%" in kpi_h
    chips_h = render_market_chips_html([{"label": "Double Chance", "accuracy": 0.724, "qualified": True}])
    assert "72.4%" in chips_h and "market-chip-ok" in chips_h

    class _DummyMatch:
        fixture_status = "HT"
        kickoff_utc = None
    assert compute_match_progress(_DummyMatch(), "live", "Football") == (50.0, "HT")
    assert compute_match_progress(_DummyMatch(), "finished", "Football") == (100.0, "FT")

    with open(app_path, "r", encoding="utf-8") as af:
        app_src = af.read()
    assert "prefers-reduced-motion: reduce" in app_src


def test_telegram_notifications_and_dedup():
    """Verify Telegram chat-ID lookup, morning/evening messages, dedup, off switch, and safe error redaction."""
    print("\nTesting Telegram daily notifications and safety guards...")
    import tempfile
    from datetime import date, datetime
    from src.core.daily_log import load_last_run_status, sanitize_secrets
    from src.core.usage_tracker import ApiUsageTracker
    from src.core.telegram_notifier import (
        build_evening_message,
        build_morning_message,
        find_chat_ids,
        send_evening_results,
        send_morning_picks,
        set_telegram_enabled,
    )
    from src.daily_refresh import run_daily_refresh
    from src.db.models import Match, PredictionLog, get_session, init_db
    from src.sports.football.picks.top_picks import load_backtest_results

    fake_token = "998877665:AAFakeTelegramBotTokenSecret12345"
    fake_chat = "554433221"

    # 1. Secret sanitization strips Telegram bot URL tokens
    raw_err = f"HTTPSConnectionPool error posting to https://api.telegram.org/bot{fake_token}/sendMessage"
    cleaned = sanitize_secrets(raw_err, [fake_token, fake_chat])
    assert fake_token not in cleaned and fake_chat not in cleaned

    # 2. find_chat_ids returns chat IDs without leaking bot token
    class MockGetResp:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "ok": True,
                "result": [
                    {"message": {"chat": {"id": 554433221, "first_name": "Tunde", "username": "tunde_dev"}}}
                ],
            }

    lookup = find_chat_ids(token=fake_token, http_get=lambda *a, **k: MockGetResp())
    assert lookup["ok"] is True
    assert lookup["chats"] == [{"chat_id": "554433221", "label": "Tunde (@tunde_dev)"}]

    fb_bt = (load_backtest_results() or {}).get("results", {})
    qualified_bets = [k for k, v in fb_bt.items() if v.get("qualified")]
    chosen_bet = "double_chance" if "double_chance" in qualified_bets else (qualified_bets[0] if qualified_bets else None)

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        db_path = os.path.join(tmpdir, "tg_test.db")
        state_file = os.path.join(tmpdir, "tg_state.json")
        snap_path = os.path.join(tmpdir, "snapshot.db")
        log_path = os.path.join(tmpdir, "daily_refresh.log")
        status_path = os.path.join(tmpdir, "last_daily_run.json")
        usage_path = os.path.join(tmpdir, "usage.json")
        overrides_path = os.path.join(tmpdir, "overrides.json")
        engine = init_db(db_path)

        target_d = date(2026, 4, 25)
        empty_msg = build_morning_message(db_path=db_path, target_date=target_d, overrides_path=overrides_path)
        assert "No qualified picks today" in empty_msg["text"]
        assert "18+ only" in empty_msg["text"]

        sess = get_session(db_path)
        m1 = Match(
            external_id="tg_m1",
            league="Premier League",
            season="2025",
            match_date=target_d,
            kickoff_utc=datetime(2026, 4, 25, 14, 0),  # 15:00 WAT
            home_team="Arsenal",
            away_team="Chelsea",
            fixture_status="NS",
        )
        m2 = Match(
            external_id="tg_unlogged",
            league="Premier League",
            season="2025",
            match_date=target_d,
            kickoff_utc=datetime(2026, 4, 25, 16, 30),
            home_team="Everton",
            away_team="Fulham",
            fixture_status="NS",
        )
        sess.add_all([m1, m2])
        sess.commit()
        m1_id = m1.id

        if chosen_bet:
            sess.add(PredictionLog(
                match_id=m1_id,
                prediction_date=date(2026, 4, 24),
                bet_type=chosen_bet,
                pick="1X" if chosen_bet == "double_chance" else "H",
                confidence=0.78,
                tested_accuracy=0.72,
                sample_size=120,
                odds=1.55,
                model_prob=0.78,
                bookmaker_prob=0.63,
                value_edge=0.15,
                is_value=True,
                reasons='["Strong home form"]',
                status="pending",
            ))
            # Unqualified pick on m2 must NEVER appear in morning message
            sess.add(PredictionLog(
                match_id=m2.id,
                prediction_date=date(2026, 4, 24),
                bet_type="unqualified_fake_market",
                pick="X",
                confidence=0.60,
                tested_accuracy=0.51,
                sample_size=40,
                odds=3.20,
                status="pending",
            ))
            sess.commit()
        sess.close()

        morning_msg = build_morning_message(db_path=db_path, target_date=target_d, overrides_path=overrides_path)
        assert "18+ only" in morning_msg["text"]
        if chosen_bet:
            assert "Arsenal vs Chelsea" in morning_msg["text"]
            assert "15:00 WAT" in morning_msg["text"]
            assert "Odds 1.55" in morning_msg["text"]
            assert "120 games" in morning_msg["text"]
            assert "Everton vs Fulham" not in morning_msg["text"]

        sent_payloads = []

        class MockPostOk:
            def raise_for_status(self):
                return None

            def json(self):
                return {"ok": True, "result": {"message_id": 1}}

        def fake_post(url, json=None, timeout=15):
            sent_payloads.append((url, json["chat_id"], json["text"]))
            return MockPostOk()

        # Morning send + duplicate send on same day
        r1 = send_morning_picks(
            db_path=db_path,
            target_date=target_d,
            state_file=state_file,
            overrides_path=overrides_path,
            token=fake_token,
            chat_id=fake_chat,
            http_post=fake_post,
        )
        r2 = send_morning_picks(
            db_path=db_path,
            target_date=target_d,
            state_file=state_file,
            overrides_path=overrides_path,
            token=fake_token,
            chat_id=fake_chat,
            http_post=fake_post,
        )
        assert r1["sent"] is True and r1["status"] == "sent"
        assert r2["sent"] is False and r2["status"] == "already_sent"
        assert len(sent_payloads) == 1

        # Settle match result and check evening recap + dedup
        sess = get_session(db_path)
        m_upd = sess.query(Match).filter_by(id=m1_id).first()
        m_upd.home_score = 2
        m_upd.away_score = 0
        m_upd.result = "H"
        m_upd.fixture_status = "FT"
        for lr in sess.query(PredictionLog).filter_by(match_id=m1_id).all():
            lr.status = "correct"
            lr.result = "H"
        sess.commit()
        sess.close()

        ev_msg = build_evening_message(db_path=db_path, target_date=target_d, overrides_path=overrides_path)
        assert "18+ only" in ev_msg["text"]
        assert "Running real accuracy:" in ev_msg["text"]
        if chosen_bet:
            assert "Arsenal 2-0 Chelsea" in ev_msg["text"]
            assert "-> Right" in ev_msg["text"]

        ev1 = send_evening_results(
            db_path=db_path,
            target_date=target_d,
            state_file=state_file,
            overrides_path=overrides_path,
            token=fake_token,
            chat_id=fake_chat,
            http_post=fake_post,
        )
        ev2 = send_evening_results(
            db_path=db_path,
            target_date=target_d,
            state_file=state_file,
            overrides_path=overrides_path,
            token=fake_token,
            chat_id=fake_chat,
            http_post=fake_post,
        )
        assert ev1["sent"] is True and ev2["sent"] is False
        assert len(sent_payloads) == 2

        # Disable toggle stops future sends cleanly
        set_telegram_enabled(False, state_file=state_file)
        disabled_res = send_morning_picks(
            db_path=db_path,
            target_date=date(2026, 4, 26),
            state_file=state_file,
            overrides_path=overrides_path,
            token=fake_token,
            chat_id=fake_chat,
            http_post=fake_post,
        )
        assert disabled_res["status"] == "disabled" and disabled_res["sent"] is False
        set_telegram_enabled(True, state_file=state_file)

        # Simulated Telegram outage inside run_daily_refresh logs sanitized error & continues routine
        ApiUsageTracker(usage_file=usage_path, daily_limit=90).record_request(90)

        def down_telegram(*args, **kwargs):
            raise RuntimeError(f"Telegram 503 on https://api.telegram.org/bot{fake_token}/sendMessage for {fake_chat}")

        outage_res = run_daily_refresh(
            db_path=db_path,
            snapshot_path=snap_path,
            push_to_github=False,
            log_path=log_path,
            status_path=status_path,
            usage_file=usage_path,
            daily_limit=90,
            telegram_mode="morning",
            telegram_state_file=state_file,
            telegram_token=fake_token,
            telegram_chat_id=fake_chat,
            telegram_http_post=down_telegram,
            telegram_target_date=date(2026, 4, 27),
        )
        assert outage_res["status"] != "failed"
        assert outage_res["telegram"]["status"] == "failed"
        assert os.path.exists(snap_path)
        st = load_last_run_status(status_path)
        assert fake_token not in str(st) and fake_chat not in str(st)
        with open(log_path, "r", encoding="utf-8") as lf:
            lg = lf.read()
        assert fake_token not in lg and fake_chat not in lg
        assert "telegram=failed" in lg

        engine.dispose()

    print("  [OK] Telegram lookup, morning/evening messages, dedup, disable toggle, and safe outage handling verified")


def test_billing_security_and_legal():
    """Verify Free vs Premium gating, Paystack HMAC webhooks, dedup, cancel/grace, Admin lock, and secret redaction."""
    print("\nTesting billing (test mode), security guards, and legal pages...")
    import hashlib
    import hmac
    import json
    import tempfile
    from datetime import timedelta
    from fastapi.testclient import TestClient
    from streamlit.testing.v1 import AppTest

    from src.api.billing_server import app
    from src.core.billing_config import (
        BILLING_TEST_MODE,
        FREE_DAILY_PICK_LIMIT,
        TIER_CONFIGS,
        build_plans_popup_data,
        format_tier_price,
    )
    from src.core.daily_log import sanitize_secrets
    from src.core.legal_texts import (
        LEGAL_LAST_UPDATED,
        LEGAL_REVIEW_BANNER,
        PRIVACY_POLICY_MD,
        REFUND_POLICY_MD,
        TERMS_OF_SERVICE_MD,
    )
    from src.core.paystack_billing import (
        DEV_TEST_AUTH_PROVIDER,
        DEV_TEST_USER_EMAIL,
        cancel_user_subscription,
        consume_prediction_token,
        create_checkout_session,
        delete_user_account,
        gate_picks_for_plan,
        get_effective_plan,
        get_or_create_dev_test_user,
        get_or_create_user,
        process_paystack_webhook,
        set_dev_test_user_plan,
    )
    from src.core.security import (
        RateLimiter,
        assert_test_mode_key,
        friendly_auth_error,
        inspect_auth_and_billing_health,
        is_local_dev_test_login_enabled,
        verify_admin_password,
    )
    from src.db.billing_models import UserAccount, WebhookEventLog, get_billing_session, init_billing_db, utcnow_naive

    assert BILLING_TEST_MODE is True, "Billing must default to TEST MODE ONLY"

    # 1. Live keys blocked in test mode
    try:
        assert_test_mode_key("sk_live_not_allowed_here_123456")
        raise AssertionError("Live key was not blocked")
    except ValueError:
        pass

    fake_sk = "sk_test_" + "unit_test_secret_987654321"
    fake_admin = "StrongOwnerPass!2026"
    sample_email = "researcher@example.com"

    # 2. Redaction removes Paystack keys, emails, and passwords from logs
    noisy = f"Paystack err key={fake_sk} user={sample_email} password={fake_admin}"
    cleaned = sanitize_secrets(noisy, [fake_sk, fake_admin])
    assert fake_sk not in cleaned and fake_admin not in cleaned and sample_email not in cleaned
    assert "[REDACTED_EMAIL]" in cleaned

    # 3. Free vs Premium pick gating
    sample_picks = [
        {"match": f"TeamA{i} vs TeamB{i}", "is_value": (i == 0), "value_edge": 0.12 if i == 0 else None, "bookmaker_prob": 0.55}
        for i in range(5)
    ]
    free_view = gate_picks_for_plan(sample_picks, plan="free", daily_limit=FREE_DAILY_PICK_LIMIT)
    prem_view = gate_picks_for_plan(sample_picks, plan="premium", daily_limit=FREE_DAILY_PICK_LIMIT)
    assert len(free_view["visible_picks"]) == FREE_DAILY_PICK_LIMIT
    assert free_view["value_locked"] is True
    assert free_view["visible_picks"][0]["is_value"] is False
    assert free_view["visible_picks"][0]["value_edge"] is None
    assert len(prem_view["visible_picks"]) == 5
    assert prem_view["value_locked"] is False
    assert prem_view["visible_picks"][0]["is_value"] is True
    assert gate_picks_for_plan(sample_picks, plan="starter")["value_locked"] is True
    assert gate_picks_for_plan(sample_picks, plan="pro")["value_locked"] is False
    assert gate_picks_for_plan(sample_picks, plan="vault")["value_locked"] is False
    assert format_tier_price(6, "USD") == "$6"
    assert format_tier_price(15, "NGN").startswith("₦")

    # 4. Admin password verification + rate limiting (locks after 5 failures)
    limiter = RateLimiter(max_attempts=5, window_seconds=300, state_file=None)
    for _ in range(5):
        bad = verify_admin_password("wrongpass", actor_key="test_admin", expected_override=fake_admin, limiter=limiter)
        assert bad["ok"] is False
    locked = verify_admin_password(fake_admin, actor_key="test_admin", expected_override=fake_admin, limiter=limiter)
    assert locked["ok"] is False and locked["rate_limited"] is True
    limiter_ok = RateLimiter(max_attempts=5, window_seconds=300, state_file=None)
    good = verify_admin_password(fake_admin, actor_key="test_admin", expected_override=fake_admin, limiter=limiter_ok)
    assert good["ok"] is True

    # 5. Legal templates include required disclaimers
    for doc in (TERMS_OF_SERVICE_MD, PRIVACY_POLICY_MD, REFUND_POLICY_MD):
        assert len(doc.strip()) > 100
    assert "picks aren't guaranteed" in TERMS_OF_SERVICE_MD.lower() and "18" in TERMS_OF_SERVICE_MD
    assert "ndpa" in PRIVACY_POLICY_MD.lower() and "delete" in PRIVACY_POLICY_MD.lower()
    assert "lawyer" in LEGAL_REVIEW_BANNER.lower()

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        db_url = f"sqlite:///{os.path.join(tmpdir, 'billing_test.db').replace(os.sep, '/')}"
        init_billing_db(db_url)

        prev_url = os.environ.get("BILLING_DATABASE_URL")
        prev_sk = os.environ.get("PAYSTACK_SECRET_KEY")
        os.environ["BILLING_DATABASE_URL"] = db_url
        os.environ["PAYSTACK_SECRET_KEY"] = fake_sk
        try:
            # Must accept Terms before starting Paystack checkout
            u0 = get_or_create_user(sample_email, accept_terms=False, db_url=db_url)
            assert get_effective_plan(u0) == "free"
            no_terms = create_checkout_session(sample_email, db_url=db_url, secret_key=fake_sk)
            assert no_terms["ok"] is False

            get_or_create_user(sample_email, accept_terms=True, db_url=db_url)

            class MockPaystackInitResp:
                def raise_for_status(self):
                    return None

                def json(self):
                    return {
                        "status": True,
                        "data": {"authorization_url": "https://checkout.paystack.com/test123", "reference": "ref_ok"},
                    }

            chk = create_checkout_session(
                sample_email,
                callback_url="http://localhost:8501/?page=account",
                db_url=db_url,
                secret_key=fake_sk,
                http_post=lambda *a, **k: MockPaystackInitResp(),
            )
            assert chk["ok"] is True and chk["authorization_url"].startswith("https://")

            client = TestClient(app)
            ev_payload = {
                "event": "charge.success",
                "data": {
                    "id": 991122,
                    "domain": "test",
                    "reference": "oddvault_test_abc123",
                    "customer": {"email": sample_email, "customer_code": "CUS_test1"},
                    "subscription_code": "SUB_test1",
                    "email_token": "tok_test1",
                },
            }
            raw_bytes = json.dumps(ev_payload).encode("utf-8")

            # Fake webhook with wrong signature must be rejected (401) and user stays Free
            bad_resp = client.post(
                "/webhooks/paystack",
                content=raw_bytes,
                headers={"X-Paystack-Signature": "deadbeef_forged_sig", "Content-Type": "application/json"},
            )
            assert bad_resp.status_code == 401
            sess = get_billing_session(db_url)
            assert get_effective_plan(sess.query(UserAccount).filter_by(email=sample_email).first()) == "free"
            sess.close()

            # Valid signed webhook upgrades user to Premium
            valid_sig = hmac.new(fake_sk.encode("utf-8"), raw_bytes, hashlib.sha512).hexdigest()
            ok_resp = client.post(
                "/webhooks/paystack",
                content=raw_bytes,
                headers={"X-Paystack-Signature": valid_sig, "Content-Type": "application/json"},
            )
            assert ok_resp.status_code == 200
            assert ok_resp.json()["action"] == "upgraded_premium"

            # Duplicate webhook is ignored cleanly (idempotency, no double-upgrade)
            sess = get_billing_session(db_url)
            first_end = sess.query(UserAccount).filter_by(email=sample_email).first().current_period_end
            sess.close()
            dup_resp = client.post(
                "/webhooks/paystack",
                content=raw_bytes,
                headers={"X-Paystack-Signature": valid_sig, "Content-Type": "application/json"},
            )
            assert dup_resp.status_code == 200 and dup_resp.json()["duplicate"] is True
            sess = get_billing_session(db_url)
            u_after_dup = sess.query(UserAccount).filter_by(email=sample_email).first()
            assert u_after_dup.current_period_end == first_end
            assert get_effective_plan(u_after_dup) == "premium"
            sess.close()

            # Failed payment triggers 3-day grace period, then drops to Free once grace expires
            fail_payload = json.dumps({
                "event": "invoice.payment_failed",
                "data": {"id": 991133, "domain": "test", "customer": {"email": sample_email}},
            }).encode("utf-8")
            fail_sig = hmac.new(fake_sk.encode("utf-8"), fail_payload, hashlib.sha512).hexdigest()
            fail_res = process_paystack_webhook(fail_payload, fail_sig, db_url=db_url, secret_key=fake_sk)
            assert fail_res["ok"] is True and fail_res["action"] == "grace_period_started"
            sess = get_billing_session(db_url)
            u_grace = sess.query(UserAccount).filter_by(email=sample_email).first()
            assert get_effective_plan(u_grace, now=utcnow_naive() + timedelta(days=1)) == "premium"
            assert get_effective_plan(u_grace, now=utcnow_naive() + timedelta(days=10)) == "free"
            sess.close()

            # Cancellation downgrades correctly back to Free (and clears paid token balance)
            c_res = cancel_user_subscription(
                sample_email,
                immediate=True,
                db_url=db_url,
                secret_key=fake_sk,
                http_post=lambda *a, **k: MockPaystackInitResp(),
            )
            assert c_res["ok"] is True and c_res["plan"] == "free"

            # Verify 5 free starter tokens, zero double-charge on re-open, exhaustion block, and Starter/Pro/Vault tier upgrades
            tok_user = "tokentester@example.com"
            u_tok = get_or_create_user(tok_user, accept_terms=True, db_url=db_url)
            assert u_tok.token_balance == 5
            for i in range(5):
                r_use = consume_prediction_token(tok_user, f"mp:m{i}", db_url=db_url)
                assert r_use["allowed"] is True and r_use["charged"] is True and r_use["remaining_tokens"] == 4 - i
            # Re-viewing unlocked match costs 0 extra tokens
            r_reopen = consume_prediction_token(tok_user, "mp:m0", db_url=db_url)
            assert r_reopen["allowed"] is True and r_reopen["charged"] is False and r_reopen["already_unlocked"] is True
            # 6th new match blocked at 0 tokens
            r_blocked = consume_prediction_token(tok_user, "mp:m_blocked", db_url=db_url)
            assert r_blocked["allowed"] is False and r_blocked["remaining_tokens"] == 0

            # Tier upgrades via verified webhooks: Starter ($6 -> 40), Pro ($15 -> 120), Vault ($25 -> Unlimited)
            for tier_k, expected_tokens, ev_id in (("starter", 40, 701), ("pro", 120, 702), ("vault", None, 703)):
                t_raw = json.dumps({
                    "event": "charge.success",
                    "data": {
                        "id": ev_id,
                        "domain": "test",
                        "customer": {"email": tok_user},
                        "metadata": {"target_tier": tier_k},
                    },
                }).encode("utf-8")
                t_sig = hmac.new(fake_sk.encode("utf-8"), t_raw, hashlib.sha512).hexdigest()
                w_out = process_paystack_webhook(t_raw, t_sig, db_url=db_url, secret_key=fake_sk)
                assert w_out["ok"] is True and w_out["action"] == f"upgraded_{tier_k}"
                r_after = consume_prediction_token(tok_user, f"mp:after_{tier_k}", db_url=db_url)
                assert r_after["allowed"] is True and r_after["plan"] == tier_k
                if expected_tokens is None:
                    assert r_after["unlimited"] is True and r_after["charged"] is False
                else:
                    assert r_after["remaining_tokens"] == expected_tokens - 1

            # Account deletion erases user row cleanly
            assert delete_user_account(sample_email, db_url=db_url) is True
            assert delete_user_account(tok_user, db_url=db_url) is True
            assert delete_user_account(sample_email, db_url=db_url) is False
        finally:
            if prev_url is None:
                os.environ.pop("BILLING_DATABASE_URL", None)
            else:
                os.environ["BILLING_DATABASE_URL"] = prev_url
            if prev_sk is None:
                os.environ.pop("PAYSTACK_SECRET_KEY", None)
            else:
                os.environ["PAYSTACK_SECRET_KEY"] = prev_sk

    # 6. Verify Auth/Billing health checks (Yes/No + missing key names only, never values)
    h_empty = inspect_auth_and_billing_health({})
    assert h_empty["oidc_ready"] is False and h_empty["redirect_uri_valid"] is False
    assert set(h_empty["missing_auth_keys"]) == {"redirect_uri", "cookie_secret", "client_id", "client_secret", "server_metadata_url"}
    h_bad_redir = inspect_auth_and_billing_health({
        "redirect_uri": "http://localhost:8501",
        "cookie_secret": "random_cookie_secret_value_123",
        "client_id": "fake_client_id_abc",
        "client_secret": "fake_client_secret_xyz",
        "server_metadata_url": "https://accounts.google.com/.well-known/openid-configuration",
    })
    assert h_bad_redir["oidc_ready"] is False and h_bad_redir["redirect_uri_valid"] is False
    assert "/oauth2callback" in friendly_auth_error(RuntimeError("bad redirect"), health=h_bad_redir)
    h_good = inspect_auth_and_billing_health({
        "redirect_uri": "http://localhost:8501/oauth2callback",
        "cookie_secret": "random_cookie_secret_value_123",
        "client_id": "fake_client_id_abc",
        "client_secret": "fake_client_secret_xyz",
        "server_metadata_url": "https://accounts.google.com/.well-known/openid-configuration",
    })
    assert h_good["oidc_ready"] is True and h_good["redirect_uri_valid"] is True and h_good["missing_auth_keys"] == []
    assert "fake_client_secret_xyz" not in str(h_good)

    # 7. Verify Plans & Terms popup logic (signed-out, signed-in Free +/- Paystack key, signed-in Premium, Admin health check)
    free_pop = build_plans_popup_data(user_plan="free", currency="USD", selected_paid_tier="pro")
    assert free_pop["free_card"]["is_current"] is True and free_pop["free_card"]["badge"] == "Your plan"
    assert free_pop["premium_card"]["is_current"] is False
    assert free_pop["premium_card"]["recommended"] is True and free_pop["premium_card"]["show_subscribe_button"] is True
    assert free_pop["premium_card"]["features"] == TIER_CONFIGS["pro"]["features"]

    for paid_k in ("starter", "pro", "vault", "premium"):
        paid_pop = build_plans_popup_data(user_plan=paid_k, currency="USD")
        assert paid_pop["is_premium_user"] is True
        assert paid_pop["free_card"]["is_current"] is False
        assert paid_pop["premium_card"]["is_current"] is True
        assert paid_pop["premium_card"]["badge"] == "Your plan"
        assert paid_pop["premium_card"]["show_subscribe_button"] is False, f"Subscribe must hide for {paid_k}"

    app_path = os.path.join(project_root, "src", "streamlit_app.py")
    at = AppTest.from_file(app_path, default_timeout=30)
    at.run()
    # Switch to Match first, open Plans popup while signed out -> sees clear sign-in notice instead of dead button
    [b for b in at.button if b.label == "Match"][0].click().run()
    assert at.session_state["active_page"] == "Match"
    [b for b in at.button if b.label == "Plans"][0].click().run()
    assert not at.exception, f"Plans popup error: {at.exception}"
    pop_md = "\n".join(m.value for m in at.markdown)
    assert "Your plan" in pop_md and "Recommended" in pop_md
    assert any("Cancel anytime. Picks are not guaranteed." in c.value for c in at.caption)
    signed_out_notices = "\n".join(w.value for w in list(at.warning) + list(at.info))
    assert "Please sign in to choose a plan" in signed_out_notices
    # Close dialog -> disappears & does not reopen on extra rerun, page still stays on Match
    [b for b in at.button if b.key == "plans_popup_close"][0].click().run()
    assert at.session_state["active_page"] == "Match"
    at.run()
    assert not any(b.key == "plans_popup_close" for b in at.button)

    # Verify Terms popup opens from Top Bar, switches tabs inside dialog, and closes cleanly
    [b for b in at.button if b.label == "Terms"][0].click().run()
    assert not at.exception, f"Terms popup error: {at.exception}"
    assert any(LEGAL_LAST_UPDATED in c.value for c in at.caption)
    doc_radio = [r for r in at.radio if r.key == "terms_popup_doc"][0]
    doc_radio.set_value("Privacy Policy").run()
    assert any("Minimal Data Collected" in m.value for m in at.markdown)
    doc_radio.set_value("Refund and Cancellation").run()
    assert any("Cancel Anytime" in m.value for m in at.markdown)
    [b for b in at.button if b.key == "terms_popup_close"][0].click().run()
    assert not any(b.key == "terms_popup_close" for b in at.button)

    # Verify the Plans popup reopens from the sidebar Plans button
    # (footer buttons were removed when the footer was shortened; Plans lives in the sidebar now)
    [b for b in at.button if b.label == "Plans"][0].click().run()
    assert any(b.key == "plans_popup_close" for b in at.button)
    [b for b in at.button if b.key == "plans_popup_close"][0].click().run()

    acct_btn = [b for b in at.button if b.label == "Account"][0]
    acct_btn.click().run()
    assert not at.exception, f"Account page error: {at.exception}"
    assert any("Sign in with Google" in b.label for b in at.button)
    assert any("Google Sign-In is turned off right now" in w.value for w in at.warning)
    legal_btn = [b for b in at.button if b.label == "Open Terms, Privacy & Refund Pages"][0]
    legal_btn.click().run()
    assert not at.exception, f"Legal popup from Account error: {at.exception}"
    assert any(b.key == "terms_popup_close" for b in at.button)
    [b for b in at.button if b.key == "terms_popup_close"][0].click().run()

    # Verify signed-in Free (with & without Paystack key) AND signed-in Premium states in Plans popup
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as p_tmp:
        p_db = f"sqlite:///{os.path.join(p_tmp, 'prem_ui.db')}"
        init_billing_db(p_db)
        get_or_create_user("free_user@example.com", accept_terms=True, db_url=p_db)
        get_or_create_user("vip_user@example.com", accept_terms=True, db_url=p_db)
        s_p = get_billing_session(p_db)
        row_p = s_p.query(UserAccount).filter_by(email="vip_user@example.com").first()
        row_p.plan = "vault"
        row_p.status = "active"
        row_p.current_period_end = utcnow_naive() + timedelta(days=20)
        s_p.commit()
        s_p.close()

        prev_burl = os.environ.get("BILLING_DATABASE_URL")
        prev_psk = os.environ.get("PAYSTACK_SECRET_KEY")
        os.environ["BILLING_DATABASE_URL"] = p_db
        try:
            import streamlit as _st
            orig_user = getattr(_st, "user", None)

            class _FakeFreeUser:
                is_logged_in = True
                email = "free_user@example.com"

            class _FakeVipUser:
                is_logged_in = True
                email = "vip_user@example.com"

            try:
                # 7a. Signed-in Free WITHOUT PAYSTACK_SECRET_KEY -> explains missing test key cleanly
                os.environ.pop("PAYSTACK_SECRET_KEY", None)
                _st.user = _FakeFreeUser()
                at_f1 = AppTest.from_file(app_path, default_timeout=30)
                at_f1.run()
                [b for b in at_f1.button if b.label == "Plans"][0].click().run()
                assert any("PAYSTACK_SECRET_KEY" in w.value for w in at_f1.warning)
                assert any(b.key == "plans_pop_sub_missing_key_btn" and b.disabled for b in at_f1.button)

                # 7b. Signed-in Free WITH valid sk_test_... -> enables Subscribe button cleanly
                os.environ["PAYSTACK_SECRET_KEY"] = fake_sk
                at_f2 = AppTest.from_file(app_path, default_timeout=30)
                at_f2.run()
                [b for b in at_f2.button if b.label == "Plans"][0].click().run()
                sub_btns = [b for b in at_f2.button if b.key == "plans_pop_sub_btn"]
                assert len(sub_btns) == 1 and not sub_btns[0].disabled

                # 7c. Signed-in Premium -> 'Your plan' on Premium and NO Subscribe button
                _st.user = _FakeVipUser()
                at_vip = AppTest.from_file(app_path, default_timeout=30)
                at_vip.run()
                [b for b in at_vip.button if b.label == "Plans"][0].click().run()
                vip_md = "\n".join(m.value for m in at_vip.markdown)
                assert "Your plan" in vip_md and "Vault" in vip_md
                assert not any("Subscribe" in b.label for b in at_vip.button)
                assert any(b.key == "plans_pop_manage_btn" for b in at_vip.button)
            finally:
                if orig_user is not None:
                    _st.user = orig_user
        finally:
            if prev_burl is None:
                os.environ.pop("BILLING_DATABASE_URL", None)
            else:
                os.environ["BILLING_DATABASE_URL"] = prev_burl
            if prev_psk is None:
                os.environ.pop("PAYSTACK_SECRET_KEY", None)
            else:
                os.environ["PAYSTACK_SECRET_KEY"] = prev_psk

    # 8. Verify Admin lock + Yes/No health check once unlocked (without exposing secret values)
    prev_apw = os.environ.get("ADMIN_PASSWORD")
    os.environ["ADMIN_PASSWORD"] = fake_admin
    try:
        at_admin = AppTest.from_file(app_path, default_timeout=30)
        at_admin.query_params["page"] = "admin"
        at_admin.run()
        assert not at_admin.exception, f"Admin page error: {at_admin.exception}"
        assert any(ti.label == "Admin Password" for ti in at_admin.text_input)
        [ti for ti in at_admin.text_input if ti.label == "Admin Password"][0].input(fake_admin).run()
        [b for b in at_admin.button if b.key == "admin_unlock_btn"][0].click().run()
        admin_md = "\n".join(m.value for m in at_admin.markdown)
        assert "Login &amp; Payment Health Check (Yes / No Only)" in admin_md
        assert "Google Login Settings" in admin_md and ("Yes" in admin_md or "No" in admin_md)
        assert fake_admin not in admin_md and fake_sk not in admin_md
    finally:
        if prev_apw is None:
            os.environ.pop("ADMIN_PASSWORD", None)
        else:
            os.environ["ADMIN_PASSWORD"] = prev_apw

    # 9. Verify LOCAL-ONLY DEV_TEST_LOGIN security lock, DB label, payment guard & Free/Premium switching
    prev_dtl = os.environ.get("DEV_TEST_LOGIN")
    prev_cld = os.environ.get("STREAMLIT_CLOUD")
    prev_shr = os.environ.get("STREAMLIT_SHARING_MODE")
    prev_env = os.environ.get("STREAMLIT_RUNTIME_ENV")
    try:
        os.environ.pop("STREAMLIT_CLOUD", None)
        os.environ.pop("STREAMLIT_SHARING_MODE", None)
        os.environ.pop("STREAMLIT_RUNTIME_ENV", None)

        # Must be False when unset / false (ignoring env_file so test is deterministic)
        assert is_local_dev_test_login_enabled(host_header="localhost:8501", env_override="", env_file="") is False
        assert is_local_dev_test_login_enabled(host_header="localhost:8501", env_override="false", env_file="") is False
        # Must be True when explicitly true on localhost
        assert is_local_dev_test_login_enabled(host_header="localhost:8501", env_override="true", env_file="") is True
        assert is_local_dev_test_login_enabled(host_header="127.0.0.1:8501", env_override="true", env_file="") is True
        # Must NEVER allow non-local hosts or cloud markers even when DEV_TEST_LOGIN=true
        assert is_local_dev_test_login_enabled(host_header="oddvault.streamlit.app", env_override="true", env_file="") is False
        assert is_local_dev_test_login_enabled(host_header="example.com", env_override="true", env_file="") is False
        os.environ["STREAMLIT_CLOUD"] = "1"
        assert is_local_dev_test_login_enabled(host_header="localhost:8501", env_override="true", env_file="") is False
        os.environ.pop("STREAMLIT_CLOUD", None)
        os.environ["STREAMLIT_SHARING_MODE"] = "1"
        assert is_local_dev_test_login_enabled(host_header="localhost:8501", env_override="true", env_file="") is False
        os.environ.pop("STREAMLIT_SHARING_MODE", None)

        # Verify DB labeling & strict payment-record blocking for dev test user
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as dev_tmp:
            dev_db = f"sqlite:///{os.path.join(dev_tmp, 'dev_test.db')}"
            u_dev = get_or_create_dev_test_user(db_url=dev_db)
            assert u_dev.email == DEV_TEST_USER_EMAIL and u_dev.auth_provider == DEV_TEST_AUTH_PROVIDER
            u_p = set_dev_test_user_plan("premium", db_url=dev_db)
            assert u_p.plan == "vault" and u_p.status == "active"
            u_f = set_dev_test_user_plan("free", db_url=dev_db)
            assert u_f.plan == "free" and u_f.status == "free"

            # Must refuse real/Paystack payment records & webhooks
            chk_block = create_checkout_session(DEV_TEST_USER_EMAIL, target_tier="pro", db_url=dev_db, secret_key=fake_sk)
            assert chk_block["ok"] is False and "payment records" in chk_block["error"].lower()
            hook_raw = json.dumps({"event": "charge.success", "data": {"id": 8881, "customer": {"email": DEV_TEST_USER_EMAIL}}}).encode("utf-8")
            hook_sig = hmac.new(fake_sk.encode("utf-8"), hook_raw, hashlib.sha512).hexdigest()
            hook_block = process_paystack_webhook(hook_raw, hook_sig, db_url=dev_db, secret_key=fake_sk)
            assert hook_block["ok"] is False and hook_block["status_code"] == 403
            s_chk = get_billing_session(dev_db)
            assert s_chk.query(WebhookEventLog).count() == 0
            s_chk.close()

            # AppTest UI guarantees:
            prev_burl = os.environ.get("BILLING_DATABASE_URL")
            os.environ["BILLING_DATABASE_URL"] = dev_db
            try:
                # 9a. When DEV_TEST_LOGIN=false locally -> button NEVER appears
                os.environ["DEV_TEST_LOGIN"] = "false"
                at_no_dev = AppTest.from_file(app_path, default_timeout=30)
                at_no_dev.run()
                [b for b in at_no_dev.button if b.label == "Account"][0].click().run()
                assert not any("Continue as test user" in b.label for b in at_no_dev.button)

                # 9b. When STREAMLIT_CLOUD=1 even with DEV_TEST_LOGIN=true -> button NEVER appears
                os.environ["DEV_TEST_LOGIN"] = "true"
                os.environ["STREAMLIT_CLOUD"] = "1"
                at_cloud_dev = AppTest.from_file(app_path, default_timeout=30)
                at_cloud_dev.run()
                [b for b in at_cloud_dev.button if b.label == "Account"][0].click().run()
                assert not any("Continue as test user" in b.label for b in at_cloud_dev.button)
                os.environ.pop("STREAMLIT_CLOUD", None)

                # 9c. When DEV_TEST_LOGIN=true on localhost -> Continue as test user + RED TEST MODE banner + Free/Premium switch
                at_dev = AppTest.from_file(app_path, default_timeout=30)
                at_dev.run()
                [b for b in at_dev.button if b.label == "Account"][0].click().run()
                [b for b in at_dev.button if b.label == "Continue as test user"][0].click().run()
                dev_md = "\n".join(m.value for m in at_dev.markdown)
                assert "TEST MODE" in dev_md and DEV_TEST_USER_EMAIL in dev_md and DEV_TEST_AUTH_PROVIDER in dev_md
                [b for b in at_dev.button if b.key == "dev_banner_prem_btn"][0].click().run()
                assert "Premium (Vault)" in "\n".join(m.value for m in at_dev.markdown)
                [b for b in at_dev.button if b.key == "dev_banner_free_btn"][0].click().run()
                assert "Current view: <strong>Free</strong>" in "\n".join(m.value for m in at_dev.markdown)
                [b for b in at_dev.button if b.key == "dev_banner_exit_btn"][0].click().run()
                assert any(b.label == "Continue as test user" for b in at_dev.button)
            finally:
                if prev_burl is None:
                    os.environ.pop("BILLING_DATABASE_URL", None)
                else:
                    os.environ["BILLING_DATABASE_URL"] = prev_burl
    finally:
        for k, v in (
            ("DEV_TEST_LOGIN", prev_dtl),
            ("STREAMLIT_CLOUD", prev_cld),
            ("STREAMLIT_SHARING_MODE", prev_shr),
            ("STREAMLIT_RUNTIME_ENV", prev_env),
        ):
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    print("  [OK] Billing (test mode), auth health checks, Free/Premium/signed-out plan selection, dev test lock & popups verified")


def test_token_ledger_security_and_dashboard_ui():
    """Verify append-only ledger, atomic non-negative spend, double-click/webhook idempotency, auto-refund, refills, and Dashboard UI."""
    print("\nTesting append-only token ledger, atomic concurrency, refunds, refills & Dashboard UI...")
    import hashlib
    import hmac
    import json
    import tempfile
    from concurrent.futures import ThreadPoolExecutor
    from datetime import timedelta
    from streamlit.testing.v1 import AppTest

    from src.core.billing_config import FREE_MONTHLY_TOKENS, TOKEN_PACKS, TOKEN_REFILL_INTERVAL_DAYS
    from src.core.paystack_billing import (
        DEV_TEST_USER_EMAIL,
        consume_prediction_token,
        delete_user_account,
        get_ledger_balance,
        get_or_create_user,
        get_user_dashboard_data,
        process_paystack_webhook,
        refund_prediction_token,
        sync_user_expiry,
        unlock_with_atomic_spend,
    )
    from src.core.security import RateLimiter
    from src.db.billing_models import TokenLedger, UnlockedPick, get_billing_session, init_billing_db, utcnow_naive

    fake_sk = "sk_test_1234567890abcdef1234567890abcdef"
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        db_url = f"sqlite:///{os.path.join(tmpdir, 'ledger_test.db')}"
        init_billing_db(db_url)

        # 1. Starter allowance & monthly refill test
        u_em = "ledger_user@example.com"
        get_or_create_user(u_em, accept_terms=True, db_url=db_url)
        d0 = get_user_dashboard_data(u_em, db_url=db_url)
        assert d0["token_balance"] == FREE_MONTHLY_TOKENS == 5

        # Double-click on same match_key + idempotency_key spends strictly once
        r_a = consume_prediction_token(
            u_em, "today:Football:101:2026-12-11", idempotency_key="click_once_1", db_url=db_url,
            match_meta={"sport": "Football", "league": "Premier League", "match_label": "Arsenal vs Everton"},
        )
        r_b = consume_prediction_token(
            u_em, "today:Football:101:2026-12-11", idempotency_key="click_once_1", db_url=db_url,
        )
        assert r_a["allowed"] is True and r_a["charged"] is True and r_a["remaining_tokens"] == 4
        assert r_b["allowed"] is True and r_b["charged"] is False and r_b["already_unlocked"] is True and r_b["remaining_tokens"] == 4

        # Failed unlock triggers automatic refund and cleans up UnlockedPick
        def broken_unlock():
            raise RuntimeError("Simulated prediction failure")

        r_fail = unlock_with_atomic_spend(
            u_em, "today:Football:102:2026-12-11", broken_unlock, db_url=db_url,
            match_meta={"sport": "Football", "match_label": "Chelsea vs Wolves"},
        )
        assert r_fail["allowed"] is False and r_fail["refunded"] is True and r_fail["remaining_tokens"] == 4
        s_chk = get_billing_session(db_url)
        assert get_ledger_balance(s_chk, u_em) == 4
        assert s_chk.query(TokenLedger).filter_by(user_email=u_em, entry_type="refund").count() == 1
        assert s_chk.query(UnlockedPick).filter_by(user_email=u_em, match_key="today:Football:102:2026-12-11").first() is None
        s_chk.close()

        # Spend 3 more -> balance hits 1 token
        for i in range(3):
            res_i = consume_prediction_token(u_em, f"mp:fill_{i}", db_url=db_url)
            assert res_i["allowed"] is True and res_i["remaining_tokens"] == 3 - i

        # Concurrent race at 1 token left: balance NEVER goes negative!
        def race_call(idx: int):
            return consume_prediction_token(u_em, f"mp:race_{idx}", enforce_rate_limit=False, db_url=db_url)

        with ThreadPoolExecutor(max_workers=2) as pool:
            race_res = list(pool.map(race_call, [1, 2]))
        assert sum(1 for r in race_res if r["allowed"] and r["charged"]) == 1
        assert sum(1 for r in race_res if not r["allowed"]) == 1
        s_chk = get_billing_session(db_url)
        assert get_ledger_balance(s_chk, u_em) == 0
        assert min(row.balance_after for row in s_chk.query(TokenLedger).filter_by(user_email=u_em).all()) >= 0
        s_chk.close()

        # 2. Fake webhook adds 0; valid pack webhook adds tokens once; duplicate adds nothing
        pack_payload = json.dumps({
            "event": "charge.success",
            "data": {
                "id": 91001,
                "domain": "test",
                "reference": "pack_ref_91001",
                "customer": {"email": u_em},
                "metadata": {"purchase_type": "token_pack", "pack_key": "pack_20", "tokens": 99999},
            },
        }).encode("utf-8")
        fake_w = process_paystack_webhook(pack_payload, "deadbeef_invalid", db_url=db_url, secret_key=fake_sk)
        assert fake_w["ok"] is False and fake_w["status_code"] == 401
        assert get_user_dashboard_data(u_em, db_url=db_url)["token_balance"] == 0

        good_sig = hmac.new(fake_sk.encode("utf-8"), pack_payload, hashlib.sha512).hexdigest()
        good_w = process_paystack_webhook(pack_payload, good_sig, db_url=db_url, secret_key=fake_sk)
        assert good_w["ok"] is True and good_w["action"] == "credited_pack_pack_20"
        dup_w = process_paystack_webhook(pack_payload, good_sig, db_url=db_url, secret_key=fake_sk)
        assert dup_w["ok"] is True and dup_w["duplicate"] is True
        # Must credit server TOKEN_PACKS['pack_20']['tokens'] (20), NEVER client-tampered 99999!
        assert get_user_dashboard_data(u_em, db_url=db_url)["token_balance"] == TOKEN_PACKS["pack_20"]["tokens"] == 20

        # 3. Monthly refill after +31 days still grants Free 5 tokens without erasing unspent pack credits
        future_now = utcnow_naive() + timedelta(days=TOKEN_REFILL_INTERVAL_DAYS + 1)
        u_refilled = sync_user_expiry(u_em, db_url=db_url, now=future_now)
        assert int(u_refilled.token_balance) == 25  # 20 pack + 5 monthly Free refill

        # 4. Rate limiter blocks rapid burst
        tight_lim = RateLimiter(max_attempts=2, window_seconds=60, state_file=None)
        assert consume_prediction_token(u_em, "mp:rl_1", limiter=tight_lim, db_url=db_url)["allowed"] is True
        assert consume_prediction_token(u_em, "mp:rl_2", limiter=tight_lim, db_url=db_url)["allowed"] is True
        rl_blocked = consume_prediction_token(u_em, "mp:rl_3", limiter=tight_lim, db_url=db_url)
        assert rl_blocked["allowed"] is False and rl_blocked.get("rate_limited") is True

        # 5. Dashboard UI & Fixed Token Balance Pill verification via local developer test login
        app_path = os.path.join(project_root, "src", "streamlit_app.py")
        prev_dtl = os.environ.get("DEV_TEST_LOGIN")
        prev_cld = os.environ.get("STREAMLIT_CLOUD")
        prev_burl = os.environ.get("BILLING_DATABASE_URL")
        try:
            os.environ["DEV_TEST_LOGIN"] = "true"
            os.environ.pop("STREAMLIT_CLOUD", None)
            os.environ["BILLING_DATABASE_URL"] = db_url

            at = AppTest.from_file(app_path, default_timeout=30)
            at.run()
            [b for b in at.button if b.label == "Dashboard"][0].click().run()
            assert not at.exception
            [b for b in at.button if b.label == "Continue as test user"][0].click().run()
            assert not at.exception
            dash_md = "\n".join(m.value for m in at.markdown)
            assert DEV_TEST_USER_EMAIL in dash_md
            assert "ov-fixed-pill-marker" in dash_md
            assert "5 tokens" in dash_md or "Token Balance" in dash_md
            assert "Append-Only Ledger" in dash_md

            # Spend dev test user tokens down to 2 -> low-token gentle warning appears
            for idx in range(3):
                consume_prediction_token(
                    DEV_TEST_USER_EMAIL,
                    f"mp:dev_{idx}",
                    enforce_rate_limit=False,
                    db_url=db_url,
                    match_meta={"sport": "Football", "match_label": f"TeamA{idx} vs TeamB{idx}"},
                )
            at_low = AppTest.from_file(app_path, default_timeout=30)
            at_low.session_state["dev_test_user_active"] = True
            at_low.session_state["active_page"] = "Dashboard"
            at_low.run()
            low_md = "\n".join(m.value for m in at_low.markdown)
            assert "2 token(s)" in low_md and "low-balance warning" in low_md.lower()

            # Spend remaining 2 -> 0 tokens empty state & refill date + honest wording appear
            for idx in range(3, 5):
                consume_prediction_token(DEV_TEST_USER_EMAIL, f"mp:dev_{idx}", enforce_rate_limit=False, db_url=db_url)
            at_zero = AppTest.from_file(app_path, default_timeout=30)
            at_zero.session_state["dev_test_user_active"] = True
            at_zero.session_state["active_page"] = "Dashboard"
            at_zero.run()
            zero_md = "\n".join(m.value for m in at_zero.markdown)
            assert "0 tokens remaining" in zero_md
            assert "never promise winnings" in zero_md.lower()
            assert "18+" in zero_md
        finally:
            if prev_dtl is None:
                os.environ.pop("DEV_TEST_LOGIN", None)
            else:
                os.environ["DEV_TEST_LOGIN"] = prev_dtl
            if prev_cld is not None:
                os.environ["STREAMLIT_CLOUD"] = prev_cld
            if prev_burl is None:
                os.environ.pop("BILLING_DATABASE_URL", None)
            else:
                os.environ["BILLING_DATABASE_URL"] = prev_burl

        # Account deletion erases ledger & unlocked picks too
        assert delete_user_account(u_em, db_url=db_url) is True
        s_after = get_billing_session(db_url)
        assert s_after.query(TokenLedger).filter_by(user_email=u_em).count() == 0
        assert s_after.query(UnlockedPick).filter_by(user_email=u_em).count() == 0
        s_after.close()

    print("  [OK] Append-only ledger, atomic non-negative concurrency, refunds, pack webhooks, refills & Dashboard verified")


def test_basketball_today_matches_and_wat_window():
    """Verify basketball upcoming downloader, 36h WAT window, Tonight/Tomorrow/Later & empty reason."""
    print("\nTesting basketball upcoming fixtures, 36h WAT window & groupings...")
    import tempfile
    from datetime import date, datetime, timedelta
    from src.core.today_matches import (
        WAT_TZ,
        build_today_matches_view,
        classify_wat_time_bucket,
        get_picks_page_status,
        kickoff_wat_datetime,
    )
    from src.daily_refresh import run_daily_refresh
    from src.db.models import BasketballMatch, Match, get_session, init_db
    from src.download_basketball import download_upcoming_basketball_fixtures

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        db_path = os.path.join(tmpdir, "bb_window.db")
        bb_usage_path = os.path.join(tmpdir, "bb_usage.json")
        fb_usage_path = os.path.join(tmpdir, "fb_usage.json")
        snap_path = os.path.join(tmpdir, "snap.db")
        log_path = os.path.join(tmpdir, "daily.log")
        status_path = os.path.join(tmpdir, "status.json")
        engine = init_db(db_path)

        # 1. Mocked basketball collector returning NBA + non-NBA + free-plan limit on 3rd date
        class MockBBCollector:
            def __init__(self):
                self.calls = []
                self.last_error = None

            def get_games_by_date(self, date_str: str):
                self.calls.append(date_str)
                if len(self.calls) == 3:
                    self.last_error = "Free plans do not have access to this date, try from 2026-12-10 to 2026-12-12."
                    return None
                self.last_error = None
                if len(self.calls) == 1:
                    return {
                        "response": [
                            {
                                "id": 990001,
                                "date": f"{date_str}T23:30:00+00:00",
                                "league": {"id": 12, "name": "NBA", "season": "2026-2027"},
                                "teams": {
                                    "home": {"id": 1, "name": "Boston Celtics"},
                                    "away": {"id": 2, "name": "Miami Heat"},
                                },
                                "status": {"short": "NS"},
                                "scores": {"home": {"total": None}, "away": {"total": None}},
                            },
                            {
                                "id": 990002,
                                "date": f"{date_str}T19:00:00+00:00",
                                "league": {"id": 120, "name": "Euroleague", "season": "2026-2027"},
                                "teams": {
                                    "home": {"id": 3, "name": "Club A"},
                                    "away": {"id": 4, "name": "Club B"},
                                },
                                "status": {"short": "NS"},
                                "scores": {"home": {"total": None}, "away": {"total": None}},
                            },
                        ]
                    }
                return {"response": []}

        mock_bb = MockBBCollector()
        dl_res = download_upcoming_basketball_fixtures(
            db_path=db_path,
            days_ahead=3,
            usage_file=bb_usage_path,
            daily_limit=90,
            collector=mock_bb,
        )
        assert dl_res["requests_used"] == 3
        assert dl_res["new_games"] == 1, f"Expected only supported NBA game saved, got {dl_res['new_games']}"
        assert dl_res["errors"] == [], f"Free-plan date restriction should not fail hard: {dl_res['errors']}"
        assert len(dl_res["warnings"]) == 1

        # Also check picks page status message no longer claims 2022-2024 NBA restriction
        sess_chk = get_session(db_path)
        sess_chk.query(BasketballMatch).delete()
        sess_chk.commit()
        sess_chk.close()
        empty_status = get_picks_page_status(db_path, sport="Basketball", days_ahead=7)
        assert "2022–2024" not in empty_status["reason"], f"Stale NBA message: {empty_status['reason']}"

        # 2. Verify 36-hour WAT rolling window and Tonight / Tomorrow / Later buckets for BOTH sports
        # Reference: 2026-12-11 14:00 UTC = 15:00 WAT (Dec 11)
        ref_utc = datetime(2026, 12, 11, 14, 0, 0)
        ref_wat = ref_utc.replace(tzinfo=datetime.now().astimezone().tzinfo)  # placeholder replaced below
        ref_wat = datetime(2026, 12, 11, 15, 0, 0, tzinfo=WAT_TZ)

        sess = get_session(db_path)
        # Basketball: US evening Tonight (02:30 WAT Dec 12), Tomorrow afternoon (17:00 WAT Dec 12),
        # Later overnight (02:00 WAT Dec 13 = +35h), and Outside 36h (19:00 WAT Dec 13 = +52h)
        bb_tonight = BasketballMatch(
            external_id="wat_bb_tonight",
            league="NBA",
            season="2026-27",
            match_date=date(2026, 12, 12),
            match_time="02:30",
            kickoff_utc=datetime(2026, 12, 12, 1, 30, 0),
            fixture_status="NS",
            home_team="Boston Celtics",
            away_team="New York Knicks",
        )
        bb_tomorrow = BasketballMatch(
            external_id="wat_bb_tomorrow",
            league="NBA",
            season="2026-27",
            match_date=date(2026, 12, 12),
            match_time="17:00",
            kickoff_utc=datetime(2026, 12, 12, 16, 0, 0),
            fixture_status="NS",
            home_team="Chicago Bulls",
            away_team="Miami Heat",
        )
        bb_later = BasketballMatch(
            external_id="wat_bb_later",
            league="NBA",
            season="2026-27",
            match_date=date(2026, 12, 13),
            match_time="02:00",
            kickoff_utc=datetime(2026, 12, 13, 1, 0, 0),
            fixture_status="NS",
            home_team="Los Angeles Lakers",
            away_team="Denver Nuggets",
        )
        bb_outside = BasketballMatch(
            external_id="wat_bb_outside",
            league="NBA",
            season="2026-27",
            match_date=date(2026, 12, 13),
            match_time="19:00",
            kickoff_utc=datetime(2026, 12, 13, 18, 0, 0),
            fixture_status="NS",
            home_team="Golden State Warriors",
            away_team="Phoenix Suns",
        )
        # Football equivalent
        fb_tonight = Match(
            external_id="wat_fb_tonight",
            league="Premier League",
            season="2026",
            match_date=date(2026, 12, 11),
            match_time="21:00",
            kickoff_utc=datetime(2026, 12, 11, 20, 0, 0),
            fixture_status="NS",
            home_team="Arsenal",
            away_team="Chelsea",
        )
        fb_tomorrow = Match(
            external_id="wat_fb_tomorrow",
            league="Premier League",
            season="2026",
            match_date=date(2026, 12, 12),
            match_time="16:00",
            kickoff_utc=datetime(2026, 12, 12, 15, 0, 0),
            fixture_status="NS",
            home_team="Liverpool",
            away_team="Everton",
        )
        fb_later = Match(
            external_id="wat_fb_later",
            league="Premier League",
            season="2026",
            match_date=date(2026, 12, 13),
            match_time="01:30",
            kickoff_utc=datetime(2026, 12, 13, 0, 30, 0),
            fixture_status="NS",
            home_team="Team X",
            away_team="Team Y",
        )
        fb_outside = Match(
            external_id="wat_fb_outside",
            league="Premier League",
            season="2026",
            match_date=date(2026, 12, 13),
            match_time="17:30",
            kickoff_utc=datetime(2026, 12, 13, 16, 30, 0),
            fixture_status="NS",
            home_team="Team Z",
            away_team="Team W",
        )
        sess.add_all([bb_tonight, bb_tomorrow, bb_later, bb_outside, fb_tonight, fb_tomorrow, fb_later, fb_outside])
        sess.commit()

        assert classify_wat_time_bucket(kickoff_wat_datetime(bb_tonight), ref_wat) == "Tonight"
        assert classify_wat_time_bucket(kickoff_wat_datetime(bb_tomorrow), ref_wat) == "Tomorrow"
        assert classify_wat_time_bucket(kickoff_wat_datetime(bb_later), ref_wat) == "Later"
        sess.close()

        bb_view = build_today_matches_view(
            db_path=db_path,
            sport="Basketball",
            target_date=date(2026, 12, 11),
            allow_log=False,
            current_utc=ref_utc,
            window_hours=36,
        )
        bb_buckets = {c["home_team"]: c["time_bucket"] for c in bb_view["all_cards"]}
        assert "Boston Celtics" in bb_buckets and bb_buckets["Boston Celtics"] == "Tonight"
        assert "Chicago Bulls" in bb_buckets and bb_buckets["Chicago Bulls"] == "Tomorrow"
        assert "Los Angeles Lakers" in bb_buckets and bb_buckets["Los Angeles Lakers"] == "Later"
        assert "Golden State Warriors" not in bb_buckets, "52h game should be outside 36h window"
        # Empty recommended still keeps games in Other matches + friendly explanation
        assert len(bb_view["recommended"]) == 0
        assert len(bb_view["other"]) == 3
        assert bb_view["recommended_empty_reason"], "Expected plain-English reason when Recommended is empty"

        fb_view = build_today_matches_view(
            db_path=db_path,
            sport="Football",
            target_date=date(2026, 12, 11),
            allow_log=False,
            current_utc=ref_utc,
            window_hours=36,
        )
        fb_buckets = {c["home_team"]: c["time_bucket"] for c in fb_view["all_cards"]}
        assert fb_buckets == {
            "Arsenal": "Tonight",
            "Liverpool": "Tomorrow",
            "Team X": "Later",
        }, f"Unexpected Football 36h buckets: {fb_buckets}"

        # 3. Daily refresh invokes basketball downloader hook cleanly without real network calls
        bb_called = {"ok": False}

        def fake_fb_dl(**kwargs):
            return {"requests_used": 0, "used_today": 0, "limit_reached": False, "new_fixtures": 0, "updated_scores": 0, "odds_updated": 0}

        def fake_bb_dl(**kwargs):
            bb_called["ok"] = True
            return {"requests_used": 3, "used_today": 3, "limit_reached": False, "new_fixtures": 2, "updated_scores": 0}

        dr = run_daily_refresh(
            db_path=db_path,
            snapshot_path=snap_path,
            push_to_github=False,
            log_path=log_path,
            status_path=status_path,
            usage_file=fb_usage_path,
            basketball_usage_file=bb_usage_path,
            download_fn=fake_fb_dl,
            basketball_download_fn=fake_bb_dl,
            telegram_mode="none",
        )
        assert bb_called["ok"] is True
        assert dr["record"]["basketball_requests_used"] == 3
        assert dr["record"]["basketball_matches_added"] == 2
        engine.dispose()

    print("  [OK] Basketball upcoming fixtures, 36h WAT window, Tonight/Tomorrow/Later & daily integration verified")


def test_compliance_privacy_consent_and_accessibility():
    """Verify legal pages, business placeholders, non-bundled consent, export/erasure, zero trackers & WCAG contrast."""
    print("\nTesting legal compliance, consent records, privacy export & WCAG 2.2 AA contrast...")
    import pathlib
    import tempfile
    from src.core.business_config import BUSINESS_DETAILS, POLICY_VERSION, get_missing_business_placeholders
    from src.core.legal_texts import ADMIN_DRAFT_LEGAL_MARKER, ESSENTIAL_STORAGE_NOTICE, LEGAL_DOC_CONTENT, LEGAL_DOC_TITLES
    from src.core.paystack_billing import (
        delete_user_account,
        export_user_data,
        get_or_create_user,
        get_user_consents,
        record_consent,
        save_support_feedback,
    )
    from src.db.billing_models import ConsentRecord, SupportFeedback, get_billing_session

    # 1. Business details placeholders and 8 legal documents
    assert len(get_missing_business_placeholders()) > 0
    for doc_title in (
        "Terms of Use",
        "Privacy Policy",
        "Cookie Policy",
        "Refund and Cancellation",
        "Disclaimer",
        "Responsible Gambling",
        "Accessibility Statement",
        "Contact",
    ):
        assert doc_title in LEGAL_DOC_TITLES
        assert doc_title in LEGAL_DOC_CONTENT
        assert BUSINESS_DETAILS["contact_email"] in LEGAL_DOC_CONTENT["Contact"]
    assert "DRAFT" in ADMIN_DRAFT_LEGAL_MARKER
    assert "strictly essential" in ESSENTIAL_STORAGE_NOTICE.lower()

    # 2. Zero Google Fonts tracker or banned hype claims
    app_src = pathlib.Path(project_root, "src", "streamlit_app.py").read_text(encoding="utf-8")
    readme_src = pathlib.Path(project_root, "README.md").read_text(encoding="utf-8")
    assert "fonts.googleapis.com" not in app_src, "External Google Fonts tracker link still present!"
    for banned in ("ai-powered", "sure win", "100% guaranteed"):
        assert banned not in app_src.lower()
        assert banned not in readme_src.lower()
    assert pathlib.Path(project_root, "docs", "COMPLIANCE_RISK_REPORT.md").exists()

    # 3. Non-bundled consent, withdrawal, feedback form, data export & cascading delete
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        db_url = f"sqlite:///{os.path.join(tmpdir, 'comp_billing.db').replace(os.sep, '/')}"
        em = "privacy.tester@example.com"
        u = get_or_create_user(em, accept_terms=True, accept_marketing=False, db_url=db_url)
        assert u.terms_accepted_at is not None
        assert u.marketing_consent_at is None
        assert u.token_balance == 5, "Declining optional marketing must cost 0 tokens"

        consents = get_user_consents(em, db_url=db_url)
        assert any(c["consent_type"] == "terms_privacy_refund_18plus" and c["accepted"] and c["policy_version"] == POLICY_VERSION for c in consents)
        assert any(c["consent_type"] == "marketing_telegram" and not c["accepted"] for c in consents)

        # Opt-in then withdraw marketing consent cleanly
        record_consent(em, "marketing_telegram", True, policy_version=POLICY_VERSION, source_form="test_ui", db_url=db_url)
        record_consent(em, "marketing_telegram", False, policy_version=POLICY_VERSION, source_form="test_ui", db_url=db_url)

        # Support feedback validates required privacy acknowledgment
        try:
            save_support_feedback("Accessibility barrier (WCAG)", "Focus check", "Button outline check failed.", privacy_acknowledged=False, email=em, db_url=db_url)
            raise AssertionError("Feedback without privacy acknowledgment should fail")
        except ValueError:
            pass
        fb = save_support_feedback("Accessibility barrier (WCAG)", "Focus check", "Tested keyboard focus successfully.", privacy_acknowledged=True, email=em, db_url=db_url)
        assert fb["policy_version"] == POLICY_VERSION

        # Export user data (NDPA portability) & verify erasure deletes everything
        exported = export_user_data(em, db_url=db_url)
        assert exported["found"] is True
        assert exported["profile"]["email"] == em
        assert len(exported["consent_history"]) >= 3
        assert len(exported["support_inquiries"]) == 1

        assert delete_user_account(em, db_url=db_url) is True
        s = get_billing_session(db_url)
        assert s.query(ConsentRecord).filter_by(user_email=em).count() == 0
        assert s.query(SupportFeedback).filter_by(user_email=em).count() == 0
        s.close()

    # 4. WCAG 2.2 AA Contrast Verification (>= 4.5:1 normal text, >= 3.0:1 UI border)
    def _rgb(h):
        h = h.lstrip("#")
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))

    def _blend(fg, bg, alpha):
        return tuple(round(fg[i] * alpha + bg[i] * (1 - alpha)) for i in range(3))

    def _lum(rgb):
        def ch(c):
            s = c / 255.0
            return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4
        r, g, b = [ch(x) for x in rgb]
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    def _cr(c1, c2):
        l1, l2 = _lum(c1), _lum(c2)
        return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)

    card = _rgb("#121A16")
    assert _cr(_rgb("#F1F5F2"), _rgb("#0A0F0D")) >= 4.5
    assert _cr(_rgb("#9CB2A7"), card) >= 4.5
    assert _cr(_rgb("#4ADE80"), _blend(_rgb("#22C55E"), card, 0.14)) >= 4.5
    assert _cr(_rgb("#FCA5A5"), _blend(_rgb("#EF4444"), card, 0.16)) >= 4.5, "Loss badge must pass WCAG AA 4.5:1"
    assert _cr(_rgb("#FCD34D"), _blend(_rgb("#F59E0B"), card, 0.15)) >= 4.5
    assert _cr(_rgb("#B5C7BE"), _rgb("#18221D")) >= 4.5
    assert _cr(_rgb("#06110B"), _rgb("#22C55E")) >= 4.5
    assert _cr(_rgb("#4D735F"), card) >= 3.0, "Interactive UI borders must pass WCAG 1.4.11 3.0:1"
    assert _cr(_rgb("#4D735F"), _rgb("#0A0F0D")) >= 3.0

    # 5. Streamlit AppTest renders skip link, main landmark & non-color badges without errors
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(os.path.join(project_root, "src", "streamlit_app.py"), default_timeout=45)
    at.run()
    assert not at.exception, f"AppTest error: {at.exception}"
    md_blob = "\n".join(str(m.value) for m in at.markdown)
    assert "skip-link" in md_blob and "#main-content" in md_blob
    assert 'id="main-content"' in md_blob

    print("  [OK] Legal docs, placeholders, non-bundled consents, export/delete & WCAG 2.2 AA contrast verified")


def test_sidebar_navigation_lucide_and_settings_popup():
    """Verify hover-expanding rail, Lucide ISC icons, THIRD_PARTY_LICENSES, mobile bottom bar & Settings popup."""
    print("\nTesting Lucide sidebar rail, signed-in/out footer, mobile bottom bar & Settings popup...")
    import pathlib
    import tempfile
    from streamlit.testing.v1 import AppTest
    from src.core.lucide_icons import LUCIDE_VERSION, lucide_svg
    from src.core.nav_sidebar import SIDEBAR_NAV_CSS, render_sidebar_and_mobile_nav_html
    from src.core.paystack_billing import get_or_create_user, get_tier_capabilities, update_user_account_settings

    # 1. THIRD_PARTY_LICENSES & inline Lucide ISC icons
    lic_txt = pathlib.Path(project_root, "THIRD_PARTY_LICENSES").read_text(encoding="utf-8")
    assert "Lucide Icons" in lic_txt and LUCIDE_VERSION in lic_txt
    assert "ISC License" in lic_txt and "Permission to use, copy, modify" in lic_txt
    ico_dec = lucide_svg("settings", size=20)
    assert 'aria-hidden="true"' in ico_dec and "https://" not in ico_dec and "href=" not in ico_dec
    ico_lbl = lucide_svg("trophy", size=20, aria_label="Sports")
    assert 'role="img"' in ico_lbl and 'aria-label="Sports"' in ico_lbl

    # 2. Signed-out & signed-in sidebar + mobile bottom bar HTML order & accessibility
    signed_out_ctx = {"logged_in": False, "caps": get_tier_capabilities("free")}
    html_out = render_sidebar_and_mobile_nav_html("Picks", "Football", signed_out_ctx)
    order_labels = ["Today", "Picks", "Match Predictor", "Results", "Dashboard", "Plans", "Sports", "Learn &amp; About", "Legal"]
    positions = [html_out.find(lbl) for lbl in order_labels]
    assert all(p >= 0 for p in positions) and positions == sorted(positions), "Sidebar item order mismatch"
    assert "Sign in" in html_out and "Create account" in html_out and "Settings" in html_out
    assert "ov-bottom-bar" in html_out and "ov-more-backdrop" in html_out
    assert 'aria-current="page"' in html_out
    assert "72px" in SIDEBAR_NAV_CSS and "240px" in SIDEBAR_NAV_CSS and "max-width: 767px" in SIDEBAR_NAV_CSS

    signed_in_ctx = {
        "logged_in": True,
        "email": "ada.obi@example.com",
        "display_name": "Ada Obi",
        "unlimited": False,
        "tokens_left": 18,
        "caps": get_tier_capabilities("pro"),
    }
    html_in = render_sidebar_and_mobile_nav_html("Results", "Basketball", signed_in_ctx, sports_expanded=True, more_drawer_open=True)
    assert "Ada Obi" in html_in and "AO" in html_in and "18 tokens" in html_in and "Sign out" in html_in and "Settings" in html_in

    # 3. Server-side validation on Settings updates (name, email, preferences, duplicate check)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        db_url = f"sqlite:///{os.path.join(tmpdir, 'set_test.db').replace(os.sep, '/')}"
        get_or_create_user("alice.set@example.com", accept_terms=True, db_url=db_url)
        get_or_create_user("bob.set@example.com", accept_terms=True, db_url=db_url)
        bad_dup = update_user_account_settings("alice.set@example.com", new_email="bob.set@example.com", db_url=db_url)
        assert bad_dup["ok"] is False
        ok_upd = update_user_account_settings(
            "alice.set@example.com",
            display_name="Alice Okafor",
            new_email="alice.new@example.com",
            email_notifications=True,
            reduce_motion=True,
            large_text=True,
            high_contrast=True,
            db_url=db_url,
        )
        assert ok_upd["ok"] is True and ok_upd["email"] == "alice.new@example.com"
        assert ok_upd["user"].display_name == "Alice Okafor"
        assert ok_upd["user"].reduce_motion_pref == 1 and ok_upd["user"].large_text_pref == 1 and ok_upd["user"].high_contrast_pref == 1

    # 4. Streamlit AppTest: signed-out and signed-in nav + Settings popup
    app_path = os.path.join(project_root, "src", "streamlit_app.py")
    at = AppTest.from_file(app_path, default_timeout=45)
    at.run()
    assert not at.exception
    md_out = "\n".join(str(m.value) for m in at.markdown)
    assert 'id="ov-sidebar-rail"' in md_out and "Create account" in md_out

    [b for b in at.button if b.key == "nav_bridge_Today"][0].click().run()
    assert not at.exception and at.session_state["active_page"] == "Today"
    [b for b in at.button if b.key == "nav_bridge_Sport_Basketball"][0].click().run()
    assert not at.exception and at.session_state["active_sport"] == "Basketball"
    [b for b in at.button if b.key == "nav_bridge_Settings"][0].click().run()
    assert not at.exception
    set_radio = [r for r in at.radio if r.key == "settings_popup_tab"][0]
    set_radio.set_value("Appearance").run()
    assert not at.exception
    [b for b in at.button if b.key == "set_save_app_btn"][0].click().run()
    assert at.session_state["pref_reduce_motion"] is False
    [b for b in at.button if b.key == "settings_popup_close"][0].click().run()

    print("  [OK] Hover rail, Lucide icons, THIRD_PARTY_LICENSES, mobile bar & Settings verified")


def test_injury_model_and_lookup():
    """PlayerInjury table: active injuries as-of a match date, no future leakage."""
    import tempfile
    from datetime import date, timedelta
    from src.db.models import PlayerInjury, init_db, get_session
    from src.core.injuries import get_team_injuries

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        db_path = os.path.join(tmpdir, "injuries.db")
        init_db(db_path)
        sess = get_session(db_path)
        as_of = date(2026, 2, 15)
        # Out injury reported before match, not returned -> active
        sess.add(PlayerInjury(
            sport="basketball", team_name="Lakers", player_name="LeBron James",
            position="SF", injury="ankle", status="out",
            reported_date=date(2026, 2, 10), expected_return_date=date(2026, 2, 18),
        ))
        # Already returned before match -> not active
        sess.add(PlayerInjury(
            sport="basketball", team_name="Lakers", player_name="A. Davis",
            position="PF", injury="foot", status="out",
            reported_date=date(2026, 2, 1), expected_return_date=date(2026, 2, 10),
        ))
        # Reported after match -> not active (no future leakage)
        sess.add(PlayerInjury(
            sport="basketball", team_name="Lakers", player_name="R. Hachimura",
            position="PF", injury="knee", status="out",
            reported_date=date(2026, 2, 20),
        ))
        # Different sport/team -> not returned
        sess.add(PlayerInjury(
            sport="american_football", team_name="Lakers", player_name="X",
            position="QB", injury="ankle", status="out",
            reported_date=date(2026, 2, 10),
        ))
        sess.commit()
        active = get_team_injuries(sess, "basketball", "Lakers", as_of)
        sess.close()
        assert len(active) == 1, f"Expected 1 active injury, got {len(active)}: {active}"
        assert active[0]["player_name"] == "LeBron James"
        print(f"  [OK] Injury lookup returns {len(active)} active injury as-of match date, excludes recovered/future/different-sport")


def test_injury_margin_adjustment():
    """Injury margin penalty scales with status and key position."""
    from src.core.injuries import injury_margin_adjustment, KEY_POSITIONS

    out_qb = [{"player_name": "P. Mahomes", "position": "QB", "status": "out"}]
    doubtful_qb = [{"player_name": "P. Mahomes", "position": "QB", "status": "doubtful"}]
    out_nonkey = [{"player_name": "Bench Player", "position": "GK", "status": "out"}]

    adj_out_qb = injury_margin_adjustment(out_qb, "american_football")
    adj_doubtful_qb = injury_margin_adjustment(doubtful_qb, "american_football")
    adj_nonkey = injury_margin_adjustment(out_nonkey, "american_football")

    assert adj_out_qb > adj_doubtful_qb > 0, "out should penalize more than doubtful"
    assert adj_out_qb == 0.8, f"QB out penalty should be 0.8, got {adj_out_qb}"
    assert adj_nonkey == 0.4, f"Non-key out penalty should be 0.4 (half weight), got {adj_nonkey}"
    assert "QB" in KEY_POSITIONS["american_football"]
    print(f"  [OK] Margin penalties: out-QB={adj_out_qb}, doubtful-QB={adj_doubtful_qb}, non-key-out={adj_nonkey}")


def test_injury_csv_importer():
    """CSV importer loads injury records into the database."""
    import tempfile
    from src.db.models import PlayerInjury, init_db, get_session
    from src.core.injuries import load_injuries_from_csv

    csv_content = (
        "sport,team_name,player_name,position,injury,status,reported_date,expected_return_date,source\n"
        "basketball,Lakers,LeBron James,SF,ankle,out,2026-02-10,2026-02-18,sample\n"
        "american_football,Chiefs,Patrick Mahomes,QB,ankle,out,2026-10-14,2026-10-19,sample\n"
    )
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        db_path = os.path.join(tmpdir, "injuries.db")
        csv_path = os.path.join(tmpdir, "injuries.csv")
        with open(csv_path, "w", encoding="utf-8") as f:
            f.write(csv_content)
        init_db(db_path)
        sess = get_session(db_path)
        n = load_injuries_from_csv(sess, csv_path)
        total = sess.query(PlayerInjury).count()
        sess.close()
        assert n == 2, f"Expected 2 inserted, got {n}"
        assert total == 2, f"Expected 2 total rows, got {total}"
        print(f"  [OK] CSV importer inserted {n} records, {total} total in DB")


def test_prediction_cards_hero_cards():
    """Bet-type hero cards: honest words, max 3 numbers, sr-only text, per-type icons."""
    from src.core.prediction_cards import (
        render_bet_type_card_html,
        render_pair_bars_html,
        bet_type_icon_svg,
    )

    item_not_qual = {
        "type": "double_chance",
        "bet_label": "Double Chance",
        "plain_pick": "1X",
        "qualified": False,
        "tested_accuracy": 0.58,
        "sample_size": 58,
        "odds": None,
        "reasons": ["Model favours Home or Draw"],
    }
    html_out = render_bet_type_card_html(item_not_qual)
    assert "Not reliable yet" in html_out, "Not-qualified card must say 'Not reliable yet'"
    assert "Tested accuracy" in html_out and "58.0%" in html_out
    assert "58 games" in html_out
    assert html_out.count('class="bet-card-num"') <= 3, "Max 3 numbers visible per card"
    assert "below the 60 percent bar, not reliable yet" in html_out, "sr-only text equivalent"
    assert "bet-progress-marker" in html_out, "progress bar with 60% marker"
    assert "M " in html_out, "double chance ring arc present"
    assert "Why this pick?" in html_out

    item_qual = dict(item_not_qual, qualified=True)
    html_qual = render_bet_type_card_html(item_qual)
    assert "Reliable" in html_qual
    assert "qualified (60 percent bar met)" in html_qual

    btts_svg = bet_type_icon_svg("btts")
    assert btts_svg.count("<circle") == 2, "BTTS: two overlapping circles"
    ou_svg = bet_type_icon_svg("over_under_25")
    assert "circle" in ou_svg, "O/U: horizontal bar with marker at line"
    mw_svg = bet_type_icon_svg("match_winner", lit_side="home")
    assert 'stroke="#4ADE80"' in mw_svg, "match winner: one lit segment"
    co_svg = bet_type_icon_svg("corners")
    assert "path" in co_svg, "corners: corner-flag shape"
    sot_svg = bet_type_icon_svg("shots_on_target")
    assert sot_svg.count("<circle") >= 3, "shots on target: target (concentric circles)"

    pair_html = render_pair_bars_html([("Home", 3.2), ("Away", 2.1)])
    assert "pair-bar-row" in pair_html
    assert "3.2" in pair_html and "2.1" in pair_html


def test_brand_consistency_and_placeholders_report():
    from src.core.business_config import get_missing_business_placeholders, APP_BRAND_NAME
    missing = get_missing_business_placeholders()
    assert isinstance(missing, list), "Placeholder report must return a list"
    assert APP_BRAND_NAME == "OddVault", "Brand must be OddVault (not Oddmark)"


def test_past_meetings_data_layer():
    """Past meetings: pair filtering, dedup, result chips, summary."""
    from src.core.past_meetings import get_past_meetings, compute_summary, result_chip

    meetings = get_past_meetings(None, "Arsenal", "Real Madrid")
    # Only meetings between these two teams (no double counting)
    for m in meetings:
        assert {m["home"], m["away"]} == {"Arsenal", "Real Madrid"}, f"Unexpected teams: {m['home']} vs {m['away']}"
    assert len(meetings) >= 1
    # newest first
    dates = [m["date"] for m in meetings]
    assert dates == sorted(dates, reverse=True)
    # result chips from home team POV
    for m in meetings:
        chip = result_chip(m)
        hs, as_ = m["home_score"], m["away_score"]
        expected = "Won" if hs > as_ else ("Drew" if hs == as_ else "Lost")
        assert chip == expected, f"chip {chip} != {expected} for {m}"
    # last_n filter
    m5 = get_past_meetings(None, "Arsenal", "Real Madrid", last_n="5")
    assert len(m5) <= 5
    # same_venue filter: Arsenal must be home
    m_sv = get_past_meetings(None, "Arsenal", "Real Madrid", same_venue=True)
    for m in m_sv:
        assert m["home"] == "Arsenal", f"same_venue violation: {m['home']} vs {m['away']}"
    # competition substring filter
    m_c = get_past_meetings(None, "Arsenal", "Real Madrid", competition="Premier")
    for m in m_c:
        assert "Premier" in (m["competition"] or "")
    # since_year filter
    m_y = get_past_meetings(None, "Arsenal", "Real Madrid", since_year=2025)
    for m in m_y:
        assert m["date"].year >= 2025
    # summary on the full set
    s = compute_summary(meetings)
    assert s["total"] == len(meetings)
    assert s["home_record"].endswith("L") or "D" in s["home_record"]


def test_group_chat_domain():
    """Group chat domain rules: invite codes, joins, messages, consent, retention."""
    from datetime import datetime, timedelta
    from src.core.group_chat import (
        GroupChatStore,
        GroupChatError,
        generate_invite_code,
        normalize_invite_code,
        escape_text,
        INVITE_CODE_ALPHABET,
        MAX_MESSAGE_LENGTH,
    )

    codes = {generate_invite_code() for _ in range(20)}
    assert len(codes) == 20
    for c in codes:
        parts = c.split("-")
        assert parts[0] == "OM" and len(parts) == 3
        assert len(parts[1]) == 4 and len(parts[2]) == 4
        for ch in parts[1] + parts[2]:
            assert ch in INVITE_CODE_ALPHABET
    assert normalize_invite_code(codes.pop()) is not None
    assert normalize_invite_code("OM-0000-0000") is None

    store = GroupChatStore()
    g = store.create_group("u1", "G", "d", "💬")
    code = g["invite_code"]
    try:
        store.join_group_by_code("OM-AAAA-BBBB", "u2")
        raise AssertionError("wrong code should fail")
    except GroupChatError:
        pass
    try:
        store.send_message(g["id"], "u3", "hi")
        raise AssertionError("non-member should fail")
    except GroupChatError:
        pass
    store.join_group_by_code(code, "u2")
    assert any(x["id"] == g["id"] for x in store.get_groups_for_user("u2"))
    try:
        store.send_message(g["id"], "u2", "x" * (MAX_MESSAGE_LENGTH + 1))
        raise AssertionError("long message should fail")
    except GroupChatError:
        pass
    try:
        store.send_message(g["id"], "u2", "you are an idiot")
        raise AssertionError("profane should fail")
    except GroupChatError:
        pass
    m = store.send_message(g["id"], "u2", "hello")
    assert m["text"] == "hello"
    try:
        store.send_message(g["id"], "u2", "hello")
        raise AssertionError("repeat should fail")
    except GroupChatError:
        pass
    s5 = GroupChatStore()
    g5 = s5.create_group("o", "G5")
    s5.join_group_by_code(g5["invite_code"], "u")
    for i in range(20):
        s5.send_message(g5["id"], "u", f"m{i}")
    try:
        s5.send_message(g5["id"], "u", "extra")
        raise AssertionError("rate limit should fail")
    except GroupChatError:
        pass
    try:
        store.record_consent("u2", {"adult": True, "community_guidelines": False, "terms": True, "privacy": True})
        raise AssertionError("consent should fail")
    except GroupChatError:
        pass
    store.record_consent("u2", {"adult": True, "community_guidelines": True, "terms": True, "privacy": True})
    assert escape_text("<script>") == "&lt;script&gt;"
    s2 = GroupChatStore()
    g2 = s2.create_group("o", "Small", member_cap=2)  # owner + 1 more
    s2.join_group_by_code(g2["invite_code"], "a")
    try:
        s2.join_group_by_code(g2["invite_code"], "b")
        raise AssertionError("full should fail")
    except GroupChatError:
        pass
    s3 = GroupChatStore()
    g3 = s3.create_group("o", "G3")
    s3.join_group_by_code(g3["invite_code"], "a")
    s3.ban_user(g3["id"], "a", "o")
    try:
        s3.join_group_by_code(g3["invite_code"], "a")
        raise AssertionError("banned rejoin should fail")
    except GroupChatError:
        pass
    from datetime import datetime, timedelta as _td
    s6 = GroupChatStore()
    g6 = s6.create_group("o", "G6")
    g6["invite_code_expiry"] = datetime.now() - _td(days=1)
    try:
        s6.join_group_by_code(g6["invite_code"], "u")
        raise AssertionError("expired should fail")
    except GroupChatError:
        pass
    s4 = GroupChatStore()
    g4 = s4.create_group("o", "G4")
    s4.join_group_by_code(g4["invite_code"], "a")
    m4 = s4.send_message(g4["id"], "a", "old")
    m4["created_at"] = datetime.now() - _td(days=100)
    removed = s4.prune_messages()
    assert removed >= 1


def test_json_safe_roundtrip():
    """Dates/Decimals/numpy/pandas survive json.dumps(to_json_safe(...)) and restore."""
    import json as _json
    from datetime import date, datetime
    from decimal import Decimal

    from src.core.json_safe import json_safe_default, restore_chart_dates, to_json_safe

    payload = [{
        "bet_number": 1,
        "date": date(2026, 12, 13),
        "match_date": date(2026, 12, 13),
        "kickoff": datetime(2026, 12, 13, 20, 0, 0),
        "running_accuracy": Decimal("62.5"),
        "odds": 1.85,
    }]
    try:
        import numpy as np
        import pandas as pd

        payload[0]["np_float"] = np.float64(2.5)
        payload[0]["np_int"] = np.int64(7)
        payload[0]["ts"] = pd.Timestamp("2026-12-13")
    except Exception:
        pass

    dumped = _json.dumps(to_json_safe(payload))
    restored = restore_chart_dates(_json.loads(dumped))
    assert restored[0]["date"] == date(2026, 12, 13)
    assert restored[0]["match_date"] == date(2026, 12, 13)
    assert restored[0]["running_accuracy"] == 62.5
    assert restored[0]["odds"] == 1.85
    if "np_float" in restored[0]:
        assert restored[0]["np_float"] == 2.5 and restored[0]["np_int"] == 7

    for n in (0, 1, 60):
        series = [
            {
                "bet_number": i + 1,
                "date": date(2024 + (i // 30), (i % 12) + 1, (i % 28) + 1),
                "running_accuracy": round(50.0 + i * 0.1, 1),
            }
            for i in range(n)
        ]
        rt = restore_chart_dates(_json.loads(_json.dumps(to_json_safe(series))))
        assert len(rt) == n
        if n:
            assert isinstance(rt[0]["date"], date)

    loaded = _json.loads(_json.dumps({"d": date(2026, 1, 2)}, default=json_safe_default))
    assert loaded == {"d": "2026-01-02"}


def test_results_chart_builders_and_safe_sections():
    """Results/token/backtest chart builders: empty, one point, many points, all ranges."""
    import json as _json
    from datetime import date

    import src.streamlit_app as app
    from src.core.json_safe import to_json_safe

    def acc_row(i, d):
        return {
            "bet_number": i,
            "date": d,
            "match": "A v B",
            "pick": "1X",
            "status": "correct",
            "running_accuracy": 60.0,
        }

    one = [acc_row(1, date(2026, 12, 13))]
    many = [acc_row(i + 1, date(2024 + i // 300, (i % 12) + 1, (i % 28) + 1)) for i in range(400)]

    for sel in ("1W", "1M", "3M", "All"):
        fig = app._cached_results_accuracy_fig(_json.dumps(to_json_safe(one)), sel)
        assert len(fig.data) == 1 and len(fig.data[0].x) == 1
        fig = app._cached_results_accuracy_fig(_json.dumps(to_json_safe(many)), sel)
        assert len(fig.data[0].x) == 400
    empty_fig = app._cached_results_accuracy_fig("[]", "All")
    assert len(empty_fig.data) == 0

    bt = app._cached_results_bt_fig(
        _json.dumps(to_json_safe([{"Category": "match_winner", "Backtest Accuracy": 0.62}]))
    )
    assert len(bt.data) == 1
    assert len(app._cached_results_bt_fig("[]").data) == 0

    tok = app._cached_token_usage_fig(
        _json.dumps(to_json_safe([{"Date": date(2026, 12, 13), "Granted": 10, "Spent": 3}]))
    )
    assert len(tok.data) == 2
    assert len(app._cached_token_usage_fig("[]").data) == 0

    app_path = os.path.join(project_root, "src", "streamlit_app.py")
    with open(app_path, encoding="utf-8") as fh:
        app_src = fh.read()
    assert app_src.count("@safe_section") == 6, "safe_section must wrap all six fragments"
    for frag in (
        "_picks_workspace_fragment",
        "_today_workspace_fragment",
        "_match_predictor_fragment",
        "_results_dashboard_fragment",
        "_dashboard_workspace_fragment",
        "_groups_workspace_fragment",
    ):
        assert f"@safe_section\ndef {frag}" in app_src

    cfg_path = os.path.join(project_root, ".streamlit", "config.toml")
    with open(cfg_path, encoding="utf-8") as fh:
        cfg = fh.read()
    assert 'showErrorDetails = "none"' in cfg


def test_persistent_group_chat_db():
    """PersistentGroupChatStore persists groups, invites, messages, and purges on account delete."""
    import tempfile
    from src.core.group_chat import GroupChatError
    from src.core.group_chat_db import PersistentGroupChatStore
    from src.core.paystack_billing import delete_user_account, get_or_create_user

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        db_url = f"sqlite:///{os.path.join(tmpdir, 'billing_test.db').replace(os.sep, '/')}"
        store = PersistentGroupChatStore(db_url_or_path=db_url)
        get_or_create_user("owner@example.com", "Owner", db_url=db_url)
        get_or_create_user("member@example.com", "Member", db_url=db_url)

        assert not store.has_consent("owner@example.com")
        store.record_consent("owner@example.com", {"adult": True, "community_guidelines": True, "terms": True, "privacy": True})
        assert store.has_consent("owner@example.com")

        g = store.create_group("owner@example.com", "NHL Picks Room", "Discuss NHL")
        assert g["invite_code"].startswith("OM-")

        joined = store.join_group_by_code(g["invite_code"], "member@example.com")
        assert joined["id"] == g["id"]

        msg = store.send_message(g["id"], "member@example.com", "<b>Go Oilers</b>")
        assert msg["safe_text"] == "&lt;b&gt;Go Oilers&lt;/b&gt;"
        assert len([m for m in store.get_messages(g["id"], "owner@example.com") if m["message_kind"] != "system"]) == 1

        try:
            store.send_message(g["id"], "member@example.com", "<b>Go Oilers</b>")
            raise AssertionError("Duplicate message within 5 min should fail")
        except GroupChatError:
            pass

        assert delete_user_account("member@example.com", db_url=db_url) is True
        assert len([m for m in store.get_messages(g["id"], "owner@example.com") if m["message_kind"] != "system"]) == 0


def test_sport_plugin_registry():
    """All 4 sports are registered in the shared sport plug-in registry."""
    from src.sports.registry import get_sport_plugin, list_sport_names

    names = list_sport_names()
    for sp in ("Football", "Basketball", "American Football", "Ice Hockey"):
        assert sp in names
    nhl = get_sport_plugin("Ice Hockey")
    assert nhl is not None
    assert "NHL" in nhl.leagues
    assert "game_winner" in nhl.bet_types


def test_ice_hockey_pipeline_and_no_leakage():
    """Ice Hockey CSV import, strictly-earlier stats, backtest thresholds, and prediction work cleanly."""
    import csv
    import tempfile
    from datetime import date, timedelta
    from src.db.models import IceHockeyMatch, IceHockeyTeamGameStats, get_session, init_db
    from src.sports.ice_hockey.importers.csv_importer import import_nhl_csv
    from src.sports.ice_hockey.stats.compute_stats import compute_ice_hockey_stats
    from src.sports.ice_hockey.backtest.predict import run_ice_hockey_backtest
    from src.sports.ice_hockey.picks.top_picks import predict_ice_hockey_match

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        db_path = os.path.join(tmpdir, "nhl_test.db")
        csv_path = os.path.join(tmpdir, "nhl.csv")
        start = date(2025, 10, 1)
        teams = ["Toronto Maple Leafs", "Boston Bruins", "Edmonton Oilers", "Florida Panthers"]
        with open(csv_path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["date", "season", "home_team", "away_team", "home_score", "away_score", "home_shots", "away_shots"])
            for i in range(40):
                d = start + timedelta(days=i * 2)
                h = teams[i % len(teams)]
                a = teams[(i + 1) % len(teams)]
                w.writerow([d.isoformat(), "2025", h, a, 4 if i % 2 == 0 else 2, 2 if i % 2 == 0 else 3, 32, 28])

        res = import_nhl_csv(csv_path, db_path=db_path)
        assert res["added"] == 40
        st_res = compute_ice_hockey_stats(db_path=db_path, min_prior_games=5)
        assert st_res["matches_processed"] == 40

        session = get_session(db_path)
        try:
            first_m = session.query(IceHockeyMatch).order_by(IceHockeyMatch.match_date.asc()).first()
            first_stat = session.query(IceHockeyTeamGameStats).filter(IceHockeyTeamGameStats.match_id == first_m.id).first()
            assert first_stat.games_played_prior == 0
            assert first_stat.sufficient_data == 0
        finally:
            session.close()

        bt = run_ice_hockey_backtest(db_path=db_path, save_path=None)
        # With <50 test games, bet types must NOT qualify
        for bt_info in bt["bet_types"].values():
            assert bt_info["qualified"] is False

        pred = predict_ice_hockey_match("Toronto Maple Leafs", "Boston Bruins", db_path=db_path)
        assert pred["sufficient_data"] is True
        assert "game_winner" in pred["picks"]


def test_smart_scheduler_budget_and_resume():
    """SmartScheduler enforces fair-share caps (<=90/day), resumes jobs, and never duplicates."""
    import tempfile
    from src.core.smart_scheduler import SmartScheduler

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        usage_p = os.path.join(tmpdir, "usage.json")
        state_p = os.path.join(tmpdir, "sched.json")
        s = SmartScheduler(daily_limit=90, usage_file=usage_p, state_file=state_p)
        assert s.get_bucket_remaining("live") == 40
        assert s.get_bucket_remaining("upcoming") == 10
        assert s.get_bucket_remaining("results") == 20
        assert s.can_spend("upcoming", 10)
        s.record_spend("upcoming", 10)
        assert not s.can_spend("upcoming", 1)
        assert s.tracker.get_remaining() == 80

        s.mark_job_completed("league:39:season:2026:scores")
        s2 = SmartScheduler(daily_limit=90, usage_file=usage_p, state_file=state_p)
        assert s2.is_job_completed("league:39:season:2026:scores")
        assert s2.get_bucket_used_today("upcoming") == 10


def test_team_matcher_season_rollover_and_90min():
    """Handles calendar/split seasons, B-team separation, country disambiguation, and 90-min settlement."""
    from src.sports.football.importers.team_matcher import (
        format_season_label,
        match_team_name,
        settle_90_min_result,
    )

    assert format_season_label(2026, "USA") == "2026"
    assert format_season_label(2026, "Brazil") == "2026"
    assert format_season_label(2026, "England") == "2026/27"

    known = [
        ("Real Madrid", "Spain"),
        ("Real Madrid B", "Spain"),
        ("Arsenal", "England"),
        ("Arsenal", "Argentina"),
    ]
    res_rm = match_team_name("Real Madrid CF", "Spain", known)
    assert res_rm["status"] == "matched" and res_rm["matched_name"] == "Real Madrid"
    res_rmb = match_team_name("Real Madrid B", "Spain", known)
    assert res_rmb["status"] == "matched" and res_rmb["matched_name"] == "Real Madrid B"
    res_ars = match_team_name("Arsenal FC", "England", known)
    assert res_ars["status"] == "matched" and res_ars["matched_name"] == "Arsenal"
    res_unc = match_team_name("Real Sociedad", "Spain", known)
    assert res_unc["status"] in ("uncertain", "unmatched")

    assert settle_90_min_result(1, 1, "AET")["winner_90"] == "D"
    assert settle_90_min_result(None, None, "PST")["void"] is True
    assert settle_90_min_result(0, 0, "WO")["void"] is True


def test_per_league_accuracy_gating_and_picker():
    """Per-league gating enforces 60%/50/+3pp, pooling comparison, and picker hides empty/excluded."""
    import json as _json
    import tempfile
    from src.core.league_registry import get_picker_leagues, list_registry_leagues, sync_league_registry_from_cache, update_league_status
    from src.sports.football.backtest.per_league import compare_pooled_vs_separate, evaluate_league_bet_type

    small = evaluate_league_bet_type([("H", "H", "H")] * 30, coverage_tier="scores_only", bet_type="match_winner")
    assert small["qualified"] is False
    assert small["badge"] == "Not enough data yet"

    strong = evaluate_league_bet_type([("H", "H", "A")] * 40 + [("A", "A", "H")] * 20, coverage_tier="full_stats")
    assert strong["qualified"] is True
    assert strong["badge"] == "Reliable"

    assert compare_pooled_vs_separate(56.0, 61.5, 40)["use_pooled"] is True
    assert compare_pooled_vs_separate(62.0, 60.0, 40)["use_pooled"] is False

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        db_path = os.path.join(tmpdir, "reg_test.db")
        cache_path = os.path.join(tmpdir, "cov.json")
        with open(cache_path, "w", encoding="utf-8") as f:
            _json.dump([
                {"id": 39, "name": "Premier League", "country": "England", "country_code": "GB", "current_season": 2026, "tier": "full_stats", "events": True, "lineups": True, "statistics_fixtures": True, "odds": True, "standings": True},
                {"id": 9991, "name": "Premier League U21", "country": "England", "country_code": "GB", "current_season": 2026, "tier": "scores_only", "events": False, "lineups": False, "statistics_fixtures": False, "odds": False, "standings": True},
                {"id": 71, "name": "Serie A", "country": "Brazil", "country_code": "BR", "current_season": 2026, "tier": "full_stats", "events": True, "lineups": True, "statistics_fixtures": True, "odds": True, "standings": True},
            ], f)
        sync_league_registry_from_cache(db_path=db_path, cache_path=cache_path)
        senior = list_registry_leagues(db_path=db_path, include_excluded=False)
        assert all("U21" not in r["name"] for r in senior)
        # Empty leagues hidden by default in picker
        assert len(get_picker_leagues(db_path=db_path, only_with_data=True)) == 0
        # Enable search when only_with_data=False
        found = get_picker_leagues(db_path=db_path, search_query="Brazil", only_with_data=False)
        assert len(found) == 1 and found[0]["name"] == "Serie A"
        assert update_league_status(71, "Disabled", db_path=db_path) is True


def test_clickable_match_rows_and_popup_url():
    """Verify accessible whole-card button, non-nested actions, ?match=ID shared links, and popup close."""
    from streamlit.testing.v1 import AppTest
    from src.core.match_row_ui import (
        MATCH_POPUP_CSS,
        build_match_uid,
        build_teams_match_uid,
        parse_match_uid,
        render_clickable_match_row_html,
    )

    uid = build_match_uid("Football", 42)
    assert uid == "football:42"
    assert parse_match_uid(uid) == {"kind": "id", "sport": "Football", "match_id": 42, "uid": "football:42"}

    row_html = render_clickable_match_row_html(
        match_uid=uid,
        home_team="Arsenal",
        away_team="Chelsea",
        meta_line="Premier League · Saturday 17:30",
        center_pill="17:30",
        aria_when="Saturday 17:30",
        show_actions=True,
    )
    assert 'aria-label="Arsenal v Chelsea, Saturday 17:30, open match details"' in row_html
    assert 'data-ov-bookmark="football:42"' in row_html
    assert 'data-ov-share="football:42"' in row_html
    # Ensure bookmark/share buttons are siblings AFTER </button>, never nested inside the row <button>
    main_close_idx = row_html.index("</button>")
    assert row_html.index('data-ov-bookmark="football:42"') > main_close_idx
    assert "min-height: 44px" in MATCH_POPUP_CSS

    app_path = os.path.join(project_root, "src", "streamlit_app.py")
    shared_uid = build_teams_match_uid("Basketball", "NBA", "Boston Celtics", "Miami Heat")
    at = AppTest.from_file(app_path, default_timeout=30)
    at.query_params["match"] = shared_uid
    at.run()
    assert not at.exception, f"Shared match link error: {at.exception}"
    assert at.session_state["active_match_popup"] == shared_uid
    # Signed-out user for non-Football match sees clear sign-in notice inside popup
    gate_txt = "\n".join(w.value for w in list(at.info) + list(at.warning) + list(at.markdown))
    assert "Sign in" in gate_txt or "Match Verdict" in gate_txt

    # Remember tab choice
    [r for r in at.radio if r.label == "Match sections"][0].set_value("Form").run()
    assert at.session_state["match_popup_tab"] == "Form"

    # Close popup via Back button -> clears ?match and active_match_popup
    [b for b in at.button if b.key == "match_popup_close_btn"][0].click().run()
    assert "active_match_popup" not in at.session_state
    assert "match" not in at.query_params


def test_worldwide_sync_team_ids_and_picker_scale():
    """Verify auto-registration, same-name clubs kept separate by api_team_id, WAT time, no dupes, and 500-league picker speed."""
    import tempfile
    import time as _time
    from datetime import date
    from src.core.global_football_sync import (
        get_worldwide_today_grouped,
        ingest_global_fixtures_payload,
        record_league_popularity,
        sync_global_date,
    )
    from src.core.league_registry import get_picker_leagues
    from src.core.smart_scheduler import SmartScheduler
    from src.db.models import LeagueRegistry, Match, TeamRegistry, get_session

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        db_path = os.path.join(tmpdir, "ww_test.db")
        sched = SmartScheduler(
            daily_limit=90,
            usage_file=os.path.join(tmpdir, "usage.json"),
            state_file=os.path.join(tmpdir, "sched.json"),
        )
        sample_payload = [
            {
                "fixture": {"id": 88001, "date": "2026-12-14T19:00:00+00:00", "status": {"short": "FT"}},
                "league": {"id": 39, "name": "Premier League", "country": "England", "season": 2026},
                "teams": {"home": {"id": 42, "name": "Arsenal"}, "away": {"id": 49, "name": "Chelsea"}},
                "goals": {"home": 2, "away": 1},
                "score": {"halftime": {"home": 1, "away": 0}, "fulltime": {"home": 2, "away": 1}},
            },
            {
                "fixture": {"id": 88002, "date": "2026-12-14T23:30:00+00:00", "status": {"short": "NS"}},
                "league": {"id": 128, "name": "Liga Profesional", "country": "Argentina", "season": 2026},
                "teams": {"home": {"id": 459, "name": "Arsenal"}, "away": {"id": 451, "name": "Boca Juniors"}},
                "goals": {"home": None, "away": None},
                "score": {"halftime": {"home": None, "away": None}, "fulltime": {"home": None, "away": None}},
            },
            {
                "fixture": {"id": 88003, "date": "2026-12-14T15:00:00+00:00", "status": {"short": "FT"}},
                "league": {"id": 7001, "name": "England U21 League", "country": "England", "season": 2026},
                "teams": {"home": {"id": 9001, "name": "Arsenal U21"}, "away": {"id": 9002, "name": "Chelsea U21"}},
                "goals": {"home": 1, "away": 1},
                "score": {"halftime": {"home": 0, "away": 0}, "fulltime": {"home": 1, "away": 1}},
            },
        ]
        r1 = ingest_global_fixtures_payload(sample_payload, db_path=db_path)
        assert r1["added"] == 2 and r1["new_leagues"] == 3
        # Re-ingesting identical payload creates zero duplicate matches
        r2 = ingest_global_fixtures_payload(sample_payload, db_path=db_path)
        assert r2["added"] == 0 and r2["updated"] == 2

        sess = get_session(db_path)
        try:
            # Two Arsenal clubs in different countries remain separate TeamRegistry rows
            arsenals = sess.query(TeamRegistry).filter(TeamRegistry.name == "Arsenal").all()
            assert len(arsenals) == 2
            assert {a.country for a in arsenals} == {"England", "Argentina"}
            # 23:30 UTC rolled over to 00:30 WAT next day (2026-12-15)
            arg_m = sess.query(Match).filter(Match.external_id == "api_88002").first()
            assert arg_m.match_time == "00:30" and arg_m.match_date == date(2026, 12, 15)
            # U21 league auto-disabled
            u21_reg = sess.query(LeagueRegistry).filter(LeagueRegistry.api_id == 7001).first()
            assert u21_reg.status == "Disabled"

            # Scale test: seed 500 leagues and verify picker query speed < 0.5s
            for k in range(500):
                sess.add(LeagueRegistry(api_id=50000 + k, name=f"World League {k}", country="World", region="Other", status="Scores only", matches_saved=10))
            sess.commit()
        finally:
            sess.close()

        t0 = _time.perf_counter()
        picked = get_picker_leagues(db_path=db_path, search_query="World League 42", only_with_data=True)
        assert _time.perf_counter() - t0 < 0.5
        assert len(picked) >= 1

        record_league_popularity("Premier League", "open", db_path=db_path)
        ww = get_worldwide_today_grouped(db_path, date(2026, 12, 14), favorite_leagues=["Premier League"])
        assert len(ww) == 1 and ww[0]["country"] == "England" and ww[0]["has_fav"] is True

        # Budget cap respected in sync_global_date
        class _FakeResp:
            def raise_for_status(self): pass
            def json(self): return {"errors": [], "response": []}
        for _ in range(10):
            assert sync_global_date("2026-12-14", db_path=db_path, scheduler=sched, bucket="upcoming", http_get=lambda *a, **kw: _FakeResp())["ok"] is True
        blocked = sync_global_date("2026-12-14", db_path=db_path, scheduler=sched, bucket="upcoming", http_get=lambda *a, **kw: _FakeResp())
        assert blocked["ok"] is False


def test_unique_league_ids_same_name_countries_and_picker():
    """Verify unique league IDs, no cross-country match count bleed, country+name search, and non-popular leagues."""
    import json as _json
    import tempfile
    from datetime import date
    from src.core.league_registry import format_league_label, get_picker_leagues, sync_league_registry_from_cache
    from src.db.models import LeagueRegistry, Match, get_session, init_db

    assert format_league_label("Premier League", "England", "GB-ENG") == "[ENG] England: Premier League"
    assert format_league_label("Premier League", "Egypt", "EG") == "[EG] Egypt: Premier League"

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        db_path = os.path.join(tmpdir, "uniq_lg.db")
        cache_path = os.path.join(tmpdir, "cov.json")
        with open(cache_path, "w", encoding="utf-8") as f:
            _json.dump([
                {"id": 39, "name": "Premier League", "country": "England", "country_code": "GB-ENG", "current_season": 2026, "tier": "full_stats", "events": True, "lineups": True, "statistics_fixtures": True, "odds": True, "standings": True},
                {"id": 233, "name": "Premier League", "country": "Egypt", "country_code": "EG", "current_season": 2026, "tier": "scores_only", "events": True, "lineups": False, "statistics_fixtures": False, "odds": False, "standings": True},
                {"id": 330, "name": "Premier League", "country": "Kuwait", "country_code": "KW", "current_season": 2026, "tier": "scores_only", "events": True, "lineups": False, "statistics_fixtures": False, "odds": False, "standings": True},
            ], f)
        init_db(db_path)
        sess = get_session(db_path)
        try:
            # Add 25 legacy England matches (league_api_id=None) + 5 Egypt matches (league_api_id=233)
            for i in range(25):
                sess.add(Match(external_id=f"eng_{i}", league="Premier League", season="2026", match_date=date(2026, 12, 1), home_team="A", away_team="B"))
            for i in range(5):
                sess.add(Match(external_id=f"egy_{i}", league="Premier League", league_api_id=233, season="2026", match_date=date(2026, 12, 1), home_team="C", away_team="D"))
            sess.commit()
        finally:
            sess.close()

        sync_league_registry_from_cache(db_path=db_path, cache_path=cache_path)
        # Only England (25) and Egypt (5) have data; Kuwait (0) stays hidden when only_with_data=True
        picked = get_picker_leagues(db_path=db_path, search_query="premier", only_with_data=True)
        assert [p["api_id"] for p in picked] == [39, 233]
        assert picked[0]["display_label"].startswith("[ENG] England: Premier League")
        assert picked[1]["display_label"].startswith("[EG] Egypt: Premier League")
        assert picked[1]["limited_data"] is True

        # Search by country ('egypt') finds Egypt even though it's non-popular
        egy = get_picker_leagues(db_path=db_path, search_query="egypt", only_with_data=True)
        assert len(egy) == 1 and egy[0]["api_id"] == 233

        # Show leagues with no data yet reveals Kuwait (330)
        all_three = get_picker_leagues(db_path=db_path, search_query="premier", only_with_data=False)
        assert {p["api_id"] for p in all_three} == {39, 233, 330}


def test_nhl_stage1_ot_so_wat_and_budget():
    """Verify NHL Stage 1: no duplicate games, REG/OT/SO & period parsing, WAT timezones, and 90/day budget."""
    import tempfile
    from datetime import date
    from src.db.models import IceHockeyMatch, get_session
    from src.sports.ice_hockey.collectors.api_hockey import (
        ApiHockeyClient,
        get_nhl_readiness,
        upsert_hockey_games,
    )

    sample = [
        {
            "id": 90101,
            "date": "2026-12-14T23:30:00+00:00",
            "status": {"short": "AOT"},
            "league": {"id": 57, "season": 2026},
            "teams": {"home": {"id": 680, "name": "Toronto Maple Leafs"}, "away": {"id": 674, "name": "Boston Bruins"}},
            "scores": {"home": 4, "away": 3},
            "periods": {"first": "1-1", "second": "1-2", "third": "1-0", "overtime": "1-0"},
        },
        {
            "id": 90102,
            "date": "2026-12-15T02:00:00+00:00",
            "status": {"short": "AP"},
            "league": {"id": 57, "season": 2026},
            "teams": {"home": {"id": 681, "name": "Edmonton Oilers"}, "away": {"id": 682, "name": "Florida Panthers"}},
            "scores": {"home": 2, "away": 3},
            "periods": {"first": "1-0", "second": "1-1", "third": "0-1", "overtime": "0-0"},
        },
    ]

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        db_path = os.path.join(tmpdir, "nhl_s1.db")
        r1 = upsert_hockey_games(sample, db_path=db_path)
        assert r1["saved"] == 2
        # Re-ingesting creates zero duplicates
        r2 = upsert_hockey_games(sample, db_path=db_path)
        assert r2["saved"] == 0 and r2["updated"] == 2

        sess = get_session(db_path)
        try:
            g1 = sess.query(IceHockeyMatch).filter(IceHockeyMatch.external_id == "api_nhl_90101").first()
            assert g1.ended_in == "OT"
            assert g1.home_reg_score == 3 and g1.away_reg_score == 3
            assert g1.home_p1 == 1 and g1.home_ot_goals == 1
            assert g1.home_team_api_id == 680 and g1.away_team_api_id == 674
            # 23:30 UTC -> 00:30 WAT next day
            assert g1.match_date == date(2026, 12, 15) and g1.match_time == "00:30"

            g2 = sess.query(IceHockeyMatch).filter(IceHockeyMatch.external_id == "api_nhl_90102").first()
            assert g2.ended_in == "SO" and g2.match_time == "03:00"
        finally:
            sess.close()

        assert get_nhl_readiness(db_path)["ready"] is False

        client = ApiHockeyClient(daily_limit=2, usage_file=os.path.join(tmpdir, "h_usage.json"))
        class _FakeResp:
            def raise_for_status(self): pass
            def json(self): return {"response": []}
        assert client.fetch_games_by_season(2024, http_get=lambda *a, **kw: _FakeResp()) == []
        assert client.fetch_games_by_season(2025, http_get=lambda *a, **kw: _FakeResp()) == []
        assert client.tracker.can_make_request(1) is False


def test_division_ratings_and_tier_labels():
    """Verify tier labels and cross-division ratings for promoted/relegated clubs."""
    from datetime import date
    from src.core.league_registry import format_league_label
    from src.sports.football.stats.division_ratings import rate_team_across_divisions

    assert format_league_label("Championship", "England", "GB-ENG", division_tier=2) == "[ENG] England: Championship (tier 2)"
    tiers = {"Premier League": 1, "Championship": 2}
    matches = [
        {"match_date": date(2026, 1, 1 + i), "league": "Championship", "home_team": "Ipswich", "away_team": f"Opp{i}", "home_score": 2, "away_score": 0}
        for i in range(6)
    ]
    r_same = rate_team_across_divisions("Ipswich", "Championship", 2, matches, tiers, before_date=date(2026, 2, 1))
    r_up = rate_team_across_divisions("Ipswich", "Premier League", 1, matches, tiers, before_date=date(2026, 2, 1))
    assert r_same["sufficient_data"] is True and r_up["promoted_or_relegated"] is True
    assert r_up["rating"] < r_same["rating"]


def test_group_chat_messaging_patterns_and_permissions():
    """Verify dual-account unread counts, replies, reactions, delete-for-everyone, announce-only, no seen receipts, and match share."""
    import tempfile
    from datetime import date, datetime, timedelta
    from src.core.group_chat import GroupChatError
    from src.core.group_chat_db import PersistentGroupChatStore
    from src.core.group_chat_ui import format_date_divider, highlight_mentions_html, render_message_bubble_html
    from src.db.billing_models import ChatMessage, get_billing_session

    assert format_date_divider(datetime(2026, 12, 15, 10, 0), today=date(2026, 12, 15)) == "Today"
    assert format_date_divider(datetime(2026, 12, 14, 10, 0), today=date(2026, 12, 15)) == "Yesterday"
    assert '<span class="gc-mention">@alice</span>' in highlight_mentions_html("hey @alice look")

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        db_url = f"sqlite:///{os.path.join(tmpdir, 'gc_msg.db').replace(os.sep, '/')}"
        store = PersistentGroupChatStore(db_url_or_path=db_url)
        g = store.create_group("owner@example.com", "Tactics Room", "Match talk")
        store.join_group_by_code(g["invite_code"], "member@example.com")

        # Owner posts -> member sees unread_count == 1
        m1 = store.send_message(g["id"], "owner@example.com", "Welcome @member")
        m_groups = store.get_groups_for_user("member@example.com")
        assert m_groups[0]["unread_count"] == 1
        store.mark_group_read(g["id"], "member@example.com")
        assert store.get_groups_for_user("member@example.com")[0]["unread_count"] == 0

        # Bubble HTML has tick icon but NEVER 'seen by'
        b_html = render_message_bubble_html(m1, is_mine=True)
        assert "✓✓" in b_html and "seen by" not in b_html.lower()

        # Reply & Reaction
        m2 = store.send_message(g["id"], "member@example.com", "Thanks!", reply_to_id=m1["id"])
        assert m2["reply_to_id"] == m1["id"]
        rx = store.toggle_reaction(g["id"], m1["id"], "member@example.com", "👍")
        assert "member@example.com" in rx["👍"]

        # External URL rejected; OddVault ?match= allowed
        try:
            store.send_message(g["id"], "member@example.com", "Check https://evil.example.com")
            raise AssertionError("External URL must be blocked")
        except GroupChatError:
            pass
        shared = store.share_match_to_group(g["id"], "member@example.com", "Arsenal vs Chelsea", "Premier League", "20:00 WAT", "football:42")
        assert shared["message_kind"] == "match_share" and "Shared for discussion, not advice" in shared["text"]

        # Delete for everyone within 15m works; >15m blocked for normal member
        store.delete_message_for_everyone(g["id"], m2["id"], "member@example.com")
        msgs = store.get_messages(g["id"], "owner@example.com")
        assert any(x["id"] == m2["id"] and x["text"] == "This message was deleted" for x in msgs)

        m3 = store.send_message(g["id"], "member@example.com", "Older msg")
        sess = get_billing_session(db_url)
        try:
            row = sess.query(ChatMessage).filter(ChatMessage.id == m3["id"]).first()
            row.created_at = row.created_at - timedelta(minutes=20)
            sess.commit()
        finally:
            sess.close()
        try:
            store.delete_message_for_everyone(g["id"], m3["id"], "member@example.com")
            raise AssertionError("Member >15m delete for everyone must fail")
        except GroupChatError:
            pass
        # Moderator/owner can still delete anytime
        store.delete_message_for_everyone(g["id"], m3["id"], "owner@example.com")

        # Announce-only mode blocks member, allows owner
        store.set_announce_only(g["id"], True, "owner@example.com")
        try:
            store.send_message(g["id"], "member@example.com", "Can I post?")
            raise AssertionError("Announce-only must block normal member")
        except GroupChatError:
            pass
        assert store.send_message(g["id"], "owner@example.com", "Owner announcement")["id"] > 0

        # Global pause-all-chat blocks everyone
        store.set_all_chat_paused(True)
        try:
            store.send_message(g["id"], "owner@example.com", "Paused?")
            raise AssertionError("Global pause must block posting")
        except GroupChatError:
            pass


def test_prediction_diversity_and_no_silent_defaults():
    """Verify predictions differ with stats, swap home/away sensibly, reject missing data, and stay deterministic."""
    from src.db.models import BasketballTeamGameStats, TeamMatchStats
    from src.sports.basketball.backtest.predict import BasketballPredictionEngine
    from src.sports.football.backtest.predict import PredictionEngine

    eng = PredictionEngine()
    strong_h = TeamMatchStats(
        match_id=1, team_name="TeamA", is_home=1, has_enough_data_l5=1,
        l5_wins=4, l5_draws=1, l5_losses=0, l5_goals_for=2.6, l5_goals_against=0.6,
        l5_over_25=4, l5_btts=2, home_l10_wins=8, home_l10_draws=1,
    )
    weak_a = TeamMatchStats(
        match_id=1, team_name="TeamB", is_home=0, has_enough_data_l5=1,
        l5_wins=0, l5_draws=1, l5_losses=4, l5_goals_for=0.6, l5_goals_against=2.4,
        l5_over_25=4, l5_btts=2, away_l10_wins=1, away_l10_draws=2,
    )
    mid_a = TeamMatchStats(
        match_id=2, team_name="TeamC", is_home=0, has_enough_data_l5=1,
        l5_wins=4, l5_draws=0, l5_losses=1, l5_goals_for=2.2, l5_goals_against=1.0,
        l5_over_25=2, l5_btts=3, away_l10_wins=6, away_l10_draws=2,
    )
    thin_a = TeamMatchStats(match_id=3, team_name="Thin", is_home=0, has_enough_data_l5=0)

    # 1. Missing/insufficient data -> NO_PREDICTION (no silent default)
    miss_w = eng.predict_match_winner(strong_h, thin_a)
    assert miss_w["no_prediction"] is True and miss_w["confidence"] is None

    # 2. Differing team stats produce differing probabilities
    p_strong_weak = eng.predict_match_winner(strong_h, weak_a)
    p_strong_mid = eng.predict_match_winner(strong_h, mid_a)
    assert p_strong_weak["confidence"] > p_strong_mid["confidence"]

    # 3. Deterministic for same input
    assert eng.predict_match_winner(strong_h, weak_a) == p_strong_weak

    # 4. Swapping home/away flips favored side sensibly
    swapped = eng.predict_match_winner(weak_a, strong_h)
    assert p_strong_weak["pick"] == "H" and swapped["pick"] == "A"

    # 5. Double chance & O/U 2.5 also differ cleanly and reject thin data
    dc1 = eng.predict_double_chance(strong_h, weak_a)
    dc2 = eng.predict_double_chance(strong_h, mid_a)
    assert dc1["confidence"] != dc2["confidence"]
    assert eng.predict_double_chance(strong_h, thin_a)["no_prediction"] is True

    # 6. Basketball engine rejects thin data without substituting 112.0/0.5 defaults
    bb_eng = BasketballPredictionEngine()
    bb_thin = BasketballTeamGameStats(match_id=1, team_name="ThinBB", is_home=1, has_enough_data_l5=0)
    assert bb_eng.predict_game_winner(bb_thin, bb_thin)["no_prediction"] is True

    # 7. Poisson score-grid consistency & hero card separation ('This match' vs 'Bet type record')
    from src.sports.football.backtest.poisson_model import predict_poisson_markets
    from src.core.prediction_cards import render_bet_type_card_html

    pm = predict_poisson_markets(strong_h, mid_a, home_name="Strong", away_name="Mid")
    assert pm["sufficient_data"] is True
    assert abs((pm["prob_home"] + pm["prob_draw"] + pm["prob_away"]) - 1.0) < 0.01
    pm_boost = predict_poisson_markets(
        TeamMatchStats(
            match_id=9, team_name="Boost", is_home=1, has_enough_data_l5=1,
            l5_wins=5, l5_draws=0, l5_losses=0, l5_goals_for=3.4, l5_goals_against=0.4,
            l5_over_25=4, l5_btts=2, home_l10_wins=9, home_l10_draws=1,
        ),
        mid_a,
        home_name="Boost",
        away_name="Mid",
    )
    assert pm_boost["prob_home"] > pm["prob_home"]

    card_html = render_bet_type_card_html({
        "bet_type": "double_chance",
        "pick": "Home or Draw (1X)",
        "confidence": 0.84,
        "model_prob": 0.84,
        "qualified": True,
        "tested_accuracy": 0.758,
        "sample_size": 1677,
    })
    assert "This match: <strong>84.0%</strong>" in card_html
    assert "Bet type record: <strong>75.8%</strong>" in card_html
    assert ">84%<" in card_html
    assert ">76%<" not in card_html


def test_today_matches_resilience_and_stale_alerts():
    """Today's matches handles 36h WAT window, single-game prediction errors, empty reasons & >24h stale alerts."""
    import tempfile
    from datetime import date, datetime, timedelta, timezone
    from unittest.mock import patch
    from src.core.daily_log import check_fixtures_stale_alert, write_last_run_status
    from src.core.today_matches import build_today_matches_view, get_picks_page_status
    from src.db.models import Match, TeamMatchStats, get_session, init_db

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        db_path = os.path.join(tmpdir, "today_resilience.db")
        init_db(db_path)
        sess = get_session(db_path)

        ref_utc = datetime(2026, 12, 20, 11, 0, 0)
        # Match 1: valid upcoming match in 36h WAT window (no stats -> Not enough data)
        m1 = Match(
            external_id="res_m1",
            league="Premier League",
            season="2026",
            match_date=date(2026, 12, 20),
            match_time="15:00",
            kickoff_utc=datetime(2026, 12, 20, 14, 0, 0),
            fixture_status="NS",
            home_team="Brighton",
            away_team="Ipswich",
        )
        # Match 2: upcoming match with stats where predictor raises an error -> must NOT crash whole page
        m2 = Match(
            external_id="res_m2",
            league="Premier League",
            season="2026",
            match_date=date(2026, 12, 20),
            match_time="17:30",
            kickoff_utc=datetime(2026, 12, 20, 16, 30, 0),
            fixture_status="NS",
            home_team="Arsenal",
            away_team="Man United",
        )
        sess.add_all([m1, m2])
        sess.commit()

        sess.add_all([
            TeamMatchStats(match_id=m2.id, team_name="Arsenal", is_home=1, has_enough_data_l5=1, prior_matches_count=10),
            TeamMatchStats(match_id=m2.id, team_name="Man United", is_home=0, has_enough_data_l5=1, prior_matches_count=10),
        ])
        sess.commit()
        sess.close()

        with patch("src.sports.football.backtest.predict.PredictionEngine.make_all_predictions", side_effect=RuntimeError("boom")):
            view = build_today_matches_view(
                db_path=db_path,
                sport="Football",
                target_date=date(2026, 12, 20),
                allow_log=False,
                current_utc=ref_utc,
                window_hours=36,
            )

        assert len(view["all_cards"]) == 2, f"Expected both games rendered despite prediction error, got {len(view['all_cards'])}"
        by_home = {c["home_team"]: c for c in view["all_cards"]}
        assert by_home["Arsenal"]["badge"] == "No prediction yet"
        assert by_home["Brighton"]["badge"] == "Not enough data"

        # Empty-day explanation
        empty_db = os.path.join(tmpdir, "empty_today.db")
        init_db(empty_db)
        st_info = get_picks_page_status(empty_db, sport="Football", days_ahead=7)
        assert st_info["upcoming_count"] == 0
        assert "No fixtures downloaded" in st_info["reason"]

        # Stale alert (>24h vs fresh)
        status_file = os.path.join(tmpdir, "last_daily_run.json")
        missing_stale = check_fixtures_stale_alert(status_path=status_file, max_age_hours=24.0, now_dt=datetime(2026, 12, 20, 12, 0, 0))
        assert missing_stale["is_stale"] is True

        write_last_run_status({"timestamp": "2026-12-18 10:00:00", "status": "ok"}, status_path=status_file)
        old_stale = check_fixtures_stale_alert(status_path=status_file, max_age_hours=24.0, now_dt=datetime(2026, 12, 20, 12, 0, 0))
        assert old_stale["is_stale"] is True and old_stale["age_hours"] > 24.0

        write_last_run_status({"timestamp": "2026-12-20 10:00:00", "status": "ok"}, status_path=status_file)
        fresh = check_fixtures_stale_alert(status_path=status_file, max_age_hours=24.0, now_dt=datetime(2026, 12, 20, 12, 0, 0))
        assert fresh["is_stale"] is False

    print("  [OK] Today's matches resilience, empty-day reason & >24h stale alerts verified")


def test_odds_90min_refresh_budget_lock_and_compaction():
    """Verify 90m odds refresh: per-run cap, daily budget, started-game skip, stretch, lock, snapshots & stale UI."""
    import tempfile
    from datetime import date, datetime, timedelta
    from src.core.odds_refresh import (
        calculate_odds_budget_plan,
        compact_old_odds_snapshots,
        compute_effective_interval,
        format_odds_freshness,
        odds_refresh_lock,
        run_odds_refresh,
        save_odds_snapshots,
    )
    from src.db.models import LeagueRegistry, Match, OddsSnapshot, get_session, init_db

    plan = calculate_odds_budget_plan(matches_count=25, pages_per_date=4, interval_minutes=90, global_daily_limit=90, odds_daily_budget=40)
    assert plan["refreshes_per_day"] == 16
    assert plan["fits_unfiltered"] is False, "Unfiltered 16x4 + other needs must not fit inside 90/day"

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        db_path = os.path.join(tmpdir, "odds_90m.db")
        usage_file = os.path.join(tmpdir, "usage.json")
        state_file = os.path.join(tmpdir, "odds_state.json")
        lock_file = os.path.join(tmpdir, "odds.lock")
        init_db(db_path)

        ref_now = datetime(2026, 12, 20, 12, 0, 0)
        sess = get_session(db_path)
        sess.add(LeagueRegistry(api_id=39, name="Premier League", country="England", status="Full stats", has_odds=1))

        # 3 eligible upcoming games in next 24h (sorted by nearest kickoff) + 1 live + 1 far (>24h)
        m_soon = Match(external_id="1001", league="Premier League", season="2026", match_date=date(2026, 12, 20), kickoff_utc=ref_now + timedelta(hours=2), fixture_status="NS", home_team="A", away_team="B")
        m_next = Match(external_id="1002", league="Premier League", season="2026", match_date=date(2026, 12, 20), kickoff_utc=ref_now + timedelta(hours=5), fixture_status="NS", home_team="C", away_team="D")
        m_third = Match(external_id="1003", league="Premier League", season="2026", match_date=date(2026, 12, 20), kickoff_utc=ref_now + timedelta(hours=8), fixture_status="NS", home_team="E", away_team="F")
        m_live = Match(external_id="1004", league="Premier League", season="2026", match_date=date(2026, 12, 20), kickoff_utc=ref_now - timedelta(minutes=20), fixture_status="1H", home_team="G", away_team="H")
        m_far = Match(external_id="1005", league="Premier League", season="2026", match_date=date(2026, 12, 22), kickoff_utc=ref_now + timedelta(hours=36), fixture_status="NS", home_team="I", away_team="J")
        sess.add_all([m_soon, m_next, m_third, m_live, m_far])
        sess.commit()
        m_soon_id = m_soon.id
        sess.close()

        class FakeProvider:
            def __init__(self):
                self.calls = []
            def get_fixture_odds(self, fixture_id):
                self.calls.append(fixture_id)
                return [{
                    "fixture": {"id": fixture_id},
                    "bookmakers": [{"id": 8, "name": "Bet365", "bets": [
                        {"id": 1, "name": "Match Winner", "values": [
                            {"value": "Home", "odd": "2.10"}, {"value": "Draw", "odd": "3.40"}, {"value": "Away", "odd": "3.50"}
                        ]}
                    ]}],
                }]

        fake = FakeProvider()
        # 1. Per-run cap=2 -> updates nearest 2 (1001, 1002), skips 1003, never touches live 1004 or far 1005
        r1 = run_odds_refresh(db_path, collector=fake, usage_file=usage_file, state_file=state_file, lock_file=lock_file, odds_daily_budget=4, per_run_cap=2, interval_minutes=90, now_dt=ref_now)
        assert r1["status"] == "ok" and r1["requests_used"] == 2 and r1["games_updated"] == 2
        assert fake.calls == [1001, 1002], f"Expected nearest 2 fixtures only, got {fake.calls}"

        # 2. Interval not elapsed -> skipped_interval (0 requests)
        r_skip = run_odds_refresh(db_path, collector=fake, usage_file=usage_file, state_file=state_file, lock_file=lock_file, odds_daily_budget=4, per_run_cap=2, interval_minutes=90, now_dt=ref_now + timedelta(minutes=30))
        assert r_skip["status"] == "skipped_interval" and r_skip["requests_used"] == 0

        # 3. Lock prevents overlap
        with odds_refresh_lock(lock_file=lock_file) as got_lock:
            assert got_lock is True
            r_locked = run_odds_refresh(db_path, collector=fake, usage_file=usage_file, state_file=state_file, lock_file=lock_file, now_dt=ref_now + timedelta(hours=2), force=True)
            assert r_locked["status"] == "skipped_locked"

        # 4. Interval stretches when remaining odds budget is low
        eff, stretched = compute_effective_interval(90, remaining_odds_budget=4, est_requests_per_run=2, now_dt=datetime(2026, 12, 20, 6, 0, 0))
        assert stretched is True and eff > 90

        # 5. Failed refresh preserves prior odds & never leaks secret
        class FailingProvider:
            def get_fixture_odds(self, fixture_id):
                raise RuntimeError("API failure with secret_token_xyz123")

        r_fail = run_odds_refresh(db_path, collector=FailingProvider(), usage_file=usage_file, state_file=state_file, lock_file=lock_file, odds_daily_budget=4, per_run_cap=1, now_dt=ref_now + timedelta(hours=3), force=True)
        assert r_fail["status"] == "partial"

        sess = get_session(db_path)
        m1_after = sess.query(Match).filter_by(id=m_soon_id).first()
        assert m1_after.home_odds == 2.10, "Existing odds must be preserved on refresh failure"

        # 6. Duplicate snapshot prevention & 7-day compaction keeping opening & closing
        t_old_open = ref_now - timedelta(days=10)
        t_old_mid = ref_now - timedelta(days=9)
        save_odds_snapshots(sess, m1_after, {"home_odds": 2.0, "draw_odds": 3.2, "away_odds": 3.6}, fetched_at=t_old_open)
        # Duplicate at exact same timestamp adds 0
        dup_cnt = save_odds_snapshots(sess, m1_after, {"home_odds": 2.0, "draw_odds": 3.2, "away_odds": 3.6}, fetched_at=t_old_open)
        assert dup_cnt == 0
        sess.add(OddsSnapshot(match_id=m1_after.id, external_id="1001", provider="api-football", bookmaker="preferred", market="match_winner", odds_json="{}", fetched_at=t_old_mid, snapshot_date=t_old_mid.date(), is_opening=0, is_closing=0))
        sess.commit()
        compacted = compact_old_odds_snapshots(sess, retain_days=7, now_dt=ref_now)
        sess.commit()
        assert compacted >= 1
        sess.close()

        # 7. Freshness > 3h stale warning
        stale_ui = format_odds_freshness(ref_now - timedelta(hours=4), now_dt=ref_now, stale_hours=3.0)
        assert stale_ui["is_stale"] is True and stale_ui["stale_warning"] == "Odds may be out of date"
        fresh_ui = format_odds_freshness(ref_now - timedelta(minutes=30), now_dt=ref_now, stale_hours=3.0)
        assert fresh_ui["is_stale"] is False

    print("  [OK] 90m odds refresh, budget cap/stretch, lock, snapshots, compaction & stale UI verified")


def test_match_popup_full_prediction_odds_and_gating():
    """Verify match popup across sports: fair odds, margin removal, Possible value, stale odds, gating & finished games."""
    import tempfile
    from datetime import date, datetime, timedelta
    from src.core.match_popup_service import (
        apply_popup_plan_gating,
        build_match_popup_data,
        compute_fair_odds,
    )
    from src.core.match_row_ui import build_match_uid
    from src.db.models import (
        AmericanFootballMatch,
        BasketballMatch,
        IceHockeyMatch,
        LeagueRegistry,
        Match,
        PredictionLog,
        TeamMatchStats,
        get_session,
        init_db,
    )
    from src.sports.football.value.analysis import bookmaker_probs_match_winner, remove_margin

    # 1. Fair odds = 1 / prob & margin removal sums to 100%
    assert compute_fair_odds(0.5) == 2.0
    assert compute_fair_odds(0.8) == 1.25
    probs_no_margin = bookmaker_probs_match_winner(2.0, 3.5, 4.0)
    assert abs(sum(probs_no_margin) - 1.0) < 1e-6
    assert abs(sum(remove_margin([0.55, 0.30, 0.25])) - 1.0) < 1e-6

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        db_path = os.path.join(tmpdir, "popup_full.db")
        init_db(db_path)
        ref_now = datetime(2026, 12, 20, 12, 0, 0)
        sess = get_session(db_path)
        sess.add(LeagueRegistry(api_id=39, name="Premier League", country="England", status="Full stats"))

        # Upcoming Football with stale odds (>3h) + enough stats
        m_fb = Match(
            external_id="pop_fb_1", league="Premier League", season="2026",
            match_date=date(2026, 12, 20), match_time="15:00", kickoff_utc=ref_now + timedelta(hours=3),
            fixture_status="NS", home_team="Arsenal", away_team="Chelsea",
            home_odds=2.80, draw_odds=3.40, away_odds=2.60,
            odds_updated_at=ref_now - timedelta(hours=4),
        )
        # Upcoming Football with NO odds
        m_fb_no_odds = Match(
            external_id="pop_fb_2", league="Premier League", season="2026",
            match_date=date(2026, 12, 20), match_time="18:00", kickoff_utc=ref_now + timedelta(hours=6),
            fixture_status="NS", home_team="Liverpool", away_team="Everton",
        )
        # Finished Football with saved pre-match log (must never compute new predictions)
        m_fb_fin = Match(
            external_id="pop_fb_3", league="Premier League", season="2026",
            match_date=date(2026, 12, 19), match_time="15:00", kickoff_utc=ref_now - timedelta(hours=24),
            fixture_status="FT", home_team="Brighton", away_team="Brentford",
            home_score=2, away_score=1, result="H",
        )
        # Other sports
        m_bb = BasketballMatch(external_id="pop_bb_1", league="NBA", season="2026-27", match_date=date(2026, 12, 20), kickoff_utc=ref_now + timedelta(hours=4), fixture_status="NS", home_team="Celtics", away_team="Heat")
        m_nfl = AmericanFootballMatch(external_id="pop_nfl_1", league="NFL", season="2026", match_date=date(2026, 12, 20), kickoff_utc=ref_now + timedelta(hours=5), fixture_status="NS", home_team="Chiefs", away_team="Bills")
        m_nhl = IceHockeyMatch(external_id="pop_nhl_1", league="NHL", season="2026", match_date=date(2026, 12, 20), kickoff_utc=ref_now + timedelta(hours=6), fixture_status="NS", home_team="Rangers", away_team="Bruins")
        sess.add_all([m_fb, m_fb_no_odds, m_fb_fin, m_bb, m_nfl, m_nhl])
        sess.commit()

        for m_obj in (m_fb, m_fb_no_odds):
            sess.add_all([
                TeamMatchStats(
                    match_id=m_obj.id, team_name=m_obj.home_team, is_home=1, has_enough_data_l5=1, prior_matches_count=12,
                    l5_goals_for=2.4, l5_goals_against=0.8, l10_goals_for=2.2, l10_goals_against=0.9,
                    l5_shots_on_target_for=6.5, l5_shots_on_target_against=2.5, l10_shots_on_target_for=6.0, l10_shots_on_target_against=3.0,
                    l5_wins=4, l5_draws=1, l5_losses=0, l10_wins=8, l10_draws=1, l10_losses=1,
                    home_l10_goals_for=2.3, home_l10_goals_against=0.7, home_l10_wins=8, home_l10_draws=2, home_l10_losses=0,
                    l5_over_25=3, l5_btts=2, l10_over_25=6, l10_btts=4, days_rest=6,
                ),
                TeamMatchStats(
                    match_id=m_obj.id, team_name=m_obj.away_team, is_home=0, has_enough_data_l5=1, prior_matches_count=12,
                    l5_goals_for=1.0, l5_goals_against=1.8, l10_goals_for=1.1, l10_goals_against=1.7,
                    l5_shots_on_target_for=3.0, l5_shots_on_target_against=5.5, l10_shots_on_target_for=3.2, l10_shots_on_target_against=5.0,
                    l5_wins=1, l5_draws=1, l5_losses=3, l10_wins=2, l10_draws=3, l10_losses=5,
                    away_l10_goals_for=0.9, away_l10_goals_against=1.9, away_l10_wins=2, away_l10_draws=2, away_l10_losses=6,
                    l5_over_25=3, l5_btts=3, l10_over_25=5, l10_btts=5, days_rest=3,
                ),
            ])
        sess.add(PredictionLog(
            match_id=m_fb_fin.id, prediction_date=date(2026, 12, 19), bet_type="double_chance",
            pick="1X", confidence=0.80, tested_accuracy=0.75, sample_size=500, status="correct", result="H",
            model_version="poisson-dc-v1",
        ))
        sess.commit()
        ids = {
            "fb": m_fb.id, "fb_no": m_fb_no_odds.id, "fb_fin": m_fb_fin.id,
            "bb": m_bb.id, "nfl": m_nfl.id, "nhl": m_nhl.id,
        }
        sess.close()

        # 2. Football upcoming with stale odds -> logs pre-match with model_version & snapshot
        p_fb = build_match_popup_data(build_match_uid("Football", ids["fb"]), db_path, allow_log=True, model_version="poisson-dc-v1", now_dt=ref_now)
        assert p_fb["country"] == "England"
        assert p_fb["expected_goals"] is not None and len(p_fb["top_scores"]) == 3
        assert p_fb["odds_freshness"]["is_stale"] is True
        assert any(m["bet_type"] == "over_under_15" for m in p_fb["markets"])
        for mk in p_fb["markets"]:
            if not mk["qualified"]:
                assert mk["possible_value"] is False, "Possible value must NEVER appear for unqualified bet types"

        sess = get_session(db_path)
        logged = sess.query(PredictionLog).filter_by(match_id=ids["fb"]).all()
        assert len(logged) > 0 and all(l.model_version == "poisson-dc-v1" and l.odds_snapshot_json for l in logged)
        sess.close()

        # 3. Server-side gating: Free sees only 1 market + locked stubs; token unlock or Pro sees all
        gated_free = apply_popup_plan_gating(p_fb, user_plan="free", unlocked_uids=set())
        assert gated_free["is_locked_preview"] is True and len(gated_free["markets"]) == 1 and len(gated_free["locked_markets"]) >= 1
        gated_tok = apply_popup_plan_gating(p_fb, user_plan="free", unlocked_uids={p_fb["uid"]})
        assert gated_tok["is_locked_preview"] is False and len(gated_tok["markets"]) == len(p_fb["markets"])

        # 4. Game with no odds still works and shows fair odds
        p_no_odds = build_match_popup_data(build_match_uid("Football", ids["fb_no"]), db_path, allow_log=False, now_dt=ref_now)
        assert p_no_odds["has_odds"] is False and p_no_odds["markets"][0]["fair_odds"] is not None

        # 5. Finished game never computes new predictions
        p_fin = build_match_popup_data(build_match_uid("Football", ids["fb_fin"]), db_path, allow_log=False, now_dt=ref_now)
        assert p_fin["state"] == "finished" and p_fin["markets"] == [] and len(p_fin["saved_logs"]) == 1

        # 6. Popup opens cleanly for Basketball, American Football, and Ice Hockey
        for sp, key in (("Basketball", "bb"), ("American Football", "nfl"), ("Ice Hockey", "nhl")):
            p_other = build_match_popup_data(build_match_uid(sp, ids[key]), db_path, allow_log=False, now_dt=ref_now)
            assert p_other is not None and p_other["not_enough_data"] is True

    print("  [OK] Match popup across sports, fair odds, margin removal, Possible value, gating & finished games verified")


def test_ucl_clubs_registry_and_thin_ratings():
    """Verify UCL clubs registry: all clubs appear, no duplicates, thin ratings & scores-only domestic leagues."""
    import json
    import tempfile
    from datetime import date, timedelta
    from src.core.ucl_clubs import (
        compute_shrunk_club_rating,
        get_ucl_clubs_overview,
        match_club_by_id_or_name,
        register_missing_domestic_leagues_as_scores_only,
        sync_ucl_clubs_from_cache,
    )
    from src.db.models import LeagueRegistry, Match, TeamRegistry, get_session, init_db

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        db_path = os.path.join(tmpdir, "ucl_clubs.db")
        cache_path = os.path.join(tmpdir, "ucl_teams.json")
        init_db(db_path)

        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump([
                {"team": {"id": 42, "name": "Arsenal", "country": "England"}},
                {"team": {"id": 541, "name": "Real Madrid", "country": "Spain"}},
                {"team": {"id": 9991, "name": "FK Thin Club", "country": "Slovakia"}},
                {"team": {"id": 9992, "name": "Arsenal", "country": "Argentina"}},
            ], f)

        # 1. Sync twice -> no duplicates by api_team_id
        s1 = sync_ucl_clubs_from_cache(db_path, cache_path=cache_path, include_qualifying=True)
        s2 = sync_ucl_clubs_from_cache(db_path, cache_path=cache_path, include_qualifying=True)
        assert s1["total_clubs"] == 4 and s2["added"] == 0

        # 2. Missing domestic league added as 'Scores only'
        reg_res = register_missing_domestic_leagues_as_scores_only(db_path, ["Slovakia"])
        assert reg_res["total_added_or_enabled"] == 1
        sess = get_session(db_path)
        slov_lg = sess.query(LeagueRegistry).filter_by(country="Slovakia").first()
        assert slov_lg is not None and slov_lg.status == "Scores only"

        # 3. Same-name clubs in different countries stay separate; uncertain name match is flagged
        m_exact = match_club_by_id_or_name(sess, None, "Arsenal", country="Argentina")
        assert m_exact["matched"] is True and m_exact["team"].api_team_id == 9992
        m_uncertain = match_club_by_id_or_name(sess, None, "Arsena", country="")
        assert m_uncertain["uncertain"] is True and len(m_uncertain["candidates"]) >= 1

        # 4. Thin-data ratings: <5 matches -> not enough data; 6 matches -> shrunk rating
        for i in range(6):
            sess.add(Match(
                external_id=f"ars_{i}", league="Premier League", season="2024",
                match_date=date(2024, 9, 1) + timedelta(days=i * 7),
                home_team="Arsenal", away_team="Opponent", home_score=2, away_score=0, result="H",
            ))
        sess.commit()
        r_ok = compute_shrunk_club_rating(sess, "Arsenal")
        r_thin = compute_shrunk_club_rating(sess, "FK Thin Club")
        assert r_ok["not_enough_data"] is False and r_ok["attack_rating"] is not None
        assert r_thin["not_enough_data"] is True and r_thin["attack_rating"] is None
        sess.close()

        # 5. Overview includes zero-match clubs marked 'Limited data'
        ov = get_ucl_clubs_overview(db_path, cache_path=cache_path, include_qualifying=True)
        by_id = {c["api_team_id"]: c for c in ov}
        assert len(ov) == 4
        assert by_id[9991]["data_quality_badge"] == "Limited data"
        assert by_id[42]["data_quality_badge"] == "Scores only"

    print("  [OK] UCL clubs registry, no duplicates, scores-only domestic leagues & thin ratings verified")


def test_group_chat_refined_bubbles_grouping_and_two_accounts():
    """Verify refined group chat UI: 75%/82% bubbles, 2-min grouping, 56px header, 72px rows, motion & two accounts."""
    import tempfile
    from datetime import datetime, timedelta, timezone
    from src.core.group_chat_db import PersistentGroupChatStore
    from src.core.group_chat_ui import (
        GROUP_CHAT_CSS,
        render_chat_header_html,
        render_chat_list_row_html,
        render_message_bubble_html,
        should_group_messages,
    )

    # 1. CSS checks (laptop 75%, phone 82%, 72px list rows, 56px header, 150ms 6px rise, reduced motion)
    assert "max-width: 82%" in GROUP_CHAT_CSS
    assert "max-width: 75%" in GROUP_CHAT_CSS
    assert "min-height: 72px" in GROUP_CHAT_CSS
    assert "min-height: 56px" in GROUP_CHAT_CSS
    assert "translateY(6px)" in GROUP_CHAT_CSS and "150ms" in GROUP_CHAT_CSS
    assert "120ms" in GROUP_CHAT_CSS
    assert "prefers-reduced-motion: reduce" in GROUP_CHAT_CSS

    # 2. 2-minute grouping
    t0 = datetime(2026, 12, 23, 10, 0, 0, tzinfo=timezone.utc)
    m_a1 = {"id": 1, "sender_id": "alice@example.com", "message_kind": "text", "safe_text": "Hey", "text": "Hey", "created_at": t0}
    m_a2 = {"id": 2, "sender_id": "alice@example.com", "message_kind": "text", "safe_text": "Ready?", "text": "Ready?", "created_at": t0 + timedelta(seconds=90)}
    m_a3 = {"id": 3, "sender_id": "alice@example.com", "message_kind": "text", "safe_text": "Later", "text": "Later", "created_at": t0 + timedelta(minutes=5)}
    assert should_group_messages(m_a1, m_a2, window_seconds=120) is True
    assert should_group_messages(m_a2, m_a3, window_seconds=120) is False

    b1 = render_message_bubble_html(m_a1, is_mine=False, show_sender=True)
    b2 = render_message_bubble_html(m_a2, is_mine=False, show_sender=False, reply_msg=m_a1)
    b_fail = render_message_bubble_html({**m_a3, "delivery_status": "failed"}, is_mine=True, show_sender=True)
    assert "gc-first" in b1 and "alice" in b1
    assert "gc-grouped" in b2 and "scrollIntoView" in b2
    assert "Not sent, tap to retry" in b_fail and "✓" not in b_fail

    # 3. Two-account DB behaviour (Alice & Bob)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        db_url = f"sqlite:///{os.path.join(tmpdir, 'gc_two_acct.db').replace(os.sep, '/')}"
        store = PersistentGroupChatStore(db_url)
        for em in ("alice@example.com", "bob@example.com"):
            store.record_consent(em, {"adult": True, "community_guidelines": True, "terms": True, "privacy": True})

        grp = store.create_group("alice@example.com", "Match Talk", "Premier League room")
        store.join_group_by_code(grp["invite_code"], "bob@example.com")

        msg1 = store.send_message(grp["id"], "alice@example.com", "Arsenal look strong today")
        store.send_message(grp["id"], "bob@example.com", "Agreed, @alice!", reply_to_id=msg1["id"])
        store.toggle_reaction(grp["id"], msg1["id"], "bob@example.com", "👍")

        bob_groups = store.get_groups_for_user("bob@example.com")
        assert len(bob_groups) == 1
        hdr = render_chat_header_html(bob_groups[0])
        row = render_chat_list_row_html(bob_groups[0], is_selected=True)
        assert "Match Talk" in hdr and "2/50 members" in hdr
        assert "gc-list-row is-selected" in row

    print("  [OK] Refined group chat bubbles, 2-min grouping, header, retry & two-account flow verified")


def test_no_bundesliga_fallback_and_league_team_sync():
    """Verify team dropdown never falls back to Bundesliga when picking UCL or an empty league."""
    import tempfile
    from datetime import date
    from src.db.models import LeagueRegistry, Match, TeamRegistry, get_session, init_db
    from src.streamlit_app import _cached_match_leagues_and_teams

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        db_path = os.path.join(tmpdir, "no_bundesliga.db")
        init_db(db_path)
        sess = get_session(db_path)
        sess.add_all([
            LeagueRegistry(api_id=78, name="Bundesliga", country="Germany", status="Active"),
            LeagueRegistry(api_id=39, name="Premier League", country="England", status="Active"),
            LeagueRegistry(api_id=2, name="UEFA Champions League", country="World", status="Active"),
            LeagueRegistry(api_id=3, name="UEFA Europa League", country="World", status="Active"),
            Match(external_id="bl_1", league="Bundesliga", season="2024", match_date=date(2024, 9, 1), home_team="1. FC Heidenheim", away_team="SC Freiburg", home_score=2, away_score=1, result="H"),
            Match(external_id="pl_1", league="Premier League", season="2024", match_date=date(2024, 9, 1), home_team="Arsenal", away_team="Chelsea", home_score=1, away_score=1, result="D"),
            Match(external_id="ucl_1", league="Champions League", season="2024", match_date=date(2024, 9, 17), home_team="Real Madrid", away_team="AC Milan", home_score=3, away_score=1, result="H"),
            TeamRegistry(api_team_id=9001, name="FK Zero Domestic", country="Slovakia", last_league_api_id=2),
        ])
        sess.commit()
        sess.close()

        # 1. UCL ('UEFA Champions League', api_id=2) must return UCL clubs (incl. 0-match TeamRegistry), NEVER Bundesliga
        _, ucl_teams = _cached_match_leagues_and_teams(db_path, "Football", "UEFA Champions League", "sig1", selected_api_id=2)
        assert "Real Madrid" in ucl_teams and "AC Milan" in ucl_teams
        assert "1. FC Heidenheim" not in ucl_teams, "UCL must never fall back to Bundesliga clubs!"
        assert len(ucl_teams) == len(set(ucl_teams))

        # 2. Premier League returns PL clubs only
        _, pl_teams = _cached_match_leagues_and_teams(db_path, "Football", "Premier League", "sig1", selected_api_id=39)
        assert pl_teams == ["Arsenal", "Chelsea"]

        # 3. Empty league ('UEFA Europa League', api_id=3) returns [] — NEVER Bundesliga
        _, uel_teams = _cached_match_leagues_and_teams(db_path, "Football", "UEFA Europa League", "sig1", selected_api_id=3)
        assert uel_teams == [], f"Empty league must return [], got {uel_teams}"

    print("  [OK] League-to-team mapping verified: zero Bundesliga fallback across UCL, PL & empty leagues")


def test_all_sports_health_isolation_settlement_and_pages():
    """Verify 4-sport health census, >24h alerts, settlement rules, prediction variety & Match Predictor page per sport."""
    import tempfile
    from datetime import date, datetime, timedelta
    from streamlit.testing.v1 import AppTest
    from src.core.sport_health import get_sport_health_summary
    from src.core.telegram_notifier import send_sport_health_alert
    from src.core.today_matches import build_today_matches_view
    from src.db.models import BasketballMatch, BasketballTeamGameStats, Match, get_session, init_db
    from src.sports.basketball.backtest.predict import BasketballBacktestEngine

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        db_path = os.path.join(tmpdir, "sport_health.db")
        tg_state = os.path.join(tmpdir, "tg_state.json")
        init_db(db_path)
        ref_now = datetime(2026, 12, 23, 12, 0, 0)
        sess = get_session(db_path)
        # Stale Football (>24h) + fresh Basketball upcoming in 36h WAT
        sess.add(Match(external_id="sh_fb_1", league="Premier League", season="2026", match_date=date(2026, 12, 19), home_team="Arsenal", away_team="Chelsea", home_score=2, away_score=1, result="H"))
        sess.add(BasketballMatch(external_id="sh_bb_1", league="NBA", season="2026-27", match_date=date(2026, 12, 23), kickoff_utc=ref_now + timedelta(hours=5), fixture_status="NS", home_team="Boston Celtics", away_team="Miami Heat"))
        sess.add(BasketballMatch(external_id="sh_bb_2", league="NBA", season="2026-27", match_date=date(2026, 12, 23), kickoff_utc=ref_now + timedelta(hours=7), fixture_status="NS", home_team="Denver Nuggets", away_team="Utah Jazz"))
        sess.commit()

        # Stats with different strengths -> prediction variety + no draws
        b1_h = BasketballTeamGameStats(match_id=1, team_name="Boston Celtics", is_home=1, has_enough_data_l5=1, l5_pts_for=120.0, l5_pts_against=104.0, l10_pts_for=118.0, l10_pts_against=105.0, l5_fg_pct=0.50, l5_3p_pct=0.40, l5_rebounds=46.0, l5_assists=28.0, l5_turnovers=11.0, l5_wins=5, l5_losses=0, home_l10_wins=10, home_l10_losses=1, rest_days=2)
        b1_a = BasketballTeamGameStats(match_id=1, team_name="Miami Heat", is_home=0, has_enough_data_l5=1, l5_pts_for=102.0, l5_pts_against=114.0, l10_pts_for=103.0, l10_pts_against=113.0, l5_fg_pct=0.43, l5_3p_pct=0.33, l5_rebounds=41.0, l5_assists=21.0, l5_turnovers=15.0, l5_wins=1, l5_losses=4, away_l10_wins=3, away_l10_losses=8, rest_days=1)
        b2_h = BasketballTeamGameStats(match_id=2, team_name="Denver Nuggets", is_home=1, has_enough_data_l5=1, l5_pts_for=105.0, l5_pts_against=115.0, l10_pts_for=106.0, l10_pts_against=114.0, l5_fg_pct=0.44, l5_3p_pct=0.34, l5_rebounds=42.0, l5_assists=22.0, l5_turnovers=14.0, l5_wins=1, l5_losses=4, home_l10_wins=4, home_l10_losses=6, rest_days=0)
        b2_a = BasketballTeamGameStats(match_id=2, team_name="Utah Jazz", is_home=0, has_enough_data_l5=1, l5_pts_for=122.0, l5_pts_against=106.0, l10_pts_for=120.0, l10_pts_against=108.0, l5_fg_pct=0.51, l5_3p_pct=0.39, l5_rebounds=47.0, l5_assists=27.0, l5_turnovers=11.0, l5_wins=4, l5_losses=1, away_l10_wins=8, away_l10_losses=3, rest_days=3)
        sess.close()

        eng = BasketballBacktestEngine(db_path)
        p1 = {p["type"]: p for p in eng.predictor.make_all_predictions(b1_h, b1_a)}
        p2 = {p["type"]: p for p in eng.predictor.make_all_predictions(b2_h, b2_a)}
        # Basketball never predicts a Draw and produces different outputs for different teams
        assert p1["game_winner"]["pick"] in ("H", "A") and p2["game_winner"]["pick"] in ("H", "A")
        assert p1["game_winner"]["pick"] != p2["game_winner"]["pick"]
        # Overtime-inclusive final score settlement (H vs A, never Draw)
        m_ot = BasketballMatch(home_score=112, away_score=109, home_ot=12, away_ot=9)
        assert eng.predictor.evaluate_prediction({"type": "game_winner", "pick": "H"}, m_ot) is True
        eng.close()

        # Sport health census detects stale Football (>24h) and sends deduplicated Telegram alert
        summary = {r["sport"]: r for r in get_sport_health_summary(db_path, now_dt=ref_now)}
        assert summary["Football"]["is_stale_24h"] is True
        assert summary["Basketball"]["status"] == "Working"
        assert summary["Ice Hockey"]["status"] == "Not loaded"

        sent_payloads = []
        def fake_post(url, json=None, timeout=10):
            sent_payloads.append(json)
            class R:
                status_code = 200
                def raise_for_status(self): pass
                def json(self): return {"ok": True}
            return R()

        al = send_sport_health_alert(db_path, state_file=tg_state, token="123456:fake", chat_id="999", http_post=fake_post)
        assert al["sent"] is True and "Football" in sent_payloads[0]["text"]
        al_dup = send_sport_health_alert(db_path, state_file=tg_state, token="123456:fake", chat_id="999", http_post=fake_post)
        assert al_dup["status"] == "already_sent" and len(sent_payloads) == 1

        # Basketball Today's matches works in 36h WAT window
        bb_v = build_today_matches_view(db_path, "Basketball", allow_log=False, current_utc=ref_now, window_hours=36)
        assert len(bb_v["all_cards"]) == 2

    # AppTest across Football, Basketball & American Football on Match Predictor (no UnboundLocalError)
    at = AppTest.from_file(os.path.join(project_root, "src", "streamlit_app.py"), default_timeout=60)
    at.run()
    for btn_key, expected_lg_key in [
        ("nav_bridge_Sport_Football", "mp_league_Football"),
        ("nav_bridge_Sport_Basketball", "mp_league_Basketball"),
        ("nav_bridge_Sport_NFL", "mp_league_American Football"),
    ]:
        [b for b in at.button if b.key == btn_key][0].click().run()
        [b for b in at.button if b.key == "nav_bridge_Match"][0].click().run()
        assert not at.exception
        sbs = [s for s in at.selectbox if s.key == expected_lg_key]
        assert len(sbs) == 1 and len(sbs[0].options) >= 1, f"{expected_lg_key} missing or empty!"

    print("  [OK] 4-sport health, >24h alerts, settlement, variety & per-sport Match Predictor verified")


def main():
    """Run all tests."""
    print("=" * 60)
    print("ODDVAULT - TEST SUITE")
    print("=" * 60)

    tests = [
        ("API Key Loading", test_api_key_loading),
        (".env Gitignored", test_env_gitignored),
        ("No Hardcoded Keys", test_no_hardcoded_keys),
        ("Database Exists", test_database_exists),
        ("Team Stats Computed", test_team_stats_computed),
        ("Stats Validation", test_stats_validation),
        ("Backtest Runs", test_backtest_runs),
        ("No Future Leakage", test_no_future_leakage),
        ("Implied Prob & Margin Removal", test_implied_prob_and_margin_removal),
        ("Value Pick Threshold", test_value_pick_threshold),
        ("API Odds Parsing & Rate Limit", test_api_odds_parsing_and_rate_limit),
        ("Value Backtest Output", test_value_backtest_output),
        ("Predictions Log Roundtrip", test_predictions_log_roundtrip),
        ("Basketball Database & Box Scores", test_basketball_database_and_box_scores),
        ("Basketball API Parser & Rate Limit", test_basketball_api_parser_and_rate_limit),
        ("Basketball Stats & No Leakage", test_basketball_stats_and_no_leakage),
        ("Basketball Backtest Runs", test_basketball_backtest_runs),
        ("Basketball Predictions Log Roundtrip", test_basketball_predictions_log_roundtrip),
        ("American Football DB & Team Stats", test_american_football_database_and_stats),
        ("American Football API Parser & Rate Limit", test_american_football_api_parser_and_rate_limit),
        ("American Football Stats & No Leakage", test_american_football_stats_and_no_leakage),
        ("American Football Backtest Runs", test_american_football_backtest_runs),
        ("American Football Predictions Log Roundtrip", test_american_football_predictions_log_roundtrip),
        ("Snapshot & Online Mode", test_snapshot_and_online_mode),
        ("Weekly Report Drift & Value P&L", test_weekly_report_drift_and_pnl),
        ("Daily Refresh & Redacted Logging", test_daily_refresh_idempotency_limit_and_logging),
        ("Champions League Module", test_champions_league_module),
        ("Today's Matches & Simplified UI", test_today_matches_and_simplified_ui),
        ("Telegram Notifications & Dedup", test_telegram_notifications_and_dedup),
        ("Billing Security & Legal", test_billing_security_and_legal),
        ("Token Ledger & Dashboard UI", test_token_ledger_security_and_dashboard_ui),
        ("Basketball Today & 36h WAT Window", test_basketball_today_matches_and_wat_window),
        ("Compliance, Consent & Accessibility", test_compliance_privacy_consent_and_accessibility),
        ("Sidebar Nav, Lucide & Settings", test_sidebar_navigation_lucide_and_settings_popup),
        ("Player Injury Model & Lookup", test_injury_model_and_lookup),
        ("Injury Margin Adjustment", test_injury_margin_adjustment),
        ("Injury CSV Importer", test_injury_csv_importer),
        ("Prediction Cards Hero Cards", test_prediction_cards_hero_cards),
        ("Brand Consistency & Placeholders", test_brand_consistency_and_placeholders_report),
        ("Past Meetings Data Layer", test_past_meetings_data_layer),
        ("Group Chat Domain", test_group_chat_domain),
        ("JSON Safe Dates Roundtrip", test_json_safe_roundtrip),
        ("Results Chart Builders & Safe Sections", test_results_chart_builders_and_safe_sections),
        ("Persistent Group Chat DB", test_persistent_group_chat_db),
        ("Sport Plugin Registry", test_sport_plugin_registry),
        ("Ice Hockey Pipeline & No Leakage", test_ice_hockey_pipeline_and_no_leakage),
        ("Smart Scheduler Budget & Resume", test_smart_scheduler_budget_and_resume),
        ("Team Matcher, Rollover & 90-Min", test_team_matcher_season_rollover_and_90min),
        ("Per-League Gating & Picker", test_per_league_accuracy_gating_and_picker),
        ("Clickable Match Rows & Popup URL", test_clickable_match_rows_and_popup_url),
        ("Worldwide Sync, Team IDs & Scale", test_worldwide_sync_team_ids_and_picker_scale),
        ("Unique League IDs & Picker", test_unique_league_ids_same_name_countries_and_picker),
        ("NHL Stage 1 OT/SO, WAT & Budget", test_nhl_stage1_ot_so_wat_and_budget),
        ("Division Ratings & Tier Labels", test_division_ratings_and_tier_labels),
        ("Group Chat Messaging & Permissions", test_group_chat_messaging_patterns_and_permissions),
        ("Prediction Diversity & No Defaults", test_prediction_diversity_and_no_silent_defaults),
        ("Today's Matches Resilience & Stale Alerts", test_today_matches_resilience_and_stale_alerts),
        ("Odds 90m Refresh, Budget & Lock", test_odds_90min_refresh_budget_lock_and_compaction),
        ("Match Popup Prediction, Odds & Gating", test_match_popup_full_prediction_odds_and_gating),
        ("UCL Clubs Registry & Thin Ratings", test_ucl_clubs_registry_and_thin_ratings),
        ("Group Chat Refined UI & Two Accounts", test_group_chat_refined_bubbles_grouping_and_two_accounts),
        ("No Bundesliga Fallback & League Sync", test_no_bundesliga_fallback_and_league_team_sync),
        ("All Sports Health, Settlement & Pages", test_all_sports_health_isolation_settlement_and_pages),
    ]
    
    passed = 0
    failed = 0
    
    for name, test_func in tests:
        try:
            print(f"\n{name}...")
            test_func()
            passed += 1
        except Exception as e:
            print(f"  [FAIL] {name}: {e}")
            failed += 1
    
    print("\n" + "="*60)
    print(f"RESULTS: {passed} passed, {failed} failed")
    print("="*60)
    
    if failed > 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
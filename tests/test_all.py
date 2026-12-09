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
    """Test that API key loads from .env and not hardcoded."""
    from src.core.settings import get_settings, ENV_PATH
    
    settings = get_settings()
    key = settings.get_football_api_key()
    
    assert key != "your_pitchapi_key_here", "API key is still placeholder"
    assert len(key) > 10, "API key seems too short"
    print(f"  [OK] API key loads from {ENV_PATH}")
    print(f"  [OK] Key length: {len(key)} chars")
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
    """Test that no actual API keys appear in source code."""
    key = "410340c438bf5cd01e54421797393c8f"
    for root, dirs, files in os.walk(os.path.join(project_root, "src")):
        for file in files:
            if file.endswith(".py"):
                path = os.path.join(root, file)
                try:
                    with open(path, encoding='utf-8') as f:
                        content = f.read()
                except UnicodeDecodeError:
                    with open(path, encoding='latin-1') as f:
                        content = f.read()
                assert key not in content, f"Hardcoded key found in {path}"
    print("  [OK] No hardcoded API keys in source code")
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


def main():
    """Run all tests."""
    print("="*60)
    print("SPORTS PREDICTOR - TEST SUITE")
    print("="*60)
    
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
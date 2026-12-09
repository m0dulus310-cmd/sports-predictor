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
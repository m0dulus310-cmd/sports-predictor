import os
import sys
from datetime import date, timedelta
from typing import List, Dict
import json

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))))
from src.core.settings import get_settings
from src.db.models import Match, TeamMatchStats, get_session, init_db
from src.sports.football.backtest.predict import PredictionEngine, BacktestEngine


def load_backtest_results() -> Dict:
    """Load backtest results from file."""
    # Go up 5 levels to project root
    project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
    results_path = os.path.join(project_root, 'results', 'backtest_results.json')
    if os.path.exists(results_path):
        with open(results_path, 'r') as f:
            return json.load(f)
    return None


def get_upcoming_matches(db_path: str = None, days_ahead: int = 7) -> List[Match]:
    """Get upcoming matches within the next N days."""
    session = get_session(db_path)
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


def find_top_picks(db_path: str = None, days_ahead: int = 7) -> List[Dict]:
    """Find top 5 qualified picks for upcoming matches."""
    # Load backtest results
    backtest_data = load_backtest_results()
    if not backtest_data:
        print("No backtest results found. Run backtest first.")
        return []
    
    accuracy_results = backtest_data.get("results", {})
    qualified_types = {k for k, v in accuracy_results.items() if v.get("qualified", False)}
    
    if not qualified_types:
        print("No bet types qualified at 60%+ accuracy with 50+ test matches.")
        return []
    
    print(f"Qualified bet types: {', '.join(qualified_types)}")
    
    # Get upcoming matches
    matches = get_upcoming_matches(db_path, days_ahead)
    print(f"Found {len(matches)} upcoming matches in next {days_ahead} days")
    
    if not matches:
        print("No upcoming matches found.")
        return []
    
    # Initialize engine
    engine = BacktestEngine(db_path)
    
    picks = []
    
    for match in matches:
        home_stats = engine.session.query(TeamMatchStats).filter(
            TeamMatchStats.match_id == match.id,
            TeamMatchStats.team_name == match.home_team,
            TeamMatchStats.has_enough_data_l5 == 1
        ).first()
        
        away_stats = engine.session.query(TeamMatchStats).filter(
            TeamMatchStats.match_id == match.id,
            TeamMatchStats.team_name == match.away_team,
            TeamMatchStats.has_enough_data_l5 == 1
        ).first()
        
        if not home_stats or not away_stats:
            continue
        
        predictions = engine.predictor.make_all_predictions(home_stats, away_stats)
        
        for pred in predictions:
            if pred["type"] in qualified_types:
                acc = accuracy_results[pred["type"]]
                picks.append({
                    "match": f"{match.home_team} vs {match.away_team}",
                    "date": str(match.match_date),
                    "time": match.match_time,
                    "pick": pred["pick"],
                    "type": pred["type"],
                    "confidence": pred["confidence"],
                    "tested_accuracy": acc["accuracy"],
                    "sample_size": acc["total"],
                    "reasons": pred["reasons"]
                })
    
    engine.close()
    
    # Sort by combined score (confidence * tested_accuracy)
    picks.sort(key=lambda x: x["confidence"] * x["tested_accuracy"], reverse=True)
    
    return picks[:5]


def print_top_picks(db_path: str = None, days_ahead: int = 7):
    """Print top 5 picks in readable format."""
    picks = find_top_picks(db_path, days_ahead)
    
    print("\n" + "="*70)
    print("TOP 5 PICKS (Qualified: 60%+ accuracy, 50+ test matches)")
    print("="*70)
    
    if not picks:
        print("\nNo qualified picks found.")
        print("Either no bet types meet the 60% threshold, or no upcoming matches have enough data.")
        print("="*70)
        return
    
    for i, pick in enumerate(picks, 1):
        print(f"\n{i}. {pick['date']} {pick['time'] or ''} - {pick['match']}")
        print(f"   Pick: {pick['pick']} ({pick['type'].replace('_', ' ').title()})")
        print(f"   Confidence: {pick['confidence']:.0%} | Tested Accuracy: {pick['tested_accuracy']:.1%} ({pick['sample_size']} matches)")
        print(f"   Reasons:")
        for reason in pick['reasons']:
            print(f"     • {reason}")
    
    print("\n" + "="*70)
    print("⚠️  REMINDER: Picks are based on historical patterns, not guarantees.")
    print("   Only bet what you can afford to lose.")
    print("="*70)


def save_picks_to_file(picks: List[Dict], db_path: str = None):
    """Save picks to JSON file for web app."""
    project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
    output = {
        "generated": str(date.today()),
        "picks": picks,
        "disclaimer": "Picks are based on historical backtesting. Not financial advice. Only bet what you can afford to lose."
    }
    
    os.makedirs(os.path.join(project_root, "results"), exist_ok=True)
    with open(os.path.join(project_root, "results", "top_picks.json"), "w") as f:
        json.dump(output, f, indent=2)
    
    print(f"Saved {len(picks)} picks to results/top_picks.json")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Find top picks for upcoming matches")
    parser.add_argument("--days", type=int, default=7, help="Days ahead to look for matches")
    parser.add_argument("--save", action="store_true", help="Save picks to JSON file")
    args = parser.parse_args()
    
    db_path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))), 'data', 'matches.db')
    init_db(db_path)
    
    picks = find_top_picks(db_path, args.days)
    print_top_picks(db_path, args.days)
    
    if args.save:
        save_picks_to_file(picks, db_path)
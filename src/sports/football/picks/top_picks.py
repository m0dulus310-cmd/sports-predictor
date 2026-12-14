import os
import sys
from datetime import date, timedelta
from typing import List, Dict
import json

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))))
from src.core.json_safe import to_json_safe
from src.core.settings import get_settings
from src.core.weekly_report import DEFAULT_OVERRIDES_PATH, build_weekly_report
from src.db.models import Match, TeamMatchStats, get_session, init_db
from src.sports.football.backtest.predict import BacktestEngine, get_calibrated_prob
from src.sports.football.stats.compute_stats import TeamStatsCalculator
from src.sports.football.value.analysis import (
    VALUE_THRESHOLD,
    get_pick_odds_and_bookmaker_prob,
    is_value_pick,
    value_edge,
)


def load_backtest_results() -> Dict:
    """Load domestic football backtest results from file."""
    project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
    results_path = os.path.join(project_root, 'results', 'backtest_results.json')
    if os.path.exists(results_path):
        with open(results_path, 'r') as f:
            return json.load(f)
    return None


def load_ucl_backtest_results() -> Dict:
    """Load separate UEFA Champions League backtest results from file."""
    project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
    results_path = os.path.join(project_root, 'results', 'ucl_backtest_results.json')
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


def find_top_picks(
    db_path: str = None,
    days_ahead: int = 7,
    log_predictions: bool = True,
    value_only: bool = False,
    overrides_path: str = DEFAULT_OVERRIDES_PATH,
) -> List[Dict]:
    """Find top 5 qualified picks for upcoming matches, ranked by value edge."""
    backtest_data = load_backtest_results()
    if not backtest_data:
        print("No backtest results found. Run backtest first.")
        return []

    accuracy_results = backtest_data.get("results", {})
    calibration = backtest_data.get("calibration", {})
    qualified_types = {k for k, v in accuracy_results.items() if v.get("qualified", False)}

    ucl_backtest = load_ucl_backtest_results() or {}
    ucl_accuracy_results = ucl_backtest.get("results", {})
    ucl_qualified_types = {k for k, v in ucl_accuracy_results.items() if v.get("qualified", False)}

    paused_all = build_weekly_report(db_path=db_path, overrides_path=overrides_path)["paused_bet_types"]
    paused_fb = {bt for sp, bt in paused_all if sp == "football"}
    if paused_fb & (qualified_types | ucl_qualified_types):
        print(f"Paused from Top 5 (underperforming vs backtest): {', '.join(sorted(paused_fb & (qualified_types | ucl_qualified_types)))}")
        qualified_types -= paused_fb
        ucl_qualified_types -= paused_fb

    if not qualified_types:
        print("No active qualified bet types available for Top 5.")
        return []

    print(f"Qualified bet types: {', '.join(sorted(qualified_types))}")

    matches = get_upcoming_matches(db_path, days_ahead)
    print(f"Found {len(matches)} upcoming matches in next {days_ahead} days")

    if not matches:
        print("No upcoming matches found.")
        return []

    engine = BacktestEngine(db_path)
    calc = TeamStatsCalculator(db_path)

    picks = []

    for match in matches:
        home_stats = engine.session.query(TeamMatchStats).filter(
            TeamMatchStats.match_id == match.id,
            TeamMatchStats.team_name == match.home_team,
        ).first()

        away_stats = engine.session.query(TeamMatchStats).filter(
            TeamMatchStats.match_id == match.id,
            TeamMatchStats.team_name == match.away_team,
        ).first()

        if not home_stats or not away_stats:
            computed_home, computed_away = calc.compute_team_stats_for_match(match)
            if computed_home and computed_away:
                home_stats = home_stats or computed_home
                away_stats = away_stats or computed_away

        if (
            not home_stats
            or not away_stats
            or home_stats.has_enough_data_l5 != 1
            or away_stats.has_enough_data_l5 != 1
        ):
            continue

        is_ucl = (match.league == "Champions League")
        match_qual_types = ucl_qualified_types if is_ucl else qualified_types
        match_acc_results = ucl_accuracy_results if is_ucl else accuracy_results
        if not match_qual_types:
            continue

        ctx = engine.predictor.get_match_context(match, home_stats, away_stats)
        predictions = engine.predictor.make_all_predictions(home_stats, away_stats, match_context=ctx)

        for pred in predictions:
            if pred["type"] not in match_qual_types or pred["confidence"] < 0.55:
                continue

            acc = match_acc_results[pred["type"]]
            model_prob = get_calibrated_prob(pred["type"], pred["confidence"], calibration)
            odds, bm_prob = get_pick_odds_and_bookmaker_prob(match, pred["type"], pred["pick"])
            edge = value_edge(model_prob, bm_prob) if bm_prob is not None else None
            val_flag = is_value_pick(model_prob, bm_prob, VALUE_THRESHOLD)

            if value_only and not val_flag:
                continue

            picks.append({
                "match_id": match.id,
                "league": match.league,
                "match": f"{match.home_team} vs {match.away_team}",
                "date": str(match.match_date),
                "time": match.match_time,
                "pick": pred["pick"],
                "type": pred["type"],
                "confidence": pred["confidence"],
                "model_prob": round(model_prob, 4),
                "bookmaker_prob": round(bm_prob, 4) if bm_prob is not None else None,
                "odds": round(odds, 3) if odds is not None else None,
                "value_edge": round(edge, 4) if edge is not None else None,
                "is_value": val_flag,
                "tested_accuracy": acc["accuracy"],
                "sample_size": acc["total"],
                "reasons": pred["reasons"],
            })

    calc.close()

    # Rank by value: value picks first, then highest value edge, then model_prob * tested_accuracy
    picks.sort(
        key=lambda x: (
            1 if x["is_value"] else 0,
            x["value_edge"] if x["value_edge"] is not None else -999.0,
            x["model_prob"] * x["tested_accuracy"],
        ),
        reverse=True,
    )

    top_picks = picks[:5]

    if log_predictions and top_picks:
        engine.save_predictions(top_picks, prediction_date=date.today())

    engine.close()
    return top_picks


def print_top_picks(db_path: str = None, days_ahead: int = 7, value_only: bool = False):
    """Print top 5 picks in readable format."""
    picks = find_top_picks(db_path, days_ahead, log_predictions=True, value_only=value_only)

    print("\n" + "=" * 75)
    print("TOP 5 PICKS (Qualified: 60%+ tested accuracy, ranked by value)")
    print("=" * 75)

    if not picks:
        print("\nNo qualified picks found.")
        print("Either no bet types meet the qualification rules, no upcoming matches have odds/data, or no value picks cleared the threshold.")
        print("=" * 75)
        print("REMINDER: Nothing is guaranteed. Past patterns do not guarantee future results.")
        print("Only bet what you can afford to lose.")
        print("=" * 75)
        return

    for i, pick in enumerate(picks, 1):
        odds_str = f"{pick['odds']:.2f}" if pick.get("odds") else "N/A"
        bm_str = f"{pick['bookmaker_prob']:.1%}" if pick.get("bookmaker_prob") is not None else "N/A"
        if pick.get("value_edge") is not None:
            edge_str = f"{pick['value_edge']:+.1%}"
            val_label = f"VALUE PICK ({edge_str} above bookmaker)" if pick["is_value"] else f"No Value ({edge_str} vs bookmaker)"
        else:
            val_label = "Odds not available yet"

        print(f"\n{i}. {pick['date']} {pick['time'] or ''} - {pick['match']} ({pick.get('league', '')})")
        print(f"   Pick: {pick['pick']} ({pick['type'].replace('_', ' ').title()}) | Odds: {odds_str} | {val_label}")
        print(
            f"   Model Chance: {pick['model_prob']:.1%} | Bookmaker Chance: {bm_str} | "
            f"Tested Accuracy: {pick['tested_accuracy']:.1%} ({pick['sample_size']} matches)"
        )
        print("   Reasons:")
        for reason in pick['reasons']:
            print(f"     - {reason}")

    print("\n" + "=" * 75)
    print("DISCLAIMER: Picks are based on historical patterns, NOT guarantees.")
    print("Bookmaker odds are hard to beat. Only bet what you can afford to lose.")
    print("=" * 75)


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
        json.dump(to_json_safe(output), f, indent=2)
    
    print(f"Saved {len(picks)} picks to results/top_picks.json")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Find top picks for upcoming matches")
    parser.add_argument("--days", type=int, default=7, help="Days ahead to look for matches")
    parser.add_argument("--value-only", action="store_true", help="Only show picks that beat bookmaker probability by 5%%+")
    parser.add_argument("--save", action="store_true", help="Save picks to JSON file")
    args = parser.parse_args()

    db_path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))), 'data', 'matches.db')
    init_db(db_path)

    print_top_picks(db_path, args.days, value_only=args.value_only)

    if args.save:
        picks = find_top_picks(db_path, args.days, log_predictions=False, value_only=args.value_only)
        save_picks_to_file(picks, db_path)
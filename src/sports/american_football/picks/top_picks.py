"""Find and log Top 5 qualified American Football (NFL) picks for upcoming games."""

import json
import os
import sys
from datetime import date, timedelta
from typing import Dict, List

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))))
from src.core.weekly_report import DEFAULT_OVERRIDES_PATH, build_weekly_report
from src.db.models import (
    AmericanFootballMatch,
    AmericanFootballTeamGameStats,
    get_session,
)
from src.sports.american_football.backtest.predict import (
    AmericanFootballBacktestEngine,
    DEFAULT_NFL_SPREAD_LINE,
    DEFAULT_NFL_TOTAL_LINE,
)
from src.sports.american_football.stats.compute_stats import AmericanFootballStatsCalculator


def load_nfl_backtest_results() -> Dict:
    project_root = os.path.dirname(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    )
    results_path = os.path.join(project_root, "results", "american_football_backtest_results.json")
    if os.path.exists(results_path):
        with open(results_path, "r") as f:
            return json.load(f)
    return None


def find_top_nfl_picks(
    db_path: str = None,
    days_ahead: int = 7,
    log_predictions: bool = True,
    overrides_path: str = DEFAULT_OVERRIDES_PATH,
) -> List[Dict]:
    backtest_data = load_nfl_backtest_results()
    if not backtest_data:
        return []

    results = backtest_data.get("results", {})
    qualified_types = {k for k, v in results.items() if v.get("qualified", False)}
    paused_all = build_weekly_report(db_path=db_path, overrides_path=overrides_path)["paused_bet_types"]
    qualified_types -= {bt for sp, bt in paused_all if sp == "american_football"}
    if not qualified_types:
        return []

    session = get_session(db_path)
    today = date.today()
    upcoming = (
        session.query(AmericanFootballMatch)
        .filter(
            AmericanFootballMatch.match_date >= today,
            AmericanFootballMatch.match_date <= today + timedelta(days=days_ahead),
            AmericanFootballMatch.home_score.is_(None),
        )
        .order_by(AmericanFootballMatch.match_date)
        .all()
    )
    session.close()
    if not upcoming:
        return []

    engine = AmericanFootballBacktestEngine(db_path)
    calc = AmericanFootballStatsCalculator(db_path)
    picks = []

    for match in upcoming:
        hs = (
            engine.session.query(AmericanFootballTeamGameStats)
            .filter(
                AmericanFootballTeamGameStats.match_id == match.id,
                AmericanFootballTeamGameStats.team_name == match.home_team,
            )
            .first()
        )
        as_ = (
            engine.session.query(AmericanFootballTeamGameStats)
            .filter(
                AmericanFootballTeamGameStats.match_id == match.id,
                AmericanFootballTeamGameStats.team_name == match.away_team,
            )
            .first()
        )
        if not hs or not as_:
            ch, ca = calc.compute_team_stats_for_match(match)
            hs = hs or ch
            as_ = as_ or ca

        if not hs or not as_ or hs.has_enough_data_l3 != 1 or as_.has_enough_data_l3 != 1:
            continue

        s_line = match.spread_line if match.spread_line is not None else DEFAULT_NFL_SPREAD_LINE
        t_line = match.total_line if match.total_line is not None else DEFAULT_NFL_TOTAL_LINE
        preds = engine.predictor.make_all_predictions(hs, as_, spread_line=s_line, total_line=t_line)

        for p in preds:
            if p["type"] in qualified_types and p["confidence"] >= 0.55:
                acc = results[p["type"]]
                picks.append({
                    "match_id": match.id,
                    "league": match.league,
                    "match": f"{match.home_team} vs {match.away_team}",
                    "date": str(match.match_date),
                    "time": match.match_time,
                    "pick": p["pick"],
                    "type": p["type"],
                    "confidence": p["confidence"],
                    "tested_accuracy": acc["accuracy"],
                    "sample_size": acc["total"],
                    "reasons": p["reasons"],
                })

    calc.close()
    picks.sort(key=lambda x: x["confidence"] * x["tested_accuracy"], reverse=True)
    top = picks[:5]

    if log_predictions and top:
        engine.save_predictions(top, prediction_date=today)

    engine.close()
    return top

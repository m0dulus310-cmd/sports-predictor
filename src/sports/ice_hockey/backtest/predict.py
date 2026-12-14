"""Chronological backtest and explainable predictions for Ice Hockey (NHL).

Qualification rules (strictly enforced, never lowered):
- Tested accuracy >= 60.0%
- Sample size >= 50 test games
- Beats naive baseline by >= 3.0 percentage points
"""

import json
import os
from typing import Dict, List, Optional, Tuple

from src.core.json_safe import to_json_safe
from src.db.models import IceHockeyMatch, IceHockeyTeamGameStats, get_session, init_db

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
HOCKEY_BACKTEST_PATH = os.path.join(PROJECT_ROOT, "data", "ice_hockey_backtest_results.json")

MIN_ACCURACY = 60.0
MIN_TEST_GAMES = 50
MIN_EDGE_OVER_BASELINE = 3.0


def predict_from_stats(home_stats: Dict, away_stats: Dict, total_line: float = 5.5) -> Dict:
    """Explainable pre-game NHL predictions from rolling team stats."""
    if not home_stats.get("sufficient_data") or not away_stats.get("sufficient_data"):
        return {
            "sufficient_data": False,
            "reason": "Not enough earlier games (need at least 5 games per team).",
            "picks": {},
        }

    h_gf = float(home_stats.get("l10_goals_for") or home_stats.get("l5_goals_for") or 3.0)
    h_ga = float(home_stats.get("l10_goals_against") or home_stats.get("l5_goals_against") or 3.0)
    a_gf = float(away_stats.get("l10_goals_for") or away_stats.get("l5_goals_for") or 3.0)
    a_ga = float(away_stats.get("l10_goals_against") or away_stats.get("l5_goals_against") or 3.0)

    h_win = float(home_stats.get("l10_win_pct") or 0.5)
    a_win = float(away_stats.get("l10_win_pct") or 0.5)

    # Expected goals with slight home ice advantage (+0.20)
    exp_home_g = 0.5 * (h_gf + a_ga) + 0.15
    exp_away_g = 0.5 * (a_gf + h_ga) - 0.05
    exp_diff = (exp_home_g - exp_away_g) + 0.8 * (h_win - a_win)

    # Rest adjustment (back-to-back fatigue)
    h_rest = home_stats.get("rest_days")
    a_rest = away_stats.get("rest_days")
    reasons_winner: List[str] = [
        f"Home goal diff form: {h_gf:.2f} GF / {h_ga:.2f} GA vs Away {a_gf:.2f} GF / {a_ga:.2f} GA",
        f"Recent win rate (L10): Home {h_win*100:.0f}% vs Away {a_win*100:.0f}%",
    ]
    if h_rest == 1 and (a_rest is None or a_rest >= 2):
        exp_diff -= 0.25
        reasons_winner.append("Home team on a back-to-back (1 day rest)")
    elif a_rest == 1 and (h_rest is None or h_rest >= 2):
        exp_diff += 0.25
        reasons_winner.append("Away team on a back-to-back (1 day rest)")

    # 1) Game Winner (Moneyline)
    win_pick = "HOME" if exp_diff >= 0 else "AWAY"
    win_conf = min(0.82, max(0.51, 0.50 + abs(exp_diff) * 0.12))

    # 2) Puck Line (-1.5 / +1.5)
    puck_pick = "HOME_-1.5" if exp_diff >= 1.15 else "AWAY_+1.5"
    puck_conf = min(0.76, max(0.51, 0.52 + abs(exp_diff - 1.15) * 0.10))
    reasons_puck = [
        f"Projected goal margin: {exp_diff:+.2f} goals",
        "Home -1.5 requires winning by 2+ goals; otherwise Away +1.5 covers",
    ]

    # 3) Total Goals O/U
    exp_total = exp_home_g + exp_away_g
    tot_pick = f"OVER_{total_line}" if exp_total >= total_line else f"UNDER_{total_line}"
    tot_conf = min(0.78, max(0.51, 0.50 + abs(exp_total - total_line) * 0.11))
    reasons_tot = [
        f"Projected combined goals: {exp_total:.2f} vs line {total_line}",
    ]

    return {
        "sufficient_data": True,
        "projected_home_goals": round(exp_home_g, 2),
        "projected_away_goals": round(exp_away_g, 2),
        "projected_total": round(exp_total, 2),
        "picks": {
            "game_winner": {
                "pick": win_pick,
                "confidence": round(win_conf, 3),
                "reasons": reasons_winner,
            },
            "puck_line": {
                "pick": puck_pick,
                "confidence": round(puck_conf, 3),
                "reasons": reasons_puck,
            },
            "total_goals": {
                "pick": tot_pick,
                "confidence": round(tot_conf, 3),
                "reasons": reasons_tot,
            },
        },
    }


def _evaluate_bet_type(rows: List[Tuple[str, str, str]]) -> Dict:
    """rows: list of (predicted, actual, baseline_pick)."""
    n = len(rows)
    if n == 0:
        return {
            "accuracy": 0.0,
            "baseline_accuracy": 0.0,
            "edge_over_baseline": 0.0,
            "test_games": 0,
            "qualified": False,
            "fail_reason": "No finished test games with sufficient prior data yet.",
        }
    correct = sum(1 for pred, act, _ in rows if pred == act)
    base_correct = sum(1 for _, act, base in rows if base == act)
    acc = round(100.0 * correct / n, 2)
    base_acc = round(100.0 * base_correct / n, 2)
    edge = round(acc - base_acc, 2)
    fails = []
    if n < MIN_TEST_GAMES:
        fails.append(f"fewer than {MIN_TEST_GAMES} test games ({n})")
    if acc < MIN_ACCURACY:
        fails.append(f"accuracy {acc:.1f}% is below {MIN_ACCURACY:.0f}%")
    if edge < MIN_EDGE_OVER_BASELINE:
        fails.append(f"edge {edge:+.1f}% is below +{MIN_EDGE_OVER_BASELINE:.0f}%")
    return {
        "accuracy": acc,
        "baseline_accuracy": base_acc,
        "edge_over_baseline": edge,
        "test_games": n,
        "qualified": len(fails) == 0,
        "fail_reason": "; ".join(fails) if fails else "",
    }


def run_ice_hockey_backtest(db_path: Optional[str] = None, save_path: Optional[str] = HOCKEY_BACKTEST_PATH) -> Dict:
    init_db(db_path)
    session = get_session(db_path)
    try:
        matches = (
            session.query(IceHockeyMatch)
            .filter(IceHockeyMatch.home_score.isnot(None), IceHockeyMatch.away_score.isnot(None))
            .order_by(IceHockeyMatch.match_date.asc(), IceHockeyMatch.id.asc())
            .all()
        )
        stats_map: Dict[Tuple[int, str], IceHockeyTeamGameStats] = {
            (r.match_id, r.team): r for r in session.query(IceHockeyTeamGameStats).all()
        }

        eligible = []
        for m in matches:
            hs = stats_map.get((m.id, m.home_team))
            aws = stats_map.get((m.id, m.away_team))
            if hs and aws and hs.sufficient_data and aws.sufficient_data:
                eligible.append((m, hs, aws))

        # Chronological split: older 60% train/warmup, newer 40% out-of-sample test
        split_idx = int(len(eligible) * 0.6) if len(eligible) >= 10 else 0
        test_slice = eligible[split_idx:]

        eval_rows: Dict[str, List[Tuple[str, str, str]]] = {
            "game_winner": [],
            "puck_line": [],
            "total_goals": [],
        }

        for m, hs, aws in test_slice:
            h_dict = {
                "sufficient_data": True,
                "l5_goals_for": hs.l5_goals_for,
                "l5_goals_against": hs.l5_goals_against,
                "l10_goals_for": hs.l10_goals_for,
                "l10_goals_against": hs.l10_goals_against,
                "l10_win_pct": hs.l10_win_pct,
                "rest_days": hs.rest_days,
            }
            a_dict = {
                "sufficient_data": True,
                "l5_goals_for": aws.l5_goals_for,
                "l5_goals_against": aws.l5_goals_against,
                "l10_goals_for": aws.l10_goals_for,
                "l10_goals_against": aws.l10_goals_against,
                "l10_win_pct": aws.l10_win_pct,
                "rest_days": aws.rest_days,
            }
            line = float(m.total_line or 5.5)
            pred = predict_from_stats(h_dict, a_dict, total_line=line)
            picks = pred["picks"]

            actual_winner = "HOME" if (m.home_score or 0) > (m.away_score or 0) else "AWAY"
            eval_rows["game_winner"].append((picks["game_winner"]["pick"], actual_winner, "HOME"))

            margin = (m.home_score or 0) - (m.away_score or 0)
            actual_puck = "HOME_-1.5" if margin >= 2 else "AWAY_+1.5"
            eval_rows["puck_line"].append((picks["puck_line"]["pick"], actual_puck, "AWAY_+1.5"))

            tot_goals = (m.home_score or 0) + (m.away_score or 0)
            actual_tot = f"OVER_{line}" if tot_goals > line else f"UNDER_{line}"
            eval_rows["total_goals"].append((picks["total_goals"]["pick"], actual_tot, f"OVER_{line}"))

        results = {
            "sport": "Ice Hockey",
            "total_finished_matches": len(matches),
            "eligible_matches": len(eligible),
            "bet_types": {bt: _evaluate_bet_type(rows) for bt, rows in eval_rows.items()},
        }
        if save_path:
            os.makedirs(os.path.dirname(save_path), exist_ok=True)
            with open(save_path, "w", encoding="utf-8") as f:
                json.dump(to_json_safe(results), f, indent=2)
        return results
    finally:
        session.close()

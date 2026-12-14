"""Forward-test Results & Weekly Report across Football, Basketball, and American Football.

Plain-English purpose:
- Looks ONLY at real forward predictions saved BEFORE matches were played and resolved AFTER.
- Compares real accuracy per sport and bet type against the backtest accuracy.
- Computes 1-unit flat-stake profit/loss for value picks at their pre-match saved odds.
- Flags and pauses any bet type whose real accuracy drops far below its backtest accuracy
  until it recovers or you manually turn it back on.
"""

import json
import os
import sys
from collections import defaultdict
from datetime import date, timedelta
from typing import Dict, List, Optional, Set, Tuple

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from src.core.json_safe import to_json_safe
from src.db.models import (
    AmericanFootballMatch,
    AmericanFootballPredictionLog,
    BasketballMatch,
    BasketballPredictionLog,
    Match,
    PredictionLog,
    get_session,
)

MIN_FORWARD_SAMPLES_TO_FLAG = 10
DRIFT_THRESHOLD = 0.10  # Flag if real accuracy is >= 10 percentage points below backtest

DEFAULT_OVERRIDES_PATH = os.path.join(PROJECT_ROOT, "results", "bet_type_overrides.json")

BACKTEST_FILES = {
    "football": os.path.join(PROJECT_ROOT, "results", "backtest_results.json"),
    "basketball": os.path.join(PROJECT_ROOT, "results", "basketball_backtest_results.json"),
    "american_football": os.path.join(PROJECT_ROOT, "results", "american_football_backtest_results.json"),
}


def load_backtest_accuracies() -> Dict[str, Dict[str, Dict]]:
    """Load backtest accuracy and qualification info per sport and bet type."""
    out: Dict[str, Dict[str, Dict]] = {}
    for sport, path in BACKTEST_FILES.items():
        out[sport] = {}
        if not os.path.exists(path):
            continue
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            for bt, res in data.get("results", {}).items():
                out[sport][bt] = {
                    "accuracy": res.get("accuracy"),
                    "total": res.get("total", 0),
                    "qualified": bool(res.get("qualified", False)),
                }
        except Exception:
            pass
    return out


def load_overrides(overrides_path: str = DEFAULT_OVERRIDES_PATH) -> Dict[str, str]:
    """Load manual bet-type overrides ('auto', 'force_on', 'force_off')."""
    if not overrides_path or not os.path.exists(overrides_path):
        return {}
    try:
        with open(overrides_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def set_bet_type_override(
    sport: str,
    bet_type: str,
    mode: str,
    overrides_path: str = DEFAULT_OVERRIDES_PATH,
) -> Dict[str, str]:
    """Persist an override ('auto', 'force_on', 'force_off') for a sport + bet_type."""
    if mode not in ("auto", "force_on", "force_off"):
        raise ValueError(f"Invalid override mode: {mode}")
    overrides = load_overrides(overrides_path)
    key = f"{sport}:{bet_type}"
    if mode == "auto":
        overrides.pop(key, None)
    else:
        overrides[key] = mode
    os.makedirs(os.path.dirname(overrides_path), exist_ok=True)
    with open(overrides_path, "w", encoding="utf-8") as f:
        json.dump(to_json_safe(overrides), f, indent=2)
    return overrides


def _fetch_sport_logs(session, sport: str, log_model, match_model) -> List[Dict]:
    """Load all forward-logged rows (saved before or on match_date) for one sport."""
    rows = (
        session.query(log_model, match_model)
        .join(match_model, log_model.match_id == match_model.id)
        .order_by(match_model.match_date.asc(), log_model.prediction_date.asc(), log_model.id.asc())
        .all()
    )
    items = []
    for entry, match in rows:
        # Strict forward-only check: must be logged before or on the match date
        if match.match_date and entry.prediction_date and entry.prediction_date > match.match_date:
            continue
        odds = getattr(entry, "odds", None)
        is_val = bool(getattr(entry, "is_value", 0))
        pnl = getattr(entry, "profit", None)
        if pnl is None and odds is not None and odds > 1.0 and entry.status in ("correct", "incorrect"):
            pnl = (odds - 1.0) if entry.status == "correct" else -1.0

        items.append({
            "id": entry.id,
            "sport": sport,
            "bet_type": entry.bet_type,
            "pick": entry.pick,
            "prediction_date": entry.prediction_date,
            "match_date": match.match_date,
            "match": f"{match.home_team} vs {match.away_team}",
            "status": entry.status,
            "result": entry.result,
            "odds": odds,
            "is_value": is_val,
            "profit": round(pnl, 4) if pnl is not None else None,
            "tested_accuracy": entry.tested_accuracy,
        })
    return items


def build_weekly_report(
    db_path: str = None,
    days_back: Optional[int] = None,
    overrides_path: str = DEFAULT_OVERRIDES_PATH,
) -> Dict:
    """Build complete forward-test Results report across all 3 sports."""
    session = get_session(db_path)
    all_items = (
        _fetch_sport_logs(session, "football", PredictionLog, Match)
        + _fetch_sport_logs(session, "basketball", BasketballPredictionLog, BasketballMatch)
        + _fetch_sport_logs(session, "american_football", AmericanFootballPredictionLog, AmericanFootballMatch)
    )
    session.close()

    # For flagging/auto-pausing we always evaluate full forward history so drift detection is consistent,
    # while display metrics respect optional days_back filter.
    cutoff = (date.today() - timedelta(days=days_back)) if days_back is not None else None
    filtered_items = [
        it for it in all_items
        if cutoff is None or (it["match_date"] and it["match_date"] >= cutoff)
    ]

    backtest_acc = load_backtest_accuracies()
    overrides = load_overrides(overrides_path)

    # Compute drift flags on full forward history
    full_stats = defaultdict(lambda: {"resolved": 0, "correct": 0})
    for it in all_items:
        if it["status"] in ("correct", "incorrect"):
            k = (it["sport"], it["bet_type"])
            full_stats[k]["resolved"] += 1
            if it["status"] == "correct":
                full_stats[k]["correct"] += 1

    # Compute filtered display stats
    disp_stats = defaultdict(lambda: {"resolved": 0, "correct": 0, "pending": 0})
    for it in filtered_items:
        k = (it["sport"], it["bet_type"])
        if it["status"] in ("correct", "incorrect"):
            disp_stats[k]["resolved"] += 1
            if it["status"] == "correct":
                disp_stats[k]["correct"] += 1
        elif it["status"] == "pending":
            disp_stats[k]["pending"] += 1

    # Union of keys from backtest + logged predictions
    all_keys: Set[Tuple[str, str]] = set(disp_stats.keys()) | set(full_stats.keys())
    for sport, bt_map in backtest_acc.items():
        for bt, info in bt_map.items():
            if info.get("qualified") or (sport, bt) in all_keys:
                all_keys.add((sport, bt))

    by_sport_bet = []
    flagged_items = []
    paused_set: Set[Tuple[str, str]] = set()

    for sport, bt in sorted(all_keys):
        bt_info = backtest_acc.get(sport, {}).get(bt, {})
        bt_accuracy = bt_info.get("accuracy")
        bt_qualified = bt_info.get("qualified", False)

        # Drift check on full history
        fs = full_stats[(sport, bt)]
        full_resolved = fs["resolved"]
        full_real_acc = (fs["correct"] / full_resolved) if full_resolved > 0 else None
        is_flagged = bool(
            full_resolved >= MIN_FORWARD_SAMPLES_TO_FLAG
            and bt_accuracy is not None
            and full_real_acc is not None
            and (bt_accuracy - full_real_acc) >= DRIFT_THRESHOLD
        )

        override = overrides.get(f"{sport}:{bt}", "auto")
        if override == "force_off":
            allowed = False
            control_status = "Paused (Manual)"
        elif override == "force_on":
            allowed = True
            control_status = "Active (Manual Override)"
        elif is_flagged:
            allowed = False
            control_status = "Paused (Underperforming)"
        else:
            allowed = True
            control_status = "Active"

        if not allowed:
            paused_set.add((sport, bt))

        ds = disp_stats[(sport, bt)]
        resolved = ds["resolved"]
        correct = ds["correct"]
        real_acc = (correct / resolved) if resolved > 0 else None
        diff = (real_acc - bt_accuracy) if (real_acc is not None and bt_accuracy is not None) else None

        row = {
            "sport": sport,
            "bet_type": bt,
            "resolved": resolved,
            "correct": correct,
            "pending": ds["pending"],
            "real_accuracy": real_acc,
            "backtest_accuracy": bt_accuracy,
            "backtest_qualified": bt_qualified,
            "diff": diff,
            "flagged": is_flagged,
            "override": override,
            "allowed_in_top5": allowed,
            "control_status": control_status,
            "full_resolved": full_resolved,
            "full_real_accuracy": full_real_acc,
        }
        by_sport_bet.append(row)
        if is_flagged or not allowed:
            flagged_items.append(row)

    # Value picks running P&L (1 unit flat stake at saved pre-match odds)
    resolved_items = [
        it for it in filtered_items
        if it["status"] in ("correct", "incorrect")
    ]
    resolved_items.sort(key=lambda x: (str(x["match_date"]), str(x["prediction_date"]), x["id"]))

    value_bets_with_odds = [
        it for it in resolved_items
        if it["is_value"] and it["odds"] is not None and it["odds"] > 1.0
    ]
    all_bets_with_odds = [
        it for it in resolved_items
        if it["odds"] is not None and it["odds"] > 1.0
    ]

    def _build_pnl(bets: List[Dict]) -> Dict:
        cum = 0.0
        wins = 0
        curve = []
        for idx, b in enumerate(bets, 1):
            pnl = (b["odds"] - 1.0) if b["status"] == "correct" else -1.0
            if b["status"] == "correct":
                wins += 1
            cum = round(cum + pnl, 4)
            curve.append({
                "bet_number": idx,
                "date": str(b["match_date"]),
                "sport": b["sport"],
                "match": b["match"],
                "bet_type": b["bet_type"],
                "pick": b["pick"],
                "odds": b["odds"],
                "status": b["status"],
                "profit": round(pnl, 2),
                "cumulative_profit": round(cum, 2),
            })
        n = len(bets)
        return {
            "bets": n,
            "wins": wins,
            "win_rate": (wins / n) if n else 0.0,
            "total_profit": round(cum, 2),
            "roi": round(cum / n, 4) if n else 0.0,
            "curve": curve,
        }

    total_resolved = len(resolved_items)
    total_correct = sum(1 for it in resolved_items if it["status"] == "correct")
    total_pending = sum(1 for it in filtered_items if it["status"] == "pending")

    # Chronological running-accuracy series for Results line chart (1W / 1M / 3M / All tabs)
    accuracy_series = []
    run_corr = 0
    for idx, it in enumerate(resolved_items, 1):
        if it["status"] == "correct":
            run_corr += 1
        accuracy_series.append({
            "bet_number": idx,
            "date": str(it["match_date"] or it["prediction_date"] or ""),
            "match_date": it["match_date"],
            "match": it["match"],
            "sport": it["sport"],
            "bet_type": it["bet_type"],
            "pick": it["pick"],
            "odds": it["odds"],
            "status": it["status"],
            "profit": it["profit"] if it["profit"] is not None else (round((it["odds"] - 1.0), 2) if (it["odds"] and it["status"] == "correct") else (-1.0 if it["status"] == "incorrect" else 0.0)),
            "running_accuracy": round((run_corr / idx) * 100.0, 1),
        })

    # Compact recent history (newest first, includes resolved + pending)
    history_sorted = sorted(
        filtered_items,
        key=lambda x: (str(x["match_date"]), str(x["prediction_date"]), x["id"]),
        reverse=True,
    )
    history = []
    for it in history_sorted:
        odds_val = it["odds"] if (it["odds"] is not None and it["odds"] > 1.0) else None
        if it["status"] == "correct":
            row_pnl = it["profit"] if it["profit"] is not None else (round(odds_val - 1.0, 2) if odds_val else None)
        elif it["status"] == "incorrect":
            row_pnl = it["profit"] if it["profit"] is not None else (-1.0 if odds_val else None)
        else:
            row_pnl = None
        history.append({
            "date": str(it["match_date"] or it["prediction_date"] or ""),
            "sport": it["sport"],
            "match": it["match"],
            "bet_type": it["bet_type"],
            "pick": it["pick"],
            "odds": odds_val,
            "status": it["status"] or "pending",
            "profit": round(float(row_pnl), 2) if row_pnl is not None else None,
            "is_value": bool(it.get("is_value")),
        })

    # Compare trailing 30d vs prior 30d window for KPI vs-last-month chips
    today_d = date.today()
    cur_start = today_d - timedelta(days=30)
    prev_start = today_d - timedelta(days=60)
    cur_res = [
        it for it in all_items
        if it["status"] in ("correct", "incorrect") and it["match_date"] and it["match_date"] >= cur_start
    ]
    prev_res = [
        it for it in all_items
        if it["status"] in ("correct", "incorrect") and it["match_date"] and prev_start <= it["match_date"] < cur_start
    ]
    cur_acc_30 = (sum(1 for it in cur_res if it["status"] == "correct") / len(cur_res)) if cur_res else None
    prev_acc_30 = (sum(1 for it in prev_res if it["status"] == "correct") / len(prev_res)) if prev_res else None
    cur_val_30 = _build_pnl([it for it in cur_res if it["is_value"] and it["odds"] is not None and it["odds"] > 1.0])
    prev_val_30 = _build_pnl([it for it in prev_res if it["is_value"] and it["odds"] is not None and it["odds"] > 1.0])

    vs_last_month = {
        "has_prior_month": len(prev_res) > 0,
        "picks_delta": (len(cur_res) - len(prev_res)) if prev_res else None,
        "accuracy_delta": round((cur_acc_30 - prev_acc_30) * 100.0, 1) if (cur_acc_30 is not None and prev_acc_30 is not None) else None,
        "profit_delta": round(cur_val_30["total_profit"] - prev_val_30["total_profit"], 2) if prev_val_30["bets"] > 0 else None,
    }

    return {
        "days_back": days_back,
        "overall": {
            "resolved": total_resolved,
            "correct": total_correct,
            "pending": total_pending,
            "accuracy": (total_correct / total_resolved) if total_resolved else 0.0,
        },
        "vs_last_month": vs_last_month,
        "accuracy_series": accuracy_series,
        "history": history,
        "by_sport_bet": by_sport_bet,
        "flagged": flagged_items,
        "paused_bet_types": paused_set,
        "value_pnl": _build_pnl(value_bets_with_odds),
        "all_odds_pnl": _build_pnl(all_bets_with_odds),
    }


def is_bet_type_allowed(
    sport: str,
    bet_type: str,
    db_path: str = None,
    overrides_path: str = DEFAULT_OVERRIDES_PATH,
) -> bool:
    """Return True if a bet type is NOT flagged/paused from appearing in Top 5."""
    report = build_weekly_report(db_path=db_path, overrides_path=overrides_path)
    return (sport, bet_type) not in report["paused_bet_types"]


def print_weekly_report(db_path: str = None, days_back: Optional[int] = None):
    """Print a plain-English weekly forward-test summary."""
    rep = build_weekly_report(db_path=db_path, days_back=days_back)
    ov = rep["overall"]
    print("\n" + "=" * 72)
    print("WEEKLY FORWARD-TEST REPORT (Real Picks Logged Before Kickoff)")
    print("=" * 72)
    print(
        f"Resolved: {ov['resolved']} | Correct: {ov['correct']} | "
        f"Accuracy: {ov['accuracy']:.1%} | Pending: {ov['pending']}"
    )

    print("\nBy Sport & Bet Type (Real vs Backtest):")
    for row in rep["by_sport_bet"]:
        if row["resolved"] == 0 and not row["backtest_qualified"]:
            continue
        real_str = f"{row['correct']}/{row['resolved']} ({row['real_accuracy']:.1%})" if row["resolved"] else "0/0 (N/A)"
        bt_str = f"{row['backtest_accuracy']:.1%}" if row["backtest_accuracy"] is not None else "N/A"
        print(
            f"  {row['sport']:17s} | {row['bet_type']:15s} | "
            f"Real: {real_str:16s} | Backtest: {bt_str:6s} | {row['control_status']}"
        )

    vp = rep["value_pnl"]
    print(
        f"\nValue Picks P&L (1u flat stake): {vp['bets']} bets | {vp['wins']} wins "
        f"({vp['win_rate']:.1%}) | Profit: {vp['total_profit']:+.2f}u | ROI: {vp['roi']:+.1%}"
    )

    if rep["flagged"]:
        print("\nFlagged / Paused Bet Types:")
        for row in rep["flagged"]:
            print(f"  - {row['sport']} / {row['bet_type']}: {row['control_status']}")
    print("=" * 72)

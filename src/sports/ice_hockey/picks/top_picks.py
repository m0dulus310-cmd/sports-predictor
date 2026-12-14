"""Top picks & match prediction interface for Ice Hockey (NHL)."""

import json
import os
from typing import Dict, Optional

from src.sports.ice_hockey.backtest.predict import HOCKEY_BACKTEST_PATH, predict_from_stats
from src.sports.ice_hockey.stats.compute_stats import get_team_latest_stats


def load_ice_hockey_backtest_results(path: str = HOCKEY_BACKTEST_PATH) -> Dict:
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {"sport": "Ice Hockey", "bet_types": {}}


def predict_ice_hockey_match(
    home_team: str,
    away_team: str,
    match_date=None,
    total_line: float = 5.5,
    db_path: Optional[str] = None,
) -> Dict:
    h_stats = get_team_latest_stats(home_team, before_date=match_date, is_home=1, db_path=db_path)
    a_stats = get_team_latest_stats(away_team, before_date=match_date, is_home=0, db_path=db_path)
    pred = predict_from_stats(h_stats, a_stats, total_line=total_line)
    bt_res = load_ice_hockey_backtest_results().get("bet_types", {})
    for bt_name, pick_obj in (pred.get("picks") or {}).items():
        meta = bt_res.get(bt_name) or {}
        pick_obj["qualified"] = bool(meta.get("qualified", False))
        pick_obj["tested_accuracy"] = meta.get("accuracy")
        pick_obj["sample_size"] = meta.get("test_games", 0)
        pick_obj["fail_reason"] = meta.get("fail_reason", "Not backtested yet.")
    pred["home_stats"] = h_stats
    pred["away_stats"] = a_stats
    return pred

"""Basketball prediction engine, honest backtesting, and predictions log."""

import json
import os
import sys
from collections import Counter
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional, Tuple
from sqlalchemy import and_, func
from sqlalchemy.orm import aliased

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))))
from src.db.models import (
    BasketballMatch,
    BasketballPredictionLog,
    BasketballTeamGameStats,
    get_session,
    init_db,
)
from src.core.injuries import get_team_injuries, injury_margin_adjustment
from src.core.json_safe import to_json_safe

DEFAULT_SPREAD_LINE = 3.5
DEFAULT_TOTAL_LINE = 224.5


def _blend(l5_val: Optional[float], l10_val: Optional[float], default: float = 0.0) -> float:
    if l5_val is not None and l10_val is not None:
        return 0.5 * l5_val + 0.5 * l10_val
    if l5_val is not None:
        return l5_val
    if l10_val is not None:
        return l10_val
    return default


def _win_pct(wins: Optional[int], losses: Optional[int], default: float = 0.5) -> float:
    w = wins or 0
    l = losses or 0
    tot = w + l
    return (w / tot) if tot > 0 else default


class BasketballPredictionEngine:
    def __init__(self, db_path: str = None):
        self.session = get_session(db_path)

    def get_games_with_stats(
        self, min_date: date = None, max_date: date = None, league: str = None
    ) -> List[Tuple[BasketballMatch, BasketballTeamGameStats, BasketballTeamGameStats]]:
        """Get completed basketball games where both teams have >=5 prior games."""
        HomeStats = aliased(BasketballTeamGameStats)
        AwayStats = aliased(BasketballTeamGameStats)

        filters = [
            BasketballMatch.home_score.isnot(None),
            BasketballMatch.away_score.isnot(None),
            HomeStats.has_enough_data_l5 == 1,
            AwayStats.has_enough_data_l5 == 1,
        ]
        if league:
            filters.append(BasketballMatch.league == league)
        if min_date:
            filters.append(BasketballMatch.match_date >= min_date)
        if max_date:
            filters.append(BasketballMatch.match_date <= max_date)

        return (
            self.session.query(BasketballMatch, HomeStats, AwayStats)
            .join(HomeStats, and_(HomeStats.match_id == BasketballMatch.id, HomeStats.team_name == BasketballMatch.home_team))
            .join(AwayStats, and_(AwayStats.match_id == BasketballMatch.id, AwayStats.team_name == BasketballMatch.away_team))
            .filter(*filters)
            .order_by(BasketballMatch.match_date.asc(), BasketballMatch.id.asc())
            .all()
        )

    def _estimate_expected_margin(
        self,
        home_stats: BasketballTeamGameStats,
        away_stats: BasketballTeamGameStats,
        match_date: Optional[date] = None,
    ) -> Tuple[float, List[str]]:
        """Estimate Home - Away expected point margin using only prior stats + rest + injuries."""
        h_diff_l5 = (home_stats.l5_pts_for or 0) - (home_stats.l5_pts_against or 0)
        h_diff_l10 = (home_stats.l10_pts_for or 0) - (home_stats.l10_pts_against or 0)
        a_diff_l5 = (away_stats.l5_pts_for or 0) - (away_stats.l5_pts_against or 0)
        a_diff_l10 = (away_stats.l10_pts_for or 0) - (away_stats.l10_pts_against or 0)

        h_net = _blend(h_diff_l5, h_diff_l10)
        a_net = _blend(a_diff_l5, a_diff_l10)

        # Home vs away venue splits
        h_home_pct = _win_pct(home_stats.home_l10_wins, home_stats.home_l10_losses)
        a_away_pct = _win_pct(away_stats.away_l10_wins, away_stats.away_l10_losses)
        split_adj = (h_home_pct - a_away_pct) * 4.0

        # Shooting & turnover adjustment when box scores exist
        box_adj = 0.0
        if home_stats.l5_fg_pct is not None and away_stats.l5_fg_pct is not None:
            box_adj += (home_stats.l5_fg_pct - away_stats.l5_fg_pct) * 40.0
        if home_stats.l5_turnovers is not None and away_stats.l5_turnovers is not None:
            box_adj += (away_stats.l5_turnovers - home_stats.l5_turnovers) * 0.4

        # Rest days adjustment (back-to-back fatigue penalty)
        rest_adj = 0.0
        h_rest = home_stats.rest_days
        a_rest = away_stats.rest_days
        if h_rest is not None and h_rest <= 1 and (a_rest is None or a_rest >= 2):
            rest_adj -= 2.0
        elif a_rest is not None and a_rest <= 1 and (h_rest is None or h_rest >= 2):
            rest_adj += 2.0

        # Injury adjustment: an absent key player weakens the injured team.
        inj_adj = 0.0
        if match_date is not None:
            home_injuries = get_team_injuries(self.session, "basketball", home_stats.team_name, match_date)
            away_injuries = get_team_injuries(self.session, "basketball", away_stats.team_name, match_date)
            home_injury_adj = injury_margin_adjustment(home_injuries, "basketball")
            away_injury_adj = injury_margin_adjustment(away_injuries, "basketball")
            # margin = home - away, so away injuries help home, home injuries hurt home
            inj_adj = away_injury_adj - home_injury_adj
        else:
            home_injuries = []
            away_injuries = []

        # NBA home court advantage (~2.5 pts)
        expected_margin = 2.5 + 0.55 * (h_net - a_net) + split_adj + box_adj + rest_adj + inj_adj

        reasons = [
            f"Home L5: {home_stats.l5_wins}W-{home_stats.l5_losses}L (avg net {h_diff_l5:+.1f} pts) | Home record (L10): {home_stats.home_l10_wins}W-{home_stats.home_l10_losses}L",
            f"Away L5: {away_stats.l5_wins}W-{away_stats.l5_losses}L (avg net {a_diff_l5:+.1f} pts) | Away record (L10): {away_stats.away_l10_wins}W-{away_stats.away_l10_losses}L",
            f"Rest days — Home: {h_rest if h_rest is not None else 'N/A'}d, Away: {a_rest if a_rest is not None else 'N/A'}d",
        ]
        if home_injuries:
            names = ", ".join(i["player_name"] for i in home_injuries[:3])
            reasons.append(
                f"Home injuries — {names} ({len(home_injuries)}): -{home_injury_adj} pts"
            )
        if away_injuries:
            names = ", ".join(i["player_name"] for i in away_injuries[:3])
            reasons.append(
                f"Away injuries — {names} ({len(away_injuries)}): +{away_injury_adj} pts for home"
            )
        if home_stats.l5_fg_pct is not None and away_stats.l5_fg_pct is not None:
            reasons.append(
                f"L5 FG% — Home: {home_stats.l5_fg_pct:.1%}, Away: {away_stats.l5_fg_pct:.1%}"
            )
        if home_stats.l5_turnovers is not None and away_stats.l5_turnovers is not None:
            reasons.append(
                f"L5 Turnovers — Home: {home_stats.l5_turnovers:.1f}, Away: {away_stats.l5_turnovers:.1f}"
            )

        return expected_margin, reasons

    def _check_sufficient(self, home_stats: BasketballTeamGameStats, away_stats: BasketballTeamGameStats, bet_type: str) -> Optional[Dict]:
        if (
            home_stats is None
            or away_stats is None
            or getattr(home_stats, "has_enough_data_l5", 0) != 1
            or getattr(away_stats, "has_enough_data_l5", 0) != 1
        ):
            return {
                "pick": "NO_PREDICTION",
                "confidence": None,
                "no_prediction": True,
                "reasons": ["No prediction: not enough data (need 5+ prior games for both teams)."],
                "type": bet_type,
            }
        return None

    def predict_game_winner(
        self,
        home_stats: BasketballTeamGameStats,
        away_stats: BasketballTeamGameStats,
        match_date: Optional[date] = None,
    ) -> Dict:
        """Predict game winner (H or A — no draws)."""
        guard = self._check_sufficient(home_stats, away_stats, "game_winner")
        if guard is not None:
            return guard
        expected_margin, reasons = self._estimate_expected_margin(
            home_stats, away_stats, match_date=match_date
        )
        pick = "H" if expected_margin >= 0 else "A"
        confidence = min(0.78, 0.50 + abs(expected_margin) * 0.025)
        reasons.append(f"Projected margin (Home - Away): {expected_margin:+.1f} pts")
        return {
            "pick": pick,
            "confidence": round(confidence, 4),
            "reasons": reasons,
            "type": "game_winner",
        }

    def predict_point_spread(
        self,
        home_stats: BasketballTeamGameStats,
        away_stats: BasketballTeamGameStats,
        spread_line: float = DEFAULT_SPREAD_LINE,
        match_date: Optional[date] = None,
    ) -> Dict:
        """Predict point spread: Home winning by more than spread_line vs Away covering."""
        guard = self._check_sufficient(home_stats, away_stats, "point_spread")
        if guard is not None:
            return guard
        expected_margin, reasons = self._estimate_expected_margin(
            home_stats, away_stats, match_date=match_date
        )
        if expected_margin > spread_line:
            pick = f"Home -{spread_line}"
        else:
            pick = f"Away +{spread_line}"
        confidence = min(0.72, 0.50 + abs(expected_margin - spread_line) * 0.02)
        reasons.append(f"Projected margin {expected_margin:+.1f} vs spread line Home -{spread_line}")
        return {
            "pick": pick,
            "confidence": round(confidence, 4),
            "reasons": reasons,
            "type": "point_spread",
        }

    def predict_total_points(
        self,
        home_stats: BasketballTeamGameStats,
        away_stats: BasketballTeamGameStats,
        total_line: float = DEFAULT_TOTAL_LINE,
        match_date: Optional[date] = None,
    ) -> Dict:
        """Predict total combined points Over or Under total_line."""
        guard = self._check_sufficient(home_stats, away_stats, "total_points")
        if guard is not None:
            return guard
        h_pf = _blend(home_stats.l5_pts_for, home_stats.l10_pts_for, 112.0)
        h_pa = _blend(home_stats.l5_pts_against, home_stats.l10_pts_against, 112.0)
        a_pf = _blend(away_stats.l5_pts_for, away_stats.l10_pts_for, 112.0)
        a_pa = _blend(away_stats.l5_pts_against, away_stats.l10_pts_against, 112.0)

        expected_total = 0.5 * (h_pf + a_pa) + 0.5 * (a_pf + h_pa)

        # Back-to-back fatigue tends to slightly depress scoring
        fatigue = 0.0
        if home_stats.rest_days is not None and home_stats.rest_days <= 1:
            fatigue -= 1.5
        if away_stats.rest_days is not None and away_stats.rest_days <= 1:
            fatigue -= 1.5
        expected_total += fatigue

        pick = f"Over {total_line}" if expected_total > total_line else f"Under {total_line}"
        confidence = min(0.72, 0.50 + abs(expected_total - total_line) * 0.015)

        reasons = [
            f"Home avg points (L5): {home_stats.l5_pts_for:.1f} for / {home_stats.l5_pts_against:.1f} allowed",
            f"Away avg points (L5): {away_stats.l5_pts_for:.1f} for / {away_stats.l5_pts_against:.1f} allowed",
            f"Rest days — Home: {home_stats.rest_days if home_stats.rest_days is not None else 'N/A'}d, Away: {away_stats.rest_days if away_stats.rest_days is not None else 'N/A'}d",
            f"Projected combined total: {expected_total:.1f} pts vs line {total_line}",
        ]
        return {
            "pick": pick,
            "confidence": round(confidence, 4),
            "reasons": reasons,
            "type": "total_points",
        }

    def make_all_predictions(
        self,
        home_stats: BasketballTeamGameStats,
        away_stats: BasketballTeamGameStats,
        spread_line: float = DEFAULT_SPREAD_LINE,
        total_line: float = DEFAULT_TOTAL_LINE,
        match_date: Optional[date] = None,
    ) -> List[Dict]:
        return [
            self.predict_game_winner(home_stats, away_stats, match_date=match_date),
            self.predict_point_spread(home_stats, away_stats, spread_line=spread_line, match_date=match_date),
            self.predict_total_points(home_stats, away_stats, total_line=total_line, match_date=match_date),
        ]

    @staticmethod
    def evaluate_prediction(prediction: Dict, match: BasketballMatch) -> bool:
        """Check whether a basketball prediction won."""
        if match.home_score is None or match.away_score is None:
            return False
        pick = prediction["pick"]
        ptype = prediction["type"]
        margin = match.home_score - match.away_score
        total = match.home_score + match.away_score

        if ptype == "game_winner":
            return (pick == "H" and margin > 0) or (pick == "A" and margin < 0)
        if ptype == "point_spread":
            # Format: "Home -3.5" or "Away +3.5"
            try:
                line = float(pick.split()[-1])
            except (ValueError, IndexError):
                line = -DEFAULT_SPREAD_LINE
            if pick.startswith("Home"):
                return (margin + line) > 0
            if pick.startswith("Away"):
                return (-margin + line) > 0
            return False
        if ptype == "total_points":
            try:
                line = float(pick.split()[-1])
            except (ValueError, IndexError):
                line = DEFAULT_TOTAL_LINE
            if pick.startswith("Over"):
                return total > line
            if pick.startswith("Under"):
                return total < line
            return False
        return False

    def close(self):
        self.session.close()


class BasketballBacktestEngine:
    def __init__(self, db_path: str = None):
        self.session = get_session(db_path)
        self.predictor = BasketballPredictionEngine(db_path)

    @staticmethod
    def compute_training_total_line(
        train_matches: List[Tuple[BasketballMatch, BasketballTeamGameStats, BasketballTeamGameStats]]
    ) -> float:
        """Choose total points line from training games only (median rounded to .5)."""
        totals = sorted(m.home_score + m.away_score for m, _, _ in train_matches if m.home_score is not None)
        if not totals:
            return DEFAULT_TOTAL_LINE
        median_total = totals[len(totals) // 2]
        return float(int(median_total)) + 0.5

    @staticmethod
    def calculate_baselines(
        test_matches: List[Tuple[BasketballMatch, BasketballTeamGameStats, BasketballTeamGameStats]],
        spread_line: float = DEFAULT_SPREAD_LINE,
        total_line: float = DEFAULT_TOTAL_LINE,
    ) -> Dict:
        baselines = {}
        if not test_matches:
            return baselines

        # 1. Game winner baseline (always pick H or always pick A)
        winners = ["H" if m.home_score > m.away_score else "A" for m, _, _ in test_matches]
        w_pick, w_cnt = Counter(winners).most_common(1)[0]
        baselines["game_winner"] = {
            "accuracy": w_cnt / len(winners),
            "pick": w_pick,
            "total": len(winners),
        }

        # 2. Point spread baseline (always Home -3.5 or always Away +3.5)
        spreads = [
            f"Home -{spread_line}" if (m.home_score - m.away_score) > spread_line else f"Away +{spread_line}"
            for m, _, _ in test_matches
        ]
        s_pick, s_cnt = Counter(spreads).most_common(1)[0]
        baselines["point_spread"] = {
            "accuracy": s_cnt / len(spreads),
            "pick": s_pick,
            "total": len(spreads),
        }

        # 3. Total points baseline (always Over line or always Under line)
        totals = [
            f"Over {total_line}" if (m.home_score + m.away_score) > total_line else f"Under {total_line}"
            for m, _, _ in test_matches
        ]
        t_pick, t_cnt = Counter(totals).most_common(1)[0]
        baselines["total_points"] = {
            "accuracy": t_cnt / len(totals),
            "pick": t_pick,
            "total": len(totals),
        }
        return baselines

    def run_backtest(
        self,
        test_start_date: date,
        min_test_matches: int = 50,
        min_edge: float = 0.03,
        spread_line: float = DEFAULT_SPREAD_LINE,
    ) -> Dict:
        print(f"Running basketball backtest from {test_start_date}...")
        all_games = self.predictor.get_games_with_stats()
        train_games = [(m, hs, as_) for m, hs, as_ in all_games if m.match_date < test_start_date]
        test_games = [(m, hs, as_) for m, hs, as_ in all_games if m.match_date >= test_start_date]

        print(f"Total games with L5 stats: {len(all_games)}")
        print(f"Train games (older): {len(train_games)} | Test games (newer): {len(test_games)}")

        total_line = self.compute_training_total_line(train_games)
        baselines = self.calculate_baselines(test_games, spread_line=spread_line, total_line=total_line)

        print(f"\nUsing total points line from training median: {total_line}")
        print("Baseline accuracies (always pick most common outcome):")
        for bt, bl in baselines.items():
            print(f"  {bt}: {bl['accuracy']:.1%} (always '{bl['pick']}')")

        bet_types = ["game_winner", "point_spread", "total_points"]
        results = {}

        for bt in bet_types:
            correct = 0
            total = 0
            for match, hs, as_ in test_games:
                preds = self.predictor.make_all_predictions(
                    hs, as_, spread_line=spread_line, total_line=total_line, match_date=match.match_date
                )
                pred = next((p for p in preds if p["type"] == bt), None)
                if pred and pred["confidence"] >= 0.55:
                    total += 1
                    if self.predictor.evaluate_prediction(pred, match):
                        correct += 1

            acc = correct / total if total > 0 else 0.0
            base = baselines.get(bt, {}).get("accuracy", 0.0)
            edge = acc - base
            qualified = acc >= 0.60 and total >= min_test_matches and edge >= min_edge

            results[bt] = {
                "correct": correct,
                "total": total,
                "accuracy": acc,
                "baseline_accuracy": base,
                "edge_over_baseline": edge,
                "qualified": qualified,
                "min_matches_met": total >= min_test_matches,
                "edge_met": edge >= min_edge,
            }
            tag = "[QUALIFIED]" if qualified else "[Not qualified]"
            print(f"  {bt}: {correct}/{total} = {acc:.1%} (baseline: {base:.1%}, edge: {edge:+.1%}) {tag}")

        return {
            "baselines": baselines,
            "results": results,
            "spread_line": spread_line,
            "total_line": total_line,
            "train_games": len(train_games),
            "test_games": len(test_games),
        }

    def save_predictions(self, picks: List[Dict], prediction_date: date = None) -> int:
        """Save basketball predictions to basketball_prediction_log before the game."""
        if prediction_date is None:
            prediction_date = date.today()

        saved = 0
        for pick in picks:
            match = None
            if pick.get("match_id"):
                match = self.session.query(BasketballMatch).filter(BasketballMatch.id == pick["match_id"]).first()
            if not match:
                match = self.session.query(BasketballMatch).filter(
                    BasketballMatch.home_team + " vs " + BasketballMatch.away_team == pick["match"],
                    BasketballMatch.match_date == date.fromisoformat(pick["date"]),
                ).first()
            if not match:
                continue
            if match.home_score is not None or match.away_score is not None:
                continue
            if match.match_date and prediction_date > match.match_date:
                continue

            existing = (
                self.session.query(BasketballPredictionLog)
                .filter(
                    BasketballPredictionLog.match_id == match.id,
                    BasketballPredictionLog.bet_type == pick["type"],
                )
                .first()
            )
            if existing:
                continue

            entry = BasketballPredictionLog(
                match_id=match.id,
                prediction_date=prediction_date,
                bet_type=pick["type"],
                pick=pick["pick"],
                confidence=pick["confidence"],
                tested_accuracy=pick.get("tested_accuracy"),
                sample_size=pick.get("sample_size"),
                odds=pick.get("odds"),
                model_prob=pick.get("model_prob"),
                bookmaker_prob=pick.get("bookmaker_prob"),
                value_edge=pick.get("value_edge"),
                is_value=1 if pick.get("is_value") else 0,
                reasons=json.dumps(to_json_safe(pick.get("reasons", []))),
                status="pending",
            )
            self.session.add(entry)
            saved += 1

        self.session.commit()
        return saved

    def check_predictions(self, days_back: int = None) -> Dict:
        """Check pending basketball predictions against actual final scores."""
        query = self.session.query(BasketballPredictionLog).filter(
            BasketballPredictionLog.status == "pending"
        )
        if days_back is not None:
            cutoff = date.today() - timedelta(days=days_back)
            query = query.filter(BasketballPredictionLog.prediction_date >= cutoff)

        pending = query.all()
        checked = 0
        correct = 0

        for entry in pending:
            match = self.session.query(BasketballMatch).filter(BasketballMatch.id == entry.match_id).first()
            if not match or match.home_score is None or match.away_score is None:
                continue
            is_correct = self.predictor.evaluate_prediction(
                {"pick": entry.pick, "type": entry.bet_type}, match
            )
            entry.status = "correct" if is_correct else "incorrect"
            entry.result = f"{match.home_team} {match.home_score}-{match.away_score} {match.away_team}"
            entry.resolved_at = datetime.utcnow()
            if entry.odds is not None and entry.odds > 1.0:
                entry.profit = round((entry.odds - 1.0) if is_correct else -1.0, 4)
            checked += 1
            if is_correct:
                correct += 1

        self.session.commit()
        summary = self.get_forward_test_summary()
        return {
            "checked": checked,
            "correct": correct,
            "accuracy": (correct / checked) if checked > 0 else 0.0,
            "running_summary": summary,
        }

    def get_forward_test_summary(self) -> Dict:
        total = self.session.query(BasketballPredictionLog).filter(BasketballPredictionLog.status != "pending").count()
        correct = self.session.query(BasketballPredictionLog).filter(BasketballPredictionLog.status == "correct").count()
        incorrect = self.session.query(BasketballPredictionLog).filter(BasketballPredictionLog.status == "incorrect").count()
        pending = self.session.query(BasketballPredictionLog).filter(BasketballPredictionLog.status == "pending").count()

        by_type_rows = (
            self.session.query(
                BasketballPredictionLog.bet_type,
                func.count(BasketballPredictionLog.id),
            )
            .filter(BasketballPredictionLog.status != "pending")
            .group_by(BasketballPredictionLog.bet_type)
            .all()
        )
        by_type = {}
        for bt, tot in by_type_rows:
            corr = (
                self.session.query(BasketballPredictionLog)
                .filter(BasketballPredictionLog.bet_type == bt, BasketballPredictionLog.status == "correct")
                .count()
            )
            by_type[bt] = {"total": tot, "correct": corr, "accuracy": corr / tot if tot else 0.0}

        return {
            "total_predictions": total,
            "correct": correct,
            "incorrect": incorrect,
            "pending": pending,
            "overall_accuracy": correct / total if total else 0.0,
            "by_type": by_type,
        }

    def close(self):
        self.session.close()
        self.predictor.close()


def run_basketball_backtest_and_save(
    db_path: str = None,
    test_split_date: str = "2023-10-24",
    min_test_matches: int = 50,
    min_edge: float = 0.03,
) -> Dict:
    engine = BasketballBacktestEngine(db_path)
    test_start = date.fromisoformat(test_split_date)
    bt_out = engine.run_backtest(test_start, min_test_matches=min_test_matches, min_edge=min_edge)
    engine.close()

    project_root = os.path.dirname(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    )
    results_path = os.path.join(project_root, "results", "basketball_backtest_results.json")
    os.makedirs(os.path.dirname(results_path), exist_ok=True)

    output = {
        "sport": "basketball",
        "league": "NBA",
        "test_start_date": test_split_date,
        "timestamp": str(date.today()),
        "min_test_matches": min_test_matches,
        "min_edge": min_edge,
        "spread_line": bt_out["spread_line"],
        "total_line": bt_out["total_line"],
        "train_games": bt_out["train_games"],
        "test_games": bt_out["test_games"],
        "baselines": bt_out["baselines"],
        "results": bt_out["results"],
    }
    with open(results_path, "w") as f:
        json.dump(to_json_safe(output), f, indent=2)

    print(f"\nSaved basketball backtest results to {results_path}")
    return output


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Run basketball backtest and manage basketball predictions log")
    parser.add_argument("--test-start", type=str, default="2023-10-24", help="Test start date (YYYY-MM-DD)")
    parser.add_argument("--min-matches", type=int, default=50, help="Minimum test games required")
    parser.add_argument("--min-edge", type=float, default=0.03, help="Minimum edge over baseline (e.g., 0.03 = 3%%)")
    parser.add_argument("--check-predictions", action="store_true", help="Check pending basketball predictions")
    parser.add_argument("--forward-summary", action="store_true", help="Show basketball forward test summary")
    args = parser.parse_args()

    db_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))),
        "data",
        "matches.db",
    )
    init_db(db_path)

    if args.check_predictions:
        eng = BasketballBacktestEngine(db_path)
        res = eng.check_predictions()
        print(f"Checked: {res['checked']} | Correct: {res['correct']} | Accuracy: {res['accuracy']:.1%}")
        eng.close()
    elif args.forward_summary:
        eng = BasketballBacktestEngine(db_path)
        s = eng.get_forward_test_summary()
        print(f"Resolved: {s['total_predictions']} | Correct: {s['correct']} | Pending: {s['pending']} | Accuracy: {s['overall_accuracy']:.1%}")
        eng.close()
    else:
        run_basketball_backtest_and_save(db_path, args.test_start, args.min_matches, args.min_edge)

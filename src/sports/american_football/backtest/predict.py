"""American Football (NFL) prediction engine, honest backtesting, and predictions log."""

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
    AmericanFootballMatch,
    AmericanFootballPredictionLog,
    AmericanFootballTeamGameStats,
    get_session,
    init_db,
)
from src.core.injuries import get_team_injuries, injury_margin_adjustment
from src.core.json_safe import to_json_safe

DEFAULT_NFL_SPREAD_LINE = 2.5
DEFAULT_NFL_TOTAL_LINE = 44.5


def _blend_nfl(l3: Optional[float], l5: Optional[float], sea: Optional[float], default: float = 0.0) -> float:
    vals = [(0.35, l3), (0.35, l5), (0.30, sea)]
    present = [(w, v) for w, v in vals if v is not None]
    if not present:
        return default
    w_sum = sum(w for w, _ in present)
    return sum(w * v for w, v in present) / w_sum


def _win_pct(wins: Optional[int], losses: Optional[int], ties: Optional[int] = 0, default: float = 0.5) -> float:
    w = wins or 0
    l = losses or 0
    t = ties or 0
    tot = w + l + t
    return ((w + 0.5 * t) / tot) if tot > 0 else default


def _format_spread_pick(home_covers: bool, spread_line: float) -> str:
    """Format spread pick cleanly given nflverse spread_line (positive = Home favored)."""
    if home_covers:
        # Home -3.0 when spread_line = +3.0; Home +3.0 when spread_line = -3.0
        sign = "-" if spread_line > 0 else "+"
        return f"Home {sign}{abs(spread_line):g}"
    sign = "+" if spread_line >= 0 else "-"
    return f"Away {sign}{abs(spread_line):g}"


class AmericanFootballPredictionEngine:
    def __init__(self, db_path: str = None):
        self.session = get_session(db_path)

    def get_games_with_stats(
        self, min_date: date = None, max_date: date = None, league: str = None
    ) -> List[Tuple[AmericanFootballMatch, AmericanFootballTeamGameStats, AmericanFootballTeamGameStats]]:
        """Get completed NFL games where both teams have >=3 earlier same-season games."""
        HomeStats = aliased(AmericanFootballTeamGameStats)
        AwayStats = aliased(AmericanFootballTeamGameStats)

        filters = [
            AmericanFootballMatch.home_score.isnot(None),
            AmericanFootballMatch.away_score.isnot(None),
            HomeStats.has_enough_data_l3 == 1,
            AwayStats.has_enough_data_l3 == 1,
        ]
        if league:
            filters.append(AmericanFootballMatch.league == league)
        if min_date:
            filters.append(AmericanFootballMatch.match_date >= min_date)
        if max_date:
            filters.append(AmericanFootballMatch.match_date <= max_date)

        return (
            self.session.query(AmericanFootballMatch, HomeStats, AwayStats)
            .join(HomeStats, and_(HomeStats.match_id == AmericanFootballMatch.id, HomeStats.team_name == AmericanFootballMatch.home_team))
            .join(AwayStats, and_(AwayStats.match_id == AmericanFootballMatch.id, AwayStats.team_name == AmericanFootballMatch.away_team))
            .filter(*filters)
            .order_by(AmericanFootballMatch.match_date.asc(), AmericanFootballMatch.id.asc())
            .all()
        )

    def _estimate_expected_margin(
        self,
        home_stats: AmericanFootballTeamGameStats,
        away_stats: AmericanFootballTeamGameStats,
        match_date: Optional[date] = None,
    ) -> Tuple[float, List[str]]:
        """Estimate Home - Away expected point margin using strictly same-season earlier stats."""
        h_pf = _blend_nfl(home_stats.l3_pts_for, home_stats.l5_pts_for, home_stats.season_pts_for, 22.0)
        h_pa = _blend_nfl(home_stats.l3_pts_against, home_stats.l5_pts_against, home_stats.season_pts_against, 22.0)
        a_pf = _blend_nfl(away_stats.l3_pts_for, away_stats.l5_pts_for, away_stats.season_pts_for, 22.0)
        a_pa = _blend_nfl(away_stats.l3_pts_against, away_stats.l5_pts_against, away_stats.season_pts_against, 22.0)

        h_net = h_pf - h_pa
        a_net = a_pf - a_pa

        h_yds = _blend_nfl(home_stats.l3_total_yards, home_stats.l5_total_yards, home_stats.season_total_yards, 330.0)
        a_yds = _blend_nfl(away_stats.l3_total_yards, away_stats.l5_total_yards, away_stats.season_total_yards, 330.0)
        yds_adj = (h_yds - a_yds) * 0.02

        h_to = _blend_nfl(home_stats.l3_turnovers, home_stats.l5_turnovers, home_stats.season_turnovers, 1.3)
        a_to = _blend_nfl(away_stats.l3_turnovers, away_stats.l5_turnovers, away_stats.season_turnovers, 1.3)
        to_adj = (a_to - h_to) * 1.5

        h_home_pct = _win_pct(home_stats.home_season_wins, home_stats.home_season_losses, home_stats.home_season_ties)
        a_away_pct = _win_pct(away_stats.away_season_wins, away_stats.away_season_losses, away_stats.away_season_ties)
        split_adj = (h_home_pct - a_away_pct) * 2.0

        rest_adj = 0.0
        if home_stats.rest_days is not None and away_stats.rest_days is not None:
            if home_stats.rest_days >= 10 and away_stats.rest_days <= 7:
                rest_adj += 1.5
            elif away_stats.rest_days >= 10 and home_stats.rest_days <= 7:
                rest_adj -= 1.5
            elif home_stats.rest_days <= 5 and away_stats.rest_days >= 7:
                rest_adj -= 1.0
            elif away_stats.rest_days <= 5 and home_stats.rest_days >= 7:
                rest_adj += 1.0

        # Injury adjustment: an absent key player weakens the injured team.
        inj_adj = 0.0
        home_injuries = []
        away_injuries = []
        if match_date is not None:
            home_injuries = get_team_injuries(self.session, "american_football", home_stats.team_name, match_date)
            away_injuries = get_team_injuries(self.session, "american_football", away_stats.team_name, match_date)
            home_injury_adj = injury_margin_adjustment(home_injuries, "american_football")
            away_injury_adj = injury_margin_adjustment(away_injuries, "american_football")
            inj_adj = away_injury_adj - home_injury_adj

        # NFL home field advantage (~1.8 pts)
        expected_margin = (
            1.8 + 0.45 * (h_net - a_net) + yds_adj + to_adj + split_adj + rest_adj + inj_adj
        )

        reasons = [
            f"Home season record: {home_stats.season_wins}W-{home_stats.season_losses}L (avg {h_pf:.1f} for / {h_pa:.1f} allowed, {h_yds:.0f} yds)",
            f"Away season record: {away_stats.season_wins}W-{away_stats.season_losses}L (avg {a_pf:.1f} for / {a_pa:.1f} allowed, {a_yds:.0f} yds)",
            f"Turnovers avg — Home: {h_to:.2f}, Away: {a_to:.2f}",
            f"Rest days — Home: {home_stats.rest_days if home_stats.rest_days is not None else 'N/A'}d, Away: {away_stats.rest_days if away_stats.rest_days is not None else 'N/A'}d",
        ]
        if home_injuries:
            names = ", ".join(i["player_name"] for i in home_injuries[:3])
            reasons.append(f"Home injuries — {names} ({len(home_injuries)}): -{injury_margin_adjustment(home_injuries, 'american_football')} pts")
        if away_injuries:
            names = ", ".join(i["player_name"] for i in away_injuries[:3])
            reasons.append(f"Away injuries — {names} ({len(away_injuries)}): +{injury_margin_adjustment(away_injuries, 'american_football')} pts for home")
        return expected_margin, reasons

    def _check_sufficient(self, home_stats: AmericanFootballTeamGameStats, away_stats: AmericanFootballTeamGameStats, bet_type: str) -> Optional[Dict]:
        if (
            home_stats is None
            or away_stats is None
            or getattr(home_stats, "has_enough_data_l3", 0) != 1
            or getattr(away_stats, "has_enough_data_l3", 0) != 1
        ):
            return {
                "pick": "NO_PREDICTION",
                "confidence": None,
                "no_prediction": True,
                "reasons": ["No prediction: not enough data (need 3+ prior games for both teams)."],
                "type": bet_type,
            }
        return None

    def predict_game_winner(
        self,
        home_stats: AmericanFootballTeamGameStats,
        away_stats: AmericanFootballTeamGameStats,
        match_date: Optional[date] = None,
    ) -> Dict:
        guard = self._check_sufficient(home_stats, away_stats, "game_winner")
        if guard is not None:
            return guard
        expected_margin, reasons = self._estimate_expected_margin(
            home_stats, away_stats, match_date=match_date
        )
        pick = "H" if expected_margin >= 0 else "A"
        confidence = min(0.75, 0.50 + abs(expected_margin) * 0.025)
        reasons.append(f"Projected margin (Home - Away): {expected_margin:+.1f} pts")
        return {
            "pick": pick,
            "confidence": round(confidence, 4),
            "reasons": reasons,
            "type": "game_winner",
        }

    def predict_point_spread(
        self,
        home_stats: AmericanFootballTeamGameStats,
        away_stats: AmericanFootballTeamGameStats,
        spread_line: float = DEFAULT_NFL_SPREAD_LINE,
        match_date: Optional[date] = None,
    ) -> Dict:
        guard = self._check_sufficient(home_stats, away_stats, "point_spread")
        if guard is not None:
            return guard
        expected_margin, reasons = self._estimate_expected_margin(
            home_stats, away_stats, match_date=match_date
        )
        home_covers = expected_margin > spread_line
        pick = _format_spread_pick(home_covers, spread_line)
        confidence = min(0.70, 0.50 + abs(expected_margin - spread_line) * 0.02)
        reasons.append(f"Projected margin {expected_margin:+.1f} vs line (Home {'-' if spread_line > 0 else '+'}{abs(spread_line):g})")
        return {
            "pick": pick,
            "confidence": round(confidence, 4),
            "reasons": reasons,
            "type": "point_spread",
            "spread_line": spread_line,
        }

    def predict_total_points(
        self,
        home_stats: AmericanFootballTeamGameStats,
        away_stats: AmericanFootballTeamGameStats,
        total_line: float = DEFAULT_NFL_TOTAL_LINE,
        match_date: Optional[date] = None,
    ) -> Dict:
        guard = self._check_sufficient(home_stats, away_stats, "total_points")
        if guard is not None:
            return guard
        h_pf = _blend_nfl(home_stats.l3_pts_for, home_stats.l5_pts_for, home_stats.season_pts_for, 22.0)
        h_pa = _blend_nfl(home_stats.l3_pts_against, home_stats.l5_pts_against, home_stats.season_pts_against, 22.0)
        a_pf = _blend_nfl(away_stats.l3_pts_for, away_stats.l5_pts_for, away_stats.season_pts_for, 22.0)
        a_pa = _blend_nfl(away_stats.l3_pts_against, away_stats.l5_pts_against, away_stats.season_pts_against, 22.0)

        expected_total = 0.5 * (h_pf + a_pa) + 0.5 * (a_pf + h_pa)
        pick = f"Over {total_line:g}" if expected_total > total_line else f"Under {total_line:g}"
        confidence = min(0.70, 0.50 + abs(expected_total - total_line) * 0.02)

        reasons = [
            f"Home avg scoring (blended): {h_pf:.1f} for / {h_pa:.1f} allowed",
            f"Away avg scoring (blended): {a_pf:.1f} for / {a_pa:.1f} allowed",
            f"Projected combined total: {expected_total:.1f} pts vs line {total_line:g}",
        ]
        return {
            "pick": pick,
            "confidence": round(confidence, 4),
            "reasons": reasons,
            "type": "total_points",
            "total_line": total_line,
        }

    def make_all_predictions(
        self,
        home_stats: AmericanFootballTeamGameStats,
        away_stats: AmericanFootballTeamGameStats,
        spread_line: float = DEFAULT_NFL_SPREAD_LINE,
        total_line: float = DEFAULT_NFL_TOTAL_LINE,
        match_date: Optional[date] = None,
    ) -> List[Dict]:
        return [
            self.predict_game_winner(home_stats, away_stats, match_date=match_date),
            self.predict_point_spread(home_stats, away_stats, spread_line=spread_line, match_date=match_date),
            self.predict_total_points(home_stats, away_stats, total_line=total_line, match_date=match_date),
        ]

    @staticmethod
    def evaluate_prediction(prediction: Dict, match: AmericanFootballMatch) -> Optional[bool]:
        """Return True/False if resolved, or None on an exact spread/total push."""
        if match.home_score is None or match.away_score is None:
            return None

        pick = prediction["pick"]
        ptype = prediction["type"]
        margin = match.home_score - match.away_score
        total = match.home_score + match.away_score

        if ptype == "game_winner":
            if margin == 0:
                return False
            return (pick == "H" and margin > 0) or (pick == "A" and margin < 0)

        if ptype == "point_spread":
            line = prediction.get("spread_line")
            if line is None:
                line = match.spread_line
            if line is None:
                try:
                    val = float(pick.split()[-1])
                    # "Home -3" -> spread_line = +3; "Away +3" -> spread_line = +3
                    line = -val if pick.startswith("Home") else val
                except (ValueError, IndexError):
                    return None
            if margin == line:
                return None  # Push
            if pick.startswith("Home"):
                return margin > line
            if pick.startswith("Away"):
                return margin < line
            return None

        if ptype == "total_points":
            line = prediction.get("total_line")
            if line is None:
                line = match.total_line
            if line is None:
                try:
                    line = float(pick.split()[-1])
                except (ValueError, IndexError):
                    return None
            if total == line:
                return None  # Push
            if pick.startswith("Over"):
                return total > line
            if pick.startswith("Under"):
                return total < line
            return None

        return None

    def close(self):
        self.session.close()


class AmericanFootballBacktestEngine:
    def __init__(self, db_path: str = None):
        self.session = get_session(db_path)
        self.predictor = AmericanFootballPredictionEngine(db_path)

    @staticmethod
    def calculate_baselines(
        test_games: List[Tuple[AmericanFootballMatch, AmericanFootballTeamGameStats, AmericanFootballTeamGameStats]]
    ) -> Dict:
        baselines = {}
        if not test_games:
            return baselines

        # 1. Game winner baseline (always Home vs always Away)
        winners = ["H" if m.home_score > m.away_score else ("A" if m.away_score > m.home_score else "T") for m, _, _ in test_games]
        w_pick, w_cnt = Counter([w for w in winners if w in ("H", "A")]).most_common(1)[0]
        baselines["game_winner"] = {
            "accuracy": w_cnt / len(winners),
            "pick": w_pick,
            "total": len(winners),
        }

        # 2. Point spread baseline (always Home cover vs always Away cover against real closing spread_line)
        spread_outcomes = []
        for m, _, _ in test_games:
            if m.spread_line is None:
                continue
            margin = m.home_score - m.away_score
            if margin == m.spread_line:
                continue
            spread_outcomes.append("Home" if margin > m.spread_line else "Away")
        if spread_outcomes:
            s_pick, s_cnt = Counter(spread_outcomes).most_common(1)[0]
            baselines["point_spread"] = {
                "accuracy": s_cnt / len(spread_outcomes),
                "pick": f"Always {s_pick}",
                "total": len(spread_outcomes),
            }

        # 3. Total points baseline (always Over vs always Under against real closing total_line)
        total_outcomes = []
        for m, _, _ in test_games:
            if m.total_line is None:
                continue
            tot = m.home_score + m.away_score
            if tot == m.total_line:
                continue
            total_outcomes.append("Over" if tot > m.total_line else "Under")
        if total_outcomes:
            t_pick, t_cnt = Counter(total_outcomes).most_common(1)[0]
            baselines["total_points"] = {
                "accuracy": t_cnt / len(total_outcomes),
                "pick": f"Always {t_pick}",
                "total": len(total_outcomes),
            }

        return baselines

    def run_backtest(
        self,
        test_start_date: date,
        min_test_matches: int = 50,
        min_edge: float = 0.03,
    ) -> Dict:
        print(f"Running American Football (NFL) backtest from {test_start_date}...")
        all_games = self.predictor.get_games_with_stats()
        train_games = [(m, hs, as_) for m, hs, as_ in all_games if m.match_date < test_start_date]
        test_games = [(m, hs, as_) for m, hs, as_ in all_games if m.match_date >= test_start_date]

        print(f"Total games with >=3 same-season prior games: {len(all_games)}")
        print(f"Train games (older seasons): {len(train_games)} | Test games (newer seasons): {len(test_games)}")

        baselines = self.calculate_baselines(test_games)
        print("\nBaseline accuracies (always pick most common outcome):")
        for bt, bl in baselines.items():
            print(f"  {bt}: {bl['accuracy']:.1%} (always '{bl['pick']}')")

        bet_types = ["game_winner", "point_spread", "total_points"]
        results = {}

        for bt in bet_types:
            correct = 0
            total = 0
            for match, hs, as_ in test_games:
                s_line = match.spread_line if match.spread_line is not None else DEFAULT_NFL_SPREAD_LINE
                t_line = match.total_line if match.total_line is not None else DEFAULT_NFL_TOTAL_LINE
                preds = self.predictor.make_all_predictions(
                    hs, as_, spread_line=s_line, total_line=t_line, match_date=match.match_date
                )
                pred = next((p for p in preds if p["type"] == bt), None)
                if pred and pred["confidence"] >= 0.55:
                    outcome = self.predictor.evaluate_prediction(pred, match)
                    if outcome is None:
                        continue  # Push
                    total += 1
                    if outcome:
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
            "train_games": len(train_games),
            "test_games": len(test_games),
        }

    def save_predictions(self, picks: List[Dict], prediction_date: date = None) -> int:
        if prediction_date is None:
            prediction_date = date.today()

        saved = 0
        for pick in picks:
            match = None
            if pick.get("match_id"):
                match = self.session.query(AmericanFootballMatch).filter(
                    AmericanFootballMatch.id == pick["match_id"]
                ).first()
            if not match:
                match = self.session.query(AmericanFootballMatch).filter(
                    AmericanFootballMatch.home_team + " vs " + AmericanFootballMatch.away_team == pick["match"],
                    AmericanFootballMatch.match_date == date.fromisoformat(pick["date"]),
                ).first()
            if not match:
                continue
            if match.home_score is not None or match.away_score is not None:
                continue
            if match.match_date and prediction_date > match.match_date:
                continue

            existing = (
                self.session.query(AmericanFootballPredictionLog)
                .filter(
                    AmericanFootballPredictionLog.match_id == match.id,
                    AmericanFootballPredictionLog.bet_type == pick["type"],
                )
                .first()
            )
            if existing:
                continue

            entry = AmericanFootballPredictionLog(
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
        query = self.session.query(AmericanFootballPredictionLog).filter(
            AmericanFootballPredictionLog.status == "pending"
        )
        if days_back is not None:
            cutoff = date.today() - timedelta(days=days_back)
            query = query.filter(AmericanFootballPredictionLog.prediction_date >= cutoff)

        pending = query.all()
        checked = 0
        correct = 0

        for entry in pending:
            match = self.session.query(AmericanFootballMatch).filter(
                AmericanFootballMatch.id == entry.match_id
            ).first()
            if not match or match.home_score is None or match.away_score is None:
                continue
            outcome = self.predictor.evaluate_prediction(
                {"pick": entry.pick, "type": entry.bet_type}, match
            )
            if outcome is None:
                entry.status = "void"
            else:
                entry.status = "correct" if outcome else "incorrect"
                checked += 1
                if outcome:
                    correct += 1
                if entry.odds is not None and entry.odds > 1.0:
                    entry.profit = round((entry.odds - 1.0) if outcome else -1.0, 4)
            entry.result = f"{match.home_team} {match.home_score}-{match.away_score} {match.away_team}"
            entry.resolved_at = datetime.utcnow()

        self.session.commit()
        summary = self.get_forward_test_summary()
        return {
            "checked": checked,
            "correct": correct,
            "accuracy": (correct / checked) if checked > 0 else 0.0,
            "running_summary": summary,
        }

    def get_forward_test_summary(self) -> Dict:
        total = self.session.query(AmericanFootballPredictionLog).filter(
            AmericanFootballPredictionLog.status.in_(["correct", "incorrect"])
        ).count()
        correct = self.session.query(AmericanFootballPredictionLog).filter(
            AmericanFootballPredictionLog.status == "correct"
        ).count()
        incorrect = self.session.query(AmericanFootballPredictionLog).filter(
            AmericanFootballPredictionLog.status == "incorrect"
        ).count()
        pending = self.session.query(AmericanFootballPredictionLog).filter(
            AmericanFootballPredictionLog.status == "pending"
        ).count()

        by_type_rows = (
            self.session.query(
                AmericanFootballPredictionLog.bet_type,
                func.count(AmericanFootballPredictionLog.id),
            )
            .filter(AmericanFootballPredictionLog.status.in_(["correct", "incorrect"]))
            .group_by(AmericanFootballPredictionLog.bet_type)
            .all()
        )
        by_type = {}
        for bt, tot in by_type_rows:
            corr = (
                self.session.query(AmericanFootballPredictionLog)
                .filter(
                    AmericanFootballPredictionLog.bet_type == bt,
                    AmericanFootballPredictionLog.status == "correct",
                )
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


def run_nfl_backtest_and_save(
    db_path: str = None,
    test_split_date: str = "2024-08-01",
    min_test_matches: int = 50,
    min_edge: float = 0.03,
) -> Dict:
    engine = AmericanFootballBacktestEngine(db_path)
    test_start = date.fromisoformat(test_split_date)
    bt_out = engine.run_backtest(test_start, min_test_matches=min_test_matches, min_edge=min_edge)
    engine.close()

    project_root = os.path.dirname(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    )
    results_path = os.path.join(project_root, "results", "american_football_backtest_results.json")
    os.makedirs(os.path.dirname(results_path), exist_ok=True)

    output = {
        "sport": "american_football",
        "league": "NFL",
        "test_start_date": test_split_date,
        "timestamp": str(date.today()),
        "min_test_matches": min_test_matches,
        "min_edge": min_edge,
        "train_games": bt_out["train_games"],
        "test_games": bt_out["test_games"],
        "baselines": bt_out["baselines"],
        "results": bt_out["results"],
    }
    with open(results_path, "w") as f:
        json.dump(to_json_safe(output), f, indent=2)

    print(f"\nSaved NFL backtest results to {results_path}")
    return output


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Run NFL backtest and manage NFL predictions log")
    parser.add_argument("--test-start", type=str, default="2024-08-01", help="Test start date (YYYY-MM-DD)")
    parser.add_argument("--min-matches", type=int, default=50, help="Minimum test games required")
    parser.add_argument("--min-edge", type=float, default=0.03, help="Minimum edge over baseline (e.g., 0.03 = 3%%)")
    parser.add_argument("--check-predictions", action="store_true", help="Check pending NFL predictions")
    parser.add_argument("--forward-summary", action="store_true", help="Show NFL forward test summary")
    args = parser.parse_args()

    db_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))),
        "data",
        "matches.db",
    )
    init_db(db_path)

    if args.check_predictions:
        eng = AmericanFootballBacktestEngine(db_path)
        res = eng.check_predictions()
        print(f"Checked: {res['checked']} | Correct: {res['correct']} | Accuracy: {res['accuracy']:.1%}")
        eng.close()
    elif args.forward_summary:
        eng = AmericanFootballBacktestEngine(db_path)
        s = eng.get_forward_test_summary()
        print(f"Resolved: {s['total_predictions']} | Correct: {s['correct']} | Pending: {s['pending']} | Accuracy: {s['overall_accuracy']:.1%}")
        eng.close()
    else:
        run_nfl_backtest_and_save(db_path, args.test_start, args.min_matches, args.min_edge)

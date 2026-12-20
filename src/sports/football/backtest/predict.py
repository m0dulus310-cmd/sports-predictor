import os
import sys
from datetime import date, datetime, timedelta
from typing import List, Dict, Optional, Tuple
from collections import defaultdict
from sqlalchemy.orm import aliased
from sqlalchemy import and_, or_, func
import json

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))))
from src.core.json_safe import to_json_safe
from src.core.settings import get_settings
from src.db.models import Match, TeamMatchStats, PredictionLog, get_session, init_db
from src.sports.football.value.analysis import (
    VALUE_THRESHOLD,
    get_pick_odds_and_bookmaker_prob,
    is_value_pick,
    value_edge,
)

SUPPORTED_VALUE_BET_TYPES = ["match_winner", "double_chance", "over_under_25", "btts"]


def _confidence_bucket(confidence: float) -> str:
    """Round confidence to nearest 0.05 bucket key for calibration."""
    return f"{round(confidence * 20) / 20:.2f}"


def get_calibrated_prob(bet_type: str, confidence: float, calibration: Optional[Dict]) -> float:
    """Return calibrated probability from earlier training matches, falling back to raw confidence."""
    if not calibration or bet_type not in calibration:
        return confidence
    bt_cal = calibration[bet_type]
    bucket = _confidence_bucket(confidence)
    buckets = bt_cal.get("buckets", {})
    if bucket in buckets and buckets[bucket] is not None:
        return float(buckets[bucket])
    overall = bt_cal.get("overall")
    if overall is not None:
        return float(overall)
    return confidence


class PredictionEngine:
    def __init__(self, db_path: str = None):
        self.session = get_session(db_path)
    
    def get_matches_with_stats(
        self,
        min_date: date = None,
        max_date: date = None,
        league: str = None,
        exclude_league: str = None,
    ) -> List[Tuple[Match, TeamMatchStats, TeamMatchStats]]:
        """Get matches with both teams' stats, optionally filtered by date range and league."""
        HomeStats = aliased(TeamMatchStats)
        AwayStats = aliased(TeamMatchStats)
        
        filters = [
            Match.home_score.isnot(None),
            Match.away_score.isnot(None),
            HomeStats.has_enough_data_l5 == 1,
            AwayStats.has_enough_data_l5 == 1
        ]
        if league:
            filters.append(Match.league == league)
        if exclude_league:
            filters.append(Match.league != exclude_league)
        
        query = self.session.query(Match, HomeStats, AwayStats).join(
            HomeStats, and_(HomeStats.match_id == Match.id, HomeStats.team_name == Match.home_team)
        ).join(
            AwayStats, and_(AwayStats.match_id == Match.id, AwayStats.team_name == Match.away_team)
        ).filter(*filters)
        
        if min_date:
            query = query.filter(Match.match_date >= min_date)
        if max_date:
            query = query.filter(Match.match_date <= max_date)
        
        query = query.order_by(Match.match_date)
        return query.all()
    
    def _check_sufficient(self, home_stats: TeamMatchStats, away_stats: TeamMatchStats, bet_type: str) -> Optional[Dict]:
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
                "reasons": ["No prediction: not enough data (need 5+ prior matches for both teams)."],
                "type": bet_type,
            }
        return None

    def predict_match_winner(self, home_stats: TeamMatchStats, away_stats: TeamMatchStats) -> Dict:
        """Predict match winner based on recent form and home advantage."""
        guard = self._check_sufficient(home_stats, away_stats, "match_winner")
        if guard is not None:
            return guard
        reasons = []
        
        home_form = home_stats.l5_wins * 3 + home_stats.l5_draws
        away_form = away_stats.l5_wins * 3 + away_stats.l5_draws
        
        home_goals = home_stats.l5_goals_for or 0
        away_goals = away_stats.l5_goals_for or 0
        home_goals_against = home_stats.l5_goals_against or 0
        away_goals_against = away_stats.l5_goals_against or 0
        
        # Home advantage factor
        home_advantage = (home_stats.home_l10_wins or 0) - (away_stats.away_l10_wins or 0)
        
        home_score = home_form + (home_goals - home_goals_against) * 2 + home_advantage * 0.5
        away_score = away_form + (away_goals - away_goals_against) * 2 - home_advantage * 0.5
        
        if home_score > away_score + 1:
            pick = "H"
            confidence = min(0.8, 0.5 + (home_score - away_score) * 0.05)
            reasons.append(f"Home form: {home_stats.l5_wins}W-{home_stats.l5_draws}D-{home_stats.l5_losses}L")
            reasons.append(f"Away form: {away_stats.l5_wins}W-{away_stats.l5_draws}D-{away_stats.l5_losses}L")
            reasons.append(f"Home goal diff (L5): {home_goals - home_goals_against:+.1f}")
            reasons.append(f"Away goal diff (L5): {away_goals - away_goals_against:+.1f}")
        elif away_score > home_score + 1:
            pick = "A"
            confidence = min(0.8, 0.5 + (away_score - home_score) * 0.05)
            reasons.append(f"Home form: {home_stats.l5_wins}W-{home_stats.l5_draws}D-{home_stats.l5_losses}L")
            reasons.append(f"Away form: {away_stats.l5_wins}W-{away_stats.l5_draws}D-{away_stats.l5_losses}L")
            reasons.append(f"Home goal diff (L5): {home_goals - home_goals_against:+.1f}")
            reasons.append(f"Away goal diff (L5): {away_goals - away_goals_against:+.1f}")
        else:
            pick = "D"
            confidence = 0.45
            reasons.append(f"Close match - Home: {home_stats.l5_wins}W-{home_stats.l5_draws}D, Away: {away_stats.l5_wins}W-{away_stats.l5_draws}D")
        
        return {"pick": pick, "confidence": confidence, "reasons": reasons, "type": "match_winner"}
    
    def predict_double_chance(self, home_stats: TeamMatchStats, away_stats: TeamMatchStats) -> Dict:
        """Predict double chance (Home/Draw or Away/Draw)."""
        guard = self._check_sufficient(home_stats, away_stats, "double_chance")
        if guard is not None:
            return guard
        reasons = []
        
        home_form_pts = (home_stats.l5_wins or 0) * 3 + (home_stats.l5_draws or 0)
        away_form_pts = (away_stats.l5_wins or 0) * 3 + (away_stats.l5_draws or 0)
        
        home_strong = (home_stats.home_l10_wins or 0) + (home_stats.home_l10_draws or 0)
        away_strong = (away_stats.away_l10_wins or 0) + (away_stats.away_l10_draws or 0)
        gd_diff = ((home_stats.l5_goals_for or 0) - (home_stats.l5_goals_against or 0)) - (
            (away_stats.l5_goals_for or 0) - (away_stats.l5_goals_against or 0)
        )
        margin = (home_form_pts - away_form_pts) + 0.3 * (home_strong - away_strong) + 0.8 * gd_diff

        if home_form_pts >= away_form_pts + 3:
            pick = "1X"
            confidence = round(min(0.82, max(0.58, 0.62 + abs(margin) * 0.015)), 4)
            reasons.append(f"Home strong: {home_stats.l5_wins}W-{home_stats.l5_draws}D in last 5")
            reasons.append(f"Home home record (L10): {home_stats.home_l10_wins}W-{home_stats.home_l10_draws}D")
        elif away_form_pts >= home_form_pts + 3:
            pick = "X2"
            confidence = round(min(0.82, max(0.58, 0.62 + abs(margin) * 0.015)), 4)
            reasons.append(f"Away strong: {away_stats.l5_wins}W-{away_stats.l5_draws}D in last 5")
            reasons.append(f"Away away record (L10): {away_stats.away_l10_wins}W-{away_stats.away_l10_draws}D")
        else:
            pick = "1X" if home_form_pts > away_form_pts else "X2"
            confidence = round(min(0.64, max(0.51, 0.53 + abs(margin) * 0.012)), 4)
            reasons.append(f"Close call - Home form pts: {home_form_pts}, Away form pts: {away_form_pts}")
        
        return {"pick": pick, "confidence": confidence, "reasons": reasons, "type": "double_chance"}
    
    def predict_over_under_25(self, home_stats: TeamMatchStats, away_stats: TeamMatchStats) -> Dict:
        """Predict over/under 2.5 goals."""
        guard = self._check_sufficient(home_stats, away_stats, "over_under_25")
        if guard is not None:
            return guard
        reasons = []
        
        home_over_rate = home_stats.l5_over_25 / 5 if home_stats.l5_over_25 else 0
        away_over_rate = away_stats.l5_over_25 / 5 if away_stats.l5_over_25 else 0
        combined_over_rate = (home_over_rate + away_over_rate) / 2
        
        home_goals = (home_stats.l5_goals_for or 0) + (home_stats.l5_goals_against or 0)
        away_goals = (away_stats.l5_goals_for or 0) + (away_stats.l5_goals_against or 0)
        avg_total_goals = (home_goals + away_goals) / 10
        
        reasons.append(f"Home over 2.5 rate (L5): {home_over_rate:.0%}")
        reasons.append(f"Away over 2.5 rate (L5): {away_over_rate:.0%}")
        reasons.append(f"Combined avg goals (L5): {avg_total_goals:.2f}")
        
        if combined_over_rate > 0.6 and avg_total_goals > 2.7:
            pick = "Over 2.5"
            confidence = round(min(0.78, 0.52 + combined_over_rate * 0.25 + max(0.0, avg_total_goals - 2.5) * 0.04), 4)
        elif combined_over_rate < 0.4 and avg_total_goals < 2.3:
            pick = "Under 2.5"
            confidence = round(min(0.78, 0.52 + (1 - combined_over_rate) * 0.25 + max(0.0, 2.5 - avg_total_goals) * 0.04), 4)
        else:
            pick = "Over 2.5" if combined_over_rate > 0.5 else "Under 2.5"
            confidence = round(min(0.60, max(0.505, 0.505 + abs(avg_total_goals - 2.5) * 0.04 + abs(combined_over_rate - 0.5) * 0.12)), 4)
        
        return {"pick": pick, "confidence": confidence, "reasons": reasons, "type": "over_under_25"}
    
    def predict_btts(self, home_stats: TeamMatchStats, away_stats: TeamMatchStats) -> Dict:
        """Predict both teams to score."""
        guard = self._check_sufficient(home_stats, away_stats, "btts")
        if guard is not None:
            return guard
        reasons = []
        
        home_btts_rate = home_stats.l5_btts / 5 if home_stats.l5_btts else 0
        away_btts_rate = away_stats.l5_btts / 5 if away_stats.l5_btts else 0
        combined_btts_rate = (home_btts_rate + away_btts_rate) / 2
        
        home_goals_for = home_stats.l5_goals_for or 0
        away_goals_for = away_stats.l5_goals_for or 0
        home_goals_against = home_stats.l5_goals_against or 0
        away_goals_against = away_stats.l5_goals_against or 0
        
        reasons.append(f"Home BTTS rate (L5): {home_btts_rate:.0%}")
        reasons.append(f"Away BTTS rate (L5): {away_btts_rate:.0%}")
        reasons.append(f"Home avg goals for: {home_goals_for:.2f}, against: {home_goals_against:.2f}")
        reasons.append(f"Away avg goals for: {away_goals_for:.2f}, against: {away_goals_against:.2f}")
        
        if combined_btts_rate > 0.6 and home_goals_for > 1 and away_goals_for > 1:
            pick = "Yes"
            confidence = round(min(0.76, 0.52 + combined_btts_rate * 0.24 + min(home_goals_for, away_goals_for) * 0.03), 4)
        elif combined_btts_rate < 0.4 or home_goals_for < 0.8 or away_goals_for < 0.8:
            pick = "No"
            confidence = round(min(0.76, 0.52 + (1 - combined_btts_rate) * 0.24), 4)
        else:
            pick = "Yes" if combined_btts_rate > 0.5 else "No"
            confidence = round(min(0.60, max(0.505, 0.505 + abs(combined_btts_rate - 0.5) * 0.15 + abs(home_goals_for - away_goals_for) * 0.02)), 4)
        
        return {"pick": pick, "confidence": confidence, "reasons": reasons, "type": "btts"}
    
    def predict_shots_on_target(self, home_stats: TeamMatchStats, away_stats: TeamMatchStats) -> Dict:
        """Predict team shots on target over/under a line."""
        guard = self._check_sufficient(home_stats, away_stats, "shots_on_target")
        if guard is not None:
            return guard
        if home_stats.l5_shots_on_target_for is None or away_stats.l5_shots_on_target_against is None:
            return {"pick": "NO_PREDICTION", "confidence": None, "no_prediction": True, "reasons": ["No prediction: shots on target data missing."], "type": "shots_on_target"}
        reasons = []
        
        home_sot = home_stats.l5_shots_on_target_for
        away_sot = away_stats.l5_shots_on_target_for or 0
        home_sot_against = home_stats.l5_shots_on_target_against or 0
        away_sot_against = away_stats.l5_shots_on_target_against
        line = 4.5
        
        reasons.append(f"Home avg SOT (L5): {home_sot:.1f}")
        reasons.append(f"Away avg SOT (L5): {away_sot:.1f}")
        reasons.append(f"Home concedes SOT (L5): {home_sot_against:.1f}")
        reasons.append(f"Away concedes SOT (L5): {away_sot_against:.1f}")
        
        pick = f"Home Over {line}" if home_sot > line else f"Home Under {line}"
        confidence = round(min(0.74, max(0.505, 0.51 + abs(home_sot - line) * 0.06)), 4)
        return {"pick": pick, "confidence": confidence, "reasons": reasons, "type": "shots_on_target"}
    
    def predict_corners(self, home_stats: TeamMatchStats, away_stats: TeamMatchStats) -> Dict:
        """Predict total corners over/under."""
        guard = self._check_sufficient(home_stats, away_stats, "corners")
        if guard is not None:
            return guard
        if home_stats.l5_corners_for is None or away_stats.l5_corners_for is None:
            return {"pick": "NO_PREDICTION", "confidence": None, "no_prediction": True, "reasons": ["No prediction: corner data missing."], "type": "corners"}
        reasons = []
        
        home_corners = home_stats.l5_corners_for
        away_corners = away_stats.l5_corners_for
        home_corners_against = home_stats.l5_corners_against or 0
        away_corners_against = away_stats.l5_corners_against or 0
        total_avg = home_corners + away_corners
        line = 9.5
        
        reasons.append(f"Home avg corners (L5): {home_corners:.1f}")
        reasons.append(f"Away avg corners (L5): {away_corners:.1f}")
        reasons.append(f"Home concedes corners (L5): {home_corners_against:.1f}")
        reasons.append(f"Away concedes corners (L5): {away_corners_against:.1f}")
        reasons.append(f"Expected total: {total_avg:.1f}")
        
        pick = f"Over {line}" if total_avg > line else f"Under {line}"
        confidence = round(min(0.74, max(0.505, 0.51 + abs(total_avg - line) * 0.04)), 4)
        return {"pick": pick, "confidence": confidence, "reasons": reasons, "type": "corners"}
    
    def get_match_context(
        self,
        match: Match,
        home_stats: TeamMatchStats = None,
        away_stats: TeamMatchStats = None,
    ) -> Dict:
        """Build match context including rest days and Champions League 2nd-leg tie score."""
        ctx = {
            "league": match.league,
            "stage": getattr(match, "stage", None),
            "leg": getattr(match, "leg", None),
            "home_days_rest": getattr(home_stats, "days_rest", None) if home_stats else None,
            "away_days_rest": getattr(away_stats, "days_rest", None) if away_stats else None,
            "first_leg_home_diff": None,
            "leg1_score_for_leg2_home": None,
        }
        if (
            match.league == "Champions League"
            and getattr(match, "leg", None) == 2
            and getattr(match, "stage", None)
            and match.match_date
        ):
            leg1 = (
                self.session.query(Match)
                .filter(
                    Match.league == "Champions League",
                    Match.season == match.season,
                    Match.stage == match.stage,
                    Match.home_team == match.away_team,
                    Match.away_team == match.home_team,
                    Match.match_date < match.match_date,
                    Match.home_score.isnot(None),
                    Match.away_score.isnot(None),
                )
                .order_by(Match.match_date.asc())
                .first()
            )
            if leg1:
                ctx["first_leg_home_diff"] = leg1.away_score - leg1.home_score
                ctx["leg1_score_for_leg2_home"] = f"{leg1.away_score}-{leg1.home_score}"
        return ctx

    def make_all_predictions(
        self,
        home_stats: TeamMatchStats,
        away_stats: TeamMatchStats,
        match_context: Optional[Dict] = None,
    ) -> List[Dict]:
        """Generate predictions for all bet types, incorporating rest days & UCL 2nd-leg tie state."""
        preds = [
            self.predict_match_winner(home_stats, away_stats),
            self.predict_double_chance(home_stats, away_stats),
            self.predict_over_under_25(home_stats, away_stats),
            self.predict_btts(home_stats, away_stats),
            self.predict_shots_on_target(home_stats, away_stats),
            self.predict_corners(home_stats, away_stats),
        ]
        if not match_context:
            return preds

        h_rest = match_context.get("home_days_rest")
        a_rest = match_context.get("away_days_rest")
        leg1_diff = match_context.get("first_leg_home_diff")
        leg1_str = match_context.get("leg1_score_for_leg2_home")

        for pred in preds:
            ptype = pred["type"]

            # Rest-day congestion adjustment
            if h_rest is not None and a_rest is not None and ptype in ("match_winner", "double_chance"):
                if h_rest <= 3 and (a_rest - h_rest) >= 3:
                    pred["reasons"].append(f"Fatigue check: Home had {h_rest}d rest vs Away {a_rest}d")
                    if pred["pick"] in ("H", "1X"):
                        pred["confidence"] = max(0.45, round(pred["confidence"] - 0.03, 3))
                elif a_rest <= 3 and (h_rest - a_rest) >= 3:
                    pred["reasons"].append(f"Rest edge: Home had {h_rest}d rest vs Away {a_rest}d")
                    if pred["pick"] in ("A", "X2"):
                        pred["confidence"] = max(0.45, round(pred["confidence"] - 0.03, 3))

            # Second-leg knockout tie adjustment (90-minute match only)
            if match_context.get("leg") == 2 and leg1_diff is not None:
                if leg1_diff >= 2:
                    if ptype in ("match_winner", "double_chance"):
                        pred["reasons"].append(
                            f"2nd leg context: Home leads {leg1_str} from 1st leg and doesn't need a 90-min win"
                        )
                        if pred["pick"] in ("H", "1X"):
                            pred["confidence"] = max(0.45, round(pred["confidence"] - 0.05, 3))
                    elif ptype == "over_under_25" and pred["pick"] == "Over 2.5":
                        pred["reasons"].append(
                            f"2nd leg context: Home leads {leg1_str} on aggregate — may manage tempo"
                        )
                        pred["confidence"] = max(0.48, round(pred["confidence"] - 0.03, 3))
                elif leg1_diff <= -1:
                    if ptype in ("over_under_25", "btts"):
                        pred["reasons"].append(
                            f"2nd leg context: Home trails {leg1_str} from 1st leg — must chase goals in 90 mins"
                        )
                        if (ptype == "over_under_25" and pred["pick"] == "Over 2.5") or (
                            ptype == "btts" and pred["pick"] == "Yes"
                        ):
                            pred["confidence"] = min(0.78, round(pred["confidence"] + 0.04, 3))
                    elif ptype == "match_winner":
                        pred["reasons"].append(
                            f"2nd leg context: Home trails {leg1_str} from 1st leg (higher risk / open game)"
                        )
                elif ptype in ("match_winner", "double_chance"):
                    pred["reasons"].append(
                        f"2nd leg context: Tied {leg1_str} after 1st leg — all to play for in 90 mins"
                    )

        return preds
    
    def evaluate_prediction(self, prediction: Dict, match: Match) -> bool:
        """Check if a prediction was correct."""
        pick = prediction["pick"]
        ptype = prediction["type"]
        
        if ptype == "match_winner":
            return pick == match.result
        elif ptype == "double_chance":
            if pick == "1X":
                return match.result in ("H", "D")
            elif pick == "X2":
                return match.result in ("A", "D")
            return False
        elif ptype == "over_under_25":
            total = match.home_score + match.away_score
            if pick == "Over 2.5":
                return total > 2.5
            else:
                return total < 2.5
        elif ptype == "btts":
            btts = match.home_score > 0 and match.away_score > 0
            return (pick == "Yes") == btts
        elif ptype == "shots_on_target":
            # Simplified - would need actual SOT data
            return False
        elif ptype == "corners":
            # Simplified - would need actual corners data
            return False
        return False
    
    def close(self):
        self.session.close()


class BacktestEngine:
    def __init__(self, db_path: str = None):
        self.session = get_session(db_path)
        self.predictor = PredictionEngine(db_path)
    
    def calculate_baselines(self, test_matches: List[Tuple[Match, TeamMatchStats, TeamMatchStats]]) -> Dict:
        """Calculate baseline accuracies (always pick most common outcome)."""
        baselines = {}
        
        # Match winner baseline
        results = [m.result for m, _, _ in test_matches if m.result]
        if results:
            from collections import Counter
            most_common = Counter(results).most_common(1)[0][0]
            correct = sum(1 for r in results if r == most_common)
            baselines["match_winner"] = {"accuracy": correct / len(results), "pick": most_common, "total": len(results)}
        
        # Double chance baseline - most common of 1X vs X2
        dc_results = []
        for m, _, _ in test_matches:
            if m.result in ("H", "D"):
                dc_results.append("1X")
            elif m.result in ("A", "D"):
                dc_results.append("X2")
        if dc_results:
            from collections import Counter
            most_common = Counter(dc_results).most_common(1)[0][0]
            correct = sum(1 for r in dc_results if r == most_common)
            baselines["double_chance"] = {"accuracy": correct / len(dc_results), "pick": most_common, "total": len(dc_results)}
        
        # Over/Under 2.5 baseline
        ou_results = []
        for m, _, _ in test_matches:
            total = m.home_score + m.away_score
            ou_results.append("Over 2.5" if total > 2.5 else "Under 2.5")
        if ou_results:
            from collections import Counter
            most_common = Counter(ou_results).most_common(1)[0][0]
            correct = sum(1 for r in ou_results if r == most_common)
            baselines["over_under_25"] = {"accuracy": correct / len(ou_results), "pick": most_common, "total": len(ou_results)}
        
        # BTTS baseline
        btts_results = []
        for m, _, _ in test_matches:
            btts_results.append("Yes" if m.home_score > 0 and m.away_score > 0 else "No")
        if btts_results:
            from collections import Counter
            most_common = Counter(btts_results).most_common(1)[0][0]
            correct = sum(1 for r in btts_results if r == most_common)
            baselines["btts"] = {"accuracy": correct / len(btts_results), "pick": most_common, "total": len(btts_results)}
        
        return baselines
    
    def run_backtest(
        self,
        test_start_date: date,
        min_test_matches: int = 50,
        min_edge: float = 0.03,
        league: str = None,
        exclude_league: str = "Champions League",
    ) -> Dict:
        """Run backtest on matches from test_start_date onwards."""
        label = league or "Domestic Football"
        print(f"Running {label} backtest from {test_start_date}...")
        
        # Get all matches with stats
        all_matches = self.predictor.get_matches_with_stats(
            league=league,
            exclude_league=None if league else exclude_league,
        )
        print(f"Total matches with stats: {len(all_matches)}")
        
        # Split by date
        train_matches = [(m, hs, as_) for m, hs, as_ in all_matches if m.match_date < test_start_date]
        test_matches = [(m, hs, as_) for m, hs, as_ in all_matches if m.match_date >= test_start_date]
        
        print(f"Train matches: {len(train_matches)}")
        print(f"Test matches: {len(test_matches)}")
        
        if len(test_matches) < min_test_matches:
            print(f"Warning: Only {len(test_matches)} test matches (minimum {min_test_matches})")
        
        # Calculate baselines
        baselines = self.calculate_baselines(test_matches)
        print("\nBaseline accuracies (always pick most common):")
        for bt, bl in baselines.items():
            print(f"  {bt}: {bl['accuracy']:.1%} (always '{bl['pick']}')")
        
        # Test each bet type
        bet_types = ["match_winner", "double_chance", "over_under_25", "btts", "shots_on_target", "corners"]
        results = {}
        
        for bet_type in bet_types:
            correct = 0
            total = 0
            
            for match, home_stats, away_stats in test_matches:
                ctx = self.predictor.get_match_context(match, home_stats, away_stats)
                predictions = self.predictor.make_all_predictions(home_stats, away_stats, match_context=ctx)
                pred = next((p for p in predictions if p["type"] == bet_type), None)
                
                if pred and not pred.get("no_prediction") and pred.get("confidence") is not None and pred["confidence"] >= 0.55:  # Only count confident predictions
                    if self.predictor.evaluate_prediction(pred, match):
                        correct += 1
                    total += 1
            
            accuracy = correct / total if total > 0 else 0
            baseline = baselines.get(bet_type, {}).get("accuracy", 0)
            edge = accuracy - baseline
            qualified = accuracy >= 0.60 and total >= min_test_matches and edge >= min_edge
            
            results[bet_type] = {
                "correct": correct,
                "total": total,
                "accuracy": accuracy,
                "baseline_accuracy": baseline,
                "edge_over_baseline": edge,
                "qualified": qualified,
                "min_matches_met": total >= min_test_matches,
                "edge_met": edge >= min_edge
            }
            
            status_parts = []
            if accuracy >= 0.60:
                status_parts.append(">=60%")
            else:
                status_parts.append("<60%")
            if total >= min_test_matches:
                status_parts.append(">=min matches")
            else:
                status_parts.append("<min matches")
            if edge >= min_edge:
                status_parts.append(f"edge>={min_edge:.0%}")
            else:
                status_parts.append(f"edge<{min_edge:.0%}")
            
            qualified_str = "[QUALIFIED]" if qualified else "[Not qualified]"
            print(f"  {bet_type}: {correct}/{total} = {accuracy:.1%} (baseline: {baseline:.1%}, edge: {edge:+.1%}) [{', '.join(status_parts)}] {qualified_str}")
        
        return results
    
    def calibrate_from_training(
        self, train_matches: List[Tuple[Match, TeamMatchStats, TeamMatchStats]], min_bucket_samples: int = 20
    ) -> Dict:
        """Estimate honest probabilities strictly from earlier (training) matches."""
        calibration = {}
        for bet_type in SUPPORTED_VALUE_BET_TYPES:
            bucket_counts = defaultdict(lambda: [0, 0])
            total_correct = 0
            total_count = 0

            for match, home_stats, away_stats in train_matches:
                predictions = self.predictor.make_all_predictions(home_stats, away_stats)
                pred = next((p for p in predictions if p["type"] == bet_type), None)
                if not pred:
                    continue
                won = self.predictor.evaluate_prediction(pred, match)
                bucket = _confidence_bucket(pred["confidence"])
                bucket_counts[bucket][1] += 1
                total_count += 1
                if won:
                    bucket_counts[bucket][0] += 1
                    total_correct += 1

            buckets_out = {
                b: (round(corr / tot, 4) if tot >= min_bucket_samples else None)
                for b, (corr, tot) in sorted(bucket_counts.items())
            }
            overall = round(total_correct / total_count, 4) if total_count >= min_bucket_samples else None
            calibration[bet_type] = {
                "buckets": buckets_out,
                "overall": overall,
                "train_samples": total_count,
            }
        return calibration

    @staticmethod
    def _empty_pnl():
        return {"bets": 0, "wins": 0, "win_rate": 0.0, "profit": 0.0, "roi": 0.0}

    @staticmethod
    def _record_pnl(bucket: Dict, won: bool, odds: float):
        bucket["bets"] += 1
        if won:
            bucket["wins"] += 1
            bucket["profit"] += (odds - 1.0)
        else:
            bucket["profit"] -= 1.0

    @staticmethod
    def _finalize_pnl(bucket: Dict) -> Dict:
        bets = bucket["bets"]
        return {
            "bets": bets,
            "wins": bucket["wins"],
            "win_rate": round(bucket["wins"] / bets, 4) if bets > 0 else 0.0,
            "profit": round(bucket["profit"], 2),
            "roi": round(bucket["profit"] / bets, 4) if bets > 0 else 0.0,
        }

    def run_value_backtest(
        self,
        test_matches: List[Tuple[Match, TeamMatchStats, TeamMatchStats]],
        qualified_types: set,
        calibration: Dict,
        threshold: float = VALUE_THRESHOLD,
    ) -> Dict:
        """Backtest profit/loss on test_matches using CSV bookmaker odds and earlier-only calibration.

        Compares:
        - qualified_value_picks: qualified bet type + confidence >= 0.55 + value edge >= threshold
        - qualified_all_picks: qualified bet type + confidence >= 0.55 (regardless of odds)
        - all_value_picks: any supported bet type with confidence >= 0.55 + value edge >= threshold
        - betting_on_everything: every model prediction across supported bet types where odds exist
        """
        summary = {
            "qualified_value_picks": self._empty_pnl(),
            "qualified_all_picks": self._empty_pnl(),
            "all_value_picks": self._empty_pnl(),
            "betting_on_everything": self._empty_pnl(),
        }
        by_type = {
            bt: {
                "odds_available": 0,
                "all_bets": self._empty_pnl(),
                "value_bets": self._empty_pnl(),
            }
            for bt in SUPPORTED_VALUE_BET_TYPES
        }

        for match, home_stats, away_stats in test_matches:
            predictions = self.predictor.make_all_predictions(home_stats, away_stats)
            for pred in predictions:
                bt = pred["type"]
                if bt not in SUPPORTED_VALUE_BET_TYPES:
                    continue

                odds, bm_prob = get_pick_odds_and_bookmaker_prob(match, bt, pred["pick"])
                if odds is None or bm_prob is None:
                    continue

                by_type[bt]["odds_available"] += 1
                won = self.predictor.evaluate_prediction(pred, match)
                model_prob = get_calibrated_prob(bt, pred["confidence"], calibration)
                is_val = is_value_pick(model_prob, bm_prob, threshold)
                is_conf = pred["confidence"] >= 0.55
                is_qual = (bt in qualified_types) and is_conf

                self._record_pnl(summary["betting_on_everything"], won, odds)
                self._record_pnl(by_type[bt]["all_bets"], won, odds)

                if is_conf and is_val:
                    self._record_pnl(summary["all_value_picks"], won, odds)
                    self._record_pnl(by_type[bt]["value_bets"], won, odds)

                if is_qual:
                    self._record_pnl(summary["qualified_all_picks"], won, odds)
                    if is_val:
                        self._record_pnl(summary["qualified_value_picks"], won, odds)

        final_summary = {k: self._finalize_pnl(v) for k, v in summary.items()}
        final_by_type = {
            bt: {
                "odds_available": info["odds_available"],
                "all_bets": self._finalize_pnl(info["all_bets"]),
                "value_bets": self._finalize_pnl(info["value_bets"]),
            }
            for bt, info in by_type.items()
        }

        return {
            "value_threshold": threshold,
            "stake_per_bet": 1.0,
            "summary": final_summary,
            "by_type": final_by_type,
        }

    def find_qualified_picks(self, upcoming_matches: List[Match], accuracy_results: Dict) -> List[Dict]:
        """Find top 5 qualified picks for upcoming matches."""
        qualified_types = {k for k, v in accuracy_results.items() if v["qualified"]}
        
        if not qualified_types:
            return []
        
        picks = []
        
        for match in upcoming_matches:
            home_stats = self.session.query(TeamMatchStats).filter(
                TeamMatchStats.match_id == match.id,
                TeamMatchStats.team_name == match.home_team,
                TeamMatchStats.has_enough_data_l5 == 1
            ).first()
            
            away_stats = self.session.query(TeamMatchStats).filter(
                TeamMatchStats.match_id == match.id,
                TeamMatchStats.team_name == match.away_team,
                TeamMatchStats.has_enough_data_l5 == 1
            ).first()
            
            if not home_stats or not away_stats:
                continue
            
            predictions = self.predictor.make_all_predictions(home_stats, away_stats)
            
            for pred in predictions:
                if pred["type"] in qualified_types:
                    acc = accuracy_results[pred["type"]]
                    picks.append({
                        "match": f"{match.home_team} vs {match.away_team}",
                        "date": str(match.match_date),
                        "pick": pred["pick"],
                        "type": pred["type"],
                        "confidence": pred["confidence"],
                        "tested_accuracy": acc["accuracy"],
                        "sample_size": acc["total"],
                        "reasons": pred["reasons"]
                    })
        
        # Sort by confidence * tested_accuracy
        picks.sort(key=lambda x: x["confidence"] * x["tested_accuracy"], reverse=True)
        return picks[:5]
    
    def save_predictions(self, picks: List[Dict], prediction_date: date = None) -> int:
        """Save predictions to the log for forward testing before matches are played."""
        if prediction_date is None:
            prediction_date = date.today()

        saved = 0
        for pick in picks:
            match = None
            if pick.get("match_id"):
                match = self.session.query(Match).filter(Match.id == pick["match_id"]).first()
            if not match:
                match = self.session.query(Match).filter(
                    Match.home_team + " vs " + Match.away_team == pick["match"],
                    Match.match_date == date.fromisoformat(pick["date"])
                ).first()

            if not match:
                print(f"Warning: Match not found for {pick['match']} on {pick['date']}")
                continue

            # Only log predictions made before the match finishes/starts
            if match.home_score is not None or match.away_score is not None:
                continue
            if match.match_date and prediction_date > match.match_date:
                continue

            existing = self.session.query(PredictionLog).filter(
                PredictionLog.match_id == match.id,
                PredictionLog.bet_type == pick["type"],
            ).first()

            if existing:
                continue

            log_entry = PredictionLog(
                match_id=match.id,
                prediction_date=prediction_date,
                bet_type=pick["type"],
                pick=pick["pick"],
                confidence=pick["confidence"],
                tested_accuracy=pick["tested_accuracy"],
                sample_size=pick["sample_size"],
                odds=pick.get("odds"),
                model_prob=pick.get("model_prob"),
                bookmaker_prob=pick.get("bookmaker_prob"),
                value_edge=pick.get("value_edge"),
                is_value=1 if pick.get("is_value") else 0,
                reasons=json.dumps(to_json_safe(pick["reasons"])),
                status="pending"
            )
            self.session.add(log_entry)
            saved += 1

        self.session.commit()
        if saved:
            print(f"Saved {saved} predictions to log for {prediction_date}")
        return saved

    def check_predictions(self, days_back: int = None) -> Dict:
        """Check pending predictions against actual match results."""
        query = self.session.query(PredictionLog).filter(
            PredictionLog.status == "pending"
        )
        if days_back is not None:
            cutoff = date.today() - timedelta(days=days_back)
            query = query.filter(PredictionLog.prediction_date >= cutoff)

        pending = query.all()
        print(f"Checking {len(pending)} pending predictions...")

        checked = 0
        correct = 0
        profit_total = 0.0
        with_odds = 0

        for pred_log in pending:
            match = self.session.query(Match).filter(Match.id == pred_log.match_id).first()
            if not match or match.home_score is None or match.away_score is None:
                continue  # Match not finished yet

            pred_dict = {
                "pick": pred_log.pick,
                "type": pred_log.bet_type
            }
            is_correct = self.predictor.evaluate_prediction(pred_dict, match)

            pred_log.status = "correct" if is_correct else "incorrect"
            pred_log.result = self._format_result(match, pred_log.bet_type)
            pred_log.resolved_at = datetime.utcnow()
            if pred_log.odds is not None and pred_log.odds > 1.0:
                pnl = (pred_log.odds - 1.0) if is_correct else -1.0
                pred_log.profit = round(pnl, 4)
                profit_total += pnl
                with_odds += 1

            checked += 1
            if is_correct:
                correct += 1

        self.session.commit()

        accuracy = correct / checked if checked > 0 else 0.0
        summary = self.get_forward_test_summary()
        print(f"Newly resolved: {checked} | Correct: {correct} | Accuracy: {accuracy:.1%}")
        if with_odds > 0:
            print(f"Resolved P&L (this check): {profit_total:+.2f} units over {with_odds} bets")
        print(
            f"Running total: {summary['correct']}/{summary['total_predictions']} "
            f"({summary['overall_accuracy']:.1%}) | Pending: {summary['pending']}"
        )

        return {
            "checked": checked,
            "correct": correct,
            "accuracy": accuracy,
            "profit": round(profit_total, 2),
            "running_summary": summary,
        }

    def _format_result(self, match: Match, bet_type: str) -> str:
        """Format actual result for logging."""
        if bet_type == "match_winner":
            return match.result
        elif bet_type == "double_chance":
            return match.result
        elif bet_type == "over_under_25":
            total = match.home_score + match.away_score
            return "Over 2.5" if total > 2.5 else "Under 2.5"
        elif bet_type == "btts":
            return "Yes" if match.home_score > 0 and match.away_score > 0 else "No"
        return "N/A"

    def get_forward_test_summary(self) -> Dict:
        """Get summary of all forward test results."""
        total = self.session.query(PredictionLog).filter(PredictionLog.status != "pending").count()
        correct = self.session.query(PredictionLog).filter(PredictionLog.status == "correct").count()
        incorrect = self.session.query(PredictionLog).filter(PredictionLog.status == "incorrect").count()
        pending = self.session.query(PredictionLog).filter(PredictionLog.status == "pending").count()

        resolved_rows = self.session.query(PredictionLog).filter(PredictionLog.status != "pending").all()
        with_odds_rows = [r for r in resolved_rows if r.profit is not None]
        total_profit = round(sum(r.profit for r in with_odds_rows), 2)
        roi = round(total_profit / len(with_odds_rows), 4) if with_odds_rows else 0.0

        value_resolved = [r for r in resolved_rows if r.is_value == 1]
        value_correct = sum(1 for r in value_resolved if r.status == "correct")
        value_profit_rows = [r for r in value_resolved if r.profit is not None]
        value_profit = round(sum(r.profit for r in value_profit_rows), 2)

        by_type = self.session.query(
            PredictionLog.bet_type,
            func.count(PredictionLog.id).label('total')
        ).filter(PredictionLog.status != "pending").group_by(PredictionLog.bet_type).all()

        type_results = {}
        for bt, tot in by_type:
            corr = self.session.query(PredictionLog).filter(
                PredictionLog.bet_type == bt,
                PredictionLog.status == "correct"
            ).count()
            type_results[bt] = {"total": tot, "correct": corr, "accuracy": corr / tot if tot > 0 else 0}

        return {
            "total_predictions": total,
            "correct": correct,
            "incorrect": incorrect,
            "pending": pending,
            "overall_accuracy": correct / total if total > 0 else 0.0,
            "resolved_with_odds": len(with_odds_rows),
            "total_profit": total_profit,
            "roi": roi,
            "value_picks": {
                "total": len(value_resolved),
                "correct": value_correct,
                "accuracy": value_correct / len(value_resolved) if value_resolved else 0.0,
                "profit": value_profit,
            },
            "by_type": type_results,
        }
    
    def close(self):
        self.session.close()
        self.predictor.close()


def run_backtest_and_save(db_path: str = None, test_split_date: str = "2024-01-01", min_test_matches: int = 50, min_edge: float = 0.03):
    """Run full domestic football backtest (excluding Champions League) and save results."""
    from datetime import date
    
    engine = BacktestEngine(db_path)
    test_start = date.fromisoformat(test_split_date)
    
    # Get domestic matches with stats (keep Champions League in its own separate test)
    all_matches = engine.predictor.get_matches_with_stats(exclude_league="Champions League")
    
    # Split by date
    train_matches = [(m, hs, as_) for m, hs, as_ in all_matches if m.match_date < test_start]
    test_matches = [(m, hs, as_) for m, hs, as_ in all_matches if m.match_date >= test_start]
    
    # Calculate baselines
    baselines = engine.calculate_baselines(test_matches)
    
    results = engine.run_backtest(test_start, min_test_matches, min_edge, exclude_league="Champions League")
    qualified_types = {k for k, v in results.items() if v.get("qualified", False)}
    calibration = engine.calibrate_from_training(train_matches)
    value_backtest = engine.run_value_backtest(test_matches, qualified_types, calibration)
    
    # Save results
    project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
    results_path = os.path.join(project_root, "results", "backtest_results.json")
    output = {
        "test_start_date": test_split_date,
        "timestamp": str(date.today()),
        "min_test_matches": min_test_matches,
        "min_edge": min_edge,
        "baselines": {k: {kk: (float(vv) if isinstance(vv, float) else vv) for kk, vv in v.items()} 
                      for k, v in baselines.items()},
        "results": {k: {kk: (float(vv) if isinstance(vv, float) else vv) for kk, vv in v.items()} 
                    for k, v in results.items()},
        "calibration": calibration,
        "value_backtest": value_backtest,
    }
    
    os.makedirs(os.path.dirname(results_path), exist_ok=True)
    with open(results_path, "w") as f:
        json.dump(to_json_safe(output), f, indent=2)
    
    print(f"\nResults saved to {results_path}")
    
    # Print summary
    print("\n=== BACKTEST SUMMARY ===")
    for bet_type, res in results.items():
        status = "[QUALIFIED]" if res["qualified"] else "[Not qualified]"
        baseline = baselines.get(bet_type, {}).get("accuracy", 0)
        edge = res["accuracy"] - baseline
        print(f"  {bet_type}: {res['accuracy']:.1%} ({res['correct']}/{res['total']}) | baseline: {baseline:.1%} | edge: {edge:+.1%} - {status}")

    print("\n=== VALUE & PROFIT BACKTEST (1 unit flat stake, calibrated on earlier data only) ===")
    vb_summary = value_backtest["summary"]
    labels = [
        ("qualified_value_picks", "Qualified Value Picks"),
        ("qualified_all_picks", "All Qualified Picks (no odds filter)"),
        ("all_value_picks", "All Value Picks (any bet type)"),
        ("betting_on_everything", "Betting on Everything (all picks w/ odds)"),
    ]
    for key, label in labels:
        row = vb_summary[key]
        print(
            f"  {label:40s}: {row['bets']:4d} bets | "
            f"{row['wins']:4d} wins ({row['win_rate']:.1%}) | "
            f"P&L: {row['profit']:+.2f}u | ROI: {row['roi']:+.1%}"
        )
    print("\nBy bet type (where CSV odds are available):")
    for bt, info in value_backtest["by_type"].items():
        if info["odds_available"] == 0:
            print(f"  {bt}: No bookmaker odds in CSVs for this bet type")
            continue
        ab = info["all_bets"]
        vb = info["value_bets"]
        print(
            f"  {bt:15s}: All {ab['bets']} bets ({ab['win_rate']:.1%}, {ab['profit']:+.2f}u, {ab['roi']:+.1%}) | "
            f"Value {vb['bets']} bets ({vb['win_rate']:.1%}, {vb['profit']:+.2f}u, {vb['roi']:+.1%})"
        )
    
    engine.close()
    return results


def run_ucl_backtest_and_save(
    db_path: str = None,
    test_split_date: str = None,
    min_test_matches: int = 50,
    min_edge: float = 0.03,
    results_path: str = None,
) -> Dict:
    """Run separate out-of-sample backtest for UEFA Champions League matches only."""
    from datetime import date

    engine = BacktestEngine(db_path)
    all_ucl = engine.predictor.get_matches_with_stats(league="Champions League")

    project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
    results_path = results_path or os.path.join(project_root, "results", "ucl_backtest_results.json")

    if len(all_ucl) < 10:
        empty_results = {
            bt: {
                "correct": 0,
                "total": 0,
                "accuracy": 0.0,
                "baseline_accuracy": 0.0,
                "edge_over_baseline": 0.0,
                "qualified": False,
                "min_matches_met": False,
                "edge_met": False,
            }
            for bt in ("match_winner", "double_chance", "over_under_25", "btts")
        }
        output = {
            "league": "Champions League",
            "test_start_date": test_split_date,
            "timestamp": str(date.today()),
            "min_test_matches": min_test_matches,
            "min_edge": min_edge,
            "total_ucl_with_stats": len(all_ucl),
            "test_matches": len(all_ucl),
            "baselines": {},
            "results": empty_results,
            "qualified_types": [],
            "status_message": (
                f"Not enough Champions League data yet ({len(all_ucl)} matches with enough prior stats; "
                f"need at least {min_test_matches} test matches for qualification)."
            ),
        }
        os.makedirs(os.path.dirname(results_path), exist_ok=True)
        with open(results_path, "w") as f:
            json.dump(to_json_safe(output), f, indent=2)
        engine.close()
        print(output["status_message"])
        return output

    if test_split_date:
        split_dt = date.fromisoformat(test_split_date)
    else:
        # Chronological split: earlier half for context/baseline, newer half out-of-sample
        mid_idx = max(1, len(all_ucl) // 2)
        split_dt = all_ucl[mid_idx][0].match_date

    train_ucl = [(m, hs, as_) for m, hs, as_ in all_ucl if m.match_date < split_dt]
    test_ucl = [(m, hs, as_) for m, hs, as_ in all_ucl if m.match_date >= split_dt]

    baselines = engine.calculate_baselines(test_ucl)
    results = engine.run_backtest(
        split_dt,
        min_test_matches=min_test_matches,
        min_edge=min_edge,
        league="Champions League",
        exclude_league=None,
    )
    qualified_types = sorted(k for k, v in results.items() if v.get("qualified", False))

    status_msg = (
        f"Qualified bet types: {', '.join(qualified_types)}"
        if qualified_types
        else (
            f"Not enough data or accuracy/edge not cleared yet ({len(test_ucl)} test matches; "
            f"picks shown as 'not reliable yet')."
        )
    )

    output = {
        "league": "Champions League",
        "test_start_date": str(split_dt),
        "timestamp": str(date.today()),
        "min_test_matches": min_test_matches,
        "min_edge": min_edge,
        "total_ucl_with_stats": len(all_ucl),
        "train_matches": len(train_ucl),
        "test_matches": len(test_ucl),
        "baselines": {k: {kk: (float(vv) if isinstance(vv, float) else vv) for kk, vv in v.items()}
                      for k, v in baselines.items()},
        "results": {k: {kk: (float(vv) if isinstance(vv, float) else vv) for kk, vv in v.items()}
                    for k, v in results.items()},
        "qualified_types": qualified_types,
        "status_message": status_msg,
    }

    os.makedirs(os.path.dirname(results_path), exist_ok=True)
    with open(results_path, "w") as f:
        json.dump(to_json_safe(output), f, indent=2)

    print(f"\nChampions League backtest saved to {results_path}")
    print(status_msg)
    engine.close()
    return output


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Run backtest and manage predictions log")
    parser.add_argument("--test-start", type=str, default="2024-01-01", help="Test start date (YYYY-MM-DD)")
    parser.add_argument("--min-matches", type=int, default=50, help="Minimum test matches required")
    parser.add_argument("--min-edge", type=float, default=0.03, help="Minimum edge over baseline (e.g., 0.03 = 3%%)")
    parser.add_argument("--ucl", action="store_true", help="Run separate Champions League backtest")
    parser.add_argument("--check-predictions", action="store_true", help="Check pending predictions against results")
    parser.add_argument("--days-back", type=int, default=None, help="Days back to check predictions (default: all pending)")
    parser.add_argument("--forward-summary", action="store_true", help="Show forward test summary")
    args = parser.parse_args()
    
    db_path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))), 'data', 'matches.db')
    init_db(db_path)
    
    engine = BacktestEngine(db_path)
    
    if args.check_predictions:
        engine.check_predictions(args.days_back)
    elif args.ucl:
        run_ucl_backtest_and_save(db_path, None if args.test_start == "2024-01-01" else args.test_start, args.min_matches, args.min_edge)
    elif args.forward_summary:
        summary = engine.get_forward_test_summary()
        print("\n=== FORWARD TEST SUMMARY ===")
        print(f"Total resolved: {summary['total_predictions']}")
        print(f"Correct: {summary['correct']} | Incorrect: {summary['incorrect']} | Pending: {summary['pending']}")
        print(f"Overall accuracy: {summary['overall_accuracy']:.1%}")
        if summary["resolved_with_odds"] > 0:
            print(f"Profit/Loss ({summary['resolved_with_odds']} bets with odds): {summary['total_profit']:+.2f}u (ROI: {summary['roi']:+.1%})")
        print("\nBy bet type:")
        for bt, res in summary["by_type"].items():
            print(f"  {bt}: {res['correct']}/{res['total']} = {res['accuracy']:.1%}")
    else:
        run_backtest_and_save(db_path, args.test_start, args.min_matches, args.min_edge)
    
    engine.close()
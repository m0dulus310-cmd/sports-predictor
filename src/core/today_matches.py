"""Today's Matches & Match-Card service for the Picks page.

Handles:
- Nigeria time (WAT = UTC+1) kickoff formatting
- Pre-kickoff vs Live vs Finished match state detection (never predicts after kickoff)
- Plain-English pick & confidence labels
- Grouping into 'Recommended' (qualified pick available) and 'Other matches'
- Saving pre-kickoff predictions to the predictions log without duplicates
"""

from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Optional

from src.core.odds_refresh import format_odds_freshness
from src.core.weekly_report import DEFAULT_OVERRIDES_PATH, build_weekly_report
from src.db.models import (
    AmericanFootballMatch,
    AmericanFootballPredictionLog,
    AmericanFootballTeamGameStats,
    BasketballMatch,
    BasketballPredictionLog,
    BasketballTeamGameStats,
    Match,
    PredictionLog,
    TeamMatchStats,
    get_session,
)
from src.sports.american_football.backtest.predict import (
    AmericanFootballBacktestEngine,
    DEFAULT_NFL_SPREAD_LINE,
    DEFAULT_NFL_TOTAL_LINE,
)
from src.sports.american_football.picks.top_picks import load_nfl_backtest_results
from src.sports.american_football.stats.compute_stats import AmericanFootballStatsCalculator
from src.sports.basketball.backtest.predict import (
    BasketballBacktestEngine,
    DEFAULT_SPREAD_LINE,
    DEFAULT_TOTAL_LINE,
)
from src.sports.basketball.picks.top_picks import load_basketball_backtest_results
from src.sports.basketball.stats.compute_stats import BasketballStatsCalculator
from src.sports.football.backtest.predict import BacktestEngine, get_calibrated_prob
from src.sports.football.picks.top_picks import load_backtest_results, load_ucl_backtest_results
from src.sports.football.stats.compute_stats import TeamStatsCalculator
from src.sports.football.value.analysis import (
    VALUE_THRESHOLD,
    get_pick_odds_and_bookmaker_prob,
    is_value_pick,
    value_edge,
)

WAT_TZ = timezone(timedelta(hours=1))
FINISHED_STATUSES = {"FT", "AET", "PEN", "AWD", "WO", "ABD"}
LIVE_STATUSES = {"1H", "HT", "2H", "ET", "BT", "P", "LIVE", "INT", "Q1", "Q2", "Q3", "Q4", "OT"}


def now_utc() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def now_wat() -> datetime:
    return datetime.now(WAT_TZ)


def kickoff_wat_datetime(match) -> Optional[datetime]:
    """Return timezone-aware WAT datetime for a match (using UTC kickoff or date/time fallback)."""
    kickoff_utc = getattr(match, "kickoff_utc", None)
    if kickoff_utc is not None:
        return kickoff_utc.replace(tzinfo=timezone.utc).astimezone(WAT_TZ)
    md = getattr(match, "match_date", None)
    if md is None:
        return None
    mt = (getattr(match, "match_time", None) or "").strip()
    hh, mm = 12, 0
    if mt and ":" in mt:
        try:
            parts = mt.split(":", 1)
            hh = max(0, min(23, int(parts[0])))
            mm = max(0, min(59, int(parts[1][:2])))
        except ValueError:
            hh, mm = 12, 0
    return datetime(md.year, md.month, md.day, hh, mm, tzinfo=WAT_TZ)


def classify_wat_time_bucket(kickoff_dt_wat: Optional[datetime], ref_wat: datetime) -> str:
    """Group a WAT kickoff datetime into 'Tonight', 'Tomorrow', or 'Later'.

    'Tonight' runs through 05:59:59 WAT the following morning so US evening games
    (00:00–04:30 WAT) stay grouped with Tonight.
    """
    if kickoff_dt_wat is None:
        return "Later"
    today_date = ref_wat.date()
    tomorrow_date = today_date + timedelta(days=1)
    tonight_end = datetime(tomorrow_date.year, tomorrow_date.month, tomorrow_date.day, 5, 59, 59, tzinfo=WAT_TZ)
    tomorrow_end = datetime(tomorrow_date.year, tomorrow_date.month, tomorrow_date.day, 23, 59, 59, tzinfo=WAT_TZ)
    if kickoff_dt_wat <= tonight_end:
        return "Tonight"
    if kickoff_dt_wat <= tomorrow_end:
        return "Tomorrow"
    return "Later"


def format_kickoff_wat(match) -> str:
    """Return kickoff time formatted in Nigeria time (WAT), e.g. '20:00 WAT'."""
    kickoff_utc = getattr(match, "kickoff_utc", None)
    if kickoff_utc is not None:
        dt = kickoff_utc.replace(tzinfo=timezone.utc).astimezone(WAT_TZ)
        return f"{dt.strftime('%H:%M')} WAT"
    mt = getattr(match, "match_time", None)
    if mt:
        return f"{mt} WAT"
    return "TBD (WAT)"


def compute_match_progress(match, state: str, sport: str = "Football", current_utc: Optional[datetime] = None):
    """Return (progress_pct 0..100, status_label) for Kickoff -> Full-time progress indicator."""
    if state == "finished":
        return 100.0, "FT"
    if state != "live":
        return 0.0, "Scheduled"

    st = (getattr(match, "fixture_status", None) or "").upper()
    if st == "HT":
        return 50.0, "HT"
    if st in ("Q1", "1Q"):
        return 22.0, "Q1"
    if st in ("Q2", "2Q"):
        return 48.0, "Q2"
    if st in ("Q3", "3Q"):
        return 72.0, "Q3"
    if st in ("Q4", "4Q"):
        return 90.0, "Q4"
    if st in ("OT", "AOT", "ET", "PEN", "P", "BT"):
        return 95.0, st

    ref_utc = current_utc or now_utc()
    kickoff_utc = getattr(match, "kickoff_utc", None)
    if kickoff_utc is not None:
        elapsed = max(1, int((ref_utc - kickoff_utc).total_seconds() // 60))
        if sport == "Football":
            if st == "1H":
                m = min(45, elapsed)
                return min(48.0, (m / 90.0) * 100.0), f"{m}'"
            if st == "2H":
                m = min(90, max(46, elapsed - 15))
                return min(96.0, (m / 90.0) * 100.0), f"{m}'"
            m = min(90, elapsed)
            return min(95.0, max(6.0, (m / 105.0) * 100.0)), f"{m}'"
        total_span = 150.0 if sport == "Basketball" else 195.0
        pct = min(95.0, max(8.0, (elapsed / total_span) * 100.0))
        return pct, f"Live · {elapsed}m"
    return 45.0, "Live"


def classify_match_state(match, current_utc: Optional[datetime] = None) -> str:
    """Return 'finished', 'live', or 'upcoming' (strictly before kickoff)."""
    if match.home_score is not None and match.away_score is not None:
        return "finished"

    st = (getattr(match, "fixture_status", None) or "").upper()
    if st in FINISHED_STATUSES:
        return "finished"
    if st in LIVE_STATUSES:
        return "live"

    ref_utc = current_utc or now_utc()
    kickoff_utc = getattr(match, "kickoff_utc", None)
    if kickoff_utc is not None:
        return "live" if ref_utc >= kickoff_utc else "upcoming"

    # Fallback when exact timestamp isn't known: if match_date is earlier than today WAT, it already started
    today_wat = ref_utc.replace(tzinfo=timezone.utc).astimezone(WAT_TZ).date()
    if getattr(match, "match_date", None) and match.match_date < today_wat:
        return "live"
    return "upcoming"


def format_plain_english_pick(bet_type: str, pick: str, home_team: str, away_team: str) -> str:
    """Convert raw pick codes ('1X', 'H', 'Yes') into clear everyday English."""
    if bet_type in ("match_winner", "game_winner"):
        if pick == "H":
            return f"{home_team} to win"
        if pick == "A":
            return f"{away_team} to win"
        if pick == "D":
            return "Match to end in a draw"
    elif bet_type == "double_chance":
        if pick == "1X":
            return f"{home_team} to win or draw"
        if pick == "X2":
            return f"{away_team} to win or draw"
        if pick == "12":
            return "Either team to win (no draw)"
    elif bet_type == "over_under_25":
        return f"{pick} goals"
    elif bet_type == "btts":
        return "Both teams to score" if pick == "Yes" else "Clean sheet (both won't score)"
    elif bet_type == "shots_on_target":
        return pick.replace("Home ", f"{home_team} ").replace("Away ", f"{away_team} ") + " shots on target"
    elif bet_type == "corners":
        return f"{pick} total corners"
    elif bet_type == "point_spread":
        return pick.replace("Home", home_team).replace("Away", away_team) + " (spread)"
    elif bet_type == "total_points":
        return f"{pick} total points"
    return pick


def format_bet_type_label(bet_type: str) -> str:
    labels = {
        "match_winner": "Match Winner (90 mins)",
        "double_chance": "Win or Draw (Double Chance)",
        "over_under_25": "Total Goals Over/Under 2.5",
        "btts": "Both Teams to Score",
        "shots_on_target": "Shots on Target",
        "corners": "Total Corners",
        "game_winner": "Game Winner",
        "point_spread": "Point Spread",
        "total_points": "Total Points",
    }
    return labels.get(bet_type, bet_type.replace("_", " ").title())


def format_confidence_label(prob: float) -> str:
    if prob >= 0.70:
        return f"High ({prob:.0%})"
    if prob >= 0.60:
        return f"Good ({prob:.0%})"
    if prob >= 0.52:
        return f"Fair ({prob:.0%})"
    return f"Low ({prob:.0%})"


def _load_saved_logs(session, log_cls, match_id: int) -> List[Dict]:
    rows = session.query(log_cls).filter(log_cls.match_id == match_id).order_by(log_cls.id.asc()).all()
    out = []
    for r in rows:
        out.append({
            "bet_type": r.bet_type,
            "bet_type_label": format_bet_type_label(r.bet_type),
            "raw_pick": r.pick,
            "confidence": r.model_prob if r.model_prob is not None else (r.confidence or 0.0),
            "odds": r.odds,
            "bookmaker_prob": r.bookmaker_prob,
            "value_edge": r.value_edge,
            "is_value": bool(r.is_value),
            "tested_accuracy": r.tested_accuracy,
            "sample_size": getattr(r, "sample_size", None),
            "status": r.status or "pending",
            "profit": r.profit,
            "prediction_date": str(r.prediction_date) if r.prediction_date else "",
        })
    return out


def _football_cards(
    db_path: str,
    target_date: date,
    league_filter: Optional[str],
    allow_log: bool,
    current_utc: datetime,
    paused_fb: set,
    window_hours: Optional[int] = None,
) -> Dict:
    session = get_session(db_path)
    ref_wat = current_utc.replace(tzinfo=timezone.utc).astimezone(WAT_TZ)
    if window_hours is not None:
        win_start_utc = current_utc - timedelta(hours=3)
        win_end_utc = current_utc + timedelta(hours=int(window_hours))
        win_start_d = (win_start_utc.replace(tzinfo=timezone.utc).astimezone(WAT_TZ)).date() - timedelta(days=1)
        win_end_d = (win_end_utc.replace(tzinfo=timezone.utc).astimezone(WAT_TZ)).date() + timedelta(days=1)
        q = session.query(Match).filter(Match.match_date >= win_start_d, Match.match_date <= win_end_d)
        if league_filter and league_filter != "All Leagues":
            q = q.filter(Match.league == league_filter)
        candidates = q.order_by(Match.kickoff_utc.asc(), Match.match_date.asc(), Match.match_time.asc(), Match.id.asc()).all()
        matches = []
        for m in candidates:
            k_wat = kickoff_wat_datetime(m)
            if k_wat is None:
                continue
            k_utc = k_wat.astimezone(timezone.utc).replace(tzinfo=None)
            if win_start_utc <= k_utc <= win_end_utc:
                matches.append(m)
        matches.sort(key=lambda m: (kickoff_wat_datetime(m) or datetime.max.replace(tzinfo=WAT_TZ), m.id))
        leagues_rows = session.query(Match.league).filter(Match.match_date >= win_start_d).distinct().all()
    else:
        q = session.query(Match).filter(Match.match_date == target_date)
        if league_filter and league_filter != "All Leagues":
            q = q.filter(Match.league == league_filter)
        matches = q.order_by(Match.kickoff_utc.asc(), Match.match_time.asc(), Match.id.asc()).all()
        leagues_rows = session.query(Match.league).filter(Match.match_date >= target_date - timedelta(days=1)).distinct().all()

    available_leagues = sorted({r[0] for r in leagues_rows if r[0]})

    next_dates = []
    if not matches:
        if window_hours is not None:
            win_end_utc = current_utc + timedelta(hours=int(window_hours))
            later_rows = (
                session.query(Match)
                .filter(Match.match_date >= ref_wat.date())
                .order_by(Match.match_date.asc(), Match.kickoff_utc.asc())
                .limit(250)
                .all()
            )
            seen_d = []
            for m in later_rows:
                kw = kickoff_wat_datetime(m)
                ku = kw.astimezone(timezone.utc).replace(tzinfo=None) if kw else None
                if ku is not None and ku > win_end_utc and m.match_date not in seen_d:
                    seen_d.append(m.match_date)
                    if len(seen_d) >= 5:
                        break
            next_dates = seen_d
        else:
            next_q = (
                session.query(Match.match_date)
                .filter(Match.match_date > target_date)
                .order_by(Match.match_date.asc())
                .distinct()
                .limit(5)
                .all()
            )
            next_dates = [r[0] for r in next_q if r[0] is not None]

    if not matches:
        session.close()
        return {"cards": [], "leagues": available_leagues, "next_dates": next_dates}

    dom_bt = load_backtest_results() or {}
    ucl_bt = load_ucl_backtest_results() or {}
    calc = TeamStatsCalculator(db_path)
    engine = BacktestEngine(db_path)

    cards = []
    for match in matches:
        state = classify_match_state(match, current_utc)
        prog_pct, prog_lbl = compute_match_progress(match, state, sport="Football", current_utc=current_utc)
        saved_logs = _load_saved_logs(session, PredictionLog, match.id)
        for item in saved_logs:
            item["plain_pick"] = format_plain_english_pick(
                item["bet_type"], item["raw_pick"], match.home_team, match.away_team
            )
            item["confidence_label"] = format_confidence_label(item["confidence"])

        is_ucl = (match.league == "Champions League")
        bt_data = ucl_bt if is_ucl else dom_bt
        acc_results = bt_data.get("results", {})
        cal = bt_data.get("calibration", {})
        qualified_types = {k for k, v in acc_results.items() if v.get("qualified", False)} - paused_fb

        card = {
            "sport": "Football",
            "match_id": match.id,
            "league": match.league,
            "stage": getattr(match, "stage", None),
            "leg": getattr(match, "leg", None),
            "date": str(match.match_date),
            "kickoff_wat": format_kickoff_wat(match),
            "time_bucket": classify_wat_time_bucket(kickoff_wat_datetime(match), ref_wat),
            "home_team": match.home_team,
            "away_team": match.away_team,
            "home_score": match.home_score,
            "away_score": match.away_score,
            "state": state,
            "progress_pct": round(prog_pct, 1),
            "progress_label": prog_lbl,
            "badge": "",
            "badge_tone": "neutral",
            "is_recommended": False,
            "has_value": False,
            "best_edge": -999.0,
            "best_confidence": 0.0,
            "best_pick": None,
            "predictions": [],
            "saved_picks": saved_logs,
            "home_form": None,
            "away_form": None,
            "not_enough_data_reason": None,
            "odds_freshness": format_odds_freshness(getattr(match, "odds_updated_at", None)),
        }

        if state in ("live", "finished"):
            card["badge"] = "Finished" if state == "finished" else "Live"
            card["badge_tone"] = "finished" if state == "finished" else "live"
            cards.append(card)
            continue

        # Upcoming: compute stats across ALL competitions strictly before match_date
        hs = session.query(TeamMatchStats).filter(
            TeamMatchStats.match_id == match.id, TeamMatchStats.team_name == match.home_team
        ).first()
        as_ = session.query(TeamMatchStats).filter(
            TeamMatchStats.match_id == match.id, TeamMatchStats.team_name == match.away_team
        ).first()
        if not hs or not as_:
            ch, ca = calc.compute_team_stats_for_match(match)
            hs = hs or ch
            as_ = as_ or ca

        if hs:
            card["home_form"] = (
                f"{hs.l5_wins}W-{hs.l5_draws}D-{hs.l5_losses}L | "
                f"Goals avg: {hs.l5_goals_for or 0:.1f} for / {hs.l5_goals_against or 0:.1f} against"
                + (f" | {hs.days_rest}d rest" if getattr(hs, "days_rest", None) is not None else "")
            )
        if as_:
            card["away_form"] = (
                f"{as_.l5_wins}W-{as_.l5_draws}D-{as_.l5_losses}L | "
                f"Goals avg: {as_.l5_goals_for or 0:.1f} for / {as_.l5_goals_against or 0:.1f} against"
                + (f" | {as_.days_rest}d rest" if getattr(as_, "days_rest", None) is not None else "")
            )

        if not hs or not as_ or hs.has_enough_data_l5 != 1 or as_.has_enough_data_l5 != 1:
            card["badge"] = "Not enough data"
            card["badge_tone"] = "warning"
            h_cnt = hs.prior_matches_count if hs else 0
            a_cnt = as_.prior_matches_count if as_ else 0
            card["not_enough_data_reason"] = (
                f"Need at least 5 prior completed matches for both clubs "
                f"({match.home_team}: {h_cnt}, {match.away_team}: {a_cnt})."
            )
            cards.append(card)
            continue

        try:
            ctx = engine.predictor.get_match_context(match, hs, as_)
            raw_preds = engine.predictor.make_all_predictions(hs, as_, match_context=ctx)
        except Exception:
            card["badge"] = "No prediction yet"
            card["badge_tone"] = "warning"
            card["not_enough_data_reason"] = "Prediction could not be computed for this match yet."
            cards.append(card)
            continue

        pred_items = []
        to_log = []
        for pred in raw_preds:
            if pred.get("no_prediction") or pred.get("confidence") is None:
                continue
            bt = pred["type"]
            acc_info = acc_results.get(bt, {})
            is_qual = (bt in qualified_types) and pred["confidence"] >= 0.55
            model_prob = get_calibrated_prob(bt, pred["confidence"], cal)
            odds, bm_prob = get_pick_odds_and_bookmaker_prob(match, bt, pred["pick"])
            edge = value_edge(model_prob, bm_prob) if bm_prob is not None else None
            val_flag = is_value_pick(model_prob, bm_prob, VALUE_THRESHOLD)

            item = {
                "bet_type": bt,
                "bet_type_label": format_bet_type_label(bt),
                "raw_pick": pred["pick"],
                "plain_pick": format_plain_english_pick(bt, pred["pick"], match.home_team, match.away_team),
                "confidence": pred["confidence"],
                "model_prob": round(model_prob, 4),
                "confidence_label": format_confidence_label(model_prob),
                "odds": round(odds, 2) if odds is not None else None,
                "bookmaker_prob": round(bm_prob, 4) if bm_prob is not None else None,
                "value_edge": round(edge, 4) if edge is not None else None,
                "is_value": val_flag,
                "qualified": is_qual,
                "tested_accuracy": acc_info.get("accuracy", 0.0),
                "sample_size": acc_info.get("total", 0),
                "reasons": pred["reasons"],
            }
            pred_items.append(item)

            if bt in ("match_winner", "double_chance", "over_under_25", "btts"):
                to_log.append({
                    "match_id": match.id,
                    "match": f"{match.home_team} vs {match.away_team}",
                    "date": str(match.match_date),
                    "type": bt,
                    "pick": pred["pick"],
                    "confidence": pred["confidence"],
                    "model_prob": item["model_prob"],
                    "bookmaker_prob": item["bookmaker_prob"],
                    "odds": item["odds"],
                    "value_edge": item["value_edge"],
                    "is_value": item["is_value"],
                    "tested_accuracy": item["tested_accuracy"],
                    "sample_size": item["sample_size"],
                    "reasons": pred["reasons"],
                })

        if allow_log:
            # Prefer logging qualified picks first (or core market picks so pre-kickoff forward log is always recorded)
            qual_to_log = [p for p in to_log if p["type"] in qualified_types and p["confidence"] >= 0.55]
            engine.save_predictions(qual_to_log or to_log[:1], prediction_date=date.today())

        # Sort match's predictions: reliable first, then value, then confidence
        pred_items.sort(
            key=lambda x: (
                1 if x["qualified"] else 0,
                1 if x["is_value"] else 0,
                x["value_edge"] if x["value_edge"] is not None else -999.0,
                x["model_prob"],
            ),
            reverse=True,
        )
        card["predictions"] = pred_items
        qual_items = [p for p in pred_items if p["qualified"]]
        if qual_items:
            best = qual_items[0]
            card["is_recommended"] = True
            card["best_pick"] = best
            card["has_value"] = best["is_value"]
            card["best_edge"] = best["value_edge"] if best["value_edge"] is not None else -999.0
            card["best_confidence"] = best["model_prob"]
            card["badge"] = "Reliable pick available"
            card["badge_tone"] = "reliable"
        else:
            card["best_pick"] = pred_items[0] if pred_items else None
            card["badge"] = "Not reliable yet"
            card["badge_tone"] = "neutral"

        cards.append(card)

    calc.close()
    engine.close()
    session.close()
    return {"cards": cards, "leagues": available_leagues, "next_dates": next_dates}


def _basketball_or_nfl_cards(
    db_path: str,
    sport: str,
    target_date: date,
    league_filter: Optional[str],
    allow_log: bool,
    current_utc: datetime,
    paused_set: set,
    window_hours: Optional[int] = None,
) -> Dict:
    is_bb = (sport == "Basketball")
    match_cls = BasketballMatch if is_bb else AmericanFootballMatch
    stats_cls = BasketballTeamGameStats if is_bb else AmericanFootballTeamGameStats
    log_cls = BasketballPredictionLog if is_bb else AmericanFootballPredictionLog

    session = get_session(db_path)
    ref_wat = current_utc.replace(tzinfo=timezone.utc).astimezone(WAT_TZ)
    if window_hours is not None:
        win_start_utc = current_utc - timedelta(hours=3)
        win_end_utc = current_utc + timedelta(hours=int(window_hours))
        win_start_d = (win_start_utc.replace(tzinfo=timezone.utc).astimezone(WAT_TZ)).date() - timedelta(days=1)
        win_end_d = (win_end_utc.replace(tzinfo=timezone.utc).astimezone(WAT_TZ)).date() + timedelta(days=1)
        q = session.query(match_cls).filter(match_cls.match_date >= win_start_d, match_cls.match_date <= win_end_d)
        if league_filter and league_filter != "All Leagues":
            q = q.filter(match_cls.league == league_filter)
        candidates = q.order_by(match_cls.kickoff_utc.asc(), match_cls.match_date.asc(), match_cls.match_time.asc(), match_cls.id.asc()).all()
        matches = []
        for m in candidates:
            k_wat = kickoff_wat_datetime(m)
            if k_wat is None:
                continue
            k_utc = k_wat.astimezone(timezone.utc).replace(tzinfo=None)
            if win_start_utc <= k_utc <= win_end_utc:
                matches.append(m)
        matches.sort(key=lambda m: (kickoff_wat_datetime(m) or datetime.max.replace(tzinfo=WAT_TZ), m.id))
    else:
        q = session.query(match_cls).filter(match_cls.match_date == target_date)
        if league_filter and league_filter != "All Leagues":
            q = q.filter(match_cls.league == league_filter)
        matches = q.order_by(match_cls.match_time.asc(), match_cls.id.asc()).all()

    available_leagues = sorted({r[0] for r in session.query(match_cls.league).distinct().all() if r[0]})
    next_dates = []
    if not matches:
        if window_hours is not None:
            win_end_utc = current_utc + timedelta(hours=int(window_hours))
            later_rows = (
                session.query(match_cls)
                .filter(match_cls.match_date >= ref_wat.date())
                .order_by(match_cls.match_date.asc(), match_cls.kickoff_utc.asc())
                .limit(250)
                .all()
            )
            seen_d = []
            for m in later_rows:
                kw = kickoff_wat_datetime(m)
                ku = kw.astimezone(timezone.utc).replace(tzinfo=None) if kw else None
                if ku is not None and ku > win_end_utc and m.match_date not in seen_d:
                    seen_d.append(m.match_date)
                    if len(seen_d) >= 5:
                        break
            next_dates = seen_d
        else:
            next_q = (
                session.query(match_cls.match_date)
                .filter(match_cls.match_date > target_date)
                .order_by(match_cls.match_date.asc())
                .distinct()
                .limit(5)
                .all()
            )
            next_dates = [r[0] for r in next_q if r[0] is not None]
        session.close()
        return {"cards": [], "leagues": available_leagues, "next_dates": next_dates, "qualified_types": []}

    bt_data = (load_basketball_backtest_results() if is_bb else load_nfl_backtest_results()) or {}
    acc_results = bt_data.get("results", {})
    qualified_types = {k for k, v in acc_results.items() if v.get("qualified", False)} - paused_set

    calc = BasketballStatsCalculator(db_path) if is_bb else AmericanFootballStatsCalculator(db_path)
    engine = BasketballBacktestEngine(db_path) if is_bb else AmericanFootballBacktestEngine(db_path)

    cards = []
    for match in matches:
        state = classify_match_state(match, current_utc)
        prog_pct, prog_lbl = compute_match_progress(match, state, sport=sport, current_utc=current_utc)
        saved_logs = _load_saved_logs(session, log_cls, match.id)
        for item in saved_logs:
            item["plain_pick"] = format_plain_english_pick(
                item["bet_type"], item["raw_pick"], match.home_team, match.away_team
            )
            item["confidence_label"] = format_confidence_label(item["confidence"])

        card = {
            "sport": sport,
            "match_id": match.id,
            "league": match.league,
            "stage": None,
            "leg": None,
            "date": str(match.match_date),
            "kickoff_wat": format_kickoff_wat(match),
            "time_bucket": classify_wat_time_bucket(kickoff_wat_datetime(match), ref_wat),
            "home_team": match.home_team,
            "away_team": match.away_team,
            "home_score": match.home_score,
            "away_score": match.away_score,
            "state": state,
            "progress_pct": round(prog_pct, 1),
            "progress_label": prog_lbl,
            "badge": "",
            "badge_tone": "neutral",
            "is_recommended": False,
            "has_value": False,
            "best_edge": -999.0,
            "best_confidence": 0.0,
            "best_pick": None,
            "predictions": [],
            "saved_picks": saved_logs,
            "home_form": None,
            "away_form": None,
            "not_enough_data_reason": None,
            "odds_freshness": format_odds_freshness(getattr(match, "odds_updated_at", None)),
        }

        if state in ("live", "finished"):
            card["badge"] = "Finished" if state == "finished" else "Live"
            card["badge_tone"] = "finished" if state == "finished" else "live"
            cards.append(card)
            continue

        hs = session.query(stats_cls).filter(stats_cls.match_id == match.id, stats_cls.team_name == match.home_team).first()
        as_ = session.query(stats_cls).filter(stats_cls.match_id == match.id, stats_cls.team_name == match.away_team).first()
        if not hs or not as_:
            ch, ca = calc.compute_team_stats_for_match(match)
            hs = hs or ch
            as_ = as_ or ca

        enough = (
            hs is not None
            and as_ is not None
            and ((hs.has_enough_data_l5 == 1 and as_.has_enough_data_l5 == 1) if is_bb else (hs.has_enough_data_l3 == 1 and as_.has_enough_data_l3 == 1))
        )
        if not enough:
            card["badge"] = "Not enough data"
            card["badge_tone"] = "warning"
            card["not_enough_data_reason"] = "Too few prior completed games to make an honest prediction."
            cards.append(card)
            continue

        try:
            if is_bb:
                s_line = bt_data.get("spread_line", DEFAULT_SPREAD_LINE)
                t_line = bt_data.get("total_line", DEFAULT_TOTAL_LINE)
                raw_preds = engine.predictor.make_all_predictions(hs, as_, spread_line=s_line, total_line=t_line)
            else:
                s_line = match.spread_line if match.spread_line is not None else DEFAULT_NFL_SPREAD_LINE
                t_line = match.total_line if match.total_line is not None else DEFAULT_NFL_TOTAL_LINE
                raw_preds = engine.predictor.make_all_predictions(hs, as_, spread_line=s_line, total_line=t_line)
        except Exception:
            card["badge"] = "No prediction yet"
            card["badge_tone"] = "warning"
            card["not_enough_data_reason"] = "Prediction could not be computed for this game yet."
            cards.append(card)
            continue

        pred_items = []
        to_log = []
        for pred in raw_preds:
            if pred.get("no_prediction") or pred.get("confidence") is None:
                continue
            bt = pred["type"]
            acc_info = acc_results.get(bt, {})
            is_qual = (bt in qualified_types) and pred["confidence"] >= 0.55
            item = {
                "bet_type": bt,
                "bet_type_label": format_bet_type_label(bt),
                "raw_pick": pred["pick"],
                "plain_pick": format_plain_english_pick(bt, pred["pick"], match.home_team, match.away_team),
                "confidence": pred["confidence"],
                "model_prob": pred["confidence"],
                "confidence_label": format_confidence_label(pred["confidence"]),
                "odds": None,
                "bookmaker_prob": None,
                "value_edge": None,
                "is_value": False,
                "qualified": is_qual,
                "tested_accuracy": acc_info.get("accuracy", 0.0),
                "sample_size": acc_info.get("total", 0),
                "reasons": pred["reasons"],
            }
            pred_items.append(item)
            if is_qual:
                to_log.append({
                    "match_id": match.id,
                    "match": f"{match.home_team} vs {match.away_team}",
                    "date": str(match.match_date),
                    "type": bt,
                    "pick": pred["pick"],
                    "confidence": pred["confidence"],
                    "tested_accuracy": item["tested_accuracy"],
                    "sample_size": item["sample_size"],
                    "reasons": pred["reasons"],
                })

        if allow_log and to_log:
            engine.save_predictions(to_log, prediction_date=date.today())

        pred_items.sort(key=lambda x: (1 if x["qualified"] else 0, x["model_prob"]), reverse=True)
        card["predictions"] = pred_items
        qual_items = [p for p in pred_items if p["qualified"]]
        if qual_items:
            best = qual_items[0]
            card["is_recommended"] = True
            card["best_pick"] = best
            card["best_confidence"] = best["model_prob"]
            card["badge"] = "Reliable pick available"
            card["badge_tone"] = "reliable"
        else:
            card["best_pick"] = pred_items[0] if pred_items else None
            card["badge"] = "Not reliable yet"
            card["badge_tone"] = "neutral"

        cards.append(card)

    calc.close()
    engine.close()
    session.close()
    return {
        "cards": cards,
        "leagues": available_leagues,
        "next_dates": next_dates,
        "qualified_types": sorted(qualified_types),
    }


def _ice_hockey_cards(
    db_path: str,
    target_date: Optional[date],
    league_filter: Optional[str],
    allow_log: bool,
    current_utc: datetime,
    paused_set: set,
    window_hours: Optional[int] = None,
) -> Dict:
    from src.db.models import IceHockeyMatch, init_db
    from src.sports.ice_hockey.picks.top_picks import load_ice_hockey_backtest_results, predict_ice_hockey_match

    init_db(db_path)
    session = get_session(db_path)
    try:
        bt_data = load_ice_hockey_backtest_results() or {}
        bt_types = bt_data.get("bet_types", {})
        qualified_types = {
            k for k, v in bt_types.items() if v.get("qualified", False) and k not in paused_set
        }
        q = session.query(IceHockeyMatch)
        if league_filter and league_filter != "All Leagues":
            q = q.filter(IceHockeyMatch.league == league_filter)
        if target_date is not None:
            q = q.filter(IceHockeyMatch.match_date >= target_date, IceHockeyMatch.match_date <= target_date + timedelta(days=2))
        rows = q.order_by(IceHockeyMatch.match_date.asc(), IceHockeyMatch.id.asc()).all()

        cards = []
        available_leagues = sorted({r.league for r in rows if r.league})
        for m in rows:
            pred = predict_ice_hockey_match(m.home_team, m.away_team, match_date=m.match_date, db_path=db_path)
            picks = pred.get("picks") or {}
            best_conf = max((p.get("confidence", 0.0) for p in picks.values()), default=0.0)
            is_rec = any(p.get("qualified") for p in picks.values()) and pred.get("sufficient_data")
            cards.append({
                "match_id": m.id,
                "sport": "Ice Hockey",
                "league": m.league,
                "match_date": m.match_date,
                "kickoff_wat": m.match_time or "TBD",
                "home_team": m.home_team,
                "away_team": m.away_team,
                "status": m.fixture_status or "NS",
                "home_score": m.home_score,
                "away_score": m.away_score,
                "is_recommended": bool(is_rec),
                "has_value": False,
                "best_edge": 0.0,
                "best_confidence": best_conf,
                "picks": picks,
                "sufficient_data": bool(pred.get("sufficient_data")),
            })
        return {
            "cards": cards,
            "leagues": available_leagues,
            "next_dates": sorted({c["match_date"] for c in cards}) if cards else [],
            "qualified_types": sorted(qualified_types),
        }
    finally:
        session.close()


def build_today_matches_view(
    db_path: str,
    sport: str = "Football",
    target_date: Optional[date] = None,
    league_filter: Optional[str] = None,
    allow_log: bool = False,
    current_utc: Optional[datetime] = None,
    overrides_path: str = DEFAULT_OVERRIDES_PATH,
    window_hours: Optional[int] = None,
) -> Dict:
    """Build Recommended and Other match cards for the selected sport and day or WAT window."""
    ref_utc = current_utc or now_utc()
    if window_hours is None and target_date is None:
        window_hours = 36
    if target_date is None:
        target_date = ref_utc.replace(tzinfo=timezone.utc).astimezone(WAT_TZ).date()

    paused_all = build_weekly_report(db_path=db_path, overrides_path=overrides_path)["paused_bet_types"]
    sport_key = sport.lower().replace(" ", "_")
    paused_set = {bt for sp, bt in paused_all if sp == sport_key}

    if sport == "Football":
        raw = _football_cards(
            db_path, target_date, league_filter, allow_log, ref_utc, paused_set, window_hours=window_hours
        )
    elif sport == "Ice Hockey":
        raw = _ice_hockey_cards(
            db_path, target_date, league_filter, allow_log, ref_utc, paused_set, window_hours=window_hours
        )
    else:
        raw = _basketball_or_nfl_cards(
            db_path, sport, target_date, league_filter, allow_log, ref_utc, paused_set, window_hours=window_hours
        )

    recommended = [c for c in raw["cards"] if c["is_recommended"]]
    recommended.sort(
        key=lambda c: (1 if c["has_value"] else 0, c["best_edge"], c["best_confidence"]),
        reverse=True,
    )
    other = [c for c in raw["cards"] if not c["is_recommended"]]

    recommended_empty_reason = None
    if not recommended and other:
        qual_types = raw.get("qualified_types")
        if qual_types is None:
            # Check football backtest results for plain-English context
            fb_res = (load_backtest_results() or {}).get("results", {})
            qual_types = [k for k, v in fb_res.items() if v.get("qualified") and k not in paused_set]
        if not qual_types:
            recommended_empty_reason = (
                f"No {sport.lower()} bet type has reached 60% tested accuracy yet. "
                "Here are today's games anyway — labelled 'Not reliable yet'."
            )
        else:
            recommended_empty_reason = (
                f"None of these {len(other)} {sport.lower()} game(s) currently have a qualified pick "
                "meeting the minimum 55% model confidence (or enough prior games). Showing them below anyway."
            )

    return {
        "sport": sport,
        "target_date": target_date,
        "window_hours": window_hours,
        "leagues": raw["leagues"],
        "recommended": recommended,
        "other": other,
        "all_cards": recommended + other,
        "next_dates": raw["next_dates"],
        "recommended_empty_reason": recommended_empty_reason,
    }


def get_picks_page_status(
    db_path: str,
    sport: str = "Football",
    days_ahead: int = 7,
    overrides_path: str = DEFAULT_OVERRIDES_PATH,
) -> Dict:
    """Return plain-English diagnostic counts for why Picks / Top Picks may be empty."""
    today_wat = now_wat().date()
    end_date = today_wat + timedelta(days=days_ahead)
    sport_key = sport.lower().replace(" ", "_")

    paused_all = build_weekly_report(db_path=db_path, overrides_path=overrides_path)["paused_bet_types"]
    paused_set = {bt for sp, bt in paused_all if sp == sport_key}

    if sport == "Football":
        bt_data = load_backtest_results() or {}
        m_cls, s_cls, enough_col = Match, TeamMatchStats, "has_enough_data_l5"
    elif sport == "Basketball":
        bt_data = load_basketball_backtest_results() or {}
        m_cls, s_cls, enough_col = BasketballMatch, BasketballTeamGameStats, "has_enough_data_l5"
    elif sport == "Ice Hockey":
        from src.db.models import IceHockeyMatch, IceHockeyTeamGameStats
        from src.sports.ice_hockey.picks.top_picks import load_ice_hockey_backtest_results
        raw_bt = load_ice_hockey_backtest_results() or {}
        bt_data = {"results": raw_bt.get("bet_types", {})}
        m_cls, s_cls, enough_col = IceHockeyMatch, IceHockeyTeamGameStats, "sufficient_data"
    else:
        bt_data = load_nfl_backtest_results() or {}
        m_cls, s_cls, enough_col = AmericanFootballMatch, AmericanFootballTeamGameStats, "has_enough_data_l3"

    results = bt_data.get("results", {})
    raw_qualified = [k for k, v in results.items() if v.get("qualified", False)]
    active_qualified = [k for k in raw_qualified if k not in paused_set]
    qualified_labels = [format_bet_type_label(k) for k in active_qualified]

    session = get_session(db_path)
    max_saved_date = None
    try:
        max_saved_date = session.query(m_cls.match_date).order_by(m_cls.match_date.desc()).limit(1).scalar()
        upcoming_rows = (
            session.query(m_cls)
            .filter(
                m_cls.home_score.is_(None),
                m_cls.match_date >= today_wat,
                m_cls.match_date <= end_date,
            )
            .all()
        )
        upcoming_count = len(upcoming_rows)
        with_data = 0
        for m in upcoming_rows:
            hs = session.query(s_cls).filter(s_cls.match_id == m.id, s_cls.team_name == m.home_team).first()
            as_ = session.query(s_cls).filter(s_cls.match_id == m.id, s_cls.team_name == m.away_team).first()
            if hs and as_ and getattr(hs, enough_col, 0) == 1 and getattr(as_, enough_col, 0) == 1:
                with_data += 1
    finally:
        session.close()

    last_updated = None
    limit_reached = False
    try:
        from src.core.daily_log import load_last_run_status
        lrs = load_last_run_status() or {}
        last_updated = lrs.get("timestamp")
        if sport == "Football":
            limit_reached = bool(lrs.get("limit_reached"))
    except Exception:
        pass

    try:
        from src.core.api_usage import ApiUsageTracker
        if sport == "Football":
            limit_reached = limit_reached or not ApiUsageTracker("data/api_usage.json", 90).can_make_request(1)
        elif sport == "Basketball":
            limit_reached = not ApiUsageTracker("data/basketball_api_usage.json", 90).can_make_request(1)
    except Exception:
        pass

    since_note = f"No fixtures downloaded since {max_saved_date}" if max_saved_date else "No fixtures downloaded yet"

    if upcoming_count == 0:
        if limit_reached and sport in ("Football", "Basketball"):
            reason = f"API daily limit reached for {sport}; resets at 01:00 WAT."
        elif sport == "American Football":
            reason = (
                f"No upcoming {sport} fixtures are saved for the next {days_ahead} days "
                "(API-Sports free plans restrict NFL access to historical 2022–2024 seasons)."
            )
        elif sport == "Basketball":
            reason = (
                f"{since_note}. No upcoming {sport} games are saved for the next {days_ahead} days. "
                "Run the daily refresh on your laptop (free API-Basketball plans cover yesterday, today, and tomorrow)."
            )
        elif sport == "Ice Hockey":
            reason = (
                f"No upcoming {sport} (NHL) games are saved for the next {days_ahead} days yet. "
                "Import NHL history or run the Hockey API sync to populate upcoming games."
            )
        else:
            reason = (
                f"{since_note}. No upcoming {sport} matches are saved for the next {days_ahead} days. "
                "Run the daily refresh on your laptop (free API-Football plans return today's date window only)."
            )
    elif with_data == 0:
        reason = (
            f"{upcoming_count} upcoming match(es) are saved, but 0 have enough prior completed matches "
            "for both teams yet."
        )
    elif not active_qualified:
        if raw_qualified and paused_set:
            reason = "Qualified bet types are currently paused because live forward accuracy dropped below backtest."
        else:
            reason = "No bet type has reached 60%+ tested accuracy (with 50+ test games and +3pp over baseline) yet."
    else:
        reason = (
            f"{upcoming_count} upcoming match(es) saved ({with_data} with enough team data) and "
            f"{', '.join(qualified_labels)} qualified, though none met the minimum 55% model confidence yet."
        )

    return {
        "sport": sport,
        "upcoming_count": upcoming_count,
        "with_data_count": with_data,
        "qualified_types": active_qualified,
        "qualified_labels": qualified_labels,
        "reason": reason,
        "last_updated": last_updated,
        "max_saved_date": str(max_saved_date) if max_saved_date else None,
        "limit_reached": limit_reached,
    }

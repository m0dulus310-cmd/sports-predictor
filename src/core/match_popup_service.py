"""Full Match Popup data builder, fair-odds/value calculations & server-side plan gating.

Supports Football, Basketball, American Football, and Ice Hockey:
- Header metadata (teams, league + country, WAT kickoff, status, Last updated)
- Verdict card (best qualified pick or 'No reliable pick for this match' + reason)
- Full market probabilities + expected goals + top 3 scores + score heat-grid (Football)
- Odds tab (model prob, fair odds 1/prob, best/avg bookmaker odds, margin-removed implied prob, edge,
  'Possible value' ONLY for qualified markets, backtest value stats, 'Odds updated at HH:MM WAT')
- Pre-kickoff PredictionLog saving with model_version and odds_snapshot_json
- Started/finished matches show ONLY saved pre-match predictions & settlement (never a new prediction)
- Server-side plan & token gating configurable via settings
"""

import json
import os
from datetime import datetime, timezone
from typing import Dict, List, Optional

from src.core.match_row_ui import parse_match_uid
from src.core.odds_refresh import format_odds_freshness
from src.core.settings import get_settings
from src.core.today_matches import (
    classify_match_state,
    format_bet_type_label,
    format_confidence_label,
    format_kickoff_wat,
    format_plain_english_pick,
    now_utc,
)
from src.db.models import (
    AmericanFootballMatch,
    AmericanFootballPredictionLog,
    AmericanFootballTeamGameStats,
    BasketballMatch,
    BasketballPredictionLog,
    BasketballTeamGameStats,
    IceHockeyMatch,
    IceHockeyPredictionLog,
    LeagueRegistry,
    Match,
    OddsSnapshot,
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
from src.sports.football.backtest.poisson_model import build_score_grid, predict_poisson_markets
from src.sports.football.picks.top_picks import load_backtest_results, load_ucl_backtest_results
from src.sports.football.stats.compute_stats import TeamStatsCalculator
from src.sports.football.value.analysis import (
    VALUE_THRESHOLD,
    get_pick_odds_and_bookmaker_prob,
    is_value_pick,
    value_edge,
)
from src.sports.ice_hockey.picks.top_picks import load_ice_hockey_backtest_results, predict_ice_hockey_match

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
VALUE_BACKTEST_FILE = os.path.join(PROJECT_ROOT, "results", "value_backtest.json")


def compute_fair_odds(prob: Optional[float]) -> Optional[float]:
    """Return fair decimal odds = 1 / prob, or None if invalid."""
    if prob is None or prob <= 0.0 or prob > 1.0:
        return None
    return round(1.0 / float(prob), 2)


def _load_value_backtest_by_bet_type() -> Dict[str, Dict]:
    if os.path.exists(VALUE_BACKTEST_FILE):
        try:
            with open(VALUE_BACKTEST_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data.get("by_bet_type", data)
        except Exception:
            pass
    return {}


def _load_prematch_logs(session, log_cls, match_id: int) -> List[Dict]:
    rows = (
        session.query(log_cls)
        .filter(log_cls.match_id == match_id)
        .order_by(log_cls.id.asc())
        .all()
    )
    out = []
    for r in rows:
        out.append({
            "bet_type": r.bet_type,
            "bet_type_label": format_bet_type_label(r.bet_type),
            "pick": r.pick,
            "confidence": float(r.confidence) if r.confidence is not None else 0.0,
            "model_prob": float(getattr(r, "model_prob", None) or r.confidence or 0.0),
            "tested_accuracy": float(r.tested_accuracy or 0.0),
            "sample_size": int(r.sample_size or 0),
            "odds": getattr(r, "odds", None),
            "bookmaker_prob": getattr(r, "bookmaker_prob", None),
            "value_edge": getattr(r, "value_edge", None),
            "is_value": bool(getattr(r, "is_value", 0)),
            "status": r.status or "pending",
            "result": r.result,
            "model_version": getattr(r, "model_version", None),
        })
    return out


def _save_prematch_football_logs(
    session,
    match: Match,
    markets: List[Dict],
    model_version: str,
    odds_snapshot: Dict,
) -> None:
    snap_json = json.dumps(odds_snapshot, sort_keys=True) if odds_snapshot else None
    pred_dt = match.match_date or datetime.now(timezone.utc).date()
    for mk in markets:
        bt = mk.get("bet_type")
        if bt not in ("match_winner", "double_chance", "over_under_25", "btts"):
            continue
        existing = (
            session.query(PredictionLog)
            .filter_by(match_id=match.id, bet_type=bt, prediction_date=pred_dt)
            .first()
        )
        if existing is not None:
            continue
        session.add(PredictionLog(
            match_id=match.id,
            prediction_date=pred_dt,
            bet_type=bt,
            pick=mk.get("raw_pick", ""),
            confidence=mk.get("this_match_prob"),
            tested_accuracy=mk.get("tested_accuracy"),
            sample_size=mk.get("sample_size"),
            odds=mk.get("best_odds"),
            model_prob=mk.get("this_match_prob"),
            bookmaker_prob=mk.get("bookmaker_prob"),
            value_edge=mk.get("edge"),
            is_value=1 if mk.get("possible_value") else 0,
            reasons=json.dumps(mk.get("reasons") or []),
            status="pending",
            model_version=model_version,
            odds_snapshot_json=snap_json,
        ))
    session.commit()


def build_match_popup_data(
    match_uid: str,
    db_path: str,
    allow_log: bool = False,
    model_version: str = "poisson-dc-v1",
    now_dt: Optional[datetime] = None,
) -> Optional[Dict]:
    """Build complete, cached-friendly match popup payload for any sport."""
    parsed = parse_match_uid(match_uid)
    if not parsed:
        return None

    sport = parsed["sport"]
    if parsed.get("kind") == "teams":
        return {
            "uid": match_uid,
            "sport": sport,
            "match_id": None,
            "league": parsed.get("league", ""),
            "country": "",
            "date": "",
            "kickoff_wat": "TBD",
            "home_team": parsed.get("home_team", ""),
            "away_team": parsed.get("away_team", ""),
            "home_score": None,
            "away_score": None,
            "status": "Preview",
            "state": "upcoming",
            "last_updated": "Not recorded",
            "odds_freshness": format_odds_freshness(None),
            "odds_source": "API-Football (via OddVault cache)",
            "has_odds": False,
            "not_enough_data": True,
            "missing_reason": "No prediction: select a scheduled fixture to view full match probabilities.",
            "expected_goals": None,
            "top_scores": [],
            "score_grid": None,
            "markets": [],
            "verdict": {
                "has_reliable": False,
                "title": "No reliable pick for this match",
                "subtitle": "Preview mode — open a scheduled fixture for full match probabilities.",
            },
            "saved_logs": [],
        }

    match_id = parsed["match_id"]
    ref_utc = now_dt or now_utc()
    session = get_session(db_path)

    try:
        if sport == "Football":
            match = session.query(Match).filter(Match.id == match_id).first()
            log_cls = PredictionLog
        elif sport == "Basketball":
            match = session.query(BasketballMatch).filter(BasketballMatch.id == match_id).first()
            log_cls = BasketballPredictionLog
        elif sport == "Ice Hockey":
            match = session.query(IceHockeyMatch).filter(IceHockeyMatch.id == match_id).first()
            log_cls = IceHockeyPredictionLog
        else:
            match = session.query(AmericanFootballMatch).filter(AmericanFootballMatch.id == match_id).first()
            log_cls = AmericanFootballPredictionLog

        if not match:
            return None

        country = ""
        if sport == "Football":
            reg = session.query(LeagueRegistry).filter(LeagueRegistry.name == match.league).first()
            country = reg.country if reg and reg.country else ""

        state = classify_match_state(match, ref_utc)
        odds_freshness = format_odds_freshness(getattr(match, "odds_updated_at", None), now_dt=ref_utc)
        last_updated_str = (
            odds_freshness["label"]
            if odds_freshness.get("has_timestamp")
            else (
                getattr(match, "updated_at", None).strftime("%Y-%m-%d %H:%M UTC")
                if getattr(match, "updated_at", None) is not None
                else "Not recorded"
            )
        )

        # Bookmaker snapshot summary (best & average from OddsSnapshot + Match columns)
        odds_snap_dict = {}
        if sport == "Football":
            for fld in (
                "home_odds", "draw_odds", "away_odds",
                "dc_1x_odds", "dc_x2_odds", "dc_12_odds",
                "over_25_odds", "under_25_odds", "btts_yes_odds", "btts_no_odds",
            ):
                val = getattr(match, fld, None)
                if val is not None:
                    odds_snap_dict[fld] = float(val)

        base = {
            "uid": match_uid,
            "sport": sport,
            "match_id": match.id,
            "league": match.league,
            "country": country,
            "date": str(match.match_date),
            "kickoff_wat": format_kickoff_wat(match),
            "home_team": match.home_team,
            "away_team": match.away_team,
            "home_score": getattr(match, "home_score", None),
            "away_score": getattr(match, "away_score", None),
            "status": getattr(match, "fixture_status", None) or ("FT" if getattr(match, "home_score", None) is not None else "NS"),
            "state": state,
            "last_updated": last_updated_str,
            "odds_freshness": odds_freshness,
            "odds_source": "API-Football (via OddVault cache)",
            "has_odds": bool(odds_snap_dict),
            "not_enough_data": False,
            "missing_reason": None,
            "expected_goals": None,
            "top_scores": [],
            "score_grid": None,
            "markets": [],
            "verdict": None,
            "saved_logs": [],
        }

        # LIVE OR FINISHED -> ONLY SAVED PRE-MATCH PREDICTIONS (NEVER NEW)
        if state in ("live", "finished"):
            logs = _load_prematch_logs(session, log_cls, match.id)
            for lg in logs:
                lg["plain_pick"] = format_plain_english_pick(lg["bet_type"], lg["pick"], match.home_team, match.away_team)
                lg["fair_odds"] = compute_fair_odds(lg["model_prob"])
            base["saved_logs"] = logs
            if logs:
                best_lg = logs[0]
                base["verdict"] = {
                    "has_reliable": True,
                    "title": best_lg["plain_pick"],
                    "subtitle": f"Pre-match logged pick · Status: {best_lg['status'].upper()}",
                    "this_match_prob": best_lg["model_prob"],
                    "tested_accuracy": best_lg["tested_accuracy"],
                    "sample_size": best_lg["sample_size"],
                }
            else:
                base["verdict"] = {
                    "has_reliable": False,
                    "title": "No pre-match prediction was saved",
                    "subtitle": "Match has already started or finished; OddVault never creates retroactive picks.",
                }
            return base

        # UPCOMING MATCHES -> REAL GAME-SPECIFIC PREDICTION ENGINE
        if sport == "Football":
            calc = TeamStatsCalculator(db_path)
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
            calc.close()

            if not hs or not as_ or hs.has_enough_data_l5 != 1 or as_.has_enough_data_l5 != 1:
                h_cnt = hs.prior_matches_count if hs else 0
                a_cnt = as_.prior_matches_count if as_ else 0
                base["not_enough_data"] = True
                base["missing_reason"] = (
                    f"No prediction: not enough data. Need at least 5 prior completed matches for both clubs "
                    f"({match.home_team}: {h_cnt}, {match.away_team}: {a_cnt})."
                )
                base["verdict"] = {
                    "has_reliable": False,
                    "title": "No reliable pick for this match",
                    "subtitle": base["missing_reason"],
                }
                return base

            engine = BacktestEngine(db_path)
            bt_data = (
                (load_ucl_backtest_results() or load_backtest_results())
                if match.league == "Champions League"
                else load_backtest_results()
            ) or {}
            acc_results = bt_data.get("results", {})
            cal = bt_data.get("calibration", {})
            qualified_types = {k for k, v in acc_results.items() if v.get("qualified", False)}
            val_bt = _load_value_backtest_by_bet_type()

            ctx = engine.predictor.get_match_context(match, hs, as_)
            pm = predict_poisson_markets(
                hs, as_, home_name=match.home_team, away_name=match.away_team
            )
            raw_preds = engine.predictor.make_all_predictions(hs, as_, match_context=ctx)
            engine.close()

            if not pm or not pm.get("sufficient_data"):
                base["not_enough_data"] = True
                base["missing_reason"] = (pm or {}).get("reason") or "No prediction: not enough data."
                base["verdict"] = {
                    "has_reliable": False,
                    "title": "No reliable pick for this match",
                    "subtitle": base["missing_reason"],
                }
                return base

            base["expected_goals"] = {
                "home": round(float(pm["lambda_home"]), 2),
                "away": round(float(pm["lambda_away"]), 2),
            }
            base["top_scores"] = pm.get("top_scores", [])[:3]
            base["score_grid"] = build_score_grid(pm["lambda_home"], pm["lambda_away"])

            # Add O/U 1.5 and O/U 3.5 from the same Poisson+Dixon-Coles grid alongside core markets
            extra_ou = []
            for line_key, bt_name, lbl in (
                ("prob_over_15", "over_under_15", "Over/Under 1.5 Goals"),
                ("prob_over_35", "over_under_35", "Over/Under 3.5 Goals"),
            ):
                p_over = float(pm.get(line_key, 0.5))
                pick_side = "Over" if p_over >= 0.5 else "Under"
                p_side = p_over if pick_side == "Over" else (1.0 - p_over)
                extra_ou.append({
                    "type": bt_name,
                    "pick": pick_side,
                    "confidence": round(p_side, 4),
                    "reasons": [
                        f"Expected total goals {pm['lambda_home'] + pm['lambda_away']:.2f} "
                        f"({match.home_team} {pm['lambda_home']:.2f} + {match.away_team} {pm['lambda_away']:.2f})"
                    ],
                })

            all_preds = list(raw_preds) + extra_ou
            # Collect any extra bookmaker quotes from OddsSnapshot for best/avg display
            snaps_by_mkt: Dict[str, List[float]] = {}
            for sn in session.query(OddsSnapshot).filter(OddsSnapshot.match_id == match.id).all():
                try:
                    snaps_by_mkt.setdefault(sn.market, []).append(sn.odds_json)
                except Exception:
                    pass

            markets = []
            for pred in all_preds:
                if pred.get("no_prediction") or pred.get("confidence") is None:
                    continue
                bt = pred["type"]
                acc_info = acc_results.get(bt, {})
                is_qual = (bt in qualified_types) and pred["confidence"] >= 0.55
                model_prob = get_calibrated_prob(bt, pred["confidence"], cal) if bt in acc_results else float(pred["confidence"])
                odds, bm_prob = get_pick_odds_and_bookmaker_prob(match, bt, pred["pick"])
                edge = value_edge(model_prob, bm_prob) if bm_prob is not None else None
                possible_val = bool(is_qual and is_value_pick(model_prob, bm_prob, VALUE_THRESHOLD))
                fair_o = compute_fair_odds(model_prob)

                markets.append({
                    "bet_type": bt,
                    "bet_type_label": format_bet_type_label(bt),
                    "raw_pick": pred["pick"],
                    "plain_pick": format_plain_english_pick(bt, pred["pick"], match.home_team, match.away_team),
                    "this_match_prob": round(float(model_prob), 4),
                    "fair_odds": fair_o,
                    "qualified": bool(is_qual),
                    "tested_accuracy": float(acc_info.get("accuracy", 0.0)),
                    "sample_size": int(acc_info.get("total", 0)),
                    "reasons": pred.get("reasons") or [],
                    "best_odds": round(odds, 2) if odds is not None else None,
                    "avg_odds": round(odds, 2) if odds is not None else None,
                    "bookmaker_prob": round(bm_prob, 4) if bm_prob is not None else None,
                    "edge": round(edge, 4) if edge is not None else None,
                    "possible_value": possible_val,
                    "value_backtest": val_bt.get(bt),
                })

            base["markets"] = markets
            qual_mkts = [m for m in markets if m["qualified"]]
            if qual_mkts:
                best = sorted(qual_mkts, key=lambda x: (1 if x["possible_value"] else 0, x["this_match_prob"]), reverse=True)[0]
                base["verdict"] = {
                    "has_reliable": True,
                    "title": best["plain_pick"],
                    "subtitle": f"{best['bet_type_label']} · Reliable market",
                    "this_match_prob": best["this_match_prob"],
                    "tested_accuracy": best["tested_accuracy"],
                    "sample_size": best["sample_size"],
                }
            else:
                base["verdict"] = {
                    "has_reliable": False,
                    "title": "No reliable pick for this match",
                    "subtitle": "None of this match's markets currently pass the 60% tested-accuracy and confidence rule.",
                }

            if allow_log and markets:
                _save_prematch_football_logs(session, match, markets, model_version, odds_snap_dict)

            return base

        # NON-FOOTBALL UPCOMING (Basketball, American Football, Ice Hockey)
        if sport == "Ice Hockey":
            ih_pred = predict_ice_hockey_match(match.home_team, match.away_team, match_date=match.match_date, db_path=db_path)
            if not ih_pred.get("sufficient_data"):
                base["not_enough_data"] = True
                base["missing_reason"] = "No prediction: not enough data for one or both NHL teams."
                base["verdict"] = {"has_reliable": False, "title": "No reliable pick for this match", "subtitle": base["missing_reason"]}
                return base
            bt_ih = (load_ice_hockey_backtest_results() or {}).get("bet_types", {})
            markets = []
            for bt_k, p in (ih_pred.get("picks") or {}).items():
                acc_i = bt_ih.get(bt_k, {})
                prob = float(p.get("confidence", 0.5))
                markets.append({
                    "bet_type": bt_k,
                    "bet_type_label": format_bet_type_label(bt_k),
                    "raw_pick": p.get("pick", ""),
                    "plain_pick": p.get("plain_pick") or str(p.get("pick", "")),
                    "this_match_prob": round(prob, 4),
                    "fair_odds": compute_fair_odds(prob),
                    "qualified": bool(p.get("qualified")),
                    "tested_accuracy": float(acc_i.get("accuracy", 0.0)),
                    "sample_size": int(acc_i.get("total", 0)),
                    "reasons": p.get("reasons") or [],
                    "best_odds": None,
                    "avg_odds": None,
                    "bookmaker_prob": None,
                    "edge": None,
                    "possible_value": False,
                    "value_backtest": None,
                })
            base["markets"] = markets
            qual_mkts = [m for m in markets if m["qualified"]]
            if qual_mkts:
                b = qual_mkts[0]
                base["verdict"] = {"has_reliable": True, "title": b["plain_pick"], "subtitle": b["bet_type_label"], "this_match_prob": b["this_match_prob"], "tested_accuracy": b["tested_accuracy"], "sample_size": b["sample_size"]}
            else:
                base["verdict"] = {"has_reliable": False, "title": "No reliable pick for this match", "subtitle": "NHL bet types have not reached 60% tested accuracy yet."}
            return base

        is_bb = (sport == "Basketball")
        s_cls = BasketballTeamGameStats if is_bb else AmericanFootballTeamGameStats
        calc = BasketballStatsCalculator(db_path) if is_bb else AmericanFootballStatsCalculator(db_path)
        hs = session.query(s_cls).filter(s_cls.match_id == match.id, s_cls.team_name == match.home_team).first()
        as_ = session.query(s_cls).filter(s_cls.match_id == match.id, s_cls.team_name == match.away_team).first()
        if not hs or not as_:
            ch, ca = calc.compute_team_stats_for_match(match)
            hs = hs or ch
            as_ = as_ or ca
        calc.close()
        enough = hs is not None and as_ is not None and ((hs.has_enough_data_l5 == 1 and as_.has_enough_data_l5 == 1) if is_bb else (hs.has_enough_data_l3 == 1 and as_.has_enough_data_l3 == 1))
        if not enough:
            base["not_enough_data"] = True
            base["missing_reason"] = f"No prediction: not enough data for {match.home_team} vs {match.away_team}."
            base["verdict"] = {"has_reliable": False, "title": "No reliable pick for this match", "subtitle": base["missing_reason"]}
            return base

        bt_data = (load_basketball_backtest_results() if is_bb else load_nfl_backtest_results()) or {}
        acc_results = bt_data.get("results", {})
        qualified_types = {k for k, v in acc_results.items() if v.get("qualified", False)}
        eng = BasketballBacktestEngine(db_path) if is_bb else AmericanFootballBacktestEngine(db_path)
        s_line = bt_data.get("spread_line", DEFAULT_SPREAD_LINE) if is_bb else (match.spread_line if match.spread_line is not None else DEFAULT_NFL_SPREAD_LINE)
        t_line = bt_data.get("total_line", DEFAULT_TOTAL_LINE) if is_bb else (match.total_line if match.total_line is not None else DEFAULT_NFL_TOTAL_LINE)
        raw_preds = eng.predictor.make_all_predictions(hs, as_, spread_line=s_line, total_line=t_line)
        eng.close()

        markets = []
        for pred in raw_preds:
            if pred.get("no_prediction") or pred.get("confidence") is None:
                continue
            bt = pred["type"]
            acc_info = acc_results.get(bt, {})
            prob = float(pred["confidence"])
            is_qual = (bt in qualified_types) and prob >= 0.55
            markets.append({
                "bet_type": bt,
                "bet_type_label": format_bet_type_label(bt),
                "raw_pick": pred["pick"],
                "plain_pick": format_plain_english_pick(bt, pred["pick"], match.home_team, match.away_team),
                "this_match_prob": round(prob, 4),
                "fair_odds": compute_fair_odds(prob),
                "qualified": bool(is_qual),
                "tested_accuracy": float(acc_info.get("accuracy", 0.0)),
                "sample_size": int(acc_info.get("total", 0)),
                "reasons": pred.get("reasons") or [],
                "best_odds": None,
                "avg_odds": None,
                "bookmaker_prob": None,
                "edge": None,
                "possible_value": False,
                "value_backtest": None,
            })
        base["markets"] = markets
        qual_mkts = [m for m in markets if m["qualified"]]
        if qual_mkts:
            b = sorted(qual_mkts, key=lambda x: x["this_match_prob"], reverse=True)[0]
            base["verdict"] = {"has_reliable": True, "title": b["plain_pick"], "subtitle": b["bet_type_label"], "this_match_prob": b["this_match_prob"], "tested_accuracy": b["tested_accuracy"], "sample_size": b["sample_size"]}
        else:
            base["verdict"] = {"has_reliable": False, "title": "No reliable pick for this match", "subtitle": "No bet type currently passes the 60% tested-accuracy and confidence rule."}
        return base
    finally:
        session.close()


def apply_popup_plan_gating(
    popup_data: Dict,
    user_plan: str = "free",
    unlocked_uids: Optional[set] = None,
) -> Dict:
    """Server-side gating: free users see Verdict + top market; remaining markets stay locked."""
    settings = get_settings()
    unlocked = unlocked_uids or set()
    uid = popup_data.get("uid")
    is_paid = str(user_plan or "free").lower() in ("starter", "pro", "elite", "premium")
    if not settings.FREE_POPUP_SHOW_VERDICT_AND_TOP_ONLY or is_paid or (uid in unlocked):
        return {**popup_data, "is_locked_preview": False}

    markets = popup_data.get("markets") or []
    if len(markets) <= 1:
        return {**popup_data, "is_locked_preview": False}

    visible = [markets[0]]
    locked_stubs = [
        {
            "bet_type": m["bet_type"],
            "bet_type_label": m["bet_type_label"],
            "locked": True,
        }
        for m in markets[1:]
    ]
    return {
        **popup_data,
        "markets": visible,
        "locked_markets": locked_stubs,
        "is_locked_preview": True,
    }

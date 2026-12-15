"""API-Sports Hockey client (strictly capped at 90 requests/day).

Supports:
- Fetching NHL games by date or season
- Parsing period scores (P1, P2, P3, OT), regulation vs OT vs shootout (REG/OT/SO)
- Permanent API team IDs (home_team_api_id / away_team_api_id) with zero duplicates
- UTC -> Nigeria WAT (UTC+1) kickoff conversion
"""

from datetime import datetime, timedelta, timezone
import json
import os
from typing import Callable, Dict, List, Optional

import requests

from src.core.ice_hockey_leagues import ICE_HOCKEY_LEAGUES
from src.core.json_safe import to_json_safe
from src.core.settings import reload_settings
from src.core.usage_tracker import ApiUsageTracker
from src.db.models import IceHockeyMatch, get_session, init_db
from src.sports.ice_hockey.importers.team_names import normalize_nhl_team

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
HOCKEY_USAGE_FILE = os.path.join(PROJECT_ROOT, "data", "ice_hockey_api_usage.json")
HOCKEY_BACKFILL_STATE_FILE = os.path.join(PROJECT_ROOT, "data", "nhl_backfill_state.json")
API_HOCKEY_BASE = "https://v1.hockey.api-sports.io"


def _parse_period_goals(raw) -> Optional[int]:
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return int(raw)
    s = str(raw).strip()
    if not s or s.lower() == "none":
        return None
    try:
        return int(s)
    except ValueError:
        return None


def _split_period_pair(val) -> tuple:
    """Parse API-Hockey period string like '2-1' into (home, away)."""
    if not val or not isinstance(val, str) or "-" not in val:
        return (None, None)
    parts = val.split("-", 1)
    return (_parse_period_goals(parts[0]), _parse_period_goals(parts[1]))


def parse_hockey_game_record(g: Dict) -> Optional[Dict]:
    """Parse a single API-Sports Hockey /games item into normalized IceHockeyMatch fields."""
    gid = str(g.get("id") or "").strip()
    if not gid:
        return None
    teams = g.get("teams") or {}
    h_obj = teams.get("home") or {}
    a_obj = teams.get("away") or {}
    home = normalize_nhl_team(h_obj.get("name") or "")
    away = normalize_nhl_team(a_obj.get("name") or "")
    if not home or not away:
        return None

    raw_dt = g.get("date") or ""
    try:
        utc_dt = datetime.fromisoformat(raw_dt.replace("Z", "+00:00")).astimezone(timezone.utc).replace(tzinfo=None)
    except Exception:
        utc_dt = datetime.now(timezone.utc).replace(tzinfo=None)
    wat_dt = utc_dt + timedelta(hours=1)

    st_short = ((g.get("status") or {}).get("short") or "NS").upper()
    scores = g.get("scores") or {}
    hs = _parse_period_goals(scores.get("home"))
    as_ = _parse_period_goals(scores.get("away"))

    periods = g.get("periods") or {}
    hp1, ap1 = _split_period_pair(periods.get("first"))
    hp2, ap2 = _split_period_pair(periods.get("second"))
    hp3, ap3 = _split_period_pair(periods.get("third"))
    hot, aot = _split_period_pair(periods.get("overtime"))

    h_reg = (hp1 + hp2 + hp3) if None not in (hp1, hp2, hp3) else None
    a_reg = (ap1 + ap2 + ap3) if None not in (ap1, ap2, ap3) else None

    ended_in = None
    res = None
    if st_short in ("FT", "AOT", "AP") and hs is not None and as_ is not None:
        res = "H" if hs > as_ else "A"
        if st_short == "AP":
            ended_in = "SO"
        elif st_short == "AOT":
            ended_in = "OT"
        else:
            ended_in = "REG"
            if h_reg is None:
                h_reg, a_reg = hs, as_

    lg_obj = g.get("league") or {}
    return {
        "external_id": f"api_nhl_{gid}",
        "league": "NHL",
        "league_api_id": int(lg_obj.get("id") or 57),
        "season": str(lg_obj.get("season") or wat_dt.year),
        "match_date": wat_dt.date(),
        "match_time": wat_dt.strftime("%H:%M"),
        "kickoff_utc": utc_dt,
        "fixture_status": st_short,
        "home_team": home,
        "away_team": away,
        "home_team_api_id": int(h_obj["id"]) if h_obj.get("id") is not None else None,
        "away_team_api_id": int(a_obj["id"]) if a_obj.get("id") is not None else None,
        "home_score": hs,
        "away_score": as_,
        "home_reg_score": h_reg,
        "away_reg_score": a_reg,
        "ended_in": ended_in,
        "home_p1": hp1,
        "home_p2": hp2,
        "home_p3": hp3,
        "home_ot_goals": hot,
        "away_p1": ap1,
        "away_p2": ap2,
        "away_p3": ap3,
        "away_ot_goals": aot,
        "result": res,
    }


def upsert_hockey_games(raw_games: List[Dict], db_path: Optional[str] = None) -> Dict[str, int]:
    init_db(db_path)
    session = get_session(db_path)
    saved = 0
    updated = 0
    try:
        for g in raw_games or []:
            parsed = parse_hockey_game_record(g)
            if not parsed:
                continue
            existing = (
                session.query(IceHockeyMatch)
                .filter(IceHockeyMatch.external_id == parsed["external_id"])
                .first()
            )
            if existing:
                for k, v in parsed.items():
                    if k != "external_id" and v is not None:
                        setattr(existing, k, v)
                updated += 1
            else:
                session.add(IceHockeyMatch(**parsed))
                saved += 1
        session.commit()
        return {"saved": saved, "updated": updated}
    finally:
        session.close()


class ApiHockeyClient:
    def __init__(self, daily_limit: int = 90, usage_file: str = HOCKEY_USAGE_FILE):
        self.tracker = ApiUsageTracker(usage_file, daily_limit=daily_limit)
        self.settings = reload_settings()

    def _headers(self) -> Dict[str, str]:
        return {"x-apisports-key": self.settings.get_ice_hockey_api_key()}

    def fetch_games_by_date(
        self,
        date_str: str,
        league_name: str = "NHL",
        http_get: Optional[Callable] = None,
    ) -> List[Dict]:
        if not self.tracker.can_make_request(1):
            return []
        league_info = ICE_HOCKEY_LEAGUES.get(league_name)
        if not league_info:
            return []
        getter = http_get or requests.get
        resp = getter(
            f"{API_HOCKEY_BASE}/games",
            headers=self._headers(),
            params={"date": date_str, "league": league_info["api_id"]},
            timeout=20,
        )
        self.tracker.record_request(1)
        resp.raise_for_status()
        payload = resp.json()
        return payload.get("response") or []

    def fetch_games_by_season(
        self,
        season: int,
        league_name: str = "NHL",
        http_get: Optional[Callable] = None,
    ) -> List[Dict]:
        if not self.tracker.can_make_request(1):
            return []
        league_info = ICE_HOCKEY_LEAGUES.get(league_name)
        if not league_info:
            return []
        getter = http_get or requests.get
        resp = getter(
            f"{API_HOCKEY_BASE}/games",
            headers=self._headers(),
            params={"season": int(season), "league": league_info["api_id"]},
            timeout=30,
        )
        self.tracker.record_request(1)
        resp.raise_for_status()
        payload = resp.json()
        return payload.get("response") or []

    def sync_upcoming_dates(
        self,
        dates: List[str],
        db_path: Optional[str] = None,
        http_get: Optional[Callable] = None,
    ) -> Dict[str, int]:
        total_saved = 0
        total_updated = 0
        for d_str in dates:
            if not self.tracker.can_make_request(1):
                break
            games = self.fetch_games_by_date(d_str, "NHL", http_get=http_get)
            res = upsert_hockey_games(games, db_path=db_path)
            total_saved += res["saved"]
            total_updated += res["updated"]
        return {"saved": total_saved, "updated": total_updated}


def get_nhl_readiness(db_path: Optional[str] = None, min_finished_games: int = 50) -> Dict:
    """Return whether NHL has enough data to appear in the main sport selector."""
    init_db(db_path)
    session = get_session(db_path)
    try:
        total = session.query(IceHockeyMatch).count()
        finished = (
            session.query(IceHockeyMatch)
            .filter(IceHockeyMatch.home_score.isnot(None), IceHockeyMatch.away_score.isnot(None))
            .count()
        )
        return {
            "ready": finished >= min_finished_games,
            "total_games": total,
            "finished_games": finished,
            "min_required": min_finished_games,
            "progress_text": f"{total} of {min_finished_games}+ games saved" if total < min_finished_games else f"{total} games saved",
        }
    finally:
        session.close()

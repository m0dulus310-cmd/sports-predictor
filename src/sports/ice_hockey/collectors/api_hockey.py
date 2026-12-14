"""API-Sports Hockey client (strictly capped at 90 requests/day)."""

from datetime import datetime, timedelta, timezone
import os
from typing import Dict, List, Optional

import requests

from src.core.ice_hockey_leagues import ICE_HOCKEY_LEAGUES
from src.core.settings import reload_settings
from src.core.usage_tracker import ApiUsageTracker
from src.db.models import IceHockeyMatch, get_session, init_db
from src.sports.ice_hockey.importers.team_names import normalize_nhl_team

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
HOCKEY_USAGE_FILE = os.path.join(PROJECT_ROOT, "data", "ice_hockey_api_usage.json")
API_HOCKEY_BASE = "https://v1.hockey.api-sports.io"


class ApiHockeyClient:
    def __init__(self, daily_limit: int = 90):
        self.tracker = ApiUsageTracker(HOCKEY_USAGE_FILE, daily_limit=daily_limit)
        self.settings = reload_settings()

    def _headers(self) -> Dict[str, str]:
        return {"x-apisports-key": self.settings.get_ice_hockey_api_key()}

    def fetch_games_by_date(self, date_str: str, league_name: str = "NHL") -> List[Dict]:
        if not self.tracker.can_make_request(1):
            return []
        league_info = ICE_HOCKEY_LEAGUES.get(league_name)
        if not league_info:
            return []
        resp = requests.get(
            f"{API_HOCKEY_BASE}/games",
            headers=self._headers(),
            params={"date": date_str, "league": league_info["api_id"]},
            timeout=15,
        )
        self.tracker.record_request(1)
        resp.raise_for_status()
        payload = resp.json()
        return payload.get("response") or []

    def sync_upcoming_dates(self, dates: List[str], db_path: Optional[str] = None) -> Dict[str, int]:
        init_db(db_path)
        session = get_session(db_path)
        saved = 0
        updated = 0
        try:
            for d_str in dates:
                if not self.tracker.can_make_request(1):
                    break
                games = self.fetch_games_by_date(d_str, "NHL")
                for g in games:
                    gid = str(g.get("id") or "")
                    if not gid:
                        continue
                    ext_id = f"api_nhl_{gid}"
                    teams = g.get("teams") or {}
                    home = normalize_nhl_team((teams.get("home") or {}).get("name") or "")
                    away = normalize_nhl_team((teams.get("away") or {}).get("name") or "")
                    if not home or not away:
                        continue
                    raw_dt = g.get("date") or ""
                    try:
                        utc_dt = datetime.fromisoformat(raw_dt.replace("Z", "+00:00")).astimezone(timezone.utc).replace(tzinfo=None)
                    except Exception:
                        utc_dt = datetime.strptime(d_str, "%Y-%m-%d")
                    wat_dt = utc_dt + timedelta(hours=1)
                    st_short = ((g.get("status") or {}).get("short") or "NS").upper()
                    scores = g.get("scores") or {}
                    hs = scores.get("home")
                    as_ = scores.get("away")
                    res = None
                    if st_short in ("FT", "AOT", "AP") and hs is not None and as_ is not None:
                        res = "H" if int(hs) > int(as_) else "A"
                    season = str((g.get("league") or {}).get("season") or wat_dt.year)

                    existing = session.query(IceHockeyMatch).filter(IceHockeyMatch.external_id == ext_id).first()
                    if existing:
                        existing.fixture_status = st_short
                        existing.home_score = int(hs) if hs is not None else existing.home_score
                        existing.away_score = int(as_) if as_ is not None else existing.away_score
                        existing.result = res or existing.result
                        updated += 1
                    else:
                        session.add(
                            IceHockeyMatch(
                                external_id=ext_id,
                                league="NHL",
                                season=season,
                                match_date=wat_dt.date(),
                                match_time=wat_dt.strftime("%H:%M"),
                                kickoff_utc=utc_dt,
                                fixture_status=st_short,
                                home_team=home,
                                away_team=away,
                                home_score=int(hs) if hs is not None else None,
                                away_score=int(as_) if as_ is not None else None,
                                result=res,
                            )
                        )
                        saved += 1
            session.commit()
            return {"saved": saved, "updated": updated}
        finally:
            session.close()

"""API-Sports Basketball v1 collector (https://v1.basketball.api-sports.io)."""

import os
import sys
import time
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional
import requests
from loguru import logger

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))))
from src.core.settings import get_settings
from src.sports.basketball.importers.team_names import normalize_nba_team_name


class ApiBasketballCollector:
    """Collector for API-Sports Basketball v1 (free tier: 100 req/day, 10 req/min)."""

    BASE_URL = "https://v1.basketball.api-sports.io"

    def __init__(self, api_key: str = None):
        settings = get_settings()
        self.api_key = api_key or settings.get_basketball_api_key()
        self.session = requests.Session()
        self.session.headers.update({"x-apisports-key": self.api_key})
        self.request_count = 0
        self.rate_limit_wait = 6.5  # Free tier: 10 requests/minute
        self.last_error: Optional[str] = None

    def _get(self, endpoint: str, params: dict = None, respect_rate_limit: bool = True) -> Optional[Dict]:
        url = f"{self.BASE_URL}{endpoint}"
        self.last_error = None
        try:
            if respect_rate_limit and self.request_count > 0:
                time.sleep(self.rate_limit_wait)
            response = self.session.get(url, params=params, timeout=30)
            self.request_count += 1

            if response.status_code == 429:
                retry_after = int(response.headers.get("Retry-After", 60))
                logger.warning(f"Rate limited. Waiting {retry_after} seconds...")
                time.sleep(retry_after)
                return self._get(endpoint, params, respect_rate_limit=False)

            response.raise_for_status()
            data = response.json()

            if data.get("errors"):
                self.last_error = str(data["errors"])
                logger.error(f"API errors on {endpoint}: {data['errors']}")
                return None

            return data
        except requests.exceptions.RequestException as e:
            self.last_error = str(e)
            logger.error(f"Request failed for {endpoint}: {e}")
            return None

    def get_status(self) -> Optional[Dict]:
        """Check account subscription and daily request usage."""
        return self._get("/status", respect_rate_limit=False)

    def get_leagues(self, name: str = None) -> List[Dict]:
        """Get available basketball leagues."""
        params = {"name": name} if name else None
        data = self._get("/leagues", params=params)
        if not data or not data.get("response"):
            return []
        return data["response"]

    def get_seasons(self) -> List:
        """Get available seasons across API-Sports Basketball."""
        data = self._get("/seasons")
        if not data or not data.get("response"):
            return []
        return data["response"]

    def get_teams(self, league_id: int, season: str) -> List[Dict]:
        """Get teams for a league and season."""
        data = self._get("/teams", params={"league": league_id, "season": season})
        if not data or not data.get("response"):
            return []
        return data["response"]

    def get_games(self, league_id: int, season: str) -> List[Dict]:
        """Get all games (including quarter & final scores) for a league/season."""
        data = self._get("/games", params={"league": league_id, "season": season})
        if not data or not data.get("response"):
            return []
        return data["response"]

    def get_games_by_date(self, date_str: str) -> Optional[Dict]:
        """Get all basketball games across leagues for a specific YYYY-MM-DD date (1 request)."""
        return self._get("/games", params={"date": date_str})

    def get_game_team_stats(self, game_id: int) -> Optional[List[Dict]]:
        """Get team box-score statistics for a single game."""
        data = self._get("/games/statistics/teams", params={"id": game_id})
        if not data or not data.get("response"):
            return None
        return data["response"]


def _to_int(val) -> Optional[int]:
    if val is None or val == "":
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def _to_pct(val) -> Optional[float]:
    """Convert API percentage (e.g. 42 or 0.42) to decimal 0.0-1.0."""
    if val is None or val == "":
        return None
    try:
        num = float(str(val).replace("%", "").strip())
        return round(num / 100.0, 4) if num > 1.0 else round(num, 4)
    except (TypeError, ValueError):
        return None


def parse_basketball_game(game: Dict, team_stats: List[Dict] = None) -> Dict:
    """Parse API-Sports Basketball /games item (+ optional /games/statistics/teams) into BasketballMatch fields."""
    teams = game.get("teams", {})
    home = teams.get("home", {})
    away = teams.get("away", {})
    home_id = home.get("id")
    away_id = away.get("id")

    scores = game.get("scores", {})
    home_scores = scores.get("home", {}) or {}
    away_scores = scores.get("away", {}) or {}

    home_total = _to_int(home_scores.get("total"))
    away_total = _to_int(away_scores.get("total"))

    result = None
    if home_total is not None and away_total is not None:
        if home_total > away_total:
            result = "H"
        elif away_total > home_total:
            result = "A"

    match_date = None
    match_time = None
    kickoff_utc = None
    if game.get("date"):
        try:
            dt = datetime.fromisoformat(str(game["date"]).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            dt_utc = dt.astimezone(timezone.utc).replace(tzinfo=None)
            dt_wat = dt.astimezone(timezone(timedelta(hours=1)))
            match_date = dt_wat.date()
            match_time = dt_wat.strftime("%H:%M")
            kickoff_utc = dt_utc
        except ValueError:
            pass

    league_info = game.get("league", {}) or {}
    league_name = "NBA" if league_info.get("id") == 12 else (league_info.get("name") or "NBA")
    raw_season = str(league_info.get("season") or "")
    season = f"{raw_season[:4]}-{raw_season[7:]}" if ("-" in raw_season and len(raw_season) == 9) else raw_season
    fixture_status = (game.get("status") or {}).get("short")

    parsed = {
        "external_id": f"apibball_{game.get('id')}",
        "league": league_name,
        "season": season,
        "season_type": game.get("stage") or "Regular Season",
        "match_date": match_date,
        "match_time": match_time,
        "kickoff_utc": kickoff_utc,
        "fixture_status": fixture_status,
        "home_team": normalize_nba_team_name(home.get("name")),
        "away_team": normalize_nba_team_name(away.get("name")),
        "home_score": home_total,
        "away_score": away_total,
        "result": result,
        "home_q1": _to_int(home_scores.get("quarter_1")),
        "home_q2": _to_int(home_scores.get("quarter_2")),
        "home_q3": _to_int(home_scores.get("quarter_3")),
        "home_q4": _to_int(home_scores.get("quarter_4")),
        "home_ot": _to_int(home_scores.get("over_time")),
        "away_q1": _to_int(away_scores.get("quarter_1")),
        "away_q2": _to_int(away_scores.get("quarter_2")),
        "away_q3": _to_int(away_scores.get("quarter_3")),
        "away_q4": _to_int(away_scores.get("quarter_4")),
        "away_ot": _to_int(away_scores.get("over_time")),
    }

    for prefix, target_id in (("home", home_id), ("away", away_id)):
        stat_row = next(
            (s for s in (team_stats or []) if s.get("team", {}).get("id") == target_id),
            None,
        )
        if not stat_row:
            continue
        fg = stat_row.get("field_goals", {}) or {}
        tp = stat_row.get("threepoint_goals", {}) or {}
        ft = stat_row.get("freethrows_goals", {}) or {}
        reb = stat_row.get("rebounds", {}) or {}

        parsed[f"{prefix}_fgm"] = _to_int(fg.get("total"))
        parsed[f"{prefix}_fga"] = _to_int(fg.get("attempts"))
        parsed[f"{prefix}_fg_pct"] = _to_pct(fg.get("percentage"))
        parsed[f"{prefix}_3pm"] = _to_int(tp.get("total"))
        parsed[f"{prefix}_3pa"] = _to_int(tp.get("attempts"))
        parsed[f"{prefix}_3p_pct"] = _to_pct(tp.get("percentage"))
        parsed[f"{prefix}_ftm"] = _to_int(ft.get("total"))
        parsed[f"{prefix}_fta"] = _to_int(ft.get("attempts"))
        parsed[f"{prefix}_ft_pct"] = _to_pct(ft.get("percentage"))
        parsed[f"{prefix}_off_rebounds"] = _to_int(reb.get("offence"))
        parsed[f"{prefix}_def_rebounds"] = _to_int(reb.get("defense"))
        parsed[f"{prefix}_rebounds"] = _to_int(reb.get("total"))
        parsed[f"{prefix}_assists"] = _to_int(stat_row.get("assists"))
        parsed[f"{prefix}_turnovers"] = _to_int(stat_row.get("turnovers"))
        parsed[f"{prefix}_steals"] = _to_int(stat_row.get("steals"))
        parsed[f"{prefix}_blocks"] = _to_int(stat_row.get("blocks"))
        parsed[f"{prefix}_fouls"] = _to_int(stat_row.get("personal_fouls"))

    return parsed

"""API-Sports American Football v1 collector (https://v1.american-football.api-sports.io)."""

import os
import sys
import time
from datetime import datetime
from typing import Dict, List, Optional
import requests
from loguru import logger

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))))
from src.core.settings import get_settings
from src.sports.american_football.importers.team_names import normalize_nfl_team_name


class ApiAmericanFootballCollector:
    """Collector for API-Sports American Football v1 (free tier: 100 req/day, 10 req/min)."""

    BASE_URL = "https://v1.american-football.api-sports.io"

    def __init__(self, api_key: str = None):
        settings = get_settings()
        self.api_key = api_key or settings.get_american_football_api_key()
        self.session = requests.Session()
        self.session.headers.update({"x-apisports-key": self.api_key})
        self.request_count = 0
        self.rate_limit_wait = 6.5

    def _get(self, endpoint: str, params: dict = None, respect_rate_limit: bool = True) -> Optional[Dict]:
        url = f"{self.BASE_URL}{endpoint}"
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
                logger.error(f"API errors on {endpoint}: {data['errors']}")
                return None

            return data
        except requests.exceptions.RequestException as e:
            logger.error(f"Request failed for {endpoint}: {e}")
            return None

    def get_status(self) -> Optional[Dict]:
        return self._get("/status", respect_rate_limit=False)

    def get_leagues(self) -> List[Dict]:
        data = self._get("/leagues")
        return data.get("response", []) if data else []

    def get_seasons(self) -> List:
        data = self._get("/seasons")
        return data.get("response", []) if data else []

    def get_games(self, league_id: int, season: int) -> List[Dict]:
        data = self._get("/games", params={"league": league_id, "season": season})
        return data.get("response", []) if data else []

    def get_game_team_stats(self, game_id: int) -> Optional[List[Dict]]:
        data = self._get("/games/statistics/teams", params={"id": game_id})
        if not data or not data.get("response"):
            return None
        return data["response"]


def _to_int(val) -> Optional[int]:
    if val is None or val == "":
        return None
    try:
        return int(float(val))
    except (TypeError, ValueError):
        return None


def _parse_hyphen_count(val) -> Optional[int]:
    """Parse API strings like '6-45' or '2-10' -> leading count (e.g. 6 penalties or 2 sacks)."""
    if val is None or val == "":
        return None
    text = str(val).strip()
    if "-" in text:
        text = text.split("-")[0]
    return _to_int(text)


def _parse_hyphen_yards(val) -> Optional[int]:
    """Parse API strings like '6-45' -> trailing yards (e.g. 45 penalty yards)."""
    if val is None or val == "":
        return None
    text = str(val).strip()
    if "-" in text:
        parts = text.split("-")
        if len(parts) >= 2:
            return _to_int(parts[1])
    return None


def parse_nfl_game(game_item: Dict, team_stats: List[Dict] = None) -> Dict:
    """Parse API-Sports American Football /games item (+ optional team stats) into AmericanFootballMatch fields."""
    game_info = game_item.get("game", {}) or {}
    date_info = game_info.get("date", {}) or {}
    league_info = game_item.get("league", {}) or {}
    teams = game_item.get("teams", {}) or {}
    home = teams.get("home", {}) or {}
    away = teams.get("away", {}) or {}
    scores = game_item.get("scores", {}) or {}

    home_total = _to_int((scores.get("home") or {}).get("total"))
    away_total = _to_int((scores.get("away") or {}).get("total"))

    result = None
    if home_total is not None and away_total is not None:
        if home_total > away_total:
            result = "H"
        elif away_total > home_total:
            result = "A"
        else:
            result = "T"

    match_date = None
    if date_info.get("date"):
        try:
            match_date = datetime.strptime(date_info["date"][:10], "%Y-%m-%d").date()
        except ValueError:
            pass

    week_raw = str(game_info.get("week") or "")
    week_num = None
    for token in week_raw.replace("-", " ").split():
        if token.isdigit():
            week_num = int(token)
            break

    parsed = {
        "external_id": f"apinfl_{game_info.get('id')}",
        "league": league_info.get("name", "NFL"),
        "season": str(league_info.get("season", "")),
        "season_type": game_info.get("stage") or "REG",
        "week": week_num,
        "match_date": match_date,
        "match_time": date_info.get("time"),
        "home_team": normalize_nfl_team_name(home.get("name")),
        "away_team": normalize_nfl_team_name(away.get("name")),
        "home_score": home_total,
        "away_score": away_total,
        "result": result,
    }

    home_id = home.get("id")
    away_id = away.get("id")
    for prefix, target_id in (("home", home_id), ("away", away_id)):
        row = next((s for s in (team_stats or []) if s.get("team", {}).get("id") == target_id), None)
        if not row:
            continue
        st = row.get("statistics", {}) or {}
        yards = st.get("yards", {}) or {}
        passing = st.get("passing", {}) or {}
        rushings = st.get("rushings", {}) or {}
        turnovers = st.get("turnovers", {}) or {}
        sacks = st.get("sacks", {}) or {}
        penalties = st.get("penalties", {}) or {}
        first_downs = st.get("first_downs", {}) or {}

        parsed[f"{prefix}_total_yards"] = _to_int(yards.get("total"))
        parsed[f"{prefix}_passing_yards"] = _to_int(passing.get("total"))
        parsed[f"{prefix}_rushing_yards"] = _to_int(rushings.get("total"))
        parsed[f"{prefix}_turnovers"] = _to_int(turnovers.get("total"))
        parsed[f"{prefix}_sacks"] = _to_int(sacks.get("total"))
        parsed[f"{prefix}_sacks_allowed"] = _parse_hyphen_count(passing.get("sacks_yards_lost"))
        parsed[f"{prefix}_penalties"] = _parse_hyphen_count(penalties.get("total"))
        parsed[f"{prefix}_penalty_yards"] = _parse_hyphen_yards(penalties.get("total"))
        parsed[f"{prefix}_first_downs"] = _to_int(first_downs.get("total"))

    return parsed

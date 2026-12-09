import os
import time
import requests
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any
from loguru import logger

from core.settings import get_settings


class ApiFootballCollector:
    BASE_URL = "https://v3.football.api-sports.io"
    
    def __init__(self, api_key: str = None):
        settings = get_settings()
        self.api_key = api_key or settings.get_football_api_key()
        self.session = requests.Session()
        self.session.headers.update({"x-apisports-key": self.api_key})
        self.request_count = 0
        self.rate_limit_wait = 6.5  # seconds between requests (free tier: 10 req/min)
        
    def _get(self, endpoint: str, params: dict = None) -> Optional[Dict]:
        url = f"{self.BASE_URL}{endpoint}"
        try:
            time.sleep(self.rate_limit_wait)
            response = self.session.get(url, params=params, timeout=30)
            self.request_count += 1
            
            if response.status_code == 429:
                retry_after = int(response.headers.get("Retry-After", 60))
                logger.warning(f"Rate limited. Waiting {retry_after} seconds...")
                time.sleep(retry_after)
                return self._get(endpoint, params)
            
            response.raise_for_status()
            data = response.json()
            
            # Check API-SPORTS specific error format
            if data.get("errors"):
                logger.error(f"API errors: {data['errors']}")
                return None
            
            return data
        except requests.exceptions.RequestException as e:
            logger.error(f"Request failed for {endpoint}: {e}")
            return None
    
    def get_leagues(self) -> List[Dict]:
        """Get all leagues. Filter for Premier League."""
        data = self._get("/leagues")
        if not data or not data.get("response"):
            return []
        return data["response"]
    
    def get_seasons(self, league_id: int) -> List[Dict]:
        """Get available seasons for a league."""
        data = self._get("/leagues", params={"id": league_id})
        if not data or not data.get("response"):
            return []
        league_data = data["response"][0]
        seasons = league_data.get("seasons", [])
        return [{"year": s.get("year"), "id": s.get("year")} for s in seasons if s.get("year")]
    
    def get_fixtures(self, league_id: int, season: int) -> List[Dict]:
        """Get all fixtures for a league/season."""
        data = self._get("/fixtures", params={"league": league_id, "season": season})
        if not data or not data.get("response"):
            return []
        return data["response"]
    
    def get_fixture_statistics(self, fixture_id: int) -> Optional[Dict]:
        """Get match statistics for a fixture."""
        data = self._get("/fixtures/statistics", params={"fixture": fixture_id})
        if not data or not data.get("response"):
            return None
        return data
    
    def get_fixture_events(self, fixture_id: int) -> Optional[Dict]:
        """Get match events (goals, cards, etc.)."""
        data = self._get("/fixtures/events", params={"fixture": fixture_id})
        if not data or not data.get("response"):
            return None
        return data
    
    def find_premier_league(self) -> Optional[Dict]:
        """Find Premier League (England, ID 39)."""
        leagues = self.get_leagues()
        for league_wrapper in leagues:
            league = league_wrapper.get("league", {})
            country = league_wrapper.get("country", {})
            if league.get("id") == 39 and country.get("name") == "England":
                return league_wrapper
        return None
    
    def get_recent_seasons(self, league_id: int, count: int = 3) -> List[Dict]:
        """Get most recent seasons."""
        seasons = self.get_seasons(league_id)
        sorted_seasons = sorted(seasons, key=lambda s: s.get("year", 0), reverse=True)
        return sorted_seasons[:count]


def parse_fixture_data(fixture: Dict, stats: Dict = None) -> Dict:
    """Parse API-Football fixture and stats into our match format."""
    fixture_data = fixture.get("fixture", {})
    teams = fixture.get("teams", {})
    goals = fixture.get("goals", {})
    score = fixture.get("score", {})
    
    home = teams.get("home", {})
    away = teams.get("away", {})
    
    # Initialize stats
    home_shots = away_shots = home_sot = away_sot = None
    home_corners = away_corners = home_fouls = away_fouls = None
    home_yellow = away_yellow = home_red = away_red = None
    
    if stats and stats.get("response"):
        for team_stat in stats["response"]:
            team_id = team_stat.get("team", {}).get("id")
            statistics = team_stat.get("statistics", [])
            
            for stat in statistics:
                stat_type = stat.get("type")
                value = stat.get("value")
                
                if team_id == home.get("id"):
                    if stat_type == "Shots on Goal":
                        home_sot = int(value) if value else None
                    elif stat_type == "Total Shots":
                        home_shots = int(value) if value else None
                    elif stat_type == "Corner Kicks":
                        home_corners = int(value) if value else None
                    elif stat_type == "Fouls":
                        home_fouls = int(value) if value else None
                    elif stat_type == "Yellow Cards":
                        home_yellow = int(value) if value else None
                    elif stat_type == "Red Cards":
                        home_red = int(value) if value else None
                elif team_id == away.get("id"):
                    if stat_type == "Shots on Goal":
                        away_sot = int(value) if value else None
                    elif stat_type == "Total Shots":
                        away_shots = int(value) if value else None
                    elif stat_type == "Corner Kicks":
                        away_corners = int(value) if value else None
                    elif stat_type == "Fouls":
                        away_fouls = int(value) if value else None
                    elif stat_type == "Yellow Cards":
                        away_yellow = int(value) if value else None
                    elif stat_type == "Red Cards":
                        away_red = int(value) if value else None
    
    home_score = goals.get("home")
    away_score = goals.get("away")
    
    # Half-time scores
    ht_score = score.get("halftime", {})
    ht_home = ht_score.get("home")
    ht_away = ht_score.get("away")
    
    # Result
    result = None
    if home_score is not None and away_score is not None:
        if home_score > away_score:
            result = "H"
        elif home_score < away_score:
            result = "A"
        else:
            result = "D"
    
    # Date
    match_date = None
    if fixture_data.get("date"):
        try:
            match_date = datetime.fromisoformat(fixture_data["date"].replace("Z", "+00:00")).date()
        except:
            pass
    
    match_time = None
    if fixture_data.get("date"):
        try:
            dt = datetime.fromisoformat(fixture_data["date"].replace("Z", "+00:00"))
            match_time = dt.strftime("%H:%M")
        except:
            pass
    
    # League info
    league_info = fixture.get("league", {})
    league_name = league_info.get("name", "Premier League")
    season = str(league_info.get("season", ""))
    
    return {
        "external_id": str(fixture_data.get("id")),
        "league": league_name,
        "season": season,
        "match_date": match_date,
        "match_time": match_time,
        "home_team": home.get("name"),
        "away_team": away.get("name"),
        "home_score": home_score,
        "away_score": away_score,
        "ht_home_score": ht_home,
        "ht_away_score": ht_away,
        "home_shots": home_shots,
        "away_shots": away_shots,
        "home_shots_on_target": home_sot,
        "away_shots_on_target": away_sot,
        "home_corners": home_corners,
        "away_corners": away_corners,
        "home_fouls": home_fouls,
        "away_fouls": away_fouls,
        "home_yellow_cards": home_yellow,
        "away_yellow_cards": away_yellow,
        "home_red_cards": home_red,
        "away_red_cards": away_red,
        "home_odds": None,  # Would need separate odds endpoint
        "draw_odds": None,
        "away_odds": None,
        "result": result,
    }
import os
import time
import requests
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any
from loguru import logger
from dotenv import load_dotenv

load_dotenv()

class PitchAPICollector:
    BASE_URL = "https://api.pitchapi.dev/v1"
    
    def __init__(self, api_key: str = None):
        self.api_key = api_key or os.getenv("FOOTBALL_API_KEY")
        if not self.api_key or self.api_key == "your_pitchapi_key_here":
            raise ValueError("FOOTBALL_API_KEY not set in .env file")
        self.session = requests.Session()
        self.session.headers.update({"X-API-KEY": self.api_key})
        self.request_count = 0
        self.rate_limit_wait = 1.0  # seconds between requests
        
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
            return response.json()
        except requests.exceptions.RequestException as e:
            logger.error(f"Request failed for {endpoint}: {e}")
            return None
    
    def get_leagues(self) -> List[Dict]:
        return self._get("/leagues") or []
    
    def get_seasons(self, league_id: str) -> List[Dict]:
        return self._get(f"/leagues/{league_id}/seasons") or []
    
    def get_matches(self, league_id: str, season_id: str) -> List[Dict]:
        return self._get(f"/leagues/{league_id}/seasons/{season_id}/matches") or []
    
    def get_match_details(self, match_id: str) -> Optional[Dict]:
        return self._get(f"/matches/{match_id}")
    
    def get_match_stats(self, match_id: str) -> Optional[Dict]:
        return self._get(f"/matches/{match_id}/stats")
    
    def get_match_shots(self, match_id: str) -> Optional[Dict]:
        return self._get(f"/matches/{match_id}/shots")

    def find_premier_league(self) -> Optional[Dict]:
        leagues = self.get_leagues()
        for league in leagues:
            if "premier" in league.get("name", "").lower() and "england" in league.get("country", "").lower():
                return league
        return None

    def get_recent_seasons(self, league_id: str, count: int = 3) -> List[Dict]:
        seasons = self.get_seasons(league_id)
        sorted_seasons = sorted(seasons, key=lambda s: s.get("start_date", ""), reverse=True)
        return sorted_seasons[:count]


def parse_match_data(match: Dict, stats: Dict = None, shots: Dict = None) -> Dict:
    home = match.get("home_team", {})
    away = match.get("away_team", {})
    score = match.get("score", {})
    ht_score = match.get("ht_score", {})
    
    home_shots = away_shots = home_sot = away_sot = None
    home_corners = away_corners = home_fouls = away_fouls = None
    home_yellow = away_yellow = home_red = away_red = None
    
    if stats:
        for team_stat in stats.get("data", []):
            team_id = team_stat.get("team_id")
            if team_id == home.get("id"):
                home_shots = team_stat.get("shots", {}).get("total")
                home_sot = team_stat.get("shots", {}).get("ongoal")
                home_corners = team_stat.get("corners")
                home_fouls = team_stat.get("fouls")
                home_yellow = team_stat.get("yellow_cards")
                home_red = team_stat.get("red_cards")
            elif team_id == away.get("id"):
                away_shots = team_stat.get("shots", {}).get("total")
                away_sot = team_stat.get("shots", {}).get("ongoal")
                away_corners = team_stat.get("corners")
                away_fouls = team_stat.get("fouls")
                away_yellow = team_stat.get("yellow_cards")
                away_red = team_stat.get("red_cards")
    
    home_score = score.get("home")
    away_score = score.get("away")
    result = None
    if home_score is not None and away_score is not None:
        if home_score > away_score:
            result = "H"
        elif home_score < away_score:
            result = "A"
        else:
            result = "D"
    
    match_date = None
    if match.get("kickoff_utc"):
        match_date = datetime.fromtimestamp(match["kickoff_utc"]).date()
    elif match.get("date"):
        try:
            match_date = datetime.strptime(match["date"], "%Y-%m-%d").date()
        except:
            pass
    
    odds = match.get("odds", {})
    
    return {
        "external_id": match.get("id"),
        "league": match.get("league", {}).get("name", "Premier League"),
        "season": match.get("season", {}).get("name", ""),
        "match_date": match_date,
        "match_time": match.get("kickoff_local_time"),
        "home_team": home.get("name"),
        "away_team": away.get("name"),
        "home_score": home_score,
        "away_score": away_score,
        "ht_home_score": ht_score.get("home"),
        "ht_away_score": ht_score.get("away"),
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
        "home_odds": odds.get("home"),
        "draw_odds": odds.get("draw"),
        "away_odds": odds.get("away"),
        "result": result,
    }
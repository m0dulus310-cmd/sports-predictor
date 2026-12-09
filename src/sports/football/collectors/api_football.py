import os
import time
import requests
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any
from loguru import logger

from core.settings import get_settings
from src.core.daily_log import sanitize_secrets
from src.sports.football.value.analysis import compute_double_chance_odds


class ApiFootballCollector:
    BASE_URL = "https://v3.football.api-sports.io"
    
    def __init__(self, api_key: str = None):
        settings = get_settings()
        self.api_key = api_key or settings.get_football_api_key()
        self.session = requests.Session()
        self.session.headers.update({"x-apisports-key": self.api_key})
        self.request_count = 0
        self.last_error: Optional[str] = None
        self.rate_limit_wait = 6.5  # seconds between requests (free tier: 10 req/min)
        
    def _get(self, endpoint: str, params: dict = None) -> Optional[Dict]:
        url = f"{self.BASE_URL}{endpoint}"
        self.last_error = None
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
                err_msg = sanitize_secrets(f"API errors: {data['errors']}")
                self.last_error = err_msg
                logger.error(err_msg)
                return None
            
            return data
        except requests.exceptions.RequestException as e:
            err_msg = sanitize_secrets(f"Request failed for {endpoint}: {e}")
            self.last_error = err_msg
            logger.error(err_msg)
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
    
    def get_fixture_odds(self, fixture_id: int) -> Optional[List[Dict]]:
        """Get bookmaker odds for a single fixture."""
        data = self._get("/odds", params={"fixture": fixture_id})
        if not data or not data.get("response"):
            return None
        return data["response"]

    def get_odds_by_date(self, date_str: str, page: int = 1) -> Optional[Dict]:
        """Get bookmaker odds for all fixtures on a date (YYYY-MM-DD)."""
        return self._get("/odds", params={"date": date_str, "page": page})

    def get_odds_by_league(self, league_id: int, season: int, page: int = 1) -> Optional[Dict]:
        """Get bookmaker odds for a league and season."""
        return self._get("/odds", params={"league": league_id, "season": season, "page": page})


def _pick_preferred_bookmaker_bet(bookmakers: List[Dict], bet_ids: tuple, bet_names: tuple) -> Optional[Dict]:
    """Find the bet entry from preferred bookmakers (Bet365 > Pinnacle > first match)."""
    preferred_order = ("bet365", "pinnacle")
    matches = []
    for bm in bookmakers or []:
        bm_name = (bm.get("name") or "").lower()
        for bet in bm.get("bets", []):
            b_id = bet.get("id")
            b_name = (bet.get("name") or "").lower()
            if b_id in bet_ids or b_name in bet_names:
                rank = 2
                for idx, pref in enumerate(preferred_order):
                    if pref in bm_name:
                        rank = idx
                        break
                matches.append((rank, bet))
    if not matches:
        return None
    matches.sort(key=lambda x: x[0])
    return matches[0][1]


def _safe_odd(val) -> Optional[float]:
    try:
        num = float(val)
        return num if num > 1.0 else None
    except (TypeError, ValueError):
        return None


def parse_odds_response(odds_items: List[Dict]) -> Dict[str, Dict]:
    """Parse API-Football /odds response items into {fixture_id: odds_dict}.

    Supports all 4 bet types:
    - Match Winner (1X2)
    - Double Chance (1X, X2, 12)
    - Goals Over/Under 2.5
    - Both Teams Score (Yes/No)
    """
    parsed_by_fixture: Dict[str, Dict] = {}

    for item in odds_items or []:
        fixture_id = item.get("fixture", {}).get("id")
        if not fixture_id:
            continue

        bookmakers = item.get("bookmakers", [])
        odds_dict = {
            "home_odds": None,
            "draw_odds": None,
            "away_odds": None,
            "dc_1x_odds": None,
            "dc_x2_odds": None,
            "dc_12_odds": None,
            "over_25_odds": None,
            "under_25_odds": None,
            "btts_yes_odds": None,
            "btts_no_odds": None,
        }

        # 1. Match Winner (bet id 1)
        mw_bet = _pick_preferred_bookmaker_bet(bookmakers, (1,), ("match winner",))
        if mw_bet:
            for v in mw_bet.get("values", []):
                label = str(v.get("value", "")).strip().lower()
                odd = _safe_odd(v.get("odd"))
                if label == "home":
                    odds_dict["home_odds"] = odd
                elif label == "draw":
                    odds_dict["draw_odds"] = odd
                elif label == "away":
                    odds_dict["away_odds"] = odd

        # 2. Double Chance (bet id 12)
        dc_bet = _pick_preferred_bookmaker_bet(bookmakers, (12,), ("double chance",))
        if dc_bet:
            for v in dc_bet.get("values", []):
                label = str(v.get("value", "")).strip().lower()
                odd = _safe_odd(v.get("odd"))
                if label in ("home/draw", "1x"):
                    odds_dict["dc_1x_odds"] = odd
                elif label in ("draw/away", "x2"):
                    odds_dict["dc_x2_odds"] = odd
                elif label in ("home/away", "12"):
                    odds_dict["dc_12_odds"] = odd

        # Derive Double Chance from 1X2 if bookmaker didn't include DC directly
        if (
            odds_dict["dc_1x_odds"] is None
            and odds_dict["home_odds"]
            and odds_dict["draw_odds"]
            and odds_dict["away_odds"]
        ):
            dc_1x, dc_x2, dc_12 = compute_double_chance_odds(
                odds_dict["home_odds"], odds_dict["draw_odds"], odds_dict["away_odds"]
            )
            odds_dict["dc_1x_odds"] = dc_1x
            odds_dict["dc_x2_odds"] = dc_x2
            odds_dict["dc_12_odds"] = dc_12

        # 3. Over/Under 2.5 Goals (bet id 5)
        ou_bet = _pick_preferred_bookmaker_bet(bookmakers, (5,), ("goals over/under",))
        if ou_bet:
            for v in ou_bet.get("values", []):
                label = str(v.get("value", "")).strip().lower()
                odd = _safe_odd(v.get("odd"))
                if label == "over 2.5":
                    odds_dict["over_25_odds"] = odd
                elif label == "under 2.5":
                    odds_dict["under_25_odds"] = odd

        # 4. Both Teams Score (bet id 8)
        btts_bet = _pick_preferred_bookmaker_bet(bookmakers, (8,), ("both teams score",))
        if btts_bet:
            for v in btts_bet.get("values", []):
                label = str(v.get("value", "")).strip().lower()
                odd = _safe_odd(v.get("odd"))
                if label == "yes":
                    odds_dict["btts_yes_odds"] = odd
                elif label == "no":
                    odds_dict["btts_no_odds"] = odd

        parsed_by_fixture[str(fixture_id)] = odds_dict

    return parsed_by_fixture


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
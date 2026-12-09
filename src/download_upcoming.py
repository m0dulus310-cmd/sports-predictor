"""Download upcoming fixtures for all configured leagues from API-Football.

Usage:
    python src/download_upcoming.py                    # all leagues
    python src/download_upcoming.py --league "Premier League"  # single league
    python src/download_upcoming.py --days 14           # 14 days ahead
"""

import os
import sys
import json
from datetime import date, timedelta
from loguru import logger

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.settings import get_settings
from core.leagues import LEAGUES, get_league_by_name
from src.db.models import Match, get_session, init_db
from sports.football.collectors.api_football import ApiFootballCollector

logger.remove()
logger.add(sys.stderr, level="INFO", format="<green>{time:HH:mm:ss}</green> | <level>{level: <8}</level> | {message}")

USAGE_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'api_usage.json')
DAILY_LIMIT = 90


class ApiUsageTracker:
    def __init__(self, usage_file=USAGE_FILE, daily_limit=DAILY_LIMIT):
        self.usage_file = usage_file
        self.daily_limit = daily_limit
        self.data = self._load()

    def _load(self):
        if os.path.exists(self.usage_file):
            try:
                with open(self.usage_file, 'r') as f:
                    return json.load(f)
            except:
                pass
        return {"daily_usage": {}, "last_run": None}

    def _save(self):
        os.makedirs(os.path.dirname(self.usage_file), exist_ok=True)
        with open(self.usage_file, 'w') as f:
            json.dump(self.data, f, indent=2)

    def get_today_usage(self):
        today = date.today().isoformat()
        return self.data.get("daily_usage", {}).get(today, 0)

    def get_remaining(self):
        return max(0, self.daily_limit - self.get_today_usage())

    def can_make_request(self, count=1):
        return self.get_today_usage() + count <= self.daily_limit

    def record_request(self, count=1):
        today = date.today().isoformat()
        if "daily_usage" not in self.data:
            self.data["daily_usage"] = {}
        self.data["daily_usage"][today] = self.data["daily_usage"].get(today, 0) + count
        self.data["last_run"] = __import__('datetime').datetime.now().isoformat()
        self._save()

    def print_status(self):
        used = self.get_today_usage()
        remaining = self.get_remaining()
        print(f"\n{'='*50}")
        print(f"API USAGE TODAY")
        print(f"{'='*50}")
        print(f"Used:      {used}/{self.daily_limit} requests")
        print(f"Remaining: {remaining} requests")
        print(f"{'='*50}")
        if used >= self.daily_limit:
            print("[STOP] Daily limit reached. Run again tomorrow.")
        elif remaining < 10:
            print(f"[WARN] Only {remaining} requests left today.")
        else:
            print(f"[OK] {remaining} requests available for this run.")


def download_upcoming_fixtures(db_path=None, days_ahead=7, league_name=None):
    tracker = ApiUsageTracker()
    tracker.print_status()

    if not tracker.can_make_request(1):
        print("\nDaily API limit reached. Try again tomorrow.")
        return None

    collector = ApiFootballCollector()
    session = get_session(db_path)

    leagues_to_process = [league_name] if league_name else [l["name"] for l in LEAGUES]

    today = date.today()
    end_date = today + timedelta(days=days_ahead)

    total_new = 0
    total_existing = 0

    for name in leagues_to_process:
        league = get_league_by_name(name)
        if not league:
            logger.warning(f"Unknown league: {name}, skipping")
            continue

        if not tracker.can_make_request(1):
            print(f"\n[PAUSE] Daily limit reached. Stopping.")
            break

        league_id = league["id"]
        print(f"\nFetching {name} fixtures from {today} to {end_date}...")

        data = collector._get("/fixtures", params={
            "league": league_id,
            "season": 2026,
            "from": today.isoformat(),
            "to": end_date.isoformat()
        })
        tracker.record_request(1)

        if not data or not data.get("response"):
            logger.info(f"No {name} fixtures found in date range")
            continue

        fixtures = data["response"]
        logger.info(f"Found {len(fixtures)} {name} fixtures")

        for fixture in fixtures:
            fixture_data = fixture.get("fixture", {})
            fixture_id = fixture_data.get("id")
            status = fixture_data.get("status", {}).get("short")

            if not fixture_id:
                continue

            existing = session.query(Match).filter(Match.external_id == str(fixture_id)).first()
            if existing:
                total_existing += 1
                continue

            teams = fixture.get("teams", {})
            goals = fixture.get("goals", {})
            score = fixture.get("score", {})
            league_info = fixture.get("league", {})

            home = teams.get("home", {})
            away = teams.get("away", {})

            home_score = goals.get("home")
            away_score = goals.get("away")

            result = None
            if home_score is not None and away_score is not None:
                if home_score > away_score:
                    result = "H"
                elif home_score < away_score:
                    result = "A"
                else:
                    result = "D"

            match_date = None
            match_time = None
            if fixture_data.get("date"):
                try:
                    dt = __import__('datetime').datetime.fromisoformat(fixture_data["date"].replace("Z", "+00:00"))
                    match_date = dt.date()
                    match_time = dt.strftime("%H:%M")
                except:
                    pass

            match = Match(
                external_id=str(fixture_id),
                league=name,
                season=str(league_info.get("season", "2026")),
                match_date=match_date,
                match_time=match_time,
                home_team=home.get("name"),
                away_team=away.get("name"),
                home_score=home_score,
                away_score=away_score,
                ht_home_score=score.get("halftime", {}).get("home"),
                ht_away_score=score.get("halftime", {}).get("away"),
                home_shots=None,
                away_shots=None,
                home_shots_on_target=None,
                away_shots_on_target=None,
                home_corners=None,
                away_corners=None,
                home_fouls=None,
                away_fouls=None,
                home_yellow_cards=None,
                away_yellow_cards=None,
                home_red_cards=None,
                away_red_cards=None,
                home_odds=None,
                draw_odds=None,
                away_odds=None,
                result=result,
            )

            try:
                session.add(match)
                session.commit()
                total_new += 1
                status_str = "UPCOMING" if status in ("NS", "TBD", "PST") else status
                print(f"  [{total_new}] {name}: {match.home_team} vs {match.away_team} on {match_date} ({status_str})")
            except Exception as e:
                session.rollback()
                logger.error(f"Failed to save fixture {fixture_id}: {e}")

    session.close()

    print(f"\n{'='*50}")
    print("UPCOMING FIXTURES DOWNLOAD SUMMARY")
    print(f"{'='*50}")
    print(f"New fixtures saved:  {total_new}")
    print(f"Already in database: {total_existing}")
    print(f"{'='*50}")

    remaining = tracker.get_remaining()
    print(f"\nRemaining API requests today: {remaining}")

    return {"new_fixtures": total_new, "existing_fixtures": total_existing}


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Download upcoming fixtures from API-Football")
    parser.add_argument("--league", default=None, help="League name (default: all)")
    parser.add_argument("--days", type=int, default=7, help="Days ahead (default: 7)")
    parser.add_argument("--db", default=None, help="Database path")
    args = parser.parse_args()

    db_path = args.db or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'matches.db')
    init_db(db_path)
    download_upcoming_fixtures(db_path, days_ahead=args.days, league_name=args.league)
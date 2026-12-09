"""Download and import NFL American Football data (Stage 1: setup and data only).

Data sources:
1. Open dataset (nflverse: nflverse/nfldata + nflverse/nflverse-data on GitHub):
   - Covers NFL regular season + playoffs across multiple seasons (2020-2025+) with
     final scores, rest days, passing/rushing/total yards, turnovers, sacks, penalties,
     and first downs per team per game.
   - Uses 0 API-Sports requests.
2. API-Sports American Football v1 (https://v1.american-football.api-sports.io):
   - Free plan: 100 requests/day (this app caps usage at 90/day), 10 req/min.
   - Accessible NFL seasons on Free plan: 2022, 2023, 2024.
   - 1 request to /games?league=1&season=YYYY returns ~335 games (schedule + scores).
   - Team box scores (/games/statistics/teams?id=GAME_ID) cost 1 request per game
     (~285 regular+playoff games/season -> ~286 requests per season, or ~4 days at 90/day).
"""

import os
import sys
from sqlalchemy import func

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.core.usage_tracker import ApiUsageTracker
from src.db.models import AmericanFootballMatch, get_session, init_db
from src.sports.american_football.importers.csv_importer import (
    DEFAULT_SEASONS,
    download_nflverse_csvs,
    import_nflverse_data,
)

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
USAGE_FILE = os.path.join(PROJECT_ROOT, "data", "american_football_api_usage.json")
DAILY_LIMIT = 90


def print_nfl_summary(db_path: str = None):
    """Print summary of NFL games saved, seasons covered, and missing stats."""
    session = get_session(db_path)

    total = session.query(AmericanFootballMatch).count()
    completed = session.query(AmericanFootballMatch).filter(
        AmericanFootballMatch.home_score.isnot(None)
    ).count()
    upcoming = total - completed

    date_range = session.query(
        func.min(AmericanFootballMatch.match_date),
        func.max(AmericanFootballMatch.match_date),
    ).filter(AmericanFootballMatch.home_score.isnot(None)).first()

    by_season = (
        session.query(
            AmericanFootballMatch.season,
            func.count(AmericanFootballMatch.id),
        )
        .filter(AmericanFootballMatch.home_score.isnot(None))
        .group_by(AmericanFootballMatch.season)
        .order_by(AmericanFootballMatch.season)
        .all()
    )

    teams_count = session.query(AmericanFootballMatch.home_team).distinct().count()

    missing_total_yards = session.query(AmericanFootballMatch).filter(
        AmericanFootballMatch.home_score.isnot(None),
        AmericanFootballMatch.home_total_yards.is_(None),
    ).count()
    missing_pass_yards = session.query(AmericanFootballMatch).filter(
        AmericanFootballMatch.home_score.isnot(None),
        AmericanFootballMatch.home_passing_yards.is_(None),
    ).count()
    missing_rush_yards = session.query(AmericanFootballMatch).filter(
        AmericanFootballMatch.home_score.isnot(None),
        AmericanFootballMatch.home_rushing_yards.is_(None),
    ).count()
    missing_turnovers = session.query(AmericanFootballMatch).filter(
        AmericanFootballMatch.home_score.isnot(None),
        AmericanFootballMatch.home_turnovers.is_(None),
    ).count()
    missing_sacks = session.query(AmericanFootballMatch).filter(
        AmericanFootballMatch.home_score.isnot(None),
        AmericanFootballMatch.home_sacks.is_(None),
    ).count()
    missing_penalties = session.query(AmericanFootballMatch).filter(
        AmericanFootballMatch.home_score.isnot(None),
        AmericanFootballMatch.home_penalties.is_(None),
    ).count()

    session.close()

    print("\n" + "=" * 60)
    print("AMERICAN FOOTBALL (NFL) DATABASE SUMMARY (Stage 1)")
    print("=" * 60)
    print(f"Total games saved:     {total} ({completed} completed, {upcoming} unplayed)")
    print(f"Unique NFL teams:      {teams_count}")
    if date_range and date_range[0]:
        print(f"Completed date range:  {date_range[0]} to {date_range[1]}")
    print("\nCompleted games by season:")
    for season, cnt in by_season:
        print(f"  {season}: {cnt} games")

    print("\nMissing stats check (among completed games):")
    print(f"  Missing total yards:   {missing_total_yards}")
    print(f"  Missing passing yards: {missing_pass_yards}")
    print(f"  Missing rushing yards: {missing_rush_yards}")
    print(f"  Missing turnovers:     {missing_turnovers}")
    print(f"  Missing sacks:         {missing_sacks}")
    print(f"  Missing penalties:     {missing_penalties}")
    print("=" * 60)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Download and import NFL data (Stage 1)")
    parser.add_argument("--db", default=None, help="Path to SQLite database")
    parser.add_argument("--import-csv", action="store_true", help="Import nflverse games and team stats (2020-2025)")
    parser.add_argument("--summary", action="store_true", help="Print NFL database summary")
    args = parser.parse_args()

    db_path = args.db or os.path.join(PROJECT_ROOT, "data", "matches.db")
    init_db(db_path)

    if args.import_csv:
        cache_dir = os.path.join(PROJECT_ROOT, "data", "american_football")
        paths = download_nflverse_csvs(cache_dir, seasons=DEFAULT_SEASONS)
        import_nflverse_data(paths["games"], paths["team_stats"], seasons=DEFAULT_SEASONS, db_path=db_path)

    # Keep tracker initialized at 90/day cap for API usage visibility
    tracker = ApiUsageTracker(USAGE_FILE, DAILY_LIMIT)
    if args.summary or args.import_csv:
        print_nfl_summary(db_path)

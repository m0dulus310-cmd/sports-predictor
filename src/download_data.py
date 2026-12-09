import os
import sys
from loguru import logger

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.core.usage_tracker import ApiUsageTracker
from src.db.models import Match, get_session, init_db
from sports.football.collectors.api_football import ApiFootballCollector, parse_fixture_data

logger.remove()
logger.add(sys.stderr, level="INFO", format="<green>{time:HH:mm:ss}</green> | <level>{level: <8}</level> | {message}")

USAGE_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'api_usage.json')
DAILY_LIMIT = 90  # Leave 10 spare out of 100


def download_premier_league_data(db_path: str = None, seasons_count: int = 3, max_requests: int = None):
    """Download Premier League matches respecting daily API limit."""
    
    # Initialize usage tracker
    tracker = ApiUsageTracker(USAGE_FILE, DAILY_LIMIT)
    tracker.print_status()
    
    if not tracker.can_make_request(1):
        print("\n❌ Daily API limit reached. Try again tomorrow.")
        return None
    
    if max_requests is None:
        max_requests = tracker.get_remaining()
    
    logger.info(f"Starting Premier League data download (max {max_requests} API calls)...")
    
    collector = ApiFootballCollector()
    session = get_session(db_path)
    
    pl = collector.find_premier_league()
    if not pl:
        logger.error("Premier League not found in available leagues")
        return
    
    league_id = pl.get("league", {}).get("id")
    logger.info(f"Found Premier League: {pl.get('league', {}).get('name')} (ID: {league_id})")
    
    seasons = collector.get_recent_seasons(league_id, seasons_count)
    logger.info(f"Found {len(seasons)} recent seasons: {[s.get('year') for s in seasons]}")
    
    # Count total fixtures to process (for progress)
    total_fixtures = 0
    fixtures_to_process = []
    
    for season in seasons:
        season_year = season.get("year")
        if not tracker.can_make_request(1):
            break
        fixtures = collector.get_fixtures(league_id, season_year)
        tracker.record_request(1)
        
        for fixture in fixtures:
            fixture_id = fixture.get("fixture", {}).get("id")
            if not fixture_id:
                continue
            
            # Check if already exists
            existing = session.query(Match).filter(Match.external_id == str(fixture_id)).first()
            if existing:
                continue
            
            # Only process finished matches
            status = fixture.get("fixture", {}).get("status", {}).get("short")
            if status != "FT":
                continue
            
            fixtures_to_process.append((season_year, fixture))
    
    total_fixtures = len(fixtures_to_process)
    logger.info(f"Total new matches to download: {total_fixtures}")
    
    if total_fixtures == 0:
        logger.info("No new matches to download.")
        session.close()
        return {"new_matches": 0, "existing_matches": 0, "errors": 0, "missing_stats": 0, "date_range": {"min": None, "max": None}, "api_calls": 0}
    
    # Now download stats for each fixture
    total_new = 0
    total_existing = 0
    total_errors = 0
    missing_stats = 0
    date_range = {"min": None, "max": None}
    
    for idx, (season_year, fixture) in enumerate(fixtures_to_process, 1):
        fixture_id = fixture.get("fixture", {}).get("id")
        
        # Check if we have requests left for stats call
        if not tracker.can_make_request(1):
            print(f"\n[PAUSE] Daily limit reached ({tracker.get_today_usage()}/{tracker.daily_limit}).")
            print(f"   Stopped at {total_new} of {total_fixtures} matches.")
            print(f"   Next run will continue from match {total_new + 1}.")
            break
        
        # Get statistics (1 API call)
        stats = collector.get_fixture_statistics(fixture_id)
        tracker.record_request(1)
        
        parsed = parse_fixture_data(fixture, stats)
        
        if parsed["home_shots_on_target"] is None or parsed["away_shots_on_target"] is None:
            missing_stats += 1
        
        match_date = parsed["match_date"]
        if match_date:
            if date_range["min"] is None or match_date < date_range["min"]:
                date_range["min"] = match_date
            if date_range["max"] is None or match_date > date_range["max"]:
                date_range["max"] = match_date
        
        try:
            db_match = Match(**parsed)
            session.add(db_match)
            session.commit()
            total_new += 1
        except Exception as e:
            session.rollback()
            logger.error(f"Failed to save match {fixture_id}: {e}")
            total_errors += 1
        
        # Progress message
        print(f"  [{total_new}/{total_fixtures}] {parsed['home_team']} {parsed['home_score']}-{parsed['away_score']} {parsed['away_team']} ({match_date})")
    
    session.close()
    
    # Final summary
    print_summary(total_new, total_existing, total_errors, missing_stats, date_range, collector.request_count)
    
    remaining = tracker.get_remaining()
    if remaining < 10 and total_new < total_fixtures:
        print(f"\n⚠️  Only {remaining} API requests left today.")
        print(f"   {total_fixtures - total_new} matches remaining for next run.")
    
    return {
        "new_matches": total_new,
        "existing_matches": total_existing,
        "errors": total_errors,
        "missing_stats": missing_stats,
        "date_range": date_range,
        "api_calls": collector.request_count
    }


def print_summary(new_matches, existing_matches, errors, missing_stats, date_range, api_calls):
    print("\n" + "="*50)
    print("DOWNLOAD SUMMARY")
    print("="*50)
    print(f"New matches saved:     {new_matches}")
    print(f"Already in database:   {existing_matches}")
    print(f"Errors:                {errors}")
    print(f"Matches missing stats: {missing_stats}")
    print(f"API calls this run:    {api_calls}")
    if date_range["min"] and date_range["max"]:
        print(f"Date range:            {date_range['min']} to {date_range['max']}")
    print("="*50)
    
    if new_matches > 0:
        expected = 380 * 3
        pct = (new_matches / expected) * 100
        print(f"\nExpected ~{expected} matches for 3 seasons")
        print(f"Got {new_matches} ({pct:.1f}% of expected)")


if __name__ == "__main__":
    db_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'matches.db')
    init_db(db_path)
    download_premier_league_data(db_path)
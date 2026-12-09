import os
import sys
from datetime import datetime
from loguru import logger

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.settings import get_settings
from src.db.models import Match, get_session, init_db
from sports.football.collectors.api_football import ApiFootballCollector, parse_fixture_data

logger.remove()
logger.add(sys.stderr, level="INFO", format="<green>{time:HH:mm:ss}</green> | <level>{level: <8}</level> | {message}")

def download_premier_league_data(db_path: str = None, seasons_count: int = 3):
    logger.info("Starting Premier League data download from API-Football...")
    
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
    
    total_new = 0
    total_existing = 0
    total_errors = 0
    missing_stats = 0
    date_range = {"min": None, "max": None}
    
    for season in seasons:
        season_year = season.get("year")
        logger.info(f"Processing season: {season_year}")
        
        fixtures = collector.get_fixtures(league_id, season_year)
        logger.info(f"Found {len(fixtures)} fixtures in {season_year}")
        
        for fixture in fixtures:
            fixture_id = fixture.get("fixture", {}).get("id")
            if not fixture_id:
                continue
            
            # Check if already exists
            existing = session.query(Match).filter(Match.external_id == str(fixture_id)).first()
            if existing:
                total_existing += 1
                continue
            
            # Only process finished matches
            status = fixture.get("fixture", {}).get("status", {}).get("short")
            if status != "FT":
                continue
            
            # Get statistics
            stats = collector.get_fixture_statistics(fixture_id)
            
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
            
            if total_new % 50 == 0:
                logger.info(f"Progress: {total_new} new matches saved...")
    
    session.close()
    
    print_summary(total_new, total_existing, total_errors, missing_stats, date_range, collector.request_count)
    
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
    print(f"API calls made:        {api_calls}")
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
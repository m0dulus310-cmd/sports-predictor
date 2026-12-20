"""Download upcoming fixtures for all configured leagues from API-Football.

Usage:
    python src/download_upcoming.py                    # all leagues
    python src/download_upcoming.py --league "Premier League"  # single league
    python src/download_upcoming.py --days 14           # 14 days ahead
"""

import os
import sys
from datetime import date, datetime, timedelta
from loguru import logger

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.leagues import LEAGUES, get_league_by_name
from src.core.daily_log import sanitize_secrets
from src.core.usage_tracker import ApiUsageTracker
from src.db.models import Match, get_session, init_db
from sports.football.collectors.api_football import (
    ApiFootballCollector,
    TWO_LEGGED_UCL_STAGES,
    assign_knockout_legs,
    extract_90min_scores,
    parse_kickoff_utc_and_wat,
    parse_odds_response,
    parse_ucl_round,
)
from sports.football.importers.team_names import normalize_team_name
from sports.football.stats.compute_stats import TeamStatsCalculator

logger.remove()
logger.add(sys.stderr, level="INFO", format="<green>{time:HH:mm:ss}</green> | <level>{level: <8}</level> | {message}")

USAGE_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'api_usage.json')
DAILY_LIMIT = 90


def _current_season(ref_date: date = None) -> int:
    ref = ref_date or date.today()
    return ref.year if ref.month >= 7 else ref.year - 1


def _apply_odds_to_match(match: Match, odds_dict: dict) -> bool:
    """Apply parsed odds dictionary to a Match object. Returns True if any odd was updated."""
    if not odds_dict:
        return False
    fields = (
        "home_odds", "draw_odds", "away_odds",
        "dc_1x_odds", "dc_x2_odds", "dc_12_odds",
        "over_25_odds", "under_25_odds",
        "btts_yes_odds", "btts_no_odds",
    )
    updated = False
    for field in fields:
        val = odds_dict.get(field)
        if val is not None and getattr(match, field) is None:
            setattr(match, field, val)
            updated = True
    return updated


def fetch_odds_for_upcoming_matches(
    session,
    collector: ApiFootballCollector,
    tracker: ApiUsageTracker,
    days_ahead: int = 7,
    league_name: str = None,
) -> dict:
    """Fetch bookmaker odds for upcoming matches using as few API requests as possible.

    Strategy:
    - Only query matches that are upcoming (match_date >= today) and missing odds.
    - Group by match date. If there are fewer missing fixtures than unique dates,
      query by fixture ID (1 call each). Otherwise query by date (1 call covers all
      fixtures on that day, paginating only if unmatched fixtures remain).
    - Never exceed the daily 90-request cap.
    """
    today = date.today()
    end_date = today + timedelta(days=days_ahead)

    query = session.query(Match).filter(
        Match.match_date >= today,
        Match.match_date <= end_date,
        Match.home_score.is_(None),
    )
    if league_name:
        query = query.filter(Match.league == league_name)

    upcoming = query.order_by(Match.match_date).all()
    missing = [
        m for m in upcoming
        if m.external_id and m.external_id.isdigit() and (
            m.home_odds is None or m.over_25_odds is None or m.btts_yes_odds is None
        )
    ]

    if not missing:
        return {"odds_updated": 0, "odds_requests": 0}

    by_ext_id = {m.external_id: m for m in missing}
    unique_dates = sorted({m.match_date.isoformat() for m in missing if m.match_date})

    odds_updated = 0
    odds_requests = 0

    if len(missing) <= len(unique_dates):
        # Fewer fixtures than dates -> query per fixture
        for m in missing:
            if not tracker.can_make_request(1):
                print("\n[PAUSE] Daily API limit reached while fetching odds.")
                break
            items = collector.get_fixture_odds(int(m.external_id))
            tracker.record_request(1)
            odds_requests += 1
            parsed = parse_odds_response(items or [])
            if _apply_odds_to_match(m, parsed.get(m.external_id)):
                odds_updated += 1
    else:
        # Fewer dates than fixtures -> query by date in bulk
        for d_str in unique_dates:
            unmatched_on_date = {
                m.external_id for m in missing
                if m.match_date and m.match_date.isoformat() == d_str
            }
            page = 1
            while unmatched_on_date and tracker.can_make_request(1):
                payload = collector.get_odds_by_date(d_str, page=page)
                tracker.record_request(1)
                odds_requests += 1
                if not payload or not payload.get("response"):
                    break
                parsed = parse_odds_response(payload["response"])
                for fid, odds_dict in parsed.items():
                    if fid in by_ext_id:
                        if _apply_odds_to_match(by_ext_id[fid], odds_dict):
                            odds_updated += 1
                        unmatched_on_date.discard(fid)
                total_pages = payload.get("paging", {}).get("total", 1) or 1
                if page >= total_pages:
                    break
                page += 1
            if not tracker.can_make_request(1) and unmatched_on_date:
                print("\n[PAUSE] Daily API limit reached while fetching odds.")
                break

    session.commit()
    return {"odds_updated": odds_updated, "odds_requests": odds_requests}


def _upsert_fixture(session, fixture: dict, league_name: str, fallback_season: int) -> str:
    """Insert or update a single API-Football fixture. Returns 'new', 'updated', 'existing', or 'skip'."""
    fixture_data = fixture.get("fixture", {})
    fixture_id = fixture_data.get("id")
    status = fixture_data.get("status", {}).get("short")
    if not fixture_id:
        return "skip"

    teams = fixture.get("teams", {})
    goals = fixture.get("goals", {})
    score = fixture.get("score", {})
    league_info = fixture.get("league", {})

    home_name = normalize_team_name((teams.get("home") or {}).get("name"))
    away_name = normalize_team_name((teams.get("away") or {}).get("name"))

    home_score, away_score, result = extract_90min_scores(goals, score)
    stage = parse_ucl_round(league_info.get("round")) if league_name == "Champions League" else None
    if league_name == "Champions League" and stage is None:
        return "skip"

    match_date, match_time, kickoff_utc = parse_kickoff_utc_and_wat(fixture_data.get("date"))

    existing = session.query(Match).filter(Match.external_id == str(fixture_id)).first()
    if not existing and match_date is not None:
        existing = (
            session.query(Match)
            .filter(
                Match.match_date == match_date,
                Match.home_team == home_name,
                Match.away_team == away_name,
            )
            .first()
        )

    if existing:
        changed = False
        if status and existing.fixture_status != status:
            existing.fixture_status = status
            changed = True
        if kickoff_utc and existing.kickoff_utc != kickoff_utc:
            existing.kickoff_utc = kickoff_utc
            existing.match_time = match_time
            changed = True
        if existing.home_score is None and home_score is not None and away_score is not None:
            existing.home_score = home_score
            existing.away_score = away_score
            existing.ht_home_score = score.get("halftime", {}).get("home")
            existing.ht_away_score = score.get("halftime", {}).get("away")
            existing.result = result
            session.commit()
            return "updated"
        if changed:
            session.commit()
        return "existing"

    match = Match(
        external_id=str(fixture_id),
        league=league_name,
        season=str(league_info.get("season", str(fallback_season))),
        stage=stage,
        match_date=match_date,
        match_time=match_time,
        kickoff_utc=kickoff_utc,
        fixture_status=status,
        home_team=home_name,
        away_team=away_name,
        home_score=home_score,
        away_score=away_score,
        ht_home_score=score.get("halftime", {}).get("home"),
        ht_away_score=score.get("halftime", {}).get("away"),
        home_odds=None,
        draw_odds=None,
        away_odds=None,
        result=result,
    )
    session.add(match)
    session.commit()
    status_str = "UPCOMING" if status in ("NS", "TBD", "PST") else status
    print(f"  + {league_name}: {match.home_team} vs {match.away_team} on {match_date} {match_time or ''} WAT ({status_str})")
    return "new"


def download_upcoming_fixtures(
    db_path=None,
    days_ahead=2,
    league_name=None,
    fetch_odds=True,
    odds_only=False,
    lookback_days=3,
    usage_file=USAGE_FILE,
    daily_limit=DAILY_LIMIT,
    collector=None,
    by_date=True,
):
    tracker = ApiUsageTracker(usage_file=usage_file, daily_limit=daily_limit)
    tracker.print_status()

    requests_before = tracker.get_today_usage()

    if not tracker.can_make_request(1):
        print("\nDaily API limit reached. Stopping politely — try again tomorrow.")
        return {
            "new_fixtures": 0,
            "updated_scores": 0,
            "existing_fixtures": 0,
            "odds_updated": 0,
            "odds_requests": 0,
            "requests_used": 0,
            "used_today": requests_before,
            "remaining_today": 0,
            "limit_reached": True,
            "errors": [],
        }

    collector = collector or ApiFootballCollector()
    session = get_session(db_path)

    today = date.today()
    end_date = today + timedelta(days=days_ahead)
    season_year = _current_season(today)
    id_to_league = {l["id"]: l["name"] for l in LEAGUES}

    total_new = 0
    total_existing = 0
    total_updated = 0
    errors = []

    if not odds_only:
        if by_date and not league_name:
            # 1 request per date for today + next N days FIRST, then recent past dates with unfinished fixtures
            dates_to_fetch = [today + timedelta(days=offset) for offset in range(days_ahead + 1)]
            pending_past_dates = [
                r[0]
                for r in session.query(Match.match_date)
                .filter(
                    Match.home_score.is_(None),
                    Match.match_date < today,
                    Match.match_date >= today - timedelta(days=max(1, lookback_days)),
                )
                .distinct()
                .all()
                if r[0] is not None
            ]
            for pdt in sorted(set(pending_past_dates), reverse=True):
                if pdt not in dates_to_fetch:
                    dates_to_fetch.append(pdt)

            for target_dt in dates_to_fetch:
                if not tracker.can_make_request(1):
                    print("\n[PAUSE] Daily API limit reached. Stopping politely.")
                    break
                print(f"\nFetching all fixtures for {target_dt} (1 API request)...")
                data = collector.get_fixtures_by_date(target_dt.isoformat())
                tracker.record_request(1)

                if data is None and getattr(collector, "last_error", None):
                    err = sanitize_secrets(collector.last_error)
                    low_err = err.lower()
                    if "free plans do not have access to this date" in low_err:
                        if target_dt > today:
                            print(
                                f"  [Info] Free API plan only allows dates through {today}; "
                                f"stopping cleanly before {target_dt}."
                            )
                            break
                        if target_dt < today:
                            print(
                                f"  [Info] Free API plan does not allow past date {target_dt}; "
                                f"continuing with remaining dates."
                            )
                            continue
                    errors.append(f"{target_dt}: {err}")
                    if "request limit" in low_err:
                        break
                    continue

                fixtures = (data or {}).get("response") or []
                supported = [
                    fx for fx in fixtures
                    if ((fx.get("league") or {}).get("id") in id_to_league)
                ]
                logger.info(f"{target_dt}: {len(fixtures)} global fixtures -> {len(supported)} in supported leagues")

                for fixture in supported:
                    l_name = id_to_league[fixture["league"]["id"]]
                    try:
                        outcome = _upsert_fixture(session, fixture, l_name, season_year)
                        if outcome == "new":
                            total_new += 1
                        elif outcome == "updated":
                            total_updated += 1
                        elif outcome == "existing":
                            total_existing += 1
                    except Exception as e:
                        session.rollback()
                        err_msg = sanitize_secrets(f"Failed to save fixture: {e}")
                        logger.error(err_msg)
                        errors.append(err_msg)
        else:
            leagues_to_process = [league_name] if league_name else [l["name"] for l in LEAGUES]
            start_date = today - timedelta(days=max(0, lookback_days))
            for name in leagues_to_process:
                league = get_league_by_name(name)
                if not league:
                    logger.warning(f"Unknown league: {name}, skipping")
                    continue

                if not tracker.can_make_request(1):
                    print("\n[PAUSE] Daily API limit reached. Stopping politely.")
                    break

                print(f"\nFetching {name} fixtures from {start_date} to {end_date} (season {season_year})...")
                data = collector._get("/fixtures", params={
                    "league": league["id"],
                    "season": season_year,
                    "from": start_date.isoformat(),
                    "to": end_date.isoformat(),
                })
                tracker.record_request(1)

                if data is None and getattr(collector, "last_error", None):
                    errors.append(f"{name}: {sanitize_secrets(collector.last_error)}")
                    continue

                fixtures = (data or {}).get("response") or []
                for fixture in fixtures:
                    try:
                        outcome = _upsert_fixture(session, fixture, name, season_year)
                        if outcome == "new":
                            total_new += 1
                        elif outcome == "updated":
                            total_updated += 1
                        elif outcome == "existing":
                            total_existing += 1
                    except Exception as e:
                        session.rollback()
                        err_msg = sanitize_secrets(f"Failed to save fixture: {e}")
                        logger.error(err_msg)
                        errors.append(err_msg)

    odds_summary = {"odds_updated": 0, "odds_requests": 0}
    if fetch_odds and tracker.can_make_request(1):
        odds_summary = fetch_odds_for_upcoming_matches(
            session, collector, tracker, days_ahead=days_ahead, league_name=league_name
        )

    assign_knockout_legs(session)
    session.close()

    # Refresh upcoming team stats so Top Picks can use them right away
    calc = TeamStatsCalculator(db_path)
    calc.compute_upcoming_team_stats()
    calc.close()

    requests_used = tracker.get_today_usage() - requests_before
    used_today = tracker.get_today_usage()
    remaining = tracker.get_remaining()
    limit_reached = not tracker.can_make_request(1)

    print(f"\n{'='*50}")
    print("UPCOMING FIXTURES & ODDS SUMMARY")
    print(f"{'='*50}")
    print(f"New fixtures saved:      {total_new}")
    print(f"Finished scores updated: {total_updated}")
    print(f"Already in database:     {total_existing}")
    print(f"Fixtures odds updated:   {odds_summary['odds_updated']} (in {odds_summary['odds_requests']} odds API calls)")
    print(f"API requests this run:   {requests_used} ({used_today}/{daily_limit} today)")
    print(f"{'='*50}")
    print(f"\nRemaining API requests today: {remaining}")

    return {
        "new_fixtures": total_new,
        "updated_scores": total_updated,
        "existing_fixtures": total_existing,
        "odds_updated": odds_summary["odds_updated"],
        "odds_requests": odds_summary["odds_requests"],
        "requests_used": requests_used,
        "used_today": used_today,
        "remaining_today": remaining,
        "limit_reached": limit_reached,
        "errors": errors,
    }


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Download upcoming fixtures and odds from API-Football")
    parser.add_argument("--league", default=None, help="League name (default: all)")
    parser.add_argument("--days", type=int, default=7, help="Days ahead (default: 7)")
    parser.add_argument("--db", default=None, help="Database path")
    parser.add_argument("--no-odds", action="store_true", help="Skip fetching odds")
    parser.add_argument("--odds-only", action="store_true", help="Only fetch odds for existing upcoming fixtures")
    args = parser.parse_args()

    db_path = args.db or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'matches.db')
    init_db(db_path)
    download_upcoming_fixtures(
        db_path,
        days_ahead=args.days,
        league_name=args.league,
        fetch_odds=not args.no_odds,
        odds_only=args.odds_only,
    )
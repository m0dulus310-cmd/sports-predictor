"""Download and import NBA basketball data (Stage 1: setup and data only).

Data sources:
1. Open CSV dataset (NocturneBear/NBA-Data-2010-2024 on GitHub):
   - Covers NBA regular season + playoffs through 2023-24 with full team box scores
     (PTS, FGM/FGA/FG%, 3PM/3PA/3P%, FTM/FTA/FT%, OREB/DREB/REB, AST, TOV, STL, BLK, PF).
   - Uses 0 API-Sports requests.
2. API-Sports Basketball v1 (https://v1.basketball.api-sports.io):
   - Free plan: 100 requests/day (this app caps usage at 90/day), 10 req/min.
   - Accessible NBA seasons on Free plan: 2022-2023, 2023-2024, 2024-2025.
   - 1 request to /games?league=12&season=YYYY-YYYY returns all ~1,380 games with
     final scores + quarter-by-quarter scores (Q1-Q4 + OT).
   - Box score stats (/games/statistics/teams?id=GAME_ID) cost 1 request per game
     (~1,315 requests for a full NBA season, or ~15 days at 90/day).
"""

import os
import sys
from datetime import datetime, timedelta, timezone
from typing import Dict, Optional
from loguru import logger
from sqlalchemy import func

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.core.basketball_leagues import BASKETBALL_LEAGUES
from src.core.daily_log import sanitize_secrets
from src.core.usage_tracker import ApiUsageTracker
from src.db.models import BasketballMatch, get_session, init_db
from src.sports.basketball.collectors.api_basketball import ApiBasketballCollector, parse_basketball_game
from src.sports.basketball.importers.csv_importer import (
    DEFAULT_SEASONS,
    download_open_nba_csvs,
    import_nba_csv,
)
from src.sports.basketball.importers.team_names import is_nba_team, normalize_nba_team_name
from src.sports.basketball.stats.compute_stats import BasketballStatsCalculator

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
USAGE_FILE = os.path.join(PROJECT_ROOT, "data", "basketball_api_usage.json")
DAILY_LIMIT = 90
NBA_LEAGUE_ID = BASKETBALL_LEAGUES[0]["id"]


def enrich_quarters_from_api(
    db_path: str,
    api_season: str,
    tracker: ApiUsageTracker,
    collector: ApiBasketballCollector,
) -> int:
    """Fill quarter scores (Q1-Q4, OT) for existing CSV games using 1 API call."""
    if not tracker.can_make_request(1):
        print(f"[PAUSE] Daily basketball API limit reached; skipping quarter enrichment for {api_season}.")
        return 0

    games = collector.get_games(NBA_LEAGUE_ID, api_season)
    tracker.record_request(1)

    if not games:
        return 0

    # Index API games by (date, home_team, away_team)
    api_lookup = {}
    for g in games:
        parsed = parse_basketball_game(g)
        if not parsed["match_date"] or parsed["home_q1"] is None:
            continue
        key = (parsed["match_date"], parsed["home_team"], parsed["away_team"])
        api_lookup[key] = parsed

    session = get_session(db_path)
    missing = session.query(BasketballMatch).filter(
        BasketballMatch.home_q1.is_(None),
        BasketballMatch.home_score.isnot(None),
    ).all()

    updated = 0
    for m in missing:
        # CSV uses US Eastern date; API-Sports uses UTC (tipoffs after 7pm ET land on +1 day UTC)
        hit = (
            api_lookup.get((m.match_date, m.home_team, m.away_team))
            or api_lookup.get((m.match_date + timedelta(days=1), m.home_team, m.away_team))
        )
        if not hit:
            continue
        for col in (
            "home_q1", "home_q2", "home_q3", "home_q4", "home_ot",
            "away_q1", "away_q2", "away_q3", "away_q4", "away_ot",
            "match_time",
        ):
            setattr(m, col, hit.get(col))
        updated += 1

    session.commit()
    session.close()
    logger.info(f"Enriched quarter scores for {updated} games in API season {api_season} (1 API call)")
    return updated


def import_api_season_games(
    db_path: str,
    api_season: str,
    tracker: ApiUsageTracker,
    collector: ApiBasketballCollector,
    max_boxscores: int = 0,
) -> Dict:
    """Import finished games (with quarter scores) from API-Sports for a season, plus optional box scores."""
    if not tracker.can_make_request(1):
        print(f"[PAUSE] Daily basketball API limit reached; skipping API season {api_season}.")
        return {"new_games": 0, "boxscores_updated": 0}

    games = collector.get_games(NBA_LEAGUE_ID, api_season)
    tracker.record_request(1)

    session = get_session(db_path)
    existing_ids = {r[0] for r in session.query(BasketballMatch.external_id).all()}

    new_games = 0
    for g in games:
        status_short = g.get("status", {}).get("short")
        if status_short not in ("FT", "AOT"):
            continue
        parsed = parse_basketball_game(g)
        if not (is_nba_team(parsed["home_team"]) and is_nba_team(parsed["away_team"])):
            continue
        if parsed["external_id"] in existing_ids:
            continue
        # Convert API season format 2024-2025 -> 2024-25 to match CSV convention
        if "-" in api_season and len(api_season) == 9:
            parsed["season"] = f"{api_season[:4]}-{api_season[7:]}"
        parsed["season_type"] = "Playoffs" if g.get("week") else "Regular Season"
        session.add(BasketballMatch(**parsed))
        existing_ids.add(parsed["external_id"])
        new_games += 1

    session.commit()

    boxscores_updated = 0
    if max_boxscores > 0:
        pending_box = (
            session.query(BasketballMatch)
            .filter(
                BasketballMatch.external_id.like("apibball_%"),
                BasketballMatch.home_score.isnot(None),
                BasketballMatch.home_fgm.is_(None),
            )
            .order_by(BasketballMatch.match_date.desc())
            .limit(max_boxscores)
            .all()
        )
        for m in pending_box:
            if not tracker.can_make_request(1):
                print("[PAUSE] Daily basketball API limit reached while fetching box scores.")
                break
            api_gid = int(m.external_id.replace("apibball_", ""))
            team_stats = collector.get_game_team_stats(api_gid)
            tracker.record_request(1)
            if not team_stats:
                continue
            # Match by home/away team ID from /games or by points matching score?
            # API returns two entries; match points against home_score/away_score or re-use parser via minimal stub
            if len(team_stats) == 2:
                # Recompute PTS = 2*(FGM - 3PM) + 3*3PM + FTM to reliably assign home vs away
                def _pts(s):
                    fgm = (s.get("field_goals") or {}).get("total") or 0
                    tpm = (s.get("threepoint_goals") or {}).get("total") or 0
                    ftm = (s.get("freethrows_goals") or {}).get("total") or 0
                    return 2 * (fgm - tpm) + 3 * tpm + ftm

                s0, s1 = team_stats[0], team_stats[1]
                if _pts(s0) == m.home_score and _pts(s1) == m.away_score:
                    home_s, away_s = s0, s1
                elif _pts(s1) == m.home_score and _pts(s0) == m.away_score:
                    home_s, away_s = s1, s0
                else:
                    continue

                stub = {
                    "id": api_gid,
                    "teams": {
                        "home": {"id": home_s["team"]["id"], "name": m.home_team},
                        "away": {"id": away_s["team"]["id"], "name": m.away_team},
                    },
                    "scores": {
                        "home": {"total": m.home_score},
                        "away": {"total": m.away_score},
                    },
                }
                parsed_stats = parse_basketball_game(stub, team_stats)
                for k, v in parsed_stats.items():
                    if k.startswith(("home_", "away_")) and k not in ("home_team", "away_team", "home_score", "away_score") and not k.endswith(("_q1", "_q2", "_q3", "_q4", "_ot")):
                        setattr(m, k, v)
                boxscores_updated += 1
        session.commit()

    session.close()
    return {"new_games": new_games, "boxscores_updated": boxscores_updated}


def download_upcoming_basketball_fixtures(
    db_path: str = None,
    days_ahead: int = 3,
    usage_file: str = USAGE_FILE,
    daily_limit: int = DAILY_LIMIT,
    collector=None,
) -> Dict:
    """Download upcoming + recent basketball games using 1 request per date for supported leagues."""
    db_path = db_path or os.path.join(PROJECT_ROOT, "data", "matches.db")
    init_db(db_path)

    tracker = ApiUsageTracker(usage_file, daily_limit=daily_limit)
    tracker.print_status("BASKETBALL API USAGE TODAY")
    if not tracker.can_make_request(1):
        print("[STOP] Daily basketball API limit reached.")
        return {
            "new_games": 0,
            "updated_games": 0,
            "requests_used": 0,
            "used_today": tracker.get_today_usage(),
            "daily_limit": daily_limit,
            "limit_reached": True,
            "saved_games": [],
            "errors": [],
        }

    if collector is None:
        collector = ApiBasketballCollector()

    supported_ids = {lg["id"]: lg["name"] for lg in BASKETBALL_LEAGUES}
    today_wat = (datetime.now(timezone.utc) + timedelta(hours=1)).date()
    target_dates = [(today_wat + timedelta(days=i)).isoformat() for i in range(max(1, int(days_ahead)))]

    session = get_session(db_path)
    # Include yesterday ONLY if there are still unfinished games on yesterday's date (settle overnight WAT scores)
    yest_wat = today_wat - timedelta(days=1)
    has_pending_yesterday = (
        session.query(BasketballMatch.id)
        .filter(BasketballMatch.match_date == yest_wat, BasketballMatch.home_score.is_(None))
        .first()
        is not None
    )
    if has_pending_yesterday:
        target_dates = [yest_wat.isoformat()] + target_dates

    new_games = 0
    updated_games = 0
    requests_used = 0
    limit_reached = False
    errors = []
    warnings = []
    saved_games = []

    try:
        for d_str in target_dates:
            if not tracker.can_make_request(1):
                limit_reached = True
                print(f"[PAUSE] Daily basketball limit reached before fetching {d_str}.")
                break

            print(f"Fetching basketball fixtures for {d_str} (1 API request)...")
            payload = collector.get_games_by_date(d_str)
            tracker.record_request(1)
            requests_used += 1

            if payload is None:
                err_txt = sanitize_secrets(str(getattr(collector, "last_error", "") or f"Failed to fetch {d_str}"))
                if "Free plans do not have access to this date" in err_txt:
                    print(f"[INFO] {d_str} outside free-plan date window; skipping cleanly.")
                    warnings.append(f"{d_str}: {err_txt}")
                else:
                    errors.append(f"{d_str}: {err_txt}")
                continue

            for g in payload.get("response") or []:
                lg_id = (g.get("league") or {}).get("id")
                if lg_id not in supported_ids:
                    continue
                parsed = parse_basketball_game(g)
                parsed["league"] = supported_ids[lg_id]
                if lg_id == 12 and not (is_nba_team(parsed["home_team"]) and is_nba_team(parsed["away_team"])):
                    continue

                ext_id = parsed["external_id"]
                existing = (
                    session.query(BasketballMatch)
                    .filter(BasketballMatch.external_id == ext_id)
                    .first()
                )
                if existing:
                    changed = False
                    for col in (
                        "match_date", "match_time", "kickoff_utc", "fixture_status",
                        "home_score", "away_score", "result", "season_type",
                        "home_q1", "home_q2", "home_q3", "home_q4", "home_ot",
                        "away_q1", "away_q2", "away_q3", "away_q4", "away_ot",
                    ):
                        val = parsed.get(col)
                        if val is not None and getattr(existing, col) != val:
                            setattr(existing, col, val)
                            changed = True
                    if changed:
                        updated_games += 1
                else:
                    row = BasketballMatch(**{
                        k: v for k, v in parsed.items()
                        if hasattr(BasketballMatch, k)
                    })
                    session.add(row)
                    new_games += 1

                saved_games.append({
                    "league": parsed["league"],
                    "date": str(parsed.get("match_date") or ""),
                    "time_wat": parsed.get("match_time") or "TBD",
                    "match": f"{parsed['home_team']} vs {parsed['away_team']}",
                    "status": parsed.get("fixture_status") or "NS",
                    "score": (
                        f"{parsed['home_score']}-{parsed['away_score']}"
                        if parsed.get("home_score") is not None
                        else "Upcoming"
                    ),
                })

            session.commit()
    finally:
        session.close()

    # Persist rolling team stats for newly added/updated completed games AND upcoming games
    if new_games > 0 or updated_games > 0:
        calc = BasketballStatsCalculator(db_path)
        try:
            calc.compute_all_team_stats()
            calc.compute_upcoming_team_stats()
        finally:
            calc.close()

    print(
        f"Basketball fixtures summary — New: {new_games}, Updated: {updated_games}, "
        f"API requests this run: {requests_used} ({tracker.get_today_usage()}/{daily_limit} today)"
    )
    return {
        "new_games": new_games,
        "updated_games": updated_games,
        "new_fixtures": new_games,
        "updated_scores": updated_games,
        "requests_used": requests_used,
        "used_today": tracker.get_today_usage(),
        "daily_limit": daily_limit,
        "limit_reached": limit_reached,
        "saved_games": saved_games,
        "warnings": warnings,
        "errors": errors,
    }


def print_basketball_summary(db_path: str = None):
    """Print summary of basketball games, date range, and missing stats."""
    session = get_session(db_path)

    total = session.query(BasketballMatch).count()
    date_range = session.query(
        func.min(BasketballMatch.match_date),
        func.max(BasketballMatch.match_date),
    ).first()

    by_season = (
        session.query(
            BasketballMatch.season,
            func.count(BasketballMatch.id),
        )
        .group_by(BasketballMatch.season)
        .order_by(BasketballMatch.season)
        .all()
    )

    missing_quarters = session.query(BasketballMatch).filter(BasketballMatch.home_q1.is_(None)).count()
    missing_fg_pct = session.query(BasketballMatch).filter(BasketballMatch.home_fg_pct.is_(None)).count()
    missing_rebounds = session.query(BasketballMatch).filter(BasketballMatch.home_rebounds.is_(None)).count()
    missing_assists = session.query(BasketballMatch).filter(BasketballMatch.home_assists.is_(None)).count()
    missing_turnovers = session.query(BasketballMatch).filter(BasketballMatch.home_turnovers.is_(None)).count()
    missing_3p_pct = session.query(BasketballMatch).filter(BasketballMatch.home_3p_pct.is_(None)).count()

    teams_count = session.query(BasketballMatch.home_team).distinct().count()

    session.close()

    print("\n" + "=" * 60)
    print("BASKETBALL DATABASE SUMMARY (Stage 1)")
    print("=" * 60)
    print(f"Total games saved:     {total}")
    print(f"Unique NBA teams:      {teams_count}")
    if date_range and date_range[0]:
        print(f"Date range:            {date_range[0]} to {date_range[1]}")
    print("\nGames by season:")
    for season, cnt in by_season:
        print(f"  {season}: {cnt} games")

    print("\nMissing stats check:")
    print(f"  Missing quarter scores (Q1-Q4): {missing_quarters} games")
    print(f"  Missing FG%:                    {missing_fg_pct} games")
    print(f"  Missing 3P%:                    {missing_3p_pct} games")
    print(f"  Missing rebounds:               {missing_rebounds} games")
    print(f"  Missing assists:                {missing_assists} games")
    print(f"  Missing turnovers:              {missing_turnovers} games")
    print("=" * 60)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Download and import NBA basketball data (Stage 1)")
    parser.add_argument("--db", default=None, help="Path to SQLite database")
    parser.add_argument("--import-csv", action="store_true", help="Import open NBA CSVs (2021-22 to 2023-24)")
    parser.add_argument("--enrich-quarters", action="store_true", help="Fetch quarter scores for 2022-23 and 2023-24 via API (2 calls)")
    parser.add_argument("--import-api-2024", action="store_true", help="Fetch 2024-25 NBA games + quarter scores via API (1 call)")
    parser.add_argument("--max-boxscores", type=int, default=0, help="Max 2024-25 box scores to fetch via API today (under 90/day cap)")
    parser.add_argument("--upcoming", action="store_true", help="Fetch upcoming NBA fixtures (1 request per date)")
    parser.add_argument("--days", type=int, default=3, help="Days ahead for --upcoming (default 3)")
    parser.add_argument("--summary", action="store_true", help="Print basketball database summary")
    args = parser.parse_args()

    db_path = args.db or os.path.join(PROJECT_ROOT, "data", "matches.db")
    init_db(db_path)

    if args.upcoming:
        download_upcoming_basketball_fixtures(db_path=db_path, days_ahead=args.days)

    if args.import_csv:
        cache_dir = os.path.join(PROJECT_ROOT, "data", "basketball")
        paths = download_open_nba_csvs(cache_dir)
        for stype, path in paths.items():
            import_nba_csv(path, season_type=stype, seasons=DEFAULT_SEASONS, db_path=db_path)

    if args.enrich_quarters or args.import_api_2024 or args.max_boxscores > 0:
        tracker = ApiUsageTracker(USAGE_FILE, DAILY_LIMIT)
        tracker.print_status("BASKETBALL API USAGE TODAY")
        collector = ApiBasketballCollector()

        if args.enrich_quarters:
            for api_s in ("2022-2023", "2023-2024"):
                enrich_quarters_from_api(db_path, api_s, tracker, collector)

        if args.import_api_2024 or args.max_boxscores > 0:
            import_api_season_games(db_path, "2024-2025", tracker, collector, max_boxscores=args.max_boxscores)

        tracker.print_status("BASKETBALL API USAGE AFTER RUN")

    print_basketball_summary(db_path)

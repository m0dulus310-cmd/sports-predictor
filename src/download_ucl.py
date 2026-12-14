"""Resumable UEFA Champions League (league ID 2) season downloader.

Shares the same 90/day API request budget (data/api_usage.json) with the daily routine.
Downloads only the main competition stages (League Phase, Knockout Play-offs,
Round of 16, Quarter-finals, Semi-finals, Final), settles strictly on 90 minutes,
normalizes team names to link with domestic clubs, and assigns knockout leg numbers.

Usage:
    python src/download_ucl.py --season 2024         # Download / resume 2024-25 season
    python src/download_ucl.py --status              # Show progress without using requests
"""

import json
import math
import os
import sys
from typing import Dict, List, Optional

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)
sys.path.insert(0, os.path.join(PROJECT_ROOT, "src"))

from src.core.daily_log import sanitize_secrets
from src.core.json_safe import to_json_safe
from src.core.usage_tracker import ApiUsageTracker
from src.db.models import Match, get_session, init_db
from src.download_upcoming import DAILY_LIMIT, USAGE_FILE
from src.sports.football.collectors.api_football import (
    ApiFootballCollector,
    assign_knockout_legs,
    parse_fixture_data,
    parse_ucl_round,
)
from src.sports.football.stats.compute_stats import TeamStatsCalculator

UCL_LEAGUE_ID = 2
UCL_STATE_FILE = os.path.join(PROJECT_ROOT, "data", "ucl_download_state.json")
DAILY_ROUTINE_RESERVE = 15  # Reserve ~15 req/day for daily fixtures + odds


def load_ucl_state(state_file: str = UCL_STATE_FILE) -> Dict:
    if os.path.exists(state_file):
        try:
            with open(state_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {"active_season": None, "seasons": {}}


def save_ucl_state(state: Dict, state_file: str = UCL_STATE_FILE):
    os.makedirs(os.path.dirname(state_file), exist_ok=True)
    with open(state_file, "w", encoding="utf-8") as f:
        json.dump(to_json_safe(state), f, indent=2)


def _get_cached_or_fetch_season_fixtures(
    season: int,
    tracker: ApiUsageTracker,
    collector: Optional[ApiFootballCollector] = None,
    cache_dir: str = os.path.join(PROJECT_ROOT, "data"),
) -> Optional[List[Dict]]:
    cache_path = os.path.join(cache_dir, f"ucl_fixtures_{season}.json")
    if os.path.exists(cache_path):
        with open(cache_path, "r", encoding="utf-8") as f:
            return json.load(f)

    if not tracker.can_make_request(1):
        return None

    collector = collector or ApiFootballCollector()
    data = collector._get("/fixtures", params={"league": UCL_LEAGUE_ID, "season": int(season)})
    tracker.record_request(1)
    if not data or not data.get("response"):
        return None

    resp = data["response"]
    os.makedirs(cache_dir, exist_ok=True)
    with open(cache_path, "w", encoding="utf-8") as f:
        json.dump(to_json_safe(resp), f)
    return resp


def _filter_main_stage_completed(fixtures: List[Dict]) -> List[Dict]:
    """Keep completed fixtures in the 6 main Champions League stages."""
    selected = []
    for fx in fixtures:
        raw_round = (fx.get("league") or {}).get("round")
        if parse_ucl_round(raw_round) is None:
            continue
        status = ((fx.get("fixture") or {}).get("status") or {}).get("short")
        if status not in ("FT", "AET", "PEN"):
            continue
        selected.append(fx)
    selected.sort(key=lambda x: ((x.get("fixture") or {}).get("date") or "", (x.get("fixture") or {}).get("id") or 0))
    return selected


def download_ucl_season(
    season: int,
    db_path: str = None,
    max_requests: Optional[int] = None,
    usage_file: str = USAGE_FILE,
    daily_limit: int = DAILY_LIMIT,
    state_file: str = UCL_STATE_FILE,
    cache_dir: str = os.path.join(PROJECT_ROOT, "data"),
    collector: Optional[ApiFootballCollector] = None,
) -> Dict:
    """Resumable download for one approved Champions League season within the 90/day limit."""
    db_path = db_path or os.path.join(PROJECT_ROOT, "data", "matches.db")
    init_db(db_path)

    tracker = ApiUsageTracker(usage_file=usage_file, daily_limit=daily_limit)
    requests_before = tracker.get_today_usage()

    fixtures = _get_cached_or_fetch_season_fixtures(
        season=season,
        tracker=tracker,
        collector=collector,
        cache_dir=cache_dir,
    )
    if fixtures is None:
        return {
            "season": int(season),
            "saved": 0,
            "total": 0,
            "newly_saved": 0,
            "remaining_matches": 0,
            "days_left": 0,
            "requests_used": tracker.get_today_usage() - requests_before,
            "limit_reached": not tracker.can_make_request(1),
            "complete": False,
            "error": "Could not load UCL fixture list (daily limit reached or API error).",
        }

    main_fixtures = _filter_main_stage_completed(fixtures)
    total_target = len(main_fixtures)

    session = get_session(db_path)
    existing_ids = {
        r[0]
        for r in session.query(Match.external_id)
        .filter(Match.league == "Champions League")
        .all()
    }
    existing_keys = {
        (r[0], r[1], r[2])
        for r in session.query(Match.match_date, Match.home_team, Match.away_team)
        .filter(Match.league == "Champions League")
        .all()
    }

    pending = []
    for fx in main_fixtures:
        fid = str((fx.get("fixture") or {}).get("id") or "")
        if not fid or fid in existing_ids:
            continue
        parsed_preview = parse_fixture_data(fx, None)
        m_key = (parsed_preview["match_date"], parsed_preview["home_team"], parsed_preview["away_team"])
        if parsed_preview["match_date"] and m_key in existing_keys:
            continue
        pending.append(fx)

    newly_saved = 0
    errors = []
    budget_left = tracker.get_remaining() if max_requests is None else min(tracker.get_remaining(), max_requests)

    if pending and budget_left > 0:
        collector = collector or ApiFootballCollector()
        for fx in pending:
            if budget_left <= 0 or not tracker.can_make_request(1):
                break
            fid = int(fx["fixture"]["id"])
            stats = collector.get_fixture_statistics(fid)
            tracker.record_request(1)
            budget_left -= 1

            if stats is None and getattr(collector, "last_error", None):
                err = sanitize_secrets(collector.last_error)
                errors.append(err)
                if "request limit" in err.lower():
                    break

            parsed = parse_fixture_data(fx, stats)
            parsed["league"] = "Champions League"
            parsed["season"] = str(season)

            try:
                session.add(Match(**parsed))
                session.commit()
                newly_saved += 1
                existing_ids.add(parsed["external_id"])
                if newly_saved % 15 == 0 or newly_saved == len(pending):
                    print(
                        f"  [UCL {season}] +{newly_saved} saved this run "
                        f"({total_target - len(pending) + newly_saved} of {total_target} total)"
                    )
            except Exception as exc:
                session.rollback()
                errors.append(sanitize_secrets(f"Failed saving UCL fixture {fid}: {exc}"))

    assign_knockout_legs(session, season=str(season))
    saved_total = (
        session.query(Match)
        .filter(
            Match.league == "Champions League",
            Match.season == str(season),
            Match.stage.isnot(None),
        )
        .count()
    )
    session.close()

    if newly_saved > 0:
        calc = TeamStatsCalculator(db_path)
        calc.compute_all_team_stats()
        calc.close()

    remaining_matches = max(0, total_target - saved_total)
    usable_per_day = max(1, daily_limit - DAILY_ROUTINE_RESERVE)
    days_left = math.ceil(remaining_matches / usable_per_day) if remaining_matches > 0 else 0
    is_complete = total_target > 0 and remaining_matches == 0

    state = load_ucl_state(state_file)
    state.setdefault("seasons", {})[str(season)] = {
        "saved": saved_total,
        "total": total_target,
        "complete": is_complete,
    }
    state["active_season"] = None if is_complete else int(season)
    save_ucl_state(state, state_file)

    requests_used = tracker.get_today_usage() - requests_before

    print(
        f"\n[UCL {season}] Progress: {saved_total} of {total_target} matches saved | "
        f"{remaining_matches} left | Est. {days_left} day(s) remaining | "
        f"API used this batch: {requests_used} ({tracker.get_today_usage()}/{daily_limit} today)"
    )

    return {
        "season": int(season),
        "saved": saved_total,
        "total": total_target,
        "newly_saved": newly_saved,
        "remaining_matches": remaining_matches,
        "days_left": days_left,
        "requests_used": requests_used,
        "used_today": tracker.get_today_usage(),
        "daily_limit": daily_limit,
        "limit_reached": not tracker.can_make_request(1),
        "complete": is_complete,
        "errors": errors,
    }


def resume_active_ucl_download(
    db_path: str = None,
    usage_file: str = USAGE_FILE,
    daily_limit: int = DAILY_LIMIT,
    state_file: str = UCL_STATE_FILE,
) -> Optional[Dict]:
    """Resume whichever single UCL season was explicitly approved, or return None."""
    state = load_ucl_state(state_file)
    active = state.get("active_season")
    if not active:
        return None
    return download_ucl_season(
        season=int(active),
        db_path=db_path,
        usage_file=usage_file,
        daily_limit=daily_limit,
        state_file=state_file,
    )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Resumable Champions League season downloader")
    parser.add_argument("--season", type=int, default=None, help="Approved UCL season start year (e.g. 2024)")
    parser.add_argument("--max-requests", type=int, default=None, help="Max API requests for this run")
    parser.add_argument("--status", action="store_true", help="Print current UCL download state only")
    args = parser.parse_args()

    if args.status:
        print(json.dumps(to_json_safe(load_ucl_state()), indent=2))
    elif args.season is not None:
        download_ucl_season(season=args.season, max_requests=args.max_requests)
    else:
        res = resume_active_ucl_download()
        if res is None:
            print("No active Champions League season queued for download.")

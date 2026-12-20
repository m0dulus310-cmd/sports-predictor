"""90-minute Odds Refresh Engine, Budget Stretching, Snapshot Storage & Compaction.

Rules:
- Visitors NEVER trigger provider API requests (CLI / scheduler only).
- Dedicated daily odds budget (default 40) + per-run cap (default 5), inside global 90/day limit.
- Only refreshes unstarted games starting within the next 24 hours in Full stats /
  Active, favourite, or most-opened leagues, sorted by nearest kick-off.
- Automatically stretches the interval when remaining odds budget is low.
- Cross-process lock file prevents overlapping runs.
- Stores timestamped OddsSnapshot rows (opening, closing, and 7-day history, then compacts).
- Never prints or logs secrets.
"""

import json
import math
import os
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from typing import Callable, Dict, List, Optional, Tuple

from src.core.daily_log import sanitize_secrets
from src.core.json_safe import to_json_safe
from src.core.settings import get_settings
from src.core.usage_tracker import ApiUsageTracker
from src.db.models import LeagueRegistry, Match, OddsSnapshot, get_session, init_db
from src.download_upcoming import (
    DAILY_LIMIT,
    USAGE_FILE,
    _apply_odds_to_match,
)


def _utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)
from src.sports.football.collectors.api_football import ApiFootballCollector, parse_odds_response

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFAULT_ODDS_STATE_FILE = os.path.join(PROJECT_ROOT, "data", "odds_budget_state.json")
DEFAULT_ODDS_LOCK_FILE = os.path.join(PROJECT_ROOT, "data", "odds_refresh.lock")
WAT_TZ = timezone(timedelta(hours=1))
FINISHED_OR_STARTED_STATUSES = {
    "FT", "AET", "PEN", "AWD", "WO", "ABD",
    "1H", "HT", "2H", "ET", "BT", "P", "LIVE", "INT",
}

MARKET_FIELDS = {
    "match_winner": ("home_odds", "draw_odds", "away_odds"),
    "double_chance": ("dc_1x_odds", "dc_x2_odds", "dc_12_odds"),
    "over_under_25": ("over_25_odds", "under_25_odds"),
    "btts": ("btts_yes_odds", "btts_no_odds"),
}


def calculate_odds_budget_plan(
    matches_count: int = 25,
    pages_per_date: int = 4,
    interval_minutes: int = 90,
    global_daily_limit: int = 90,
    odds_daily_budget: int = 40,
    other_needs_requests: int = 50,
) -> Dict:
    """Calculate exact daily API request cost for odds refreshes vs limits."""
    refreshes_per_day = max(1, int(1440 // max(1, int(interval_minutes))))
    unfiltered_per_refresh = max(1, int(pages_per_date))
    unfiltered_daily = unfiltered_per_refresh * refreshes_per_day
    per_fixture_daily = max(0, int(matches_count)) * refreshes_per_day
    fits_unfiltered = (unfiltered_daily + other_needs_requests) <= global_daily_limit
    safe_refreshes_at_budget = max(0, int(odds_daily_budget // max(1, unfiltered_per_refresh)))
    return {
        "interval_minutes": int(interval_minutes),
        "refreshes_per_day": refreshes_per_day,
        "unfiltered_per_refresh": unfiltered_per_refresh,
        "unfiltered_daily_requests": unfiltered_daily,
        "per_fixture_daily_requests": per_fixture_daily,
        "global_daily_limit": int(global_daily_limit),
        "other_needs_requests": int(other_needs_requests),
        "odds_daily_budget": int(odds_daily_budget),
        "fits_unfiltered": fits_unfiltered,
        "safe_refreshes_at_budget": safe_refreshes_at_budget,
    }


def format_odds_freshness(
    odds_updated_at: Optional[datetime],
    now_dt: Optional[datetime] = None,
    stale_hours: float = 3.0,
) -> Dict:
    """Format 'Odds updated at HH:MM' (WAT), age, and >3h stale warning."""
    if odds_updated_at is None:
        return {
            "has_timestamp": False,
            "label": "Odds update time unavailable",
            "age_hours": None,
            "is_stale": False,
            "stale_warning": None,
        }
    ref_now = now_dt or _utc_now_naive()
    age_sec = max(0.0, (ref_now - odds_updated_at).total_seconds())
    age_hours = age_sec / 3600.0
    age_mins = int(round(age_sec / 60.0))
    wat_dt = odds_updated_at.replace(tzinfo=timezone.utc).astimezone(WAT_TZ)
    hhmm = wat_dt.strftime("%H:%M")
    if age_mins < 60:
        age_txt = f"{age_mins}m ago"
    else:
        age_txt = f"{age_hours:.1f}h ago"
    is_stale = age_hours > float(stale_hours)
    return {
        "has_timestamp": True,
        "label": f"Odds updated at {hhmm} WAT ({age_txt})",
        "age_hours": round(age_hours, 2),
        "is_stale": is_stale,
        "stale_warning": "Odds may be out of date" if is_stale else None,
    }


@contextmanager
def odds_refresh_lock(lock_file: str = DEFAULT_ODDS_LOCK_FILE, stale_lock_seconds: int = 900):
    """Cross-process atomic lock file so two odds refreshes never overlap."""
    os.makedirs(os.path.dirname(lock_file), exist_ok=True)
    if os.path.exists(lock_file):
        try:
            age = datetime.now().timestamp() - os.path.getmtime(lock_file)
            if age > stale_lock_seconds:
                os.remove(lock_file)
        except OSError:
            pass

    fd = None
    try:
        fd = os.open(lock_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, f"{os.getpid()}:{datetime.now(timezone.utc).isoformat()}".encode("utf-8"))
    except FileExistsError:
        yield False
        return
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass

    try:
        yield True
    finally:
        try:
            if os.path.exists(lock_file):
                os.remove(lock_file)
        except OSError:
            pass


def load_odds_refresh_state(state_file: str = DEFAULT_ODDS_STATE_FILE) -> Dict:
    if os.path.exists(state_file):
        try:
            with open(state_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                data.setdefault("daily_odds_requests", {})
                data.setdefault("runs", [])
                data.setdefault("last_refresh_at", None)
                return data
        except Exception:
            pass
    return {"daily_odds_requests": {}, "runs": [], "last_refresh_at": None}


def _save_odds_refresh_state(state: Dict, state_file: str = DEFAULT_ODDS_STATE_FILE) -> None:
    os.makedirs(os.path.dirname(state_file), exist_ok=True)
    state["runs"] = (state.get("runs") or [])[-30:]
    with open(state_file, "w", encoding="utf-8") as f:
        json.dump(to_json_safe(state), f, indent=2)


def compute_effective_interval(
    base_interval_minutes: int,
    remaining_odds_budget: int,
    est_requests_per_run: int,
    now_dt: Optional[datetime] = None,
) -> Tuple[int, bool]:
    """Stretch refresh interval automatically if remaining odds budget cannot sustain base_interval."""
    base = max(15, int(base_interval_minutes))
    if remaining_odds_budget <= 0:
        return base, False
    ref_now = now_dt or _utc_now_naive()
    end_of_day = datetime(ref_now.year, ref_now.month, ref_now.day, 23, 59, 59)
    mins_left = max(base, (end_of_day - ref_now).total_seconds() / 60.0)
    runs_needed_at_base = max(1, int(math.ceil(mins_left / base)))
    est_cost = max(1, int(est_requests_per_run))
    runs_affordable = max(1, int(remaining_odds_budget // est_cost))
    if runs_affordable >= runs_needed_at_base:
        return base, False
    stretched = max(base, int(math.ceil(mins_left / runs_affordable)))
    return stretched, (stretched > base)


def select_eligible_odds_matches(
    session,
    now_dt: Optional[datetime] = None,
    horizon_hours: int = 24,
    top_opened_limit: int = 10,
) -> List[Match]:
    """Select unstarted matches within next 24h in Full stats, favourite, or most-opened leagues."""
    ref_now = now_dt or _utc_now_naive()
    horizon_end = ref_now + timedelta(hours=int(horizon_hours))

    reg_rows = session.query(LeagueRegistry).all()
    eligible_leagues = set()
    if reg_rows:
        opened_sorted = sorted(
            [r for r in reg_rows if (r.open_count or 0) > 0 or (r.search_count or 0) > 0],
            key=lambda r: ((r.open_count or 0) + (r.search_count or 0)),
            reverse=True,
        )[:top_opened_limit]
        opened_names = {r.name for r in opened_sorted}
        for r in reg_rows:
            if (
                r.status in ("Full stats", "Active")
                or (r.fav_count or 0) > 0
                or (r.manual_priority or 0) > 0
                or r.name in opened_names
            ):
                eligible_leagues.add(r.name)

    candidates = (
        session.query(Match)
        .filter(
            Match.home_score.is_(None),
            Match.match_date >= (ref_now - timedelta(days=1)).date(),
            Match.match_date <= (horizon_end + timedelta(days=1)).date(),
        )
        .order_by(Match.kickoff_utc.asc(), Match.match_date.asc(), Match.id.asc())
        .all()
    )

    eligible: List[Match] = []
    for m in candidates:
        status = (m.fixture_status or "NS").upper()
        if status in FINISHED_OR_STARTED_STATUSES:
            continue
        k_utc = m.kickoff_utc
        if k_utc is None and m.match_date is not None:
            k_utc = datetime(m.match_date.year, m.match_date.month, m.match_date.day, 12, 0, 0)
        if k_utc is None:
            continue
        if not (ref_now < k_utc <= horizon_end):
            continue
        if eligible_leagues and m.league not in eligible_leagues:
            continue
        eligible.append(m)

    eligible.sort(
        key=lambda m: (
            m.kickoff_utc or datetime(m.match_date.year, m.match_date.month, m.match_date.day, 12, 0, 0),
            m.id,
        )
    )
    return eligible


def save_odds_snapshots(
    session,
    match: Match,
    odds_dict: Optional[Dict],
    fetched_at: datetime,
    provider: str = "api-football",
    bookmaker: str = "preferred",
) -> int:
    """Persist timestamped OddsSnapshot rows per market, maintaining opening & closing flags."""
    if not odds_dict:
        return 0
    saved = 0
    snap_dt = fetched_at.replace(microsecond=0)
    for market, fields in MARKET_FIELDS.items():
        market_payload = {f: odds_dict[f] for f in fields if odds_dict.get(f) is not None}
        if not market_payload:
            continue

        existing = (
            session.query(OddsSnapshot)
            .filter_by(
                match_id=match.id,
                provider=provider,
                bookmaker=bookmaker,
                market=market,
                fetched_at=snap_dt,
            )
            .first()
        )
        if existing is not None:
            continue

        prev_snaps = (
            session.query(OddsSnapshot)
            .filter_by(match_id=match.id, provider=provider, bookmaker=bookmaker, market=market)
            .order_by(OddsSnapshot.fetched_at.asc())
            .all()
        )
        is_opening = 1 if not prev_snaps else 0
        for ps in prev_snaps:
            if ps.is_closing:
                ps.is_closing = 0

        snap = OddsSnapshot(
            match_id=match.id,
            external_id=str(match.external_id or ""),
            provider=provider,
            bookmaker=bookmaker,
            market=market,
            odds_json=json.dumps(market_payload, sort_keys=True),
            fetched_at=snap_dt,
            snapshot_date=snap_dt.date(),
            is_opening=is_opening,
            is_closing=1,
        )
        session.add(snap)
        saved += 1

    if saved > 0:
        match.odds_updated_at = snap_dt
    return saved


def compact_old_odds_snapshots(
    session,
    retain_days: int = 7,
    now_dt: Optional[datetime] = None,
) -> int:
    """Delete intermediate snapshots older than retain_days while preserving opening & closing."""
    cutoff = (now_dt or _utc_now_naive()) - timedelta(days=int(retain_days))
    deleted = (
        session.query(OddsSnapshot)
        .filter(
            OddsSnapshot.fetched_at < cutoff,
            OddsSnapshot.is_opening == 0,
            OddsSnapshot.is_closing == 0,
        )
        .delete(synchronize_session=False)
    )
    return int(deleted or 0)


def run_odds_refresh(
    db_path: str,
    collector=None,
    usage_file: str = USAGE_FILE,
    state_file: str = DEFAULT_ODDS_STATE_FILE,
    lock_file: str = DEFAULT_ODDS_LOCK_FILE,
    daily_limit: int = DAILY_LIMIT,
    odds_daily_budget: Optional[int] = None,
    per_run_cap: Optional[int] = None,
    interval_minutes: Optional[int] = None,
    now_dt: Optional[datetime] = None,
    force: bool = False,
) -> Dict:
    """Run a single budget-safe, lock-protected odds refresh."""
    settings = get_settings()
    base_interval = int(interval_minutes or settings.ODDS_REFRESH_INTERVAL_MINUTES)
    odds_budget = int(odds_daily_budget if odds_daily_budget is not None else settings.ODDS_DAILY_BUDGET)
    run_cap = int(per_run_cap if per_run_cap is not None else settings.ODDS_PER_RUN_CAP)
    ref_now = (now_dt or _utc_now_naive()).replace(microsecond=0)
    today_str = ref_now.date().isoformat()

    with odds_refresh_lock(lock_file=lock_file) as acquired:
        if not acquired:
            return {
                "status": "skipped_locked",
                "requests_used": 0,
                "games_updated": 0,
                "snapshots_saved": 0,
                "interval_stretched": False,
                "effective_interval_minutes": base_interval,
                "odds_budget_remaining": odds_budget,
            }

        init_db(db_path)
        state = load_odds_refresh_state(state_file)
        odds_used_today = int(state.get("daily_odds_requests", {}).get(today_str, 0))
        odds_remaining = max(0, odds_budget - odds_used_today)

        tracker = ApiUsageTracker(usage_file, daily_limit=daily_limit)
        global_remaining = tracker.get_remaining()
        effective_budget = min(odds_remaining, global_remaining)

        session = get_session(db_path)
        try:
            eligible = select_eligible_odds_matches(session, now_dt=ref_now, horizon_hours=24)
            if not eligible:
                rec = {
                    "timestamp": ref_now.strftime("%Y-%m-%d %H:%M:%S"),
                    "status": "skipped_no_games",
                    "requests_used": 0,
                    "games_updated": 0,
                    "snapshots_saved": 0,
                    "interval_stretched": False,
                    "effective_interval_minutes": base_interval,
                    "odds_budget_remaining": odds_remaining,
                    "error": None,
                }
                state.setdefault("runs", []).append(rec)
                _save_odds_refresh_state(state, state_file)
                return rec

            est_cost = min(run_cap, max(1, len(eligible)))
            eff_interval, stretched = compute_effective_interval(
                base_interval, effective_budget, est_cost, now_dt=ref_now
            )

            last_iso = state.get("last_refresh_at")
            if last_iso and not force:
                try:
                    last_dt = datetime.fromisoformat(last_iso)
                    elapsed_min = (ref_now - last_dt).total_seconds() / 60.0
                    if elapsed_min < eff_interval:
                        rec = {
                            "timestamp": ref_now.strftime("%Y-%m-%d %H:%M:%S"),
                            "status": "skipped_interval",
                            "requests_used": 0,
                            "games_updated": 0,
                            "snapshots_saved": 0,
                            "interval_stretched": stretched,
                            "effective_interval_minutes": eff_interval,
                            "odds_budget_remaining": odds_remaining,
                            "error": None,
                        }
                        state.setdefault("runs", []).append(rec)
                        _save_odds_refresh_state(state, state_file)
                        return rec
                except ValueError:
                    pass

            if effective_budget <= 0:
                rec = {
                    "timestamp": ref_now.strftime("%Y-%m-%d %H:%M:%S"),
                    "status": "budget_exhausted",
                    "requests_used": 0,
                    "games_updated": 0,
                    "snapshots_saved": 0,
                    "interval_stretched": True,
                    "effective_interval_minutes": eff_interval,
                    "odds_budget_remaining": 0,
                    "error": "Daily odds budget reached",
                }
                state.setdefault("runs", []).append(rec)
                _save_odds_refresh_state(state, state_file)
                return rec

            if collector is None:
                api_key = settings.get_football_api_key()
                if not api_key:
                    raise RuntimeError("FOOTBALL_API_KEY is not configured.")
                collector = ApiFootballCollector(api_key)

            allowed_this_run = min(run_cap, effective_budget)
            requests_used = 0
            games_updated = 0
            snapshots_saved = 0
            errors: List[str] = []

            for m in eligible:
                if requests_used >= allowed_this_run or not tracker.can_make_request(1):
                    break
                try:
                    ext_id = int(m.external_id)
                except (TypeError, ValueError):
                    continue
                try:
                    items = collector.get_fixture_odds(ext_id)
                    tracker.record_request(1)
                    requests_used += 1
                    parsed = parse_odds_response(items or [])
                    odds_dict = parsed.get(str(m.external_id))
                    if odds_dict:
                        _apply_odds_to_match(m, odds_dict)
                        snaps = save_odds_snapshots(session, m, odds_dict, fetched_at=ref_now)
                        if snaps > 0:
                            games_updated += 1
                            snapshots_saved += snaps
                except Exception as exc:
                    errors.append(sanitize_secrets(str(exc)))

            compacted = compact_old_odds_snapshots(session, retain_days=7, now_dt=ref_now)
            session.commit()

            new_used_today = odds_used_today + requests_used
            state.setdefault("daily_odds_requests", {})[today_str] = new_used_today
            state["last_refresh_at"] = ref_now.isoformat()
            rec = {
                "timestamp": ref_now.strftime("%Y-%m-%d %H:%M:%S"),
                "status": "ok" if not errors else "partial",
                "requests_used": requests_used,
                "games_updated": games_updated,
                "snapshots_saved": snapshots_saved,
                "compacted": compacted,
                "interval_stretched": stretched,
                "effective_interval_minutes": eff_interval,
                "odds_budget_remaining": max(0, odds_budget - new_used_today),
                "error": "; ".join(errors) if errors else None,
            }
            state.setdefault("runs", []).append(rec)
            _save_odds_refresh_state(state, state_file)
            return rec
        finally:
            session.close()

"""Global worldwide football fixture sync, auto-registration, and popularity ranking.

Key guarantees:
- 1 API request per date fetches ALL worldwide fixtures & scores.
- Auto-registers any new league into LeagueRegistry (excluding youth/reserve/amateur/women by default).
- Auto-registers every club into TeamRegistry keyed by permanent api_team_id so same-name clubs
  in different countries never merge.
- Never duplicates matches (keyed by external_id='api_<fixture_id>') and never exceeds SmartScheduler budget.
"""

from datetime import date, datetime, timedelta, timezone
from typing import Callable, Dict, List, Optional

import requests

from src.core.league_registry import country_badge, infer_region, is_excluded_competition
from src.core.settings import reload_settings
from src.core.smart_scheduler import SmartScheduler
from src.db.models import LeagueRegistry, Match, TeamRegistry, get_session, init_db
from src.sports.football.importers.team_matcher import VOID_STATUSES

API_FOOTBALL_FIXTURES_URL = "https://v3.football.api-sports.io/fixtures"


def _upsert_team(session, api_team_id: Optional[int], name: str, country: str, league_api_id: Optional[int]) -> str:
    """Register team by permanent api_team_id and disambiguate same-name clubs across countries."""
    if not name:
        return name
    if api_team_id is not None:
        existing = session.query(TeamRegistry).filter(TeamRegistry.api_team_id == int(api_team_id)).first()
        if existing:
            existing.name = name
            if country:
                existing.country = country
            if league_api_id is not None:
                existing.last_league_api_id = int(league_api_id)
            existing.last_seen_at = datetime.now(timezone.utc).replace(tzinfo=None)
        else:
            session.add(
                TeamRegistry(
                    api_team_id=int(api_team_id),
                    name=name,
                    country=country or "",
                    last_league_api_id=int(league_api_id) if league_api_id is not None else None,
                    last_seen_at=datetime.now(timezone.utc).replace(tzinfo=None),
                )
            )
            session.flush()

        clash = (
            session.query(TeamRegistry)
            .filter(
                TeamRegistry.name == name,
                TeamRegistry.api_team_id != int(api_team_id),
                TeamRegistry.country != (country or ""),
            )
            .first()
        )
        if clash and country:
            return f"{name} ({country})"
    return name


def ingest_global_fixtures_payload(fixtures: List[Dict], db_path: Optional[str] = None) -> Dict[str, int]:
    """Ingest a list of API-Football /fixtures items into Match, LeagueRegistry, and TeamRegistry."""
    init_db(db_path)
    session = get_session(db_path)
    added = 0
    updated = 0
    new_leagues = 0
    try:
        for item in fixtures or []:
            fix = item.get("fixture") or {}
            lg = item.get("league") or {}
            teams = item.get("teams") or {}
            goals = item.get("goals") or {}
            score = item.get("score") or {}

            fid = fix.get("id")
            lg_id = lg.get("id")
            lg_name = (lg.get("name") or "").strip()
            country = (lg.get("country") or "").strip()
            if not fid or not lg_id or not lg_name:
                continue

            # 1. Auto-register league if unseen
            reg = session.query(LeagueRegistry).filter(LeagueRegistry.api_id == int(lg_id)).first()
            excluded = 1 if is_excluded_competition(lg_name) else 0
            if reg is None:
                reg = LeagueRegistry(
                    api_id=int(lg_id),
                    name=lg_name,
                    country=country,
                    country_code="",
                    region=infer_region(country),
                    league_type="League",
                    current_season=int(lg.get("season") or date.today().year),
                    coverage_tier="scores_only",
                    has_fixtures=1,
                    status="Disabled" if excluded else "Scores only",
                    is_excluded_category=excluded,
                    priority=9 if excluded else 3,
                    matches_saved=0,
                    last_updated=datetime.now(timezone.utc).replace(tzinfo=None),
                )
                session.add(reg)
                session.flush()
                new_leagues += 1

            # Skip saving matches for Disabled leagues (e.g. youth/women unless enabled by admin)
            if reg.status == "Disabled":
                continue

            # 2. Register teams permanently by api_team_id
            h_obj = teams.get("home") or {}
            a_obj = teams.get("away") or {}
            h_id = h_obj.get("id")
            a_id = a_obj.get("id")
            h_name = _upsert_team(session, h_id, (h_obj.get("name") or "").strip(), country, lg_id)
            a_name = _upsert_team(session, a_id, (a_obj.get("name") or "").strip(), country, lg_id)
            if not h_name or not a_name:
                continue

            # 3. Parse UTC kickoff -> Nigeria WAT (UTC+1)
            raw_dt = fix.get("date") or ""
            try:
                utc_dt = datetime.fromisoformat(raw_dt.replace("Z", "+00:00")).astimezone(timezone.utc).replace(tzinfo=None)
            except Exception:
                utc_dt = datetime.now(timezone.utc).replace(tzinfo=None)
            wat_dt = utc_dt + timedelta(hours=1)

            st_short = ((fix.get("status") or {}).get("short") or "NS").upper()
            ft_score = score.get("fulltime") or {}
            # Always settle on 90-minute regulation score when available
            hs = ft_score.get("home") if ft_score.get("home") is not None else goals.get("home")
            as_ = ft_score.get("away") if ft_score.get("away") is not None else goals.get("away")
            if st_short in VOID_STATUSES or st_short in ("NS", "TBD"):
                hs, as_ = None, None
            ht_score = score.get("halftime") or {}

            ext_id = f"api_{fid}"
            existing = session.query(Match).filter(Match.external_id == ext_id).first()
            if existing:
                existing.fixture_status = st_short
                existing.kickoff_utc = utc_dt
                existing.match_date = wat_dt.date()
                existing.match_time = wat_dt.strftime("%H:%M")
                if hs is not None and as_ is not None:
                    existing.home_score = int(hs)
                    existing.away_score = int(as_)
                if h_id is not None:
                    existing.home_team_api_id = int(h_id)
                if a_id is not None:
                    existing.away_team_api_id = int(a_id)
                updated += 1
            else:
                session.add(
                    Match(
                        external_id=ext_id,
                        league=reg.name,
                        league_api_id=int(lg_id),
                        season=str(lg.get("season") or wat_dt.year),
                        match_date=wat_dt.date(),
                        match_time=wat_dt.strftime("%H:%M"),
                        kickoff_utc=utc_dt,
                        fixture_status=st_short,
                        home_team=h_name,
                        away_team=a_name,
                        home_team_api_id=int(h_id) if h_id is not None else None,
                        away_team_api_id=int(a_id) if a_id is not None else None,
                        home_score=int(hs) if hs is not None else None,
                        away_score=int(as_) if as_ is not None else None,
                        ht_home_score=int(ht_score["home"]) if ht_score.get("home") is not None else None,
                        ht_away_score=int(ht_score["away"]) if ht_score.get("away") is not None else None,
                    )
                )
                reg.matches_saved = int(reg.matches_saved or 0) + 1
                reg.last_updated = datetime.now(timezone.utc).replace(tzinfo=None)
                added += 1

        session.commit()
        return {"added": added, "updated": updated, "new_leagues": new_leagues}
    finally:
        session.close()


def sync_global_date(
    date_str: str,
    db_path: Optional[str] = None,
    scheduler: Optional[SmartScheduler] = None,
    bucket: str = "upcoming",
    http_get: Optional[Callable] = None,
) -> Dict:
    """Fetch ALL worldwide fixtures for a single date (1 request) within SmartScheduler budget."""
    sched = scheduler or SmartScheduler()
    if not sched.can_spend(bucket, 1):
        return {"ok": False, "reason": f"Budget reached for {bucket}.", "added": 0, "updated": 0, "new_leagues": 0}

    key = reload_settings().get_football_api_key()
    getter = http_get or requests.get
    resp = getter(
        API_FOOTBALL_FIXTURES_URL,
        headers={"x-apisports-key": key},
        params={"date": date_str},
        timeout=30,
    )
    sched.record_spend(bucket, 1)
    resp.raise_for_status()
    payload = resp.json()
    errs = payload.get("errors")
    if errs and isinstance(errs, dict) and errs:
        return {"ok": False, "reason": str(errs), "added": 0, "updated": 0, "new_leagues": 0}

    res = ingest_global_fixtures_payload(payload.get("response") or [], db_path=db_path)
    return {"ok": True, **res}


def record_league_popularity(league_name: str, event_type: str, db_path: Optional[str] = None) -> None:
    """Increment aggregate popularity counters (zero personal data stored)."""
    if not league_name or event_type not in ("search", "open", "fav"):
        return
    init_db(db_path)
    session = get_session(db_path)
    try:
        reg = session.query(LeagueRegistry).filter(LeagueRegistry.name == league_name).first()
        if not reg:
            return
        if event_type == "search":
            reg.search_count = int(reg.search_count or 0) + 1
        elif event_type == "open":
            reg.open_count = int(reg.open_count or 0) + 1
        elif event_type == "fav":
            reg.fav_count = int(reg.fav_count or 0) + 1
        session.commit()
    finally:
        session.close()


def update_league_manual_priority(api_id: int, manual_priority: int, db_path: Optional[str] = None) -> bool:
    init_db(db_path)
    session = get_session(db_path)
    try:
        reg = session.query(LeagueRegistry).filter(LeagueRegistry.api_id == int(api_id)).first()
        if not reg:
            return False
        reg.manual_priority = int(manual_priority)
        session.commit()
        return True
    finally:
        session.close()


def get_worldwide_today_grouped(
    db_path: Optional[str],
    target_date: date,
    favorite_leagues: Optional[List[str]] = None,
) -> List[Dict]:
    """Return matches for target_date grouped by country, with favourites first."""
    init_db(db_path)
    session = get_session(db_path)
    fav_set = set(favorite_leagues or [])
    try:
        rows = (
            session.query(Match)
            .filter(Match.match_date == target_date)
            .order_by(Match.match_time.asc(), Match.league.asc(), Match.id.asc())
            .all()
        )
        reg_by_name = {
            r.name: r for r in session.query(LeagueRegistry).all()
        }
        grouped: Dict[str, Dict] = {}
        for m in rows:
            reg = reg_by_name.get(m.league)
            country = reg.country if reg and reg.country else "Other"
            badge = country_badge(country, reg.country_code if reg else "")
            is_fav = m.league in fav_set
            g = grouped.setdefault(
                country,
                {"country": country, "badge": badge, "has_fav": False, "matches": []},
            )
            if is_fav:
                g["has_fav"] = True
            g["matches"].append({
                "match_id": m.id,
                "league": m.league,
                "date": str(m.match_date),
                "kickoff_wat": m.match_time or "TBD",
                "home_team": m.home_team,
                "away_team": m.away_team,
                "home_score": m.home_score,
                "away_score": m.away_score,
                "status": m.fixture_status or "NS",
                "is_fav": is_fav,
                "quality_badge": "Full stats" if (reg and reg.coverage_tier == "full_stats") else "Scores only",
            })
        out = list(grouped.values())
        out.sort(key=lambda x: (0 if x["has_fav"] else 1, -len(x["matches"]), x["country"]))
        return out
    finally:
        session.close()

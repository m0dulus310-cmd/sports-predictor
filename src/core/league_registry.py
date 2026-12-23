"""League Registry & Coverage Manager for Football leagues and cups.

Populates LeagueRegistry from data/league_coverage_cache.json (zero API calls)
and tracks each league's status (Active, Scores only, Pending, Disabled),
coverage flags, seasons imported, matches saved, and request cost.
"""

import json
import os
import re
from datetime import datetime, timezone
from typing import Dict, List, Optional

from src.core.leagues import LEAGUES
from src.db.models import LeagueRegistry, Match, get_session, init_db

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
COVERAGE_CACHE_PATH = os.path.join(PROJECT_ROOT, "data", "league_coverage_cache.json")

EXCLUDED_CATEGORY_PATTERN = re.compile(
    r"\b(women|feminina|feminin|frauen|vrouwen|damallsvenskan|u17|u18|u19|u20|u21|u23|youth|junior|juniors|primavera|reserve|reserves|amateur|oberliga|regional)\b",
    re.IGNORECASE,
)

# Tier 2: Free CSV leagues available from football-data.co.uk
FOOTBALL_DATA_UK_LEAGUES = [
    {"csv_code": "E0", "name": "Premier League", "country": "England", "api_id": 39, "division_tier": 1},
    {"csv_code": "E1", "name": "Championship", "country": "England", "api_id": 40, "division_tier": 2},
    {"csv_code": "E2", "name": "League One", "country": "England", "api_id": 41, "division_tier": 3},
    {"csv_code": "E3", "name": "League Two", "country": "England", "api_id": 42, "division_tier": 4},
    {"csv_code": "EC", "name": "National League", "country": "England", "api_id": 43, "division_tier": 5},
    {"csv_code": "SC0", "name": "Premiership", "country": "Scotland", "api_id": 179, "division_tier": 1},
    {"csv_code": "SC1", "name": "Championship", "country": "Scotland", "api_id": 180, "division_tier": 2},
    {"csv_code": "SC2", "name": "League One", "country": "Scotland", "api_id": 183, "division_tier": 3},
    {"csv_code": "SC3", "name": "League Two", "country": "Scotland", "api_id": 184, "division_tier": 4},
    {"csv_code": "D1", "name": "Bundesliga", "country": "Germany", "api_id": 78, "division_tier": 1},
    {"csv_code": "D2", "name": "2. Bundesliga", "country": "Germany", "api_id": 79, "division_tier": 2},
    {"csv_code": "I1", "name": "Serie A", "country": "Italy", "api_id": 135, "division_tier": 1},
    {"csv_code": "I2", "name": "Serie B", "country": "Italy", "api_id": 136, "division_tier": 2},
    {"csv_code": "SP1", "name": "La Liga", "country": "Spain", "api_id": 140, "division_tier": 1},
    {"csv_code": "SP2", "name": "Segunda División", "country": "Spain", "api_id": 141, "division_tier": 2},
    {"csv_code": "F1", "name": "Ligue 1", "country": "France", "api_id": 61, "division_tier": 1},
    {"csv_code": "F2", "name": "Ligue 2", "country": "France", "api_id": 62, "division_tier": 2},
    {"csv_code": "N1", "name": "Eredivisie", "country": "Netherlands", "api_id": 88, "division_tier": 1},
    {"csv_code": "B1", "name": "Jupiler Pro League", "country": "Belgium", "api_id": 144, "division_tier": 1},
    {"csv_code": "P1", "name": "Primeira Liga", "country": "Portugal", "api_id": 94, "division_tier": 1},
    {"csv_code": "T1", "name": "Süper Lig", "country": "Turkey", "api_id": 203, "division_tier": 1},
    {"csv_code": "G1", "name": "Super League 1", "country": "Greece", "api_id": 197, "division_tier": 1},
]

_KNOWN_TIER_BY_ID = {l["api_id"]: l["division_tier"] for l in FOOTBALL_DATA_UK_LEAGUES}
_KNOWN_TIER_BY_ID.update({
    80: 3,   # Germany 3. Liga
    138: 3,  # Italy Serie C
    435: 3,  # Spain Primera RFEF
    63: 3,   # France National 1
    89: 2,   # Netherlands Eerste Divisie
    95: 2,   # Portugal Liga Portugal 2
    145: 2,  # Belgium Challenger Pro League
    204: 2,  # Turkey 1. Lig
    72: 2,   # Brazil Serie B
    75: 3,   # Brazil Serie C
    255: 2,  # USA USL Championship
    129: 2,  # Argentina Primera Nacional
    99: 2,   # Japan J2 League
    263: 2,  # Mexico Liga de Expansión MX
})


def infer_division_tier(api_id: int, name: str = "", country: str = "") -> int:
    if int(api_id) in _KNOWN_TIER_BY_ID:
        return _KNOWN_TIER_BY_ID[int(api_id)]
    low = (name or "").lower()
    if any(k in low for k in ("national league", "league two", "4. liga", "serie d", "tercera")):
        return 4
    if any(k in low for k in ("league one", "3. liga", "serie c", "primera división rfef", "national 1", "j3 league", "serie c")):
        return 3
    if any(k in low for k in ("championship", "2. bundesliga", "serie b", "segunda", "ligue 2", "eerste divisie", "1. lig", "j2 league", "division 2", "2. division", "primera nacional", "usl championship", "challenger pro")):
        return 2
    return 1

_REGION_MAP = {
    "England": "Europe", "Scotland": "Europe", "Wales": "Europe", "Northern Ireland": "Europe",
    "Ireland": "Europe", "Spain": "Europe", "Germany": "Europe", "Italy": "Europe",
    "France": "Europe", "Netherlands": "Europe", "Portugal": "Europe", "Belgium": "Europe",
    "Turkey": "Europe", "Greece": "Europe", "Austria": "Europe", "Switzerland": "Europe",
    "Denmark": "Europe", "Norway": "Europe", "Sweden": "Europe", "Poland": "Europe",
    "Russia": "Europe", "Ukraine": "Europe", "Croatia": "Europe", "Czech-Republic": "Europe",
    "Romania": "Europe", "Serbia": "Europe", "Europe": "Europe",
    "Brazil": "South America", "Argentina": "South America", "Colombia": "South America",
    "Chile": "South America", "Uruguay": "South America", "Peru": "South America",
    "Ecuador": "South America", "Paraguay": "South America",
    "USA": "North America", "Mexico": "North America", "Canada": "North America",
    "Costa-Rica": "North America",
    "Japan": "Asia", "South-Korea": "Asia", "Saudi-Arabia": "Asia", "China": "Asia",
    "Australia": "Oceania", "New-Zealand": "Oceania",
    "Nigeria": "Africa", "Egypt": "Africa", "Morocco": "Africa", "South-Africa": "Africa",
    "Tunisia": "Africa", "Algeria": "Africa", "Ghana": "Africa", "Kenya": "Africa",
    "World": "International",
}

POPULAR_LEAGUE_IDS = (39, 140, 78, 135, 61, 2, 3, 40, 88, 94, 71, 253)

# Permanent region for continental / international competitions (country is "World" so
# the region must come from the competition itself, never its name alone).
_CONTINENTAL_REGION_BY_API_ID = {
    # Europe (UEFA)
    2: "Europe", 3: "Europe", 4: "Europe", 5: "Europe", 848: "Europe",
    # Africa (CAF)
    6: "Africa", 12: "Africa",
    # South America (CONMEBOL)
    13: "South America",
    # North America (CONCACAF)
    16: "North America", 536: "North America", 808: "North America",
    # Asia (AFC)
    7: "Asia", 17: "Asia", 18: "Asia",
    # World (FIFA / global)
    1: "World", 8: "World", 15: "World",
    # Oceania (OFC)
    27: "Oceania",
}

_CONTINENTAL_CLUB_KEYWORDS = (
    "champions league", "europa league", "conference league", "libertadores",
    "club world cup", "arab club champions cup", "asean club championship",
    "gulf champions league", "concacaf w champions cup", "oceania champions league",
)

_INTERNATIONAL_KEYWORDS = (
    "world cup", "nations league", "africa cup of nations", "asian cup",
    "euro championship", "european championship", "ofc nations cup",
    "concacaf nations league", "asean championship",
)


def competition_type_for(name: str, country: str, cache_type: str) -> str:
    """Explicit competition type: league | cup | continental | international."""
    n = (name or "").lower()
    c = (country or "").strip()
    if c == "World":
        for kw in _CONTINENTAL_CLUB_KEYWORDS:
            if kw in n:
                return "continental"
        for kw in _INTERNATIONAL_KEYWORDS:
            if kw in n:
                return "international"
    return "league" if (cache_type or "League") == "League" else "cup"


def picker_region_for(api_id: int, name: str, country: str, region: str) -> str:
    """Region used to sub-group international & continental competitions."""
    if (country or "").strip() == "World":
        return _CONTINENTAL_REGION_BY_API_ID.get(int(api_id), "World")
    return region or "Other"


PICKER_REGION_ORDER = ["Europe", "Africa", "South America", "North America", "Asia", "Oceania", "World", "Other"]


def picker_region_rank(region: str) -> int:
    try:
        return PICKER_REGION_ORDER.index(region)
    except ValueError:
        return len(PICKER_REGION_ORDER)


def is_continental_competition(competition_type: str, country: str) -> bool:
    return competition_type in ("continental", "international") or (country or "").strip() == "World"


def infer_region(country: str) -> str:
    return _REGION_MAP.get(country or "", "Other")


def country_badge(country: str, country_code: str = "") -> str:
    """Return a clean 2-letter/3-letter country code badge (zero external images)."""
    cc = (country_code or "").strip().upper()
    if cc == "GB-ENG":
        return "ENG"
    if cc == "GB-SCT":
        return "SCO"
    if cc == "GB-WLS":
        return "WAL"
    if cc == "GB-NIR":
        return "NIR"
    if cc and len(cc) >= 2 and "-" not in cc:
        return cc[:3]
    c = (country or "WL").strip()
    if c == "England":
        return "ENG"
    if c == "Scotland":
        return "SCO"
    if c == "Wales":
        return "WAL"
    if c == "World":
        return "INT"
    return c[:3].upper()


def format_league_label(
    name: str,
    country: str = "",
    country_code: str = "",
    with_badge: bool = True,
    division_tier: int = 1,
) -> str:
    """Never identify a league by name alone when country is known; show (tier N) for lower divisions."""
    n = (name or "").strip()
    c = (country or "").strip()
    tier_suffix = f" (tier {int(division_tier)})" if int(division_tier or 1) >= 2 else ""
    if not c:
        return f"{n}{tier_suffix}"
    if with_badge:
        b = country_badge(c, country_code)
        return f"[{b}] {c}: {n}{tier_suffix}"
    return f"{c}: {n}{tier_suffix}"


def is_excluded_competition(name: str) -> bool:
    return bool(EXCLUDED_CATEGORY_PATTERN.search(name or ""))


def sync_league_registry_from_cache(
    db_path: Optional[str] = None,
    cache_path: str = COVERAGE_CACHE_PATH,
) -> Dict[str, int]:
    """Populate/update LeagueRegistry from local coverage cache + active LEAGUES (0 API requests)."""
    init_db(db_path)
    session = get_session(db_path)
    try:
        active_by_id = {l["id"]: l for l in LEAGUES}
        csv_by_id = {l["api_id"]: l for l in FOOTBALL_DATA_UK_LEAGUES}

        # Count saved matches accurately by league_api_id first; legacy NULL rows map ONLY to built-in LEAGUES
        legacy_name_to_id = {l["name"]: int(l["id"]) for l in LEAGUES}
        counts_by_id: Dict[int, int] = {}
        for lg_api_id, lg_name in session.query(Match.league_api_id, Match.league).all():
            resolved_id = int(lg_api_id) if lg_api_id is not None else legacy_name_to_id.get(lg_name)
            if resolved_id is not None:
                counts_by_id[resolved_id] = counts_by_id.get(resolved_id, 0) + 1

        rows = []
        if os.path.exists(cache_path):
            with open(cache_path, "r", encoding="utf-8") as f:
                rows = json.load(f)
        else:
            # Fallback to built-in LEAGUES when cache hasn't been fetched
            for l in LEAGUES:
                rows.append({
                    "id": l["id"],
                    "name": l["name"],
                    "country": l["country"],
                    "country_code": "",
                    "type": "Cup" if "League" not in l["name"] and "Serie" not in l["name"] and "Liga" not in l["name"] else "League",
                    "current_season": 2026,
                    "tier": "full_stats",
                    "fixtures": True,
                    "events": True,
                    "lineups": True,
                    "statistics_fixtures": True,
                    "odds": True,
                    "standings": True,
                })

        added = 0
        updated = 0
        for r in rows:
            api_id = int(r["id"])
            name = str(r.get("name") or "")
            country = str(r.get("country") or "")
            excluded = 1 if is_excluded_competition(name) else 0
            tier = r.get("tier") or "scores_only"
            csv_entry = csv_by_id.get(api_id)
            csv_code = (active_by_id.get(api_id) or {}).get("csv_code") or (csv_entry or {}).get("csv_code")
            comp_type = competition_type_for(name, country, str(r.get("type") or "League"))

            if api_id in active_by_id:
                default_status = "Active" if tier == "full_stats" else "Scores only"
                prio = 1
            elif excluded:
                default_status = "Disabled"
                prio = 9
            elif csv_entry:
                default_status = "Pending"
                prio = 1
            elif api_id in POPULAR_LEAGUE_IDS or tier == "full_stats":
                default_status = "Pending"
                prio = 2
            else:
                default_status = "Pending"
                prio = 3

            existing = session.query(LeagueRegistry).filter(LeagueRegistry.api_id == api_id).first()
            saved_cnt = counts_by_id.get(api_id, 0)
            div_tier = infer_division_tier(api_id, name, country)
            if existing:
                existing.current_season = r.get("current_season") or existing.current_season
                existing.coverage_tier = tier
                existing.division_tier = div_tier
                existing.competition_type = comp_type
                existing.has_events = 1 if r.get("events") else 0
                existing.has_lineups = 1 if r.get("lineups") else 0
                existing.has_stats = 1 if r.get("statistics_fixtures") else 0
                existing.has_odds = 1 if r.get("odds") else 0
                existing.has_standings = 1 if r.get("standings") else 0
                existing.matches_saved = saved_cnt
                updated += 1
            else:
                session.add(
                    LeagueRegistry(
                        api_id=api_id,
                        name=name,
                        country=country,
                        country_code=str(r.get("country_code") or ""),
                        region=infer_region(country),
                        league_type=str(r.get("type") or "League"),
                        competition_type=comp_type,
                        current_season=r.get("current_season"),
                        coverage_tier=tier,
                        has_fixtures=1,
                        has_events=1 if r.get("events") else 0,
                        has_lineups=1 if r.get("lineups") else 0,
                        has_stats=1 if r.get("statistics_fixtures") else 0,
                        has_odds=1 if r.get("odds") else 0,
                        has_standings=1 if r.get("standings") else 0,
                        status=default_status,
                        is_excluded_category=excluded,
                        priority=prio,
                        division_tier=div_tier,
                        csv_code=csv_code,
                        matches_saved=saved_cnt,
                        last_updated=datetime.now(timezone.utc).replace(tzinfo=None) if saved_cnt > 0 else None,
                    )
                )
                added += 1
        session.commit()
        return {"added": added, "updated": updated}
    finally:
        session.close()


def list_registry_leagues(
    db_path: Optional[str] = None,
    status_filter: Optional[str] = None,
    include_excluded: bool = False,
) -> List[Dict]:
    init_db(db_path)
    session = get_session(db_path)
    try:
        q = session.query(LeagueRegistry)
        if status_filter and status_filter != "All":
            q = q.filter(LeagueRegistry.status == status_filter)
        if not include_excluded:
            q = q.filter(LeagueRegistry.is_excluded_category == 0)
        rows = q.order_by(LeagueRegistry.priority.asc(), LeagueRegistry.country.asc(), LeagueRegistry.name.asc()).all()
        return [
            {
                "api_id": r.api_id,
                "name": r.name,
                "country": r.country,
                "country_code": country_badge(r.country, r.country_code),
                "region": r.region,
                "competition_type": r.competition_type,
                "coverage_tier": r.coverage_tier,
                "quality_badge": "Full stats" if r.coverage_tier == "full_stats" else ("Scores only" if r.coverage_tier == "scores_only" else "Minimal"),
                "status": r.status,
                "is_excluded": bool(r.is_excluded_category),
                "priority": r.priority,
                "csv_code": r.csv_code,
                "current_season": r.current_season,
                "seasons_imported": json.loads(r.seasons_imported or "[]"),
                "matches_saved": int(r.matches_saved or 0),
                "request_cost": int(r.request_cost or 0),
                "last_updated": r.last_updated,
            }
            for r in rows
        ]
    finally:
        session.close()


def update_league_status(api_id: int, new_status: str, db_path: Optional[str] = None) -> bool:
    if new_status not in ("Active", "Scores only", "Pending", "Disabled"):
        raise ValueError(f"Unsupported league status: {new_status}")
    init_db(db_path)
    session = get_session(db_path)
    try:
        row = session.query(LeagueRegistry).filter(LeagueRegistry.api_id == int(api_id)).first()
        if not row:
            return False
        row.status = new_status
        session.commit()
        return True
    finally:
        session.close()


def get_picker_leagues(
    db_path: Optional[str] = None,
    search_query: str = "",
    only_with_data: bool = True,
    favorite_api_ids: Optional[List[int]] = None,
    show_empty: bool = False,
) -> List[Dict]:
    """Fast league picker feed keyed by api_id.

    Group order: Favourites, Popular, International & continental competitions
    (sub-grouped by permanent region with a globe label), then Region · Country.

    Competitions with saved matches are never hidden. Competitions with no saved
    matches are shown only when ``show_empty`` is true and are marked 'Data loading'.
    """
    init_db(db_path)
    session = get_session(db_path)
    fav_set = {int(x) for x in (favorite_api_ids or [])}
    try:
        q = session.query(LeagueRegistry).filter(LeagueRegistry.status != "Disabled")
        # Never hide a competition that has saved matches. No-data competitions are
        # included only when show_empty is requested.
        if show_empty:
            pass
        elif only_with_data:
            q = q.filter(LeagueRegistry.matches_saved > 0)
        if search_query and search_query.strip():
            term = f"%{search_query.strip()}%"
            q = q.filter(
                (LeagueRegistry.name.ilike(term))
                | (LeagueRegistry.country.ilike(term))
                | (LeagueRegistry.region.ilike(term))
            )
        rows = q.order_by(LeagueRegistry.priority.asc(), LeagueRegistry.country.asc(), LeagueRegistry.name.asc()).all()
        items = []
        for r in rows:
            saved = int(r.matches_saved or 0)
            limited = (0 < saved < 20)
            div_tier = int(getattr(r, "division_tier", 1) or 1)
            b = country_badge(r.country, r.country_code)
            q_badge = "Full stats" if r.coverage_tier == "full_stats" else ("Scores only" if r.coverage_tier == "scores_only" else "Minimal")
            comp_type = getattr(r, "competition_type", "league") or "league"
            is_continental = is_continental_competition(comp_type, r.country)
            region = picker_region_for(r.api_id, r.name, r.country, r.region)
            data_loading = saved == 0
            lim_txt = " · Data loading" if data_loading else (" · Limited data" if limited else "")
            short_lbl = format_league_label(r.name, r.country, r.country_code, with_badge=False, division_tier=div_tier)
            if is_continental:
                globe = "🌍"
                short_lbl = f"{globe} {region}: {r.name}"
                disp_lbl = f"{short_lbl} · {q_badge}{lim_txt}"
            else:
                disp_lbl = f"{format_league_label(r.name, r.country, r.country_code, with_badge=True, division_tier=div_tier)} · {q_badge}{lim_txt}"
            is_fav = r.api_id in fav_set
            is_pop = r.api_id in POPULAR_LEAGUE_IDS
            if is_fav:
                group_name, group_order, region_rank = "Favourites", 0, 0
                sort_region, sort_country = "", ""
            elif is_pop:
                group_name, group_order, region_rank = "Popular", 1, 0
                sort_region, sort_country = "", ""
            elif is_continental:
                group_name = f"🌍 International & continental — {region}"
                group_order, region_rank = 2, picker_region_rank(region)
                sort_region, sort_country = region, ""
            else:
                group_name = f"{r.region} · {r.country}"
                group_order, region_rank = 3, 0
                sort_region, sort_country = r.region, r.country
            items.append({
                "api_id": r.api_id,
                "name": r.name,
                "country": r.country,
                "badge": b,
                "region": region,
                "division_tier": div_tier,
                "short_label": short_lbl,
                "display_label": disp_lbl,
                "quality_badge": q_badge,
                "limited_data": limited,
                "data_loading": data_loading,
                "is_favorite": is_fav,
                "is_popular": is_pop,
                "is_continental": is_continental,
                "competition_type": comp_type,
                "group": group_name,
                "group_order": group_order,
                "region_rank": region_rank,
                "sort_region": sort_region,
                "sort_country": sort_country,
                "matches_saved": saved,
                "status": r.status,
            })
        items.sort(
            key=lambda x: (
                x["group_order"],
                x["region_rank"],
                1 if x["limited_data"] else 0,
                1 if x["data_loading"] else 0,
                x["sort_region"],
                x["sort_country"],
                x["division_tier"],
                x["name"],
            )
        )
        return items
    finally:
        session.close()


def get_league_display_map(db_path: Optional[str] = None) -> Dict[str, str]:
    """Map built-in/active league names to Country: League labels for cards & history."""
    from src.core.leagues import LEAGUES
    out: Dict[str, str] = {}
    for l in LEAGUES:
        out[l["name"]] = format_league_label(l["name"], l["country"], with_badge=True)
    init_db(db_path)
    session = get_session(db_path)
    try:
        for r in session.query(LeagueRegistry).filter(LeagueRegistry.status.in_(("Active", "Scores only"))).all():
            if r.name not in out:
                out[r.name] = format_league_label(r.name, r.country, r.country_code, with_badge=True)
    finally:
        session.close()
    return out

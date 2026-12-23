"""UEFA Champions League Clubs Registry, Domestic League Auto-Mapping, Cross-Competition Ratings & Backfill Planner."""

import json
import os
import re
from datetime import date, datetime
from typing import Dict, List, Optional, Tuple

from sqlalchemy import or_

from src.core.league_registry import infer_division_tier
from src.db.models import LeagueRegistry, Match, TeamMatchStats, TeamRegistry, get_session, init_db
from src.sports.football.importers.team_names import normalize_team_name
from src.sports.football.stats.division_ratings import DEFAULT_TIER_STEP_GAP

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFAULT_UCL_TEAMS_CACHE = os.path.join(PROJECT_ROOT, "data", "ucl_teams_2024.json")


def _norm_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def match_club_by_id_or_name(
    session,
    api_team_id: Optional[int],
    name: str,
    country: str = "",
) -> Dict:
    """Match a club by permanent api_team_id first, then exact name+country; flag uncertain matches."""
    if api_team_id is not None:
        by_id = session.query(TeamRegistry).filter(TeamRegistry.api_team_id == int(api_team_id)).first()
        if by_id is not None:
            return {"matched": True, "team": by_id, "uncertain": False, "candidates": []}

    norm = _norm_name(name)
    all_rows = session.query(TeamRegistry).all()
    exact_country = [
        r for r in all_rows
        if _norm_name(r.name) == norm and (not country or (r.country or "").lower() == country.lower())
    ]
    if len(exact_country) == 1:
        return {"matched": True, "team": exact_country[0], "uncertain": False, "candidates": []}

    # Same-name clubs across different countries must stay separate and be flagged
    near = [r for r in all_rows if norm and (norm in _norm_name(r.name) or _norm_name(r.name) in norm)]
    if near:
        return {
            "matched": False,
            "team": None,
            "uncertain": True,
            "candidates": [{"api_team_id": r.api_team_id, "name": r.name, "country": r.country} for r in near[:5]],
        }
    return {"matched": False, "team": None, "uncertain": False, "candidates": []}


def sync_ucl_clubs_from_cache(
    db_path: str,
    cache_path: str = DEFAULT_UCL_TEAMS_CACHE,
    include_qualifying: bool = True,
) -> Dict:
    """Upsert UCL clubs into TeamRegistry by api_team_id without duplicates."""
    init_db(db_path)
    if not os.path.exists(cache_path):
        return {"synced": 0, "added": 0, "updated": 0, "total_clubs": 0}

    with open(cache_path, "r", encoding="utf-8") as f:
        raw_items = json.load(f)

    session = get_session(db_path)
    try:
        main_stage_names = set()
        if not include_qualifying:
            for h, a in session.query(Match.home_team, Match.away_team).filter(Match.league == "Champions League").all():
                main_stage_names.add(h)
                main_stage_names.add(a)

        added = 0
        updated = 0
        seen_ids = set()
        for item in raw_items:
            t = item.get("team") or item
            tid = t.get("id")
            tname = (t.get("name") or "").strip()
            tcountry = (t.get("country") or "").strip()
            if not tid or not tname:
                continue
            tid = int(tid)
            if tid in seen_ids:
                continue
            if not include_qualifying and main_stage_names and tname not in main_stage_names:
                continue
            seen_ids.add(tid)

            existing = session.query(TeamRegistry).filter(TeamRegistry.api_team_id == tid).first()
            if existing is None:
                session.add(TeamRegistry(
                    api_team_id=tid,
                    name=tname,
                    country=tcountry,
                    last_league_api_id=2,
                    last_seen_at=datetime.utcnow(),
                ))
                added += 1
            else:
                existing.name = tname
                if tcountry:
                    existing.country = tcountry
                existing.last_seen_at = datetime.utcnow()
                updated += 1

        session.commit()
        return {"synced": len(seen_ids), "added": added, "updated": updated, "total_clubs": len(seen_ids)}
    finally:
        session.close()


def register_missing_domestic_leagues_as_scores_only(
    db_path: str,
    countries: List[str],
) -> Dict:
    """Ensure each club's tier-1 domestic league in LeagueRegistry is at least 'Scores only'."""
    init_db(db_path)
    session = get_session(db_path)
    try:
        promoted = []
        created = []
        for country in sorted({c.strip() for c in countries if c and c.strip()}):
            rows = (
                session.query(LeagueRegistry)
                .filter(LeagueRegistry.country == country, LeagueRegistry.league_type == "League")
                .order_by(LeagueRegistry.division_tier.asc(), LeagueRegistry.api_id.asc())
                .all()
            )
            if rows:
                top = rows[0]
                if top.status not in ("Active", "Scores only"):
                    top.status = "Scores only"
                    top.coverage_tier = top.coverage_tier or "scores_only"
                    promoted.append({"api_id": top.api_id, "name": top.name, "country": country})
            else:
                # Deterministic negative placeholder api_id if registry cache hasn't been synced
                synthetic_id = -abs(hash(f"dom:{country}")) % 1000000 - 1
                if session.query(LeagueRegistry).filter(LeagueRegistry.api_id == synthetic_id).first() is None:
                    session.add(LeagueRegistry(
                        api_id=synthetic_id,
                        name=f"{country} Top Division",
                        country=country,
                        league_type="League",
                        division_tier=1,
                        coverage_tier="scores_only",
                        status="Scores only",
                    ))
                    created.append({"api_id": synthetic_id, "name": f"{country} Top Division", "country": country})
        session.commit()
        return {"promoted": promoted, "created": created, "total_added_or_enabled": len(promoted) + len(created)}
    finally:
        session.close()


def compute_shrunk_club_rating(
    session,
    team_name: str,
    as_of_date: Optional[date] = None,
    api_team_id: Optional[int] = None,
) -> Dict:
    """Compute cross-competition attack/defence rating with Bayesian shrinkage and min-5 data check."""
    canon_name = normalize_team_name(team_name)
    conds = [
        Match.home_team == team_name,
        Match.away_team == team_name,
        Match.home_team == canon_name,
        Match.away_team == canon_name,
    ]
    if api_team_id is not None:
        conds.extend([Match.home_team_api_id == int(api_team_id), Match.away_team_api_id == int(api_team_id)])
    q = session.query(Match).filter(
        Match.home_score.isnot(None),
        Match.away_score.isnot(None),
        or_(*conds),
    )
    if as_of_date is not None:
        q = q.filter(Match.match_date < as_of_date)
    matches = q.order_by(Match.match_date.desc(), Match.id.desc()).limit(20).all()

    n = len(matches)
    if n < 5:
        return {
            "not_enough_data": True,
            "matches_count": n,
            "attack_rating": None,
            "defence_rating": None,
            "form_index_label": "Limited data",
            "reason": f"Not enough data ({n}/5 completed matches across domestic & European competitions).",
        }

    gf_sum = 0.0
    ga_sum = 0.0
    pts = 0
    recent_form = []
    for idx, m in enumerate(matches):
        w = 1.0 if idx < 5 else 0.65
        div_tier = infer_division_tier(getattr(m, "league_api_id", None) or 0, m.league or "")
        div_factor = max(0.65, 1.0 - max(0, div_tier - 1) * (DEFAULT_TIER_STEP_GAP * 0.45))
        is_home = (m.home_team in (team_name, canon_name)) or (api_team_id is not None and m.home_team_api_id == int(api_team_id))
        gf = float(m.home_score if is_home else m.away_score)
        ga = float(m.away_score if is_home else m.home_score)
        gf_sum += w * gf * div_factor
        ga_sum += w * ga / max(0.7, div_factor)
        if idx < 5:
            if gf > ga:
                pts += 3
                recent_form.append("W")
            elif gf == ga:
                pts += 1
                recent_form.append("D")
            else:
                recent_form.append("L")

    # Shrinkage toward 1.0 when sample size < 15
    shrink = n / float(n + 10)
    raw_att = (gf_sum / max(1.0, sum(1.0 if i < 5 else 0.65 for i in range(n)))) / 1.35
    raw_def = (ga_sum / max(1.0, sum(1.0 if i < 5 else 0.65 for i in range(n)))) / 1.35
    att = round(1.0 + shrink * (raw_att - 1.0), 3)
    defn = round(1.0 + shrink * (raw_def - 1.0), 3)

    if pts >= 11:
        form_lbl = f"Hot ({''.join(recent_form)})"
    elif pts >= 7:
        form_lbl = f"Steady ({''.join(recent_form)})"
    else:
        form_lbl = f"Cold ({''.join(recent_form)})"

    return {
        "not_enough_data": False,
        "matches_count": n,
        "attack_rating": att,
        "defence_rating": defn,
        "form_index_label": form_lbl,
        "reason": None,
    }


def get_ucl_clubs_overview(
    db_path: str,
    cache_path: str = DEFAULT_UCL_TEAMS_CACHE,
    search_query: str = "",
    include_qualifying: bool = True,
) -> List[Dict]:
    """Return all participating UCL clubs with country, domestic league status, badge, form & matches."""
    init_db(db_path)
    if os.path.exists(cache_path):
        sync_ucl_clubs_from_cache(db_path, cache_path=cache_path, include_qualifying=include_qualifying)

    session = get_session(db_path)
    try:
        clubs = session.query(TeamRegistry).order_by(TeamRegistry.name.asc()).all()
        dom_by_country = {}
        for lg in session.query(LeagueRegistry).filter(LeagueRegistry.league_type == "League").order_by(LeagueRegistry.division_tier.asc()).all():
            dom_by_country.setdefault(lg.country, lg)

        q_txt = (search_query or "").strip().lower()
        out = []
        for c in clubs:
            if q_txt and q_txt not in (c.name or "").lower() and q_txt not in (c.country or "").lower():
                continue

            canon_name = normalize_team_name(c.name)
            completed_q = session.query(Match).filter(
                Match.home_score.isnot(None),
                or_(
                    Match.home_team == c.name,
                    Match.away_team == c.name,
                    Match.home_team == canon_name,
                    Match.away_team == canon_name,
                    Match.home_team_api_id == c.api_team_id,
                    Match.away_team_api_id == c.api_team_id,
                ),
            )
            saved_cnt = completed_q.count()
            recent_matches = completed_q.order_by(Match.match_date.desc(), Match.id.desc()).limit(5).all()
            upcoming_matches = (
                session.query(Match)
                .filter(
                    Match.home_score.is_(None),
                    or_(
                        Match.home_team == c.name,
                        Match.away_team == c.name,
                        Match.home_team == canon_name,
                        Match.away_team == canon_name,
                        Match.home_team_api_id == c.api_team_id,
                        Match.away_team_api_id == c.api_team_id,
                    ),
                )
                .order_by(Match.match_date.asc(), Match.id.asc())
                .limit(5)
                .all()
            )

            rating = compute_shrunk_club_rating(session, c.name, api_team_id=c.api_team_id)
            dom_lg = dom_by_country.get(c.country)
            dom_status = dom_lg.status if dom_lg else "Not in registry"
            dom_name = dom_lg.name if dom_lg else f"{c.country} Top Division"

            if saved_cnt >= 15:
                badge = "Full history"
            elif saved_cnt >= 5:
                badge = "Scores only"
            else:
                badge = "Limited data"

            out.append({
                "api_team_id": c.api_team_id,
                "name": c.name,
                "country": c.country or "Unknown",
                "domestic_league": dom_name,
                "domestic_status": dom_status,
                "matches_saved": saved_cnt,
                "data_quality_badge": badge,
                "form_index_label": rating["form_index_label"],
                "rating": rating,
                "recent_results": [
                    {
                        "date": str(m.match_date),
                        "league": m.league,
                        "home_team": m.home_team,
                        "away_team": m.away_team,
                        "score": f"{m.home_score}-{m.away_score}",
                    }
                    for m in recent_matches
                ],
                "upcoming_fixtures": [
                    {
                        "date": str(m.match_date),
                        "league": m.league,
                        "home_team": m.home_team,
                        "away_team": m.away_team,
                    }
                    for m in upcoming_matches
                ],
            })
        return out
    finally:
        session.close()

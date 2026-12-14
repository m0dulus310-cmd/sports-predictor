"""Data-handling helpers for multi-league football expansion:
- Calendar-year vs split-year season formatting (e.g. USA/Brazil vs England/Spain)
- Country-scoped team name matching with reserve/B-team separation & uncertain-match flagging
- 90-minute match settlement & postponed/abandoned/walkover void handling
"""

from difflib import SequenceMatcher
import re
from typing import Dict, List, Optional, Tuple

CALENDAR_YEAR_COUNTRIES = {
    "USA", "Brazil", "Norway", "Sweden", "Finland", "Japan", "South-Korea",
    "China", "Ireland", "Iceland", "Belarus", "Kazakhstan", "Argentina", "Colombia",
}

RESERVE_MARKERS_RE = re.compile(
    r"\b(b|ii|iii|u19|u20|u21|u23|reserves?|castilla|atlético b|juvenil)\b",
    re.IGNORECASE,
)

VOID_STATUSES = {"PST", "CANC", "ABD", "AWD", "WO", "SUSP", "INT"}
FINISHED_90_STATUSES = {"FT", "AET", "PEN"}


def format_season_label(season_year: int, country: str) -> str:
    """Handle season rollover cleanly for both calendar-year (USA/Brazil) and split-year (Europe) leagues."""
    if (country or "") in CALENDAR_YEAR_COUNTRIES:
        return str(int(season_year))
    nxt = (int(season_year) + 1) % 100
    return f"{int(season_year)}/{nxt:02d}"


def _clean_team(name: str) -> str:
    s = " ".join((name or "").strip().lower().split())
    for prefix in ("fc ", "cf ", "ac ", "as ", "sc ", "cd ", "ca "):
        if s.startswith(prefix):
            s = s[len(prefix):]
    for suffix in (" fc", " cf", " sc", " ac"):
        if s.endswith(suffix):
            s = s[:-len(suffix)]
    return s.strip()


def _is_reserve_team(name: str) -> bool:
    return bool(RESERVE_MARKERS_RE.search(name or ""))


def match_team_name(
    raw_name: str,
    country: str,
    known_teams_in_country: List[Tuple[str, str]],
    threshold: float = 0.86,
) -> Dict:
    """Match a team name strictly within its country and reserve-tier boundary.

    known_teams_in_country: list of (canonical_name, country)
    Returns: {"status": "matched"|"uncertain"|"unmatched", "matched_name": str|None, "candidates": list}
    """
    raw_clean = _clean_team(raw_name)
    raw_is_res = _is_reserve_team(raw_name)

    same_country = [(n, c) for (n, c) in known_teams_in_country if (c or "").lower() == (country or "").lower()]
    if not same_country:
        return {"status": "unmatched", "matched_name": None, "candidates": []}

    # 1. Exact cleaned match within country & reserve boundary
    for canon, _ in same_country:
        if _is_reserve_team(canon) != raw_is_res:
            continue
        if _clean_team(canon) == raw_clean:
            return {"status": "matched", "matched_name": canon, "candidates": [canon]}

    # 2. Fuzzy match — flag uncertain instead of silently guessing
    scored: List[Tuple[float, str]] = []
    for canon, _ in same_country:
        if _is_reserve_team(canon) != raw_is_res:
            continue
        ratio = SequenceMatcher(None, raw_clean, _clean_team(canon)).ratio()
        if ratio >= 0.72:
            scored.append((ratio, canon))
    scored.sort(reverse=True)

    if not scored:
        return {"status": "unmatched", "matched_name": None, "candidates": []}

    best_score, best_name = scored[0]
    if best_score >= threshold and (len(scored) == 1 or best_score - scored[1][0] >= 0.08):
        return {"status": "matched", "matched_name": best_name, "candidates": [best_name]}

    return {
        "status": "uncertain",
        "matched_name": None,
        "candidates": [name for _, name in scored[:3]],
    }


def settle_90_min_result(
    home_90: Optional[int],
    away_90: Optional[int],
    fixture_status: str,
) -> Dict:
    """Settle football bets strictly on 90-minute regulation score; void postponed/abandoned/walkover."""
    st = (fixture_status or "").strip().upper()
    if st in VOID_STATUSES:
        return {"settled": False, "void": True, "reason": f"Match status {st} (voided)"}
    if st not in FINISHED_90_STATUSES or home_90 is None or away_90 is None:
        return {"settled": False, "void": False, "reason": "Match not finished yet"}

    h, a = int(home_90), int(away_90)
    winner = "H" if h > a else ("A" if a > h else "D")
    return {
        "settled": True,
        "void": False,
        "home_goals_90": h,
        "away_goals_90": a,
        "winner_90": winner,
        "total_goals_90": h + a,
        "btts_90": (h > 0 and a > 0),
    }

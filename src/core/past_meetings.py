"""Past Meetings data layer.

Loads completed meetings between two specific teams from the match tables
(football, basketball, American football), normalises them, applies filters,
and computes a summary. Data comes from the database only; nothing is guessed
or filled in.
"""

from datetime import date
from typing import Dict, List, Optional

from sqlalchemy import or_

from src.db.models import get_session


def _norm_name(s) -> str:
    return " ".join(str(s or "").split()).strip().lower()


class TeamAlias:
    """Maps known team-name variants to canonical names."""

    def __init__(self, mapping: Dict[str, str]):
        self.map = mapping

    @classmethod
    def build(cls, db_path: Optional[str] = None) -> "TeamAlias":
        mapping: Dict[str, str] = {}
        session = get_session(db_path)
        try:
            names = set()
            for model in ("matches", "basketball_matches", "american_football_matches"):
                try:
                    from src.db.models import Base

                    t = Base.metadata.tables.get(model)
                    if not t:
                        continue
                    for row in session.execute(t.select()).fetchall():
                        for v in row:
                            if isinstance(v, str) and v.strip():
                                names.add(v.strip())
                except Exception:
                    continue
        finally:
            session.close()
        for n in names:
            key = _norm_name(n)
            mapping.setdefault(key, n)
            mapping.setdefault(n, n)
        return cls(mapping)

    def resolve(self, name: str) -> str:
        return self.map.get(_norm_name(name), name)


def _meeting_from_football(r) -> Dict:
    comp_parts = [p for p in (r.league, r.stage, r.leg) if p]
    return {
        "id": r.id,
        "sport": "football",
        "date": r.match_date,
        "competition": " / ".join(str(p) for p in comp_parts),
        "home": r.home_team,
        "away": r.away_team,
        "home_score": r.home_score,
        "away_score": r.away_score,
        "ht_home": r.ht_home_score,
        "ht_away": r.ht_away_score,
        "shots": [r.home_shots, r.away_shots],
        "sot": [r.home_shots_on_target, r.away_shots_on_target],
        "corners": [r.home_corners, r.away_corners],
        "fouls": [r.home_fouls, r.away_fouls],
        "yellow": [r.home_yellow_cards, r.away_yellow_cards],
        "red": [r.home_red_cards, r.away_red_cards],
        "home_odds": r.home_odds,
        "away_odds": r.away_odds,
    }


def _meeting_from_basic(r) -> Dict:
    comp = str(getattr(r, "league", "") or "") or str(r.__class__.__name__).replace("Match", "")
    return {
        "id": r.id,
        "sport": str(r.__class__.__name__).replace("Match", "").lower(),
        "date": getattr(r, "match_date", None),
        "competition": comp,
        "home": r.home_team,
        "away": r.away_team,
        "home_score": r.home_score,
        "away_score": r.away_score,
        "ht_home": None,
        "ht_away": None,
        "shots": None,
        "sot": None,
        "corners": None,
        "fouls": None,
        "yellow": None,
        "red": None,
        "home_odds": getattr(r, "home_odds", None),
        "away_odds": getattr(r, "away_odds", None),
    }


def _fetch_between(session, home_c: str, away_c: str) -> List[Dict]:
    """Rows where the two teams are the home/away pair (in either order)."""
    from src.db.models import Match, BasketballMatch, AmericanFootballMatch

    out: List[Dict] = []

    cond_f = or_(
        (Match.home_team == home_c) & (Match.away_team == away_c),
        (Match.home_team == away_c) & (Match.away_team == home_c),
    )
    rows_f = session.query(Match).filter(
        cond_f,
        Match.home_score.isnot(None),
        Match.away_score.isnot(None),
    ).all()
    out.extend(_meeting_from_football(r) for r in rows_f)

    try:
        from src.db.models import BasketballMatch

        cond_b = or_(
            (BasketballMatch.home_team == home_c) & (BasketballMatch.away_team == away_c),
            (BasketballMatch.home_team == away_c) & (BasketballMatch.away_team == home_c),
        )
        rows_b = session.query(BasketballMatch).filter(
            cond_b,
            BasketballMatch.home_score.isnot(None),
            BasketballMatch.away_score.isnot(None),
        ).all()
        out.extend(_meeting_from_basic(r) for r in rows_b)
    except Exception:
        pass

    try:
        from src.db.models import AmericanFootballMatch

        cond_n = or_(
            (AmericanFootballMatch.home_team == home_c) & (AmericanFootballMatch.away_team == away_c),
            (AmericanFootballMatch.home_team == away_c) & (AmericanFootballMatch.away_team == home_c),
        )
        rows_n = session.query(AmericanFootballMatch).filter(
            cond_n,
            AmericanFootballMatch.home_score.isnot(None),
            AmericanFootballMatch.away_score.isnot(None),
        ).all()
        out.extend(_meeting_from_basic(r) for r in rows_n)
    except Exception:
        pass

    return out


def get_past_meetings(
    db_path: Optional[str],
    home_team: str,
    away_team: str,
    last_n: str = "all",
    same_venue: bool = False,
    competition: Optional[str] = None,
    since_year: Optional[int] = None,
) -> List[Dict]:
    """Return normalised meetings between home_team and away_team, newest first.

    Filters: last_n in {"5","10","all"}; same_venue keeps only meetings where
    the given home_team is at home; competition is a case-insensitive substring
    match against the meeting's competition label; since_year keeps meetings
    from that year or later. Meetings are deduped by id.
    """
    ta = TeamAlias.build(db_path)
    home_c = ta.resolve(home_team)
    away_c = ta.resolve(away_team)

    session = get_session(db_path)
    try:
        rows = _fetch_between(session, home_c, away_c)
    finally:
        session.close()

    seen = set()
    meetings: List[Dict] = []
    for m in rows:
        if m["id"] in seen:
            continue
        seen.add(m["id"])
        if same_venue and not (m["home"] == home_c and m["away"] == away_c):
            continue
        if since_year is not None and (m["date"] is None or m["date"].year < since_year):
            continue
        if competition and competition.lower() not in (m["competition"] or "").lower():
            continue
        meetings.append(m)

    if last_n and last_n != "all":
        try:
            n = int(last_n)
            meetings = meetings[:n]
        except (TypeError, ValueError):
            pass
    meetings.sort(key=lambda m: (m["date"] is None, m["date"] or date.min), reverse=True)
    return meetings


def result_chip(m: Dict) -> str:
    """Won/Drew/Lost from the home team's perspective."""
    hs, as_ = m["home_score"], m["away_score"]
    if hs is None or as_ is None:
        return "N/A"
    if hs > as_:
        return "Won"
    if hs == as_:
        return "Drew"
    return "Lost"


def compute_summary(meetings: List[Dict]) -> Dict:
    """Compute summary stats from normalised meetings."""
    total = len(meetings)
    hw = sum(1 for m in meetings if (m["home_score"] or 0) > (m["away_score"] or 0))
    hd = sum(1 for m in meetings if (m["home_score"] or 0) == (m["away_score"] or 0))
    hl = sum(1 for m in meetings if (m["home_score"] or 0) < (m["away_score"] or 0))
    aw = sum(1 for m in meetings if (m["away_score"] or 0) > (m["home_score"] or 0))
    ad = hd
    al = sum(1 for m in meetings if (m["away_score"] or 0) < (m["home_score"] or 0))

    total_goals = sum(((m["home_score"] or 0) + (m["away_score"] or 0)) for m in meetings)
    avg_total_goals = round(total_goals / total, 2) if total else None

    btts_count = sum(1 for m in meetings if (m["home_score"] or 0) > 0 and (m["away_score"] or 0) > 0)
    btts_freq = round(btts_count / total, 2) if total else None

    over_count = sum(1 for m in meetings if ((m["home_score"] or 0) + (m["away_score"] or 0)) > 2.5)
    over_freq = round(over_count / total, 2) if total else None

    corners_vals = [c for m in meetings for c in (m["corners"] or []) if c is not None]
    card_vals = [c for m in meetings for c in (m["yellow"] or []) + (m["red"] or []) if c is not None]
    avg_corners = round(sum(corners_vals) / len(corners_vals), 1) if corners_vals else None
    avg_cards = round(sum(card_vals) / len(card_vals), 1) if card_vals else None

    home_margins = [(m["home_score"] or 0) - (m["away_score"] or 0) for m in meetings]
    away_margins = [(m["away_score"] or 0) - (m["home_score"] or 0) for m in meetings]
    home_biggest = max(home_margins) if home_margins else None
    away_biggest = max(away_margins) if away_margins else None

    dates = [m["date"] for m in meetings if m["date"]]
    date_range = f"{min(dates)} to {max(dates)}" if dates else None

    return {
        "total": total,
        "date_range": date_range,
        "home_record": f"{hw}W-{hd}D-{hl}L",
        "away_record": f"{aw}W-{ad}D-{al}L",
        "avg_total_goals": avg_total_goals,
        "btts_freq": btts_freq,
        "over_2_5_freq": over_freq,
        "avg_corners": avg_corners,
        "avg_cards": avg_cards,
        "home_biggest_win": home_biggest,
        "away_biggest_win": away_biggest,
    }

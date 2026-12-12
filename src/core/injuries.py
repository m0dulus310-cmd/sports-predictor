"""Player injury tracking for lineup context.

Backtesting-safe: an injury only counts for a match if it was reported on or
before the match date and the player had not yet returned. No future leakage.
"""

import csv
from datetime import date
from typing import Dict, List, Optional

from loguru import logger

from src.db.models import PlayerInjury

# Penalty (expected margin points) applied to a team per injured player,
# keyed by injury status. A key absence depresses the team's expected output.
STATUS_PENALTY = {
    "out": 0.8,
    "doubtful": 0.4,
    "questionable": 0.2,
}

# Positions treated as "key" absences that carry the full penalty. Other
# positions still count but at a reduced weight.
KEY_POSITIONS = {
    "american_football": {"QB", "RB", "WR", "TE"},
    "basketball": {"PG", "SG", "SF", "PF", "C"},
    "football": {"GK", "CB", "LB", "CM", "CAM", "ST", "LW", "RW"},
}

NON_KEY_WEIGHT = 0.5


def _parse_date(value: Optional[str]) -> Optional[date]:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError:
        logger.warning("Could not parse date '{0}'", value)
        return None


def get_team_injuries(
    session,
    sport: str,
    team_name: str,
    as_of_date: date,
) -> List[Dict]:
    """Return active injuries for a team as of a match date.

    An injury is active if reported on/before `as_of_date` and the player has
    not returned by `as_of_date` (expected_return_date is NULL or >= as_of_date).
    """
    rows = (
        session.query(PlayerInjury)
        .filter(
            PlayerInjury.sport == sport,
            PlayerInjury.team_name == team_name,
            PlayerInjury.reported_date <= as_of_date,
        )
        .order_by(PlayerInjury.reported_date.desc())
        .all()
    )

    active = []
    for r in rows:
        ret = r.expected_return_date
        if ret is not None and ret < as_of_date:
            continue  # already back before this match
        active.append(
            {
                "player_name": r.player_name,
                "position": r.position,
                "injury": r.injury,
                "status": r.status,
                "reported_date": str(r.reported_date),
                "expected_return_date": str(ret) if ret else None,
                "source": r.source,
            }
        )
    return active


def injury_margin_adjustment(
    injuries: List[Dict],
    sport: str,
    key_positions: Optional[set] = None,
) -> float:
    """Expected-margin penalty for the team that owns these injuries.

    Positive number = how many points the team is weakened. Callers subtract
    this from the injured team's expected margin (or add to the opponent's).
    """
    if key_positions is None:
        key_positions = KEY_POSITIONS.get(sport, set())

    total = 0.0
    for inj in injuries:
        status = (inj.get("status") or "").lower()
        penalty = STATUS_PENALTY.get(status, 0.0)
        if penalty == 0.0:
            continue
        position = (inj.get("position") or "").upper()
        if position and position not in key_positions:
            penalty *= NON_KEY_WEIGHT
        total += penalty
    return round(total, 3)


def load_injuries_from_csv(session, csv_path: str) -> int:
    """Bulk import injuries from a CSV file.

    Expected header: sport,team_name,player_name,position,injury,status,reported_date,expected_return_date,source
    """
    inserted = 0
    with open(csv_path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            reported = _parse_date(row.get("reported_date", ""))
            expected = _parse_date(row.get("expected_return_date", ""))
            if not reported:
                logger.warning("Skipping row with no reported_date: {0}", row)
                continue
            session.add(
                PlayerInjury(
                    sport=(row.get("sport") or "").strip(),
                    team_name=(row.get("team_name") or "").strip(),
                    player_name=(row.get("player_name") or "").strip(),
                    position=(row.get("position") or "").strip() or None,
                    injury=(row.get("injury") or "").strip() or None,
                    status=(row.get("status") or "out").strip(),
                    reported_date=reported,
                    expected_return_date=expected,
                    source=(row.get("source") or "csv").strip() or "csv",
                )
            )
            inserted += 1
    session.commit()
    logger.info("Inserted {0} injury records from {1}", inserted, csv_path)
    return inserted


def main():
    import sys
    from src.db.models import init_db, get_session

    db_path = None
    csv_path = None
    args = sys.argv[1:]
    for i, a in enumerate(args):
        if a == "--db" and i + 1 < len(args):
            db_path = args[i + 1]
        elif a == "--csv" and i + 1 < len(args):
            csv_path = args[i + 1]
    if not csv_path:
        print("Usage: python -m src.core.injuries --csv path/to/injuries.csv [--db path/to/matches.db]")
        return 1
    init_db(db_path)
    session = get_session(db_path)
    try:
        n = load_injuries_from_csv(session, csv_path)
        print(f"Imported {n} injury records.")
    finally:
        session.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

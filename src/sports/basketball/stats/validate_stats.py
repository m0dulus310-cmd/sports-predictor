"""Validate computed basketball team stats against manual calculation."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))))
from src.db.models import BasketballMatch, BasketballTeamGameStats, get_session, init_db


def validate_team_stats(team_name: str, db_path: str = None) -> bool:
    session = get_session(db_path)

    latest = (
        session.query(BasketballMatch)
        .filter(
            (BasketballMatch.home_team == team_name) | (BasketballMatch.away_team == team_name),
            BasketballMatch.home_score.isnot(None),
            BasketballMatch.away_score.isnot(None),
        )
        .order_by(BasketballMatch.match_date.desc(), BasketballMatch.id.desc())
        .first()
    )
    if not latest:
        print(f"No completed games found for {team_name}")
        session.close()
        return False

    prior = (
        session.query(BasketballMatch)
        .filter(
            (BasketballMatch.home_team == team_name) | (BasketballMatch.away_team == team_name),
            BasketballMatch.match_date < latest.match_date,
            BasketballMatch.home_score.isnot(None),
            BasketballMatch.away_score.isnot(None),
        )
        .order_by(BasketballMatch.match_date.desc(), BasketballMatch.id.desc())
        .limit(5)
        .all()
    )

    wins = losses = 0
    pts_for = []
    pts_ag = []
    for g in prior:
        is_h = g.home_team == team_name
        pf, pa = (g.home_score, g.away_score) if is_h else (g.away_score, g.home_score)
        pts_for.append(pf)
        pts_ag.append(pa)
        if pf > pa:
            wins += 1
        else:
            losses += 1

    expected_rest = (latest.match_date - prior[0].match_date).days if prior else None
    stored = (
        session.query(BasketballTeamGameStats)
        .filter(
            BasketballTeamGameStats.match_id == latest.id,
            BasketballTeamGameStats.team_name == team_name,
        )
        .first()
    )
    session.close()

    if not stored:
        print(f"No stored stats for {team_name}")
        return False

    ok = (
        stored.l5_wins == wins
        and stored.l5_losses == losses
        and stored.rest_days == expected_rest
        and abs(stored.l5_pts_for - sum(pts_for) / len(pts_for)) < 0.01
        and abs(stored.l5_pts_against - sum(pts_ag) / len(pts_ag)) < 0.01
    )
    status = "[OK]" if ok else "[FAIL]"
    print(
        f"{status} {team_name} ({latest.match_date}): L5 {stored.l5_wins}W-{stored.l5_losses}L | "
        f"PTS {stored.l5_pts_for:.1f}-{stored.l5_pts_against:.1f} | Rest: {stored.rest_days}d"
    )
    return ok


def check_data_quality(db_path: str = None):
    session = get_session(db_path)
    total = session.query(BasketballTeamGameStats).count()
    l5_ok = session.query(BasketballTeamGameStats).filter(BasketballTeamGameStats.has_enough_data_l5 == 1).count()
    l10_ok = session.query(BasketballTeamGameStats).filter(BasketballTeamGameStats.has_enough_data_l10 == 1).count()
    with_fg = session.query(BasketballTeamGameStats).filter(BasketballTeamGameStats.l5_fg_pct.isnot(None)).count()
    with_rest = session.query(BasketballTeamGameStats).filter(BasketballTeamGameStats.rest_days.isnot(None)).count()
    session.close()

    print("\n=== Basketball Stats Quality Report ===")
    print(f"Total team-game stat rows: {total}")
    if total:
        print(f"Rows with >=5 prior games:  {l5_ok} ({l5_ok / total:.1%})")
        print(f"Rows with >=10 prior games: {l10_ok} ({l10_ok / total:.1%})")
        print(f"Rows with L5 FG% available: {with_fg} ({with_fg / total:.1%})")
        print(f"Rows with rest_days:        {with_rest} ({with_rest / total:.1%})")


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Validate basketball team stats")
    parser.add_argument("--team", type=str, help="Team name to validate")
    parser.add_argument("--quality", action="store_true", help="Print overall quality report")
    args = parser.parse_args()

    db_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))),
        "data",
        "matches.db",
    )
    init_db(db_path)

    if args.team:
        validate_team_stats(args.team, db_path)
    elif args.quality:
        check_data_quality(db_path)
    else:
        print("Use --team 'Boston Celtics' or --quality")

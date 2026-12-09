"""Validate computed American Football (NFL) team stats against manual calculation."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))))
from src.db.models import (
    AmericanFootballMatch,
    AmericanFootballTeamGameStats,
    get_session,
    init_db,
)


def validate_team_stats(team_name: str, db_path: str = None) -> bool:
    session = get_session(db_path)

    latest = (
        session.query(AmericanFootballMatch)
        .filter(
            (AmericanFootballMatch.home_team == team_name) | (AmericanFootballMatch.away_team == team_name),
            AmericanFootballMatch.home_score.isnot(None),
            AmericanFootballMatch.away_score.isnot(None),
        )
        .order_by(AmericanFootballMatch.match_date.desc(), AmericanFootballMatch.id.desc())
        .first()
    )
    if not latest:
        print(f"No completed games found for {team_name}")
        session.close()
        return False

    prior_same_season = (
        session.query(AmericanFootballMatch)
        .filter(
            (AmericanFootballMatch.home_team == team_name) | (AmericanFootballMatch.away_team == team_name),
            AmericanFootballMatch.season == latest.season,
            AmericanFootballMatch.match_date < latest.match_date,
            AmericanFootballMatch.home_score.isnot(None),
            AmericanFootballMatch.away_score.isnot(None),
        )
        .order_by(AmericanFootballMatch.match_date.desc(), AmericanFootballMatch.id.desc())
        .all()
    )

    l3 = prior_same_season[:3]
    pts_for = [g.home_score if g.home_team == team_name else g.away_score for g in l3]
    yds_for = [g.home_total_yards if g.home_team == team_name else g.away_total_yards for g in l3]
    expected_rest = (latest.match_date - prior_same_season[0].match_date).days if prior_same_season else None

    stored = (
        session.query(AmericanFootballTeamGameStats)
        .filter(
            AmericanFootballTeamGameStats.match_id == latest.id,
            AmericanFootballTeamGameStats.team_name == team_name,
        )
        .first()
    )
    session.close()

    if not stored:
        print(f"No stored stats for {team_name}")
        return False

    ok = (
        stored.prior_season_games_count == len(prior_same_season)
        and stored.carries_prior_season == 0
        and stored.rest_days == expected_rest
        and (
            not l3
            or (
                abs(stored.l3_pts_for - sum(pts_for) / len(pts_for)) < 0.01
                and abs(stored.l3_total_yards - sum(yds_for) / len(yds_for)) < 0.01
            )
        )
    )
    tag = "[OK]" if ok else "[FAIL]"
    print(
        f"{tag} {team_name} ({latest.season} W{latest.week}, {latest.match_date}): "
        f"Same-season prior={stored.prior_season_games_count} | "
        f"L3 PTS={stored.l3_pts_for:.1f} | L3 YDS={stored.l3_total_yards:.1f} | Rest={stored.rest_days}d"
    )
    return ok


def check_data_quality(db_path: str = None):
    session = get_session(db_path)
    total = session.query(AmericanFootballTeamGameStats).count()
    l3_ok = session.query(AmericanFootballTeamGameStats).filter(AmericanFootballTeamGameStats.has_enough_data_l3 == 1).count()
    l5_ok = session.query(AmericanFootballTeamGameStats).filter(AmericanFootballTeamGameStats.has_enough_data_l5 == 1).count()
    with_rest = session.query(AmericanFootballTeamGameStats).filter(AmericanFootballTeamGameStats.rest_days.isnot(None)).count()
    session.close()

    print("\n=== American Football Stats Quality Report ===")
    print(f"Total team-game stat rows:  {total}")
    if total:
        print(f"Rows with >=3 same-season:  {l3_ok} ({l3_ok / total:.1%})")
        print(f"Rows with >=5 same-season:  {l5_ok} ({l5_ok / total:.1%})")
        print(f"Rows with same-season rest: {with_rest} ({with_rest / total:.1%})")


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Validate NFL team stats")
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
        print("Use --team 'Kansas City Chiefs' or --quality")

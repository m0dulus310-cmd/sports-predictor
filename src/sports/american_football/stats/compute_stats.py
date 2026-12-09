"""Compute rolling team stats for American Football (NFL) using only earlier same-season games."""

import os
import sys
from collections import defaultdict
from datetime import date
from typing import Dict, List, Optional, Tuple
from sqlalchemy import or_

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))))
from src.db.models import (
    AmericanFootballMatch,
    AmericanFootballTeamGameStats,
    get_session,
    init_db,
)


def _avg(values: List[float]) -> Optional[float]:
    return round(sum(values) / len(values), 4) if values else None


def _summarize_nfl_games(games: List[AmericanFootballMatch], team_name: str) -> Dict:
    """Summarize NFL team stats from a list of prior games."""
    if not games:
        return {
            "pts_for": None,
            "pts_against": None,
            "total_yards": None,
            "passing_yards": None,
            "rushing_yards": None,
            "turnovers": None,
            "sacks": None,
            "penalties": None,
            "wins": 0,
            "losses": 0,
            "ties": 0,
            "count": 0,
        }

    pts_for, pts_against = [], []
    tot_yds, pass_yds, rush_yds, tos, sacks, pens = [], [], [], [], [], []
    wins = losses = ties = 0

    for g in games:
        is_home = g.home_team == team_name
        if is_home:
            pf, pa = g.home_score, g.away_score
            ty = g.home_total_yards
            py = g.home_passing_yards
            ry = g.home_rushing_yards
            to = g.home_turnovers
            sk = g.home_sacks
            pn = g.home_penalties
        else:
            pf, pa = g.away_score, g.home_score
            ty = g.away_total_yards
            py = g.away_passing_yards
            ry = g.away_rushing_yards
            to = g.away_turnovers
            sk = g.away_sacks
            pn = g.away_penalties

        if pf is not None and pa is not None:
            pts_for.append(pf)
            pts_against.append(pa)
            if pf > pa:
                wins += 1
            elif pf < pa:
                losses += 1
            else:
                ties += 1

        if ty is not None:
            tot_yds.append(ty)
        if py is not None:
            pass_yds.append(py)
        if ry is not None:
            rush_yds.append(ry)
        if to is not None:
            tos.append(to)
        if sk is not None:
            sacks.append(sk)
        if pn is not None:
            pens.append(pn)

    return {
        "pts_for": _avg(pts_for),
        "pts_against": _avg(pts_against),
        "total_yards": _avg(tot_yds),
        "passing_yards": _avg(pass_yds),
        "rushing_yards": _avg(rush_yds),
        "turnovers": _avg(tos),
        "sacks": _avg(sacks),
        "penalties": _avg(pens),
        "wins": wins,
        "losses": losses,
        "ties": ties,
        "count": len(games),
    }


def _build_nfl_stat_row(
    match: AmericanFootballMatch,
    team_name: str,
    is_home: int,
    same_season_prior: List[AmericanFootballMatch],
    same_season_home: List[AmericanFootballMatch],
    same_season_away: List[AmericanFootballMatch],
    prev_season_games: List[AmericanFootballMatch],
) -> AmericanFootballTeamGameStats:
    """Build AmericanFootballTeamGameStats strictly using earlier same-season games.

    Previous-season summary is stored separately with carries_prior_season=0 so
    roster changes between seasons never pollute L3, L5, or Season-to-date stats.
    """
    l3 = _summarize_nfl_games(same_season_prior[:3], team_name)
    l5 = _summarize_nfl_games(same_season_prior[:5], team_name)
    sea = _summarize_nfl_games(same_season_prior, team_name)
    h_sea = _summarize_nfl_games(same_season_home, team_name)
    a_sea = _summarize_nfl_games(same_season_away, team_name)
    prev = _summarize_nfl_games(prev_season_games, team_name)

    rest_days = None
    if same_season_prior and same_season_prior[0].match_date and match.match_date:
        rest_days = (match.match_date - same_season_prior[0].match_date).days

    return AmericanFootballTeamGameStats(
        match_id=match.id,
        team_name=team_name,
        is_home=is_home,
        # L3 (same season)
        l3_pts_for=l3["pts_for"],
        l3_pts_against=l3["pts_against"],
        l3_total_yards=l3["total_yards"],
        l3_passing_yards=l3["passing_yards"],
        l3_rushing_yards=l3["rushing_yards"],
        l3_turnovers=l3["turnovers"],
        l3_sacks=l3["sacks"],
        l3_penalties=l3["penalties"],
        l3_wins=l3["wins"],
        l3_losses=l3["losses"],
        l3_ties=l3["ties"],
        # L5 (same season)
        l5_pts_for=l5["pts_for"],
        l5_pts_against=l5["pts_against"],
        l5_total_yards=l5["total_yards"],
        l5_passing_yards=l5["passing_yards"],
        l5_rushing_yards=l5["rushing_yards"],
        l5_turnovers=l5["turnovers"],
        l5_sacks=l5["sacks"],
        l5_penalties=l5["penalties"],
        l5_wins=l5["wins"],
        l5_losses=l5["losses"],
        l5_ties=l5["ties"],
        # Season so far (same season)
        season_pts_for=sea["pts_for"],
        season_pts_against=sea["pts_against"],
        season_total_yards=sea["total_yards"],
        season_passing_yards=sea["passing_yards"],
        season_rushing_yards=sea["rushing_yards"],
        season_turnovers=sea["turnovers"],
        season_sacks=sea["sacks"],
        season_penalties=sea["penalties"],
        season_wins=sea["wins"],
        season_losses=sea["losses"],
        season_ties=sea["ties"],
        # Home / Away splits (same season)
        home_season_wins=h_sea["wins"],
        home_season_losses=h_sea["losses"],
        home_season_ties=h_sea["ties"],
        home_season_pts_for=h_sea["pts_for"],
        home_season_pts_against=h_sea["pts_against"],
        away_season_wins=a_sea["wins"],
        away_season_losses=a_sea["losses"],
        away_season_ties=a_sea["ties"],
        away_season_pts_for=a_sea["pts_for"],
        away_season_pts_against=a_sea["pts_against"],
        # Prior season kept separate
        prev_season_wins=prev["wins"] if prev["count"] else None,
        prev_season_losses=prev["losses"] if prev["count"] else None,
        prev_season_ties=prev["ties"] if prev["count"] else None,
        prev_season_pts_for=prev["pts_for"],
        prev_season_pts_against=prev["pts_against"],
        carries_prior_season=0,
        # Rest & sufficiency
        rest_days=rest_days,
        prior_season_games_count=sea["count"],
        has_enough_data_l3=1 if sea["count"] >= 3 else 0,
        has_enough_data_l5=1 if sea["count"] >= 5 else 0,
    )


class AmericanFootballStatsCalculator:
    def __init__(self, db_path: str = None):
        self.session = get_session(db_path)
        self.insufficient_data_msg = "not enough data"

    def get_team_prior_games(
        self, team_name: str, match_date: date, season: str = None, league: str = None
    ) -> List[AmericanFootballMatch]:
        filters = [
            or_(AmericanFootballMatch.home_team == team_name, AmericanFootballMatch.away_team == team_name),
            AmericanFootballMatch.match_date < match_date,
            AmericanFootballMatch.home_score.isnot(None),
            AmericanFootballMatch.away_score.isnot(None),
        ]
        if season:
            filters.append(AmericanFootballMatch.season == season)
        if league:
            filters.append(AmericanFootballMatch.league == league)
        return (
            self.session.query(AmericanFootballMatch)
            .filter(*filters)
            .order_by(AmericanFootballMatch.match_date.desc(), AmericanFootballMatch.id.desc())
            .all()
        )

    def compute_team_stats_for_match(
        self, match: AmericanFootballMatch
    ) -> Tuple[Optional[AmericanFootballTeamGameStats], Optional[AmericanFootballTeamGameStats]]:
        if not match or not match.match_date:
            return None, None

        prev_season_str = str(int(match.season) - 1) if str(match.season).isdigit() else None

        def _for_team(team: str):
            same_prior = self.get_team_prior_games(team, match.match_date, season=match.season, league=match.league)
            h_prior = [g for g in same_prior if g.home_team == team]
            a_prior = [g for g in same_prior if g.away_team == team]
            prev_games = (
                self.get_team_prior_games(team, match.match_date, season=prev_season_str, league=match.league)
                if prev_season_str
                else []
            )
            return same_prior, h_prior, a_prior, prev_games

        hs_p, hh_p, ha_p, h_prev = _for_team(match.home_team)
        as_p, ah_p, aa_p, a_prev = _for_team(match.away_team)

        return (
            _build_nfl_stat_row(match, match.home_team, 1, hs_p, hh_p, ha_p, h_prev),
            _build_nfl_stat_row(match, match.away_team, 0, as_p, ah_p, aa_p, a_prev),
        )

    def compute_all_team_stats(self) -> Tuple[int, int]:
        """Compute stats chronologically across all completed NFL games with zero future leakage."""
        matches = (
            self.session.query(AmericanFootballMatch)
            .filter(
                AmericanFootballMatch.home_score.isnot(None),
                AmericanFootballMatch.away_score.isnot(None),
                AmericanFootballMatch.match_date.isnot(None),
            )
            .order_by(AmericanFootballMatch.match_date.asc(), AmericanFootballMatch.id.asc())
            .all()
        )
        print(f"Found {len(matches)} completed NFL games")

        existing_ids = {
            r[0]
            for r in self.session.query(AmericanFootballTeamGameStats.match_id).distinct().all()
        }

        # Keyed by (team, season) so stats never carry silently across seasons
        team_season_all = defaultdict(list)
        team_season_home = defaultdict(list)
        team_season_away = defaultdict(list)

        by_date = defaultdict(list)
        for m in matches:
            by_date[m.match_date].append(m)

        processed = 0
        skipped = 0
        to_insert = []

        for d in sorted(by_date.keys()):
            day_games = by_date[d]
            for m in day_games:
                if m.id in existing_ids:
                    skipped += 1
                else:
                    prev_s = str(int(m.season) - 1) if str(m.season).isdigit() else None

                    h_prior = list(reversed(team_season_all[(m.home_team, m.season)]))
                    h_home = list(reversed(team_season_home[(m.home_team, m.season)]))
                    h_away = list(reversed(team_season_away[(m.home_team, m.season)]))
                    h_prev = list(reversed(team_season_all[(m.home_team, prev_s)])) if prev_s else []

                    a_prior = list(reversed(team_season_all[(m.away_team, m.season)]))
                    a_home = list(reversed(team_season_home[(m.away_team, m.season)]))
                    a_away = list(reversed(team_season_away[(m.away_team, m.season)]))
                    a_prev = list(reversed(team_season_all[(m.away_team, prev_s)])) if prev_s else []

                    to_insert.append(_build_nfl_stat_row(m, m.home_team, 1, h_prior, h_home, h_away, h_prev))
                    to_insert.append(_build_nfl_stat_row(m, m.away_team, 0, a_prior, a_home, a_away, a_prev))
                    processed += 1

            for m in day_games:
                team_season_all[(m.home_team, m.season)].append(m)
                team_season_home[(m.home_team, m.season)].append(m)
                team_season_all[(m.away_team, m.season)].append(m)
                team_season_away[(m.away_team, m.season)].append(m)

        if to_insert:
            self.session.bulk_save_objects(to_insert)
            self.session.commit()

        print(f"Done! Processed: {processed}, Skipped (already had stats): {skipped}")
        self.compute_upcoming_team_stats()
        return processed, skipped

    def compute_upcoming_team_stats(self) -> int:
        upcoming = (
            self.session.query(AmericanFootballMatch)
            .filter(
                AmericanFootballMatch.home_score.is_(None),
                AmericanFootballMatch.away_score.is_(None),
                AmericanFootballMatch.match_date.isnot(None),
            )
            .order_by(AmericanFootballMatch.match_date)
            .all()
        )
        if not upcoming:
            return 0
        updated = 0
        for m in upcoming:
            self.session.query(AmericanFootballTeamGameStats).filter(
                AmericanFootballTeamGameStats.match_id == m.id
            ).delete()
            hs, as_ = self.compute_team_stats_for_match(m)
            if hs and as_:
                self.session.add(hs)
                self.session.add(as_)
                updated += 1
        self.session.commit()
        print(f"Computed stats for {updated} upcoming NFL games")
        return updated

    def close(self):
        self.session.close()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Compute NFL team stats")
    parser.add_argument("--compute-all", action="store_true", help="Compute stats for all NFL games")
    args = parser.parse_args()

    db_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))),
        "data",
        "matches.db",
    )
    init_db(db_path)
    calc = AmericanFootballStatsCalculator(db_path)
    if args.compute_all:
        calc.compute_all_team_stats()
    else:
        print("Use --compute-all to compute NFL team stats")
    calc.close()

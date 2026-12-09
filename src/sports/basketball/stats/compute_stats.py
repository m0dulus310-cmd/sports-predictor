"""Compute rolling team stats for basketball games using only earlier games."""

import os
import sys
from collections import defaultdict
from datetime import date
from typing import Dict, List, Optional, Tuple
from sqlalchemy import or_

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))))
from src.db.models import BasketballMatch, BasketballTeamGameStats, get_session, init_db


def _avg(values: List[float]) -> Optional[float]:
    return round(sum(values) / len(values), 4) if values else None


def _summarize_games(games: List[BasketballMatch], team_name: str) -> Dict:
    """Summarize team box-score stats and W/L record from a list of prior games."""
    if not games:
        return {
            "pts_for": None,
            "pts_against": None,
            "rebounds": None,
            "assists": None,
            "turnovers": None,
            "fg_pct": None,
            "fg3_pct": None,
            "wins": 0,
            "losses": 0,
            "count": 0,
        }

    pts_for, pts_against = [], []
    rebounds, assists, turnovers, fg_pcts, fg3_pcts = [], [], [], [], []
    wins = losses = 0

    for g in games:
        is_home = g.home_team == team_name
        if is_home:
            pf, pa = g.home_score, g.away_score
            reb = g.home_rebounds
            ast = g.home_assists
            tov = g.home_turnovers
            fgp = g.home_fg_pct
            tp = g.home_3p_pct
        else:
            pf, pa = g.away_score, g.home_score
            reb = g.away_rebounds
            ast = g.away_assists
            tov = g.away_turnovers
            fgp = g.away_fg_pct
            tp = g.away_3p_pct

        if pf is not None and pa is not None:
            pts_for.append(pf)
            pts_against.append(pa)
            if pf > pa:
                wins += 1
            elif pa > pf:
                losses += 1

        if reb is not None:
            rebounds.append(reb)
        if ast is not None:
            assists.append(ast)
        if tov is not None:
            turnovers.append(tov)
        if fgp is not None:
            fg_pcts.append(fgp)
        if tp is not None:
            fg3_pcts.append(tp)

    return {
        "pts_for": _avg(pts_for),
        "pts_against": _avg(pts_against),
        "rebounds": _avg(rebounds),
        "assists": _avg(assists),
        "turnovers": _avg(turnovers),
        "fg_pct": _avg(fg_pcts),
        "fg3_pct": _avg(fg3_pcts),
        "wins": wins,
        "losses": losses,
        "count": len(games),
    }


def _build_stat_row(
    match: BasketballMatch,
    team_name: str,
    is_home: int,
    prior_all: List[BasketballMatch],
    prior_home: List[BasketballMatch],
    prior_away: List[BasketballMatch],
) -> BasketballTeamGameStats:
    """Build a BasketballTeamGameStats object from strictly prior games (newest-first)."""
    l5 = _summarize_games(prior_all[:5], team_name)
    l10 = _summarize_games(prior_all[:10], team_name)
    home_l10 = _summarize_games(prior_home[:10], team_name)
    away_l10 = _summarize_games(prior_away[:10], team_name)

    rest_days = None
    if prior_all and prior_all[0].match_date and match.match_date:
        rest_days = (match.match_date - prior_all[0].match_date).days

    return BasketballTeamGameStats(
        match_id=match.id,
        team_name=team_name,
        is_home=is_home,
        l5_pts_for=l5["pts_for"],
        l5_pts_against=l5["pts_against"],
        l5_rebounds=l5["rebounds"],
        l5_assists=l5["assists"],
        l5_turnovers=l5["turnovers"],
        l5_fg_pct=l5["fg_pct"],
        l5_3p_pct=l5["fg3_pct"],
        l5_wins=l5["wins"],
        l5_losses=l5["losses"],
        l10_pts_for=l10["pts_for"],
        l10_pts_against=l10["pts_against"],
        l10_rebounds=l10["rebounds"],
        l10_assists=l10["assists"],
        l10_turnovers=l10["turnovers"],
        l10_fg_pct=l10["fg_pct"],
        l10_3p_pct=l10["fg3_pct"],
        l10_wins=l10["wins"],
        l10_losses=l10["losses"],
        home_l10_pts_for=home_l10["pts_for"],
        home_l10_pts_against=home_l10["pts_against"],
        home_l10_wins=home_l10["wins"],
        home_l10_losses=home_l10["losses"],
        away_l10_pts_for=away_l10["pts_for"],
        away_l10_pts_against=away_l10["pts_against"],
        away_l10_wins=away_l10["wins"],
        away_l10_losses=away_l10["losses"],
        rest_days=rest_days,
        has_enough_data_l5=1 if l5["count"] >= 5 else 0,
        has_enough_data_l10=1 if l10["count"] >= 10 else 0,
        prior_matches_count=len(prior_all),
    )


class BasketballStatsCalculator:
    def __init__(self, db_path: str = None):
        self.session = get_session(db_path)
        self.insufficient_data_msg = "not enough data"

    def get_team_prior_games(
        self, team_name: str, match_date: date, limit: int = None, league: str = None
    ) -> List[BasketballMatch]:
        filters = [
            or_(BasketballMatch.home_team == team_name, BasketballMatch.away_team == team_name),
            BasketballMatch.match_date < match_date,
            BasketballMatch.home_score.isnot(None),
            BasketballMatch.away_score.isnot(None),
        ]
        if league:
            filters.append(BasketballMatch.league == league)
        q = self.session.query(BasketballMatch).filter(*filters).order_by(
            BasketballMatch.match_date.desc(), BasketballMatch.id.desc()
        )
        if limit:
            q = q.limit(limit)
        return q.all()

    def compute_team_stats_for_match(
        self, match: BasketballMatch
    ) -> Tuple[Optional[BasketballTeamGameStats], Optional[BasketballTeamGameStats]]:
        """Compute stats for both teams in a single game using only earlier completed games."""
        if not match or not match.match_date:
            return None, None

        def _fetch_splits(team: str):
            all_prior = self.get_team_prior_games(team, match.match_date, league=match.league)
            home_prior = [g for g in all_prior if g.home_team == team][:10]
            away_prior = [g for g in all_prior if g.away_team == team][:10]
            return all_prior, home_prior, away_prior

        h_all, h_home, h_away = _fetch_splits(match.home_team)
        a_all, a_home, a_away = _fetch_splits(match.away_team)

        return (
            _build_stat_row(match, match.home_team, 1, h_all, h_home, h_away),
            _build_stat_row(match, match.away_team, 0, a_all, a_home, a_away),
        )

    def compute_all_team_stats(self) -> Tuple[int, int]:
        """Compute stats chronologically for all basketball games without any future leakage."""
        matches = (
            self.session.query(BasketballMatch)
            .filter(
                BasketballMatch.home_score.isnot(None),
                BasketballMatch.away_score.isnot(None),
                BasketballMatch.match_date.isnot(None),
            )
            .order_by(BasketballMatch.match_date.asc(), BasketballMatch.id.asc())
            .all()
        )
        print(f"Found {len(matches)} completed basketball games")

        existing_match_ids = {
            r[0]
            for r in self.session.query(BasketballTeamGameStats.match_id).distinct().all()
        }

        team_all = defaultdict(list)   # newest-first via reverse slice or prepend
        team_home = defaultdict(list)
        team_away = defaultdict(list)

        # Group by match_date so games on the same day never see each other's outcomes
        by_date = defaultdict(list)
        for m in matches:
            by_date[m.match_date].append(m)

        processed = 0
        skipped = 0
        to_insert = []

        for d in sorted(by_date.keys()):
            day_games = by_date[d]
            for m in day_games:
                if m.id in existing_match_ids:
                    skipped += 1
                else:
                    h_all = list(reversed(team_all[m.home_team]))
                    h_home = list(reversed(team_home[m.home_team][-10:]))
                    h_away = list(reversed(team_away[m.home_team][-10:]))

                    a_all = list(reversed(team_all[m.away_team]))
                    a_home = list(reversed(team_home[m.away_team][-10:]))
                    a_away = list(reversed(team_away[m.away_team][-10:]))

                    to_insert.append(_build_stat_row(m, m.home_team, 1, h_all, h_home, h_away))
                    to_insert.append(_build_stat_row(m, m.away_team, 0, a_all, a_home, a_away))
                    processed += 1

            # Update history ONLY after all games on date d have had their pre-game stats built
            for m in day_games:
                team_all[m.home_team].append(m)
                team_home[m.home_team].append(m)
                team_all[m.away_team].append(m)
                team_away[m.away_team].append(m)

        if to_insert:
            self.session.bulk_save_objects(to_insert)
            self.session.commit()

        print(f"Done! Processed: {processed}, Skipped (already had stats): {skipped}")
        self.compute_upcoming_team_stats()
        return processed, skipped

    def compute_upcoming_team_stats(self) -> int:
        """Compute or refresh stats for upcoming (unfinished) basketball games."""
        upcoming = (
            self.session.query(BasketballMatch)
            .filter(
                BasketballMatch.home_score.is_(None),
                BasketballMatch.away_score.is_(None),
                BasketballMatch.match_date.isnot(None),
            )
            .order_by(BasketballMatch.match_date)
            .all()
        )
        if not upcoming:
            return 0

        updated = 0
        for m in upcoming:
            self.session.query(BasketballTeamGameStats).filter(
                BasketballTeamGameStats.match_id == m.id
            ).delete()
            hs, as_ = self.compute_team_stats_for_match(m)
            if hs and as_:
                self.session.add(hs)
                self.session.add(as_)
                updated += 1
        self.session.commit()
        print(f"Computed stats for {updated} upcoming basketball games")
        return updated

    def get_team_latest_stats(self, team_name: str):
        latest_match = (
            self.session.query(BasketballMatch)
            .filter(
                or_(BasketballMatch.home_team == team_name, BasketballMatch.away_team == team_name),
                BasketballMatch.home_score.isnot(None),
                BasketballMatch.away_score.isnot(None),
            )
            .order_by(BasketballMatch.match_date.desc(), BasketballMatch.id.desc())
            .first()
        )
        if not latest_match:
            return None
        stats = (
            self.session.query(BasketballTeamGameStats)
            .filter(
                BasketballTeamGameStats.match_id == latest_match.id,
                BasketballTeamGameStats.team_name == team_name,
            )
            .first()
        )
        return stats, latest_match

    def close(self):
        self.session.close()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Compute basketball team stats")
    parser.add_argument("--compute-all", action="store_true", help="Compute stats for all basketball games")
    parser.add_argument("--team", type=str, help="Print latest stats for an NBA team")
    args = parser.parse_args()

    db_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))),
        "data",
        "matches.db",
    )
    init_db(db_path)
    calc = BasketballStatsCalculator(db_path)

    if args.compute_all:
        calc.compute_all_team_stats()
    elif args.team:
        res = calc.get_team_latest_stats(args.team)
        if not res or not res[0]:
            print(f"No stats found for {args.team}")
        else:
            s, m = res
            print(f"{args.team} latest game: {m.match_date} ({m.home_team} {m.home_score}-{m.away_score} {m.away_team})")
            if not s.has_enough_data_l5:
                print("Status: not enough data (fewer than 5 prior games)")
            else:
                print(
                    f"L5: {s.l5_wins}W-{s.l5_losses}L | PTS {s.l5_pts_for:.1f}/{s.l5_pts_against:.1f} | "
                    f"Rest days: {s.rest_days}"
                )
    else:
        print("Use --compute-all or --team 'Team Name'")

    calc.close()

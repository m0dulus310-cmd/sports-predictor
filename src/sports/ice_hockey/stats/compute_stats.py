"""Pre-game rolling team statistics for Ice Hockey (NHL).

STRICT RULE: For every match M, statistics are computed ONLY from matches
strictly before M.match_date (never M itself or any later match).
"""

from typing import Dict, List, Optional

from src.db.models import IceHockeyMatch, IceHockeyTeamGameStats, get_session, init_db


def _avg(vals: List[float]) -> Optional[float]:
    clean = [v for v in vals if v is not None]
    return round(sum(clean) / len(clean), 3) if clean else None


def compute_ice_hockey_stats(db_path: Optional[str] = None, min_prior_games: int = 5) -> Dict[str, int]:
    init_db(db_path)
    session = get_session(db_path)
    try:
        matches = (
            session.query(IceHockeyMatch)
            .filter(IceHockeyMatch.home_score.isnot(None), IceHockeyMatch.away_score.isnot(None))
            .order_by(IceHockeyMatch.match_date.asc(), IceHockeyMatch.id.asc())
            .all()
        )
        # Clear and recompute cleanly
        session.query(IceHockeyTeamGameStats).delete()
        history: Dict[str, List[Dict]] = {}
        rows_created = 0

        for m in matches:
            for team, is_home in ((m.home_team, 1), (m.away_team, 0)):
                prior = [g for g in history.get(team, []) if g["match_date"] < m.match_date]
                prior_cnt = len(prior)
                sufficient = 1 if prior_cnt >= min_prior_games else 0
                rest_days = (m.match_date - prior[-1]["match_date"]).days if prior else None

                l5 = prior[-5:]
                l10 = prior[-10:]
                venue_prior = [g for g in prior if g["is_home"] == is_home][-10:]

                session.add(
                    IceHockeyTeamGameStats(
                        match_id=m.id,
                        team=team,
                        is_home=is_home,
                        games_played_prior=prior_cnt,
                        sufficient_data=sufficient,
                        rest_days=rest_days,
                        l5_goals_for=_avg([g["gf"] for g in l5]),
                        l5_goals_against=_avg([g["ga"] for g in l5]),
                        l5_shots_for=_avg([g["sf"] for g in l5]),
                        l5_shots_against=_avg([g["sa"] for g in l5]),
                        l5_pp_goals=_avg([g["ppg"] for g in l5]),
                        l5_win_pct=_avg([g["win"] for g in l5]),
                        l10_goals_for=_avg([g["gf"] for g in l10]),
                        l10_goals_against=_avg([g["ga"] for g in l10]),
                        l10_shots_for=_avg([g["sf"] for g in l10]),
                        l10_win_pct=_avg([g["win"] for g in l10]),
                        venue_win_pct=_avg([g["win"] for g in venue_prior]),
                        venue_goals_for=_avg([g["gf"] for g in venue_prior]),
                        venue_goals_against=_avg([g["ga"] for g in venue_prior]),
                    )
                )
                rows_created += 1

            # Append current match to history AFTER recording pre-match stats
            h_win = 1.0 if (m.home_score or 0) > (m.away_score or 0) else 0.0
            a_win = 1.0 - h_win
            history.setdefault(m.home_team, []).append(
                {
                    "match_date": m.match_date,
                    "is_home": 1,
                    "gf": float(m.home_score),
                    "ga": float(m.away_score),
                    "sf": float(m.home_shots) if m.home_shots is not None else None,
                    "sa": float(m.away_shots) if m.away_shots is not None else None,
                    "ppg": float(m.home_pp_goals) if m.home_pp_goals is not None else None,
                    "win": h_win,
                }
            )
            history.setdefault(m.away_team, []).append(
                {
                    "match_date": m.match_date,
                    "is_home": 0,
                    "gf": float(m.away_score),
                    "ga": float(m.home_score),
                    "sf": float(m.away_shots) if m.away_shots is not None else None,
                    "sa": float(m.home_shots) if m.home_shots is not None else None,
                    "ppg": float(m.away_pp_goals) if m.away_pp_goals is not None else None,
                    "win": a_win,
                }
            )

        session.commit()
        return {"matches_processed": len(matches), "stat_rows_created": rows_created}
    finally:
        session.close()


def get_team_latest_stats(team: str, before_date=None, is_home: Optional[int] = None, db_path: Optional[str] = None, min_prior_games: int = 5) -> Dict:
    """Compute pre-game stats for a team strictly from matches before before_date."""
    init_db(db_path)
    session = get_session(db_path)
    try:
        q = session.query(IceHockeyMatch).filter(
            IceHockeyMatch.home_score.isnot(None),
            IceHockeyMatch.away_score.isnot(None),
            (IceHockeyMatch.home_team == team) | (IceHockeyMatch.away_team == team),
        )
        if before_date is not None:
            q = q.filter(IceHockeyMatch.match_date < before_date)
        games = q.order_by(IceHockeyMatch.match_date.asc(), IceHockeyMatch.id.asc()).all()
        if not games:
            return {"team": team, "games_played": 0, "sufficient_data": False}

        records = []
        for g in games:
            home_flag = 1 if g.home_team == team else 0
            gf = float(g.home_score if home_flag else g.away_score)
            ga = float(g.away_score if home_flag else g.home_score)
            sf = float(g.home_shots if home_flag else g.away_shots) if (g.home_shots is not None and g.away_shots is not None) else None
            sa = float(g.away_shots if home_flag else g.home_shots) if (g.home_shots is not None and g.away_shots is not None) else None
            records.append({"date": g.match_date, "is_home": home_flag, "gf": gf, "ga": ga, "sf": sf, "sa": sa, "win": 1.0 if gf > ga else 0.0})

        l5 = records[-5:]
        l10 = records[-10:]
        venue = [r for r in records if is_home is None or r["is_home"] == is_home][-10:]
        rest_days = (before_date - records[-1]["date"]).days if before_date is not None else None
        return {
            "team": team,
            "games_played": len(records),
            "sufficient_data": len(records) >= min_prior_games,
            "rest_days": rest_days,
            "l5_goals_for": _avg([r["gf"] for r in l5]),
            "l5_goals_against": _avg([r["ga"] for r in l5]),
            "l5_shots_for": _avg([r["sf"] for r in l5]),
            "l5_win_pct": _avg([r["win"] for r in l5]),
            "l10_goals_for": _avg([r["gf"] for r in l10]),
            "l10_goals_against": _avg([r["ga"] for r in l10]),
            "l10_win_pct": _avg([r["win"] for r in l10]),
            "venue_win_pct": _avg([r["win"] for r in venue]),
            "venue_goals_for": _avg([r["gf"] for r in venue]),
            "venue_goals_against": _avg([r["ga"] for r in venue]),
        }
    finally:
        session.close()

from datetime import date, timedelta
from typing import List, Dict, Optional, Tuple
from sqlalchemy.orm import Session
from sqlalchemy import and_, or_, func
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
from core.settings import get_settings
from src.db.models import Match, TeamMatchStats, get_session, init_db


class TeamStatsCalculator:
    def __init__(self, db_path: str = None):
        self.session = get_session(db_path)
        self.insufficient_data_msg = "not enough data"
    
    def get_team_prior_matches(self, team_name: str, match_date: date, limit: int = None, league: str = None) -> List[Match]:
        """Get all matches for a team before a given date, ordered by date descending."""
        filters = [
            or_(Match.home_team == team_name, Match.away_team == team_name),
            Match.match_date < match_date,
            Match.home_score.isnot(None),
            Match.away_score.isnot(None)
        ]
        if league:
            filters.append(Match.league == league)
        query = self.session.query(Match).filter(*filters).order_by(Match.match_date.desc())
        
        if limit:
            query = query.limit(limit)
        return query.all()
    
    def get_team_prior_matches_home_away(self, team_name: str, match_date: date, is_home: bool, limit: int = None, league: str = None) -> List[Match]:
        """Get prior matches for a team filtered by home/away status."""
        if is_home:
            filters = [
                Match.home_team == team_name,
                Match.match_date < match_date,
                Match.home_score.isnot(None),
                Match.away_score.isnot(None)
            ]
            if league:
                filters.append(Match.league == league)
            query = self.session.query(Match).filter(*filters).order_by(Match.match_date.desc())
        else:
            filters = [
                Match.away_team == team_name,
                Match.match_date < match_date,
                Match.home_score.isnot(None),
                Match.away_score.isnot(None)
            ]
            if league:
                filters.append(Match.league == league)
            query = self.session.query(Match).filter(*filters).order_by(Match.match_date.desc())
        
        if limit:
            query = query.limit(limit)
        return query.all()
    
    def calculate_match_stats(self, matches: List[Match], team_name: str) -> Dict:
        """Calculate aggregate stats from a list of matches for a team."""
        if not matches:
            return {
                'shots_on_target_for': None,
                'shots_on_target_against': None,
                'goals_for': None,
                'goals_against': None,
                'corners_for': None,
                'corners_against': None,
                'yellow_cards': None,
                'red_cards': None,
                'fouls_for': None,
                'fouls_against': None,
                'wins': 0,
                'draws': 0,
                'losses': 0,
                'over_25': 0,
                'btts': 0,
                'count': 0
            }
        
        shots_for = []
        shots_against = []
        goals_for = []
        goals_against = []
        corners_for = []
        corners_against = []
        yellows = []
        reds = []
        fouls_for = []
        fouls_against = []
        wins = draws = losses = 0
        over_25 = 0
        btts = 0
        
        for m in matches:
            is_home = m.home_team == team_name
            
            if is_home:
                gf, ga = m.home_score, m.away_score
                sot_for = m.home_shots_on_target
                sot_against = m.away_shots_on_target
                cf = m.home_corners
                ca = m.away_corners
                yc = m.home_yellow_cards
                rc = m.home_red_cards
                ff = m.home_fouls
                fa = m.away_fouls
            else:
                gf, ga = m.away_score, m.home_score
                sot_for = m.away_shots_on_target
                sot_against = m.home_shots_on_target
                cf = m.away_corners
                ca = m.home_corners
                yc = m.away_yellow_cards
                rc = m.away_red_cards
                ff = m.away_fouls
                fa = m.home_fouls
            
            if gf is not None and ga is not None:
                goals_for.append(gf)
                goals_against.append(ga)
                total_goals = gf + ga
                if total_goals > 2.5:
                    over_25 += 1
                if gf > 0 and ga > 0:
                    btts += 1
                
                if gf > ga:
                    wins += 1
                elif gf == ga:
                    draws += 1
                else:
                    losses += 1
            
            if sot_for is not None:
                shots_for.append(sot_for)
            if sot_against is not None:
                shots_against.append(sot_against)
            if cf is not None:
                corners_for.append(cf)
            if ca is not None:
                corners_against.append(ca)
            if yc is not None:
                yellows.append(yc)
            if rc is not None:
                reds.append(rc)
            if ff is not None:
                fouls_for.append(ff)
            if fa is not None:
                fouls_against.append(fa)
        
        def avg(lst):
            return sum(lst) / len(lst) if lst else None
        
        return {
            'shots_on_target_for': avg(shots_for),
            'shots_on_target_against': avg(shots_against),
            'goals_for': avg(goals_for),
            'goals_against': avg(goals_against),
            'corners_for': avg(corners_for),
            'corners_against': avg(corners_against),
            'yellow_cards': avg(yellows),
            'red_cards': avg(reds),
            'fouls_for': avg(fouls_for),
            'fouls_against': avg(fouls_against),
            'wins': wins,
            'draws': draws,
            'losses': losses,
            'over_25': over_25,
            'btts': btts,
            'count': len(matches)
        }
    
    def compute_team_stats_for_match(self, match: Match) -> Tuple[TeamMatchStats, TeamMatchStats]:
        """Compute stats for both teams in a match using only prior matches."""
        match_date = match.match_date
        if not match_date:
            return None, None
        
        home_team = match.home_team
        away_team = match.away_team
        
        # Get prior matches for both teams
        home_prior = self.get_team_prior_matches(home_team, match_date, limit=10)
        away_prior = self.get_team_prior_matches(away_team, match_date, limit=10)

        home_days_rest = (match_date - home_prior[0].match_date).days if home_prior and home_prior[0].match_date else None
        away_days_rest = (match_date - away_prior[0].match_date).days if away_prior and away_prior[0].match_date else None
        
        home_prior_5 = home_prior[:5]
        away_prior_5 = away_prior[:5]
        home_prior_10 = home_prior[:10]
        away_prior_10 = away_prior[:10]
        
        # Home/away specific
        home_home_prior = self.get_team_prior_matches_home_away(home_team, match_date, is_home=True, limit=10)
        home_away_prior = self.get_team_prior_matches_home_away(home_team, match_date, is_home=False, limit=10)
        away_home_prior = self.get_team_prior_matches_home_away(away_team, match_date, is_home=True, limit=10)
        away_away_prior = self.get_team_prior_matches_home_away(away_team, match_date, is_home=False, limit=10)
        
        # Calculate stats
        home_l5 = self.calculate_match_stats(home_prior_5, home_team)
        home_l10 = self.calculate_match_stats(home_prior_10, home_team)
        home_home_l10 = self.calculate_match_stats(home_home_prior, home_team)
        home_away_l10 = self.calculate_match_stats(home_away_prior, home_team)
        
        away_l5 = self.calculate_match_stats(away_prior_5, away_team)
        away_l10 = self.calculate_match_stats(away_prior_10, away_team)
        away_home_l10 = self.calculate_match_stats(away_home_prior, away_team)
        away_away_l10 = self.calculate_match_stats(away_away_prior, away_team)
        
        # Create TeamMatchStats objects
        home_stats = TeamMatchStats(
            match_id=match.id,
            team_name=home_team,
            is_home=1,
            # Last 5
            l5_shots_on_target_for=home_l5['shots_on_target_for'],
            l5_shots_on_target_against=home_l5['shots_on_target_against'],
            l5_goals_for=home_l5['goals_for'],
            l5_goals_against=home_l5['goals_against'],
            l5_corners_for=home_l5['corners_for'],
            l5_corners_against=home_l5['corners_against'],
            l5_yellow_cards=home_l5['yellow_cards'],
            l5_red_cards=home_l5['red_cards'],
            l5_fouls_for=home_l5['fouls_for'],
            l5_fouls_against=home_l5['fouls_against'],
            l5_wins=home_l5['wins'],
            l5_draws=home_l5['draws'],
            l5_losses=home_l5['losses'],
            l5_over_25=home_l5['over_25'],
            l5_btts=home_l5['btts'],
            # Last 10
            l10_shots_on_target_for=home_l10['shots_on_target_for'],
            l10_shots_on_target_against=home_l10['shots_on_target_against'],
            l10_goals_for=home_l10['goals_for'],
            l10_goals_against=home_l10['goals_against'],
            l10_corners_for=home_l10['corners_for'],
            l10_corners_against=home_l10['corners_against'],
            l10_yellow_cards=home_l10['yellow_cards'],
            l10_red_cards=home_l10['red_cards'],
            l10_fouls_for=home_l10['fouls_for'],
            l10_fouls_against=home_l10['fouls_against'],
            l10_wins=home_l10['wins'],
            l10_draws=home_l10['draws'],
            l10_losses=home_l10['losses'],
            l10_over_25=home_l10['over_25'],
            l10_btts=home_l10['btts'],
            # Home/Away
            home_l10_shots_on_target_for=home_home_l10['shots_on_target_for'],
            home_l10_shots_on_target_against=home_home_l10['shots_on_target_against'],
            home_l10_goals_for=home_home_l10['goals_for'],
            home_l10_goals_against=home_home_l10['goals_against'],
            home_l10_wins=home_home_l10['wins'],
            home_l10_draws=home_home_l10['draws'],
            home_l10_losses=home_home_l10['losses'],
            away_l10_shots_on_target_for=home_away_l10['shots_on_target_for'],
            away_l10_shots_on_target_against=home_away_l10['shots_on_target_against'],
            away_l10_goals_for=home_away_l10['goals_for'],
            away_l10_goals_against=home_away_l10['goals_against'],
            away_l10_wins=home_away_l10['wins'],
            away_l10_draws=home_away_l10['draws'],
            away_l10_losses=home_away_l10['losses'],
            # Data sufficiency
            has_enough_data_l5=1 if home_l5['count'] >= 5 else 0,
            has_enough_data_l10=1 if home_l10['count'] >= 10 else 0,
            prior_matches_count=home_l10['count'],
            days_rest=home_days_rest,
        )
        
        away_stats = TeamMatchStats(
            match_id=match.id,
            team_name=away_team,
            is_home=0,
            # Last 5
            l5_shots_on_target_for=away_l5['shots_on_target_for'],
            l5_shots_on_target_against=away_l5['shots_on_target_against'],
            l5_goals_for=away_l5['goals_for'],
            l5_goals_against=away_l5['goals_against'],
            l5_corners_for=away_l5['corners_for'],
            l5_corners_against=away_l5['corners_against'],
            l5_yellow_cards=away_l5['yellow_cards'],
            l5_red_cards=away_l5['red_cards'],
            l5_fouls_for=away_l5['fouls_for'],
            l5_fouls_against=away_l5['fouls_against'],
            l5_wins=away_l5['wins'],
            l5_draws=away_l5['draws'],
            l5_losses=away_l5['losses'],
            l5_over_25=away_l5['over_25'],
            l5_btts=away_l5['btts'],
            # Last 10
            l10_shots_on_target_for=away_l10['shots_on_target_for'],
            l10_shots_on_target_against=away_l10['shots_on_target_against'],
            l10_goals_for=away_l10['goals_for'],
            l10_goals_against=away_l10['goals_against'],
            l10_corners_for=away_l10['corners_for'],
            l10_corners_against=away_l10['corners_against'],
            l10_yellow_cards=away_l10['yellow_cards'],
            l10_red_cards=away_l10['red_cards'],
            l10_fouls_for=away_l10['fouls_for'],
            l10_fouls_against=away_l10['fouls_against'],
            l10_wins=away_l10['wins'],
            l10_draws=away_l10['draws'],
            l10_losses=away_l10['losses'],
            l10_over_25=away_l10['over_25'],
            l10_btts=away_l10['btts'],
            # Home/Away
            home_l10_shots_on_target_for=away_home_l10['shots_on_target_for'],
            home_l10_shots_on_target_against=away_home_l10['shots_on_target_against'],
            home_l10_goals_for=away_home_l10['goals_for'],
            home_l10_goals_against=away_home_l10['goals_against'],
            home_l10_wins=away_home_l10['wins'],
            home_l10_draws=away_home_l10['draws'],
            home_l10_losses=away_home_l10['losses'],
            away_l10_shots_on_target_for=away_away_l10['shots_on_target_for'],
            away_l10_shots_on_target_against=away_away_l10['shots_on_target_against'],
            away_l10_goals_for=away_away_l10['goals_for'],
            away_l10_goals_against=away_away_l10['goals_against'],
            away_l10_wins=away_away_l10['wins'],
            away_l10_draws=away_away_l10['draws'],
            away_l10_losses=away_away_l10['losses'],
            # Data sufficiency
            has_enough_data_l5=1 if away_l5['count'] >= 5 else 0,
            has_enough_data_l10=1 if away_l10['count'] >= 10 else 0,
            prior_matches_count=away_l10['count'],
            days_rest=away_days_rest,
        )
        
        return home_stats, away_stats
    
    def compute_all_team_stats(self, batch_size: int = 100):
        """Compute stats for all matches in the database."""
        matches = self.session.query(Match).filter(
            Match.home_score.isnot(None),
            Match.away_score.isnot(None),
            Match.match_date.isnot(None)
        ).order_by(Match.match_date).all()
        
        print(f"Found {len(matches)} completed matches")
        
        processed = 0
        skipped = 0
        
        for match in matches:
            # Check if stats already exist
            existing = self.session.query(TeamMatchStats).filter(
                TeamMatchStats.match_id == match.id
            ).first()
            if existing:
                skipped += 1
                continue
            
            home_stats, away_stats = self.compute_team_stats_for_match(match)
            if home_stats and away_stats:
                self.session.add(home_stats)
                self.session.add(away_stats)
            
            processed += 1
            if processed % batch_size == 0:
                self.session.commit()
                print(f"Processed {processed} matches...")
        
        self.session.commit()
        print(f"\nDone! Processed: {processed}, Skipped (already had stats): {skipped}")
        self.compute_upcoming_team_stats()
        return processed, skipped

    def compute_upcoming_team_stats(self) -> int:
        """Compute or refresh stats for upcoming (unfinished) matches using prior completed matches."""
        upcoming_matches = self.session.query(Match).filter(
            Match.home_score.is_(None),
            Match.away_score.is_(None),
            Match.match_date.isnot(None)
        ).order_by(Match.match_date).all()

        if not upcoming_matches:
            return 0

        updated = 0
        for match in upcoming_matches:
            self.session.query(TeamMatchStats).filter(
                TeamMatchStats.match_id == match.id
            ).delete()
            home_stats, away_stats = self.compute_team_stats_for_match(match)
            if home_stats and away_stats:
                self.session.add(home_stats)
                self.session.add(away_stats)
                updated += 1

        self.session.commit()
        print(f"Computed stats for {updated} upcoming matches")
        return updated
    
    def get_team_latest_stats(self, team_name: str) -> Optional[TeamMatchStats]:
        """Get the most recent stats for a team."""
        latest_match = self.session.query(Match).filter(
            or_(Match.home_team == team_name, Match.away_team == team_name),
            Match.home_score.isnot(None),
            Match.away_score.isnot(None)
        ).order_by(Match.match_date.desc()).first()
        
        if not latest_match:
            return None
        
        is_home = latest_match.home_team == team_name
        stats = self.session.query(TeamMatchStats).filter(
            TeamMatchStats.match_id == latest_match.id,
            TeamMatchStats.team_name == team_name
        ).first()
        
        return stats, latest_match
    
    def close(self):
        self.session.close()


def print_team_stats(team_name: str, db_path: str = None):
    """Print readable team stats for the latest match."""
    calc = TeamStatsCalculator(db_path)
    result = calc.get_team_latest_stats(team_name)
    calc.close()
    
    if not result or not result[0]:
        print(f"No stats found for {team_name}")
        return
    
    stats, match = result
    is_home = match.home_team == team_name
    opponent = match.away_team if is_home else match.home_team
    venue = "Home" if is_home else "Away"
    
    print(f"\n{'='*60}")
    print(f"{team_name} - Latest Match Stats ({venue} vs {opponent})")
    print(f"Match Date: {match.match_date}")
    print(f"Score: {match.home_score}-{match.away_score}")
    print(f"{'='*60}")
    
    def fmt(val, decimals=2):
        if val is None:
            return "N/A"
        return f"{val:.{decimals}f}"
    
    print(f"\n--- Last 5 Matches ---")
    print(f"Record: {stats.l5_wins}W - {stats.l5_draws}D - {stats.l5_losses}L")
    print(f"Shots on Target: {fmt(stats.l5_shots_on_target_for)} for / {fmt(stats.l5_shots_on_target_against)} against")
    print(f"Goals: {fmt(stats.l5_goals_for)} for / {fmt(stats.l5_goals_against)} against")
    print(f"Corners: {fmt(stats.l5_corners_for)} for / {fmt(stats.l5_corners_against)} against")
    print(f"Yellow Cards: {fmt(stats.l5_yellow_cards)} | Red Cards: {fmt(stats.l5_red_cards)}")
    print(f"Fouls: {fmt(stats.l5_fouls_for)} for / {fmt(stats.l5_fouls_against)} against")
    print(f"Over 2.5 Goals: {stats.l5_over_25}/5 | Both Teams Score: {stats.l5_btts}/5")
    
    print(f"\n--- Last 10 Matches ---")
    print(f"Record: {stats.l10_wins}W - {stats.l10_draws}D - {stats.l10_losses}L")
    print(f"Shots on Target: {fmt(stats.l10_shots_on_target_for)} for / {fmt(stats.l10_shots_on_target_against)} against")
    print(f"Goals: {fmt(stats.l10_goals_for)} for / {fmt(stats.l10_goals_against)} against")
    print(f"Corners: {fmt(stats.l10_corners_for)} for / {fmt(stats.l10_corners_against)} against")
    print(f"Over 2.5 Goals: {stats.l10_over_25}/10 | Both Teams Score: {stats.l10_btts}/10")
    
    print(f"\n--- Home/Away Split (Last 10) ---")
    print(f"Home: {stats.home_l10_wins}W - {stats.home_l10_draws}D - {stats.home_l10_losses}L | "
          f"SOT: {fmt(stats.home_l10_shots_on_target_for)} for / {fmt(stats.home_l10_shots_on_target_against)} against")
    print(f"Away: {stats.away_l10_wins}W - {stats.away_l10_draws}D - {stats.away_l10_losses}L | "
          f"SOT: {fmt(stats.away_l10_shots_on_target_for)} for / {fmt(stats.away_l10_shots_on_target_against)} against")
    
    print(f"\n--- Data Quality ---")
    print(f"Prior matches available: {stats.prior_matches_count}")
    print(f"Days rest since last game: {stats.days_rest if stats.days_rest is not None else 'N/A'}")
    print(f"Enough for 5-match stats: {'Yes' if stats.has_enough_data_l5 else 'No'}")
    print(f"Enough for 10-match stats: {'Yes' if stats.has_enough_data_l10 else 'No'}")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Compute team stats or look up a team")
    parser.add_argument("--team", type=str, help="Team name to look up")
    parser.add_argument("--compute-all", action="store_true", help="Compute stats for all matches")
    args = parser.parse_args()
    
    # Go up 5 levels: stats -> football -> sports -> src -> project_root
    db_path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))), 'data', 'matches.db')
    init_db(db_path)
    
    if args.compute_all:
        calc = TeamStatsCalculator(db_path)
        calc.compute_all_team_stats()
        calc.close()
    elif args.team:
        print_team_stats(args.team, db_path)
    else:
        print("Use --team 'Team Name' to look up a team, or --compute-all to compute all stats")
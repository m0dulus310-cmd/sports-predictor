import os
import sys
from datetime import date

# Go up 5 levels to reach project root
project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
sys.path.insert(0, project_root)
print(f"DEBUG: Added to sys.path: {project_root}")

from src.core.settings import get_settings
from src.db.models import Match, TeamMatchStats, get_session, init_db


def validate_team_stats(team_name: str, db_path: str = None):
    """Manually verify stats for a team by checking last 5 matches."""
    session = get_session(db_path)
    
    # Get the latest match for this team
    latest_match = session.query(Match).filter(
        (Match.home_team == team_name) | (Match.away_team == team_name),
        Match.home_score.isnot(None),
        Match.away_score.isnot(None)
    ).order_by(Match.match_date.desc()).first()
    
    if not latest_match:
        print(f"No completed matches found for {team_name}")
        session.close()
        return
    
    is_home = latest_match.home_team == team_name
    match_date = latest_match.match_date
    
    print(f"Validating {team_name} stats from match: {latest_match.home_team} {latest_match.home_score}-{latest_match.away_score} {latest_match.away_team} on {match_date}")
    print(f"Team played {'Home' if is_home else 'Away'}\n")
    
    # Get prior matches manually
    prior_matches = session.query(Match).filter(
        ((Match.home_team == team_name) | (Match.away_team == team_name)),
        Match.match_date < match_date,
        Match.home_score.isnot(None),
        Match.away_score.isnot(None)
    ).order_by(Match.match_date.desc()).limit(5).all()
    
    print(f"Found {len(prior_matches)} prior matches (last 5):")
    
    shots_for = []
    shots_against = []
    goals_for = []
    goals_against = []
    wins = draws = losses = 0
    
    for m in prior_matches:
        team_is_home = m.home_team == team_name
        if team_is_home:
            gf, ga = m.home_score, m.away_score
            sot_f, sot_a = m.home_shots_on_target, m.away_shots_on_target
        else:
            gf, ga = m.away_score, m.home_score
            sot_f, sot_a = m.away_shots_on_target, m.home_shots_on_target
        
        result = "W" if gf > ga else "D" if gf == ga else "L"
        if result == "W": wins += 1
        elif result == "D": draws += 1
        else: losses += 1
        
        if sot_f is not None:
            shots_for.append(sot_f)
        if sot_a is not None:
            shots_against.append(sot_a)
        goals_for.append(gf)
        goals_against.append(ga)
        
        opp = m.away_team if team_is_home else m.home_team
        venue = "H" if team_is_home else "A"
        print(f"  {m.match_date} {venue} vs {opp}: {gf}-{ga} ({result}) | SOT: {sot_f}-{sot_a}")
    
    # Calculate manual averages
    def avg(lst):
        return sum(lst) / len(lst) if lst else None
    
    print(f"\nManual Calculation (Last 5):")
    print(f"  Record: {wins}W-{draws}D-{losses}L")
    print(f"  Avg SOT For: {avg(shots_for):.2f}" if avg(shots_for) is not None else "  Avg SOT For: N/A")
    print(f"  Avg SOT Against: {avg(shots_against):.2f}" if avg(shots_against) is not None else "  Avg SOT Against: N/A")
    print(f"  Avg Goals For: {avg(goals_for):.2f}" if avg(goals_for) is not None else "  Avg Goals For: N/A")
    print(f"  Avg Goals Against: {avg(goals_against):.2f}" if avg(goals_against) is not None else "  Avg Goals Against: N/A")
    
    # Compare with stored stats
    stored = session.query(TeamMatchStats).filter(
        TeamMatchStats.match_id == latest_match.id,
        TeamMatchStats.team_name == team_name
    ).first()
    
    if stored:
        print(f"\nStored Stats:")
        print(f"  Record: {stored.l5_wins}W-{stored.l5_draws}D-{stored.l5_losses}L")
        print(f"  Avg SOT For: {stored.l5_shots_on_target_for:.2f}" if stored.l5_shots_on_target_for else "  Avg SOT For: N/A")
        print(f"  Avg SOT Against: {stored.l5_shots_on_target_against:.2f}" if stored.l5_shots_on_target_against else "  Avg SOT Against: N/A")
        print(f"  Avg Goals For: {stored.l5_goals_for:.2f}" if stored.l5_goals_for else "  Avg Goals For: N/A")
        print(f"  Avg Goals Against: {stored.l5_goals_against:.2f}" if stored.l5_goals_against else "  Avg Goals Against: N/A")
        
        # Check match
        matches = (
            wins == stored.l5_wins and
            draws == stored.l5_draws and
            losses == stored.l5_losses and
            (abs(avg(shots_for) - stored.l5_shots_on_target_for) < 0.01 if avg(shots_for) and stored.l5_shots_on_target_for else avg(shots_for) == stored.l5_shots_on_target_for) and
            (abs(avg(shots_against) - stored.l5_shots_on_target_against) < 0.01 if avg(shots_against) and stored.l5_shots_on_target_against else avg(shots_against) == stored.l5_shots_on_target_against)
        )
        
        if matches:
            print("\n[OK] VALIDATION PASSED: Manual calculation matches stored stats!")
        else:
            print("\n[FAIL] VALIDATION FAILED: Mismatch between manual and stored!")
    else:
        print("\nNo stored stats found for this match")
    
    session.close()


def check_data_quality(db_path: str = None):
    """Check overall data quality of computed stats."""
    session = get_session(db_path)
    
    total_stats = session.query(TeamMatchStats).count()
    stats_with_l5 = session.query(TeamMatchStats).filter(TeamMatchStats.has_enough_data_l5 == 1).count()
    stats_with_l10 = session.query(TeamMatchStats).filter(TeamMatchStats.has_enough_data_l10 == 1).count()
    
    print(f"\n=== Data Quality Report ===")
    print(f"Total team-match stat rows: {total_stats}")
    print(f"Rows with >=5 prior matches: {stats_with_l5} ({stats_with_l5/total_stats*100:.1f}%)")
    print(f"Rows with >=10 prior matches: {stats_with_l10} ({stats_with_l10/total_stats*100:.1f}%)")
    
    # Check for missing shots on target
    missing_sot = session.query(TeamMatchStats).filter(
        TeamMatchStats.l5_shots_on_target_for.is_(None)
    ).count()
    print(f"Rows missing L5 SOT For: {missing_sot}")
    
    # Sample some teams
    print(f"\n=== Sample Teams (Latest Stats) ===")
    latest_stats = session.query(TeamMatchStats).order_by(TeamMatchStats.id.desc()).limit(10).all()
    for s in latest_stats:
        has_l5 = "[OK]" if s.has_enough_data_l5 else "[NO]"
        has_l10 = "[OK]" if s.has_enough_data_l10 else "[NO]"
        sot_str = f"{s.l5_shots_on_target_for:.1f}" if s.l5_shots_on_target_for else "N/A"
        print(f"  {s.team_name}: L5 SOT={sot_str} | L5 WDL={s.l5_wins}-{s.l5_draws}-{s.l5_losses} | L5={has_l5} L10={has_l10}")
    
    session.close()


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Validate team stats")
    parser.add_argument("--team", type=str, help="Team name to validate")
    parser.add_argument("--quality", action="store_true", help="Run data quality check")
    args = parser.parse_args()
    
    db_path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))), 'data', 'matches.db')
    init_db(db_path)
    
    if args.team:
        validate_team_stats(args.team, db_path)
    elif args.quality:
        check_data_quality(db_path)
    else:
        print("Use --team 'Team Name' to validate a team, or --quality for overall check")
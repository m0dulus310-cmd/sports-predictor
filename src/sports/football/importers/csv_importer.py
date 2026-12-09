"""Import historical match data from football-data.co.uk CSV files.

CSV format (standard football-data.co.uk columns):
  Div, Date, Time, HomeTeam, AwayTeam, FTHG, FTAG, HTHG, HTAG,
  HS, AS, HST, AST, HC, AC, HF, AF, HY, AY, HR, AR,
  B365H, B365D, B365A, ...
"""

import os
import sys
import csv
import json
from datetime import datetime
from loguru import logger

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))

from src.db.models import Match, get_session, init_db
from src.core.leagues import LEAGUES, get_league_by_name
from src.sports.football.importers.team_names import normalize_team_name
from src.sports.football.value.analysis import compute_double_chance_odds

logger.remove()
logger.add(sys.stderr, level="INFO", format="<green>{time:HH:mm:ss}</green> | <level>{level: <8}</level> | {message}")


def parse_date(date_str: str) -> str:
    """Parse football-data.co.uk date format (DD/MM/YYYY or DD/MM/YY)."""
    if not date_str:
        return None
    for fmt in ("%d/%m/%Y", "%d/%m/%y", "%Y-%m-%d"):
        try:
            return datetime.strptime(date_str.strip(), fmt).date()
        except ValueError:
            continue
    return None


def parse_int(val) -> int:
    """Safely parse an integer from CSV."""
    if val is None or val == "" or val == "NA":
        return None
    try:
        return int(float(val))
    except (ValueError, TypeError):
        return None


def parse_float(val) -> float:
    """Safely parse a float from CSV."""
    if val is None or val == "" or val == "NA":
        return None
    try:
        return float(val)
    except (ValueError, TypeError):
        return None


def import_csv(csv_path: str, league_name: str, db_path: str = None, dry_run: bool = False) -> dict:
    """Import a football-data.co.uk CSV file into the database.

    Args:
        csv_path: Path to the CSV file.
        league_name: Name of the league (must match LEAGUES list).
        db_path: Path to SQLite database.
        dry_run: If True, don't save to DB, just report.

    Returns:
        dict with counts of imported/skipped/errors.
    """
    league = get_league_by_name(league_name)
    if not league:
        logger.error(f"Unknown league: {league_name}. Add it to src/core/leagues.py first.")
        return {"error": "unknown_league"}

    if not os.path.exists(csv_path):
        logger.error(f"CSV file not found: {csv_path}")
        return {"error": "file_not_found"}

    session = get_session(db_path)
    stats = {"imported": 0, "skipped": 0, "errors": 0, "total": 0}

    with open(csv_path, "r", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            stats["total"] += 1

            home_team = normalize_team_name(row.get("HomeTeam", "").strip())
            away_team = normalize_team_name(row.get("AwayTeam", "").strip())

            if not home_team or not away_team:
                stats["errors"] += 1
                continue

            match_date = parse_date(row.get("Date", ""))
            if not match_date:
                stats["errors"] += 1
                continue

            home_score = parse_int(row.get("FTHG"))
            away_score = parse_int(row.get("FTAG"))

            # Result
            result = None
            if home_score is not None and away_score is not None:
                if home_score > away_score:
                    result = "H"
                elif home_score < away_score:
                    result = "A"
                else:
                    result = "D"

            # Half-time
            ht_home = parse_int(row.get("HTHG"))
            ht_away = parse_int(row.get("HTAG"))

            # Shots
            home_shots = parse_int(row.get("HS"))
            away_shots = parse_int(row.get("AS"))
            home_sot = parse_int(row.get("HST"))
            away_sot = parse_int(row.get("AST"))

            # Corners
            home_corners = parse_int(row.get("HC"))
            away_corners = parse_int(row.get("AC"))

            # Fouls
            home_fouls = parse_int(row.get("HF"))
            away_fouls = parse_int(row.get("AF"))

            # Cards
            home_yellow = parse_int(row.get("HY"))
            away_yellow = parse_int(row.get("AY"))
            home_red = parse_int(row.get("HR"))
            away_red = parse_int(row.get("AR"))

            # Odds (Bet365, Pinnacle, Betway, Interwetten, or market average)
            home_odds = parse_float(row.get("B365H") or row.get("PSH") or row.get("BWH") or row.get("IWH") or row.get("AvgH"))
            draw_odds = parse_float(row.get("B365D") or row.get("PSD") or row.get("BWD") or row.get("IWD") or row.get("AvgD"))
            away_odds = parse_float(row.get("B365A") or row.get("PSA") or row.get("BWA") or row.get("IWA") or row.get("AvgA"))

            # Double chance odds derived from 1X2 odds
            dc_1x_odds, dc_x2_odds, dc_12_odds = compute_double_chance_odds(home_odds, draw_odds, away_odds)

            # Over/Under 2.5 odds
            over_25_odds = parse_float(row.get("B365>2.5") or row.get("B365O2.5") or row.get("P>2.5") or row.get("Avg>2.5"))
            under_25_odds = parse_float(row.get("B365<2.5") or row.get("B365U2.5") or row.get("P<2.5") or row.get("Avg<2.5"))

            # BTTS odds
            btts_yes_odds = parse_float(row.get("B365BTTS_Yes") or row.get("B365BTTSY") or row.get("BTTS_Yes"))
            btts_no_odds = parse_float(row.get("B365BTTS_No") or row.get("B365BTTSN") or row.get("BTTS_No"))

            # Time
            match_time = row.get("Time", "").strip() or None

            # Season from date (Aug-Jul)
            season_year = match_date.year
            if match_date.month < 7:
                season_year -= 1
            season = f"{season_year}/{season_year + 1}"

            # External ID: use CSV row composite key
            external_id = f"csv_{league_name}_{match_date.isoformat()}_{home_team}_{away_team}"

            # Check if already exists
            existing = session.query(Match).filter(Match.external_id == external_id).first()
            if existing:
                stats["skipped"] += 1
                continue

            # Also check by date + teams (in case API data exists)
            existing2 = session.query(Match).filter(
                Match.match_date == match_date,
                Match.home_team == home_team,
                Match.away_team == away_team
            ).first()
            if existing2:
                stats["skipped"] += 1
                continue

            if dry_run:
                stats["imported"] += 1
                continue

            match = Match(
                external_id=external_id,
                league=league_name,
                season=season,
                match_date=match_date,
                match_time=match_time,
                home_team=home_team,
                away_team=away_team,
                home_score=home_score,
                away_score=away_score,
                ht_home_score=ht_home,
                ht_away_score=ht_away,
                home_shots=home_shots,
                away_shots=away_shots,
                home_shots_on_target=home_sot,
                away_shots_on_target=away_sot,
                home_corners=home_corners,
                away_corners=away_corners,
                home_fouls=home_fouls,
                away_fouls=away_fouls,
                home_yellow_cards=home_yellow,
                away_yellow_cards=away_yellow,
                home_red_cards=home_red,
                away_red_cards=away_red,
                home_odds=home_odds,
                draw_odds=draw_odds,
                away_odds=away_odds,
                dc_1x_odds=dc_1x_odds,
                dc_x2_odds=dc_x2_odds,
                dc_12_odds=dc_12_odds,
                over_25_odds=over_25_odds,
                under_25_odds=under_25_odds,
                btts_yes_odds=btts_yes_odds,
                btts_no_odds=btts_no_odds,
                result=result,
            )

            try:
                session.add(match)
                session.commit()
                stats["imported"] += 1
            except Exception as e:
                session.rollback()
                logger.error(f"Failed to save {home_team} vs {away_team}: {e}")
                stats["errors"] += 1

    session.close()

    logger.info(f"CSV import complete: {stats['imported']} imported, {stats['skipped']} skipped, {stats['errors']} errors out of {stats['total']} rows")
    return stats


def backfill_double_chance_odds(db_path: str = None) -> int:
    """Populate missing double-chance odds on matches that already have 1X2 odds."""
    session = get_session(db_path)
    matches = session.query(Match).filter(
        Match.home_odds.isnot(None),
        Match.draw_odds.isnot(None),
        Match.away_odds.isnot(None),
        Match.dc_1x_odds.is_(None),
    ).all()
    updated = 0
    for m in matches:
        dc_1x, dc_x2, dc_12 = compute_double_chance_odds(m.home_odds, m.draw_odds, m.away_odds)
        if dc_1x or dc_x2 or dc_12:
            m.dc_1x_odds = dc_1x
            m.dc_x2_odds = dc_x2
            m.dc_12_odds = dc_12
            updated += 1
    session.commit()
    session.close()
    logger.info(f"Backfilled double-chance odds for {updated} matches")
    return updated


def import_all_csvs(csv_dir: str = None, db_path: str = None, dry_run: bool = False) -> dict:
    """Import all bundled football-data.co.uk CSV files from data/csv/."""
    project_root = os.path.dirname(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    )
    csv_dir = csv_dir or os.path.join(project_root, "data", "csv")
    init_db(db_path)

    code_to_league = {l["csv_code"]: l["name"] for l in LEAGUES if l.get("csv_code")}
    totals = {"files": 0, "imported": 0, "skipped": 0, "errors": 0}

    for fname in sorted(os.listdir(csv_dir)):
        if not fname.endswith(".csv"):
            continue
        csv_code = fname.split("_", 1)[0]
        league_name = code_to_league.get(csv_code)
        if not league_name:
            continue
        res = import_csv(os.path.join(csv_dir, fname), league_name, db_path=db_path, dry_run=dry_run)
        totals["files"] += 1
        totals["imported"] += res.get("imported", 0)
        totals["skipped"] += res.get("skipped", 0)
        totals["errors"] += res.get("errors", 0)

    logger.info(
        f"Imported {totals['files']} CSV files: "
        f"{totals['imported']} matches added, {totals['skipped']} skipped, {totals['errors']} errors"
    )
    return totals


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Import football-data.co.uk CSV into database")
    parser.add_argument("csv_path", nargs="?", default=None, help="Path to single CSV file")
    parser.add_argument("--league", default=None, help="League name (e.g. 'Premier League')")
    parser.add_argument("--import-all", action="store_true", help="Import all bundled CSVs in data/csv/")
    parser.add_argument("--db", default=None, help="Database path")
    parser.add_argument("--dry-run", action="store_true", help="Don't save, just report")
    args = parser.parse_args()

    project_root = os.path.dirname(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    )
    db_path = args.db or os.path.join(project_root, "data", "matches.db")

    if args.import_all:
        import_all_csvs(db_path=db_path, dry_run=args.dry_run)
    else:
        if not args.csv_path or not args.league:
            parser.error("Provide csv_path and --league, or pass --import-all")
        init_db(db_path)
        import_csv(args.csv_path, args.league, db_path, dry_run=args.dry_run)
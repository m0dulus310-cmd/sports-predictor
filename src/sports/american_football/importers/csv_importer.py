"""Import historical NFL games & team stats from nflverse open datasets.

Sources (0 API requests):
- Games & lines: https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv
- Weekly team box scores: https://github.com/nflverse/nflverse-data/releases/download/stats_team/stats_team_week_{season}.csv
"""

import csv
import os
import sys
from datetime import datetime
from typing import Dict, Optional, Tuple
import requests
from loguru import logger

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))))
from src.db.models import AmericanFootballMatch, get_session
from src.sports.american_football.importers.team_names import normalize_nfl_team_name

DEFAULT_SEASONS = (2020, 2021, 2022, 2023, 2024, 2025)

GAMES_CSV_URL = "https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv"
TEAM_STATS_URL_TEMPLATE = (
    "https://github.com/nflverse/nflverse-data/releases/download/stats_team/stats_team_week_{season}.csv"
)


def _parse_int(val) -> Optional[int]:
    if val is None or val == "" or val == "NA":
        return None
    try:
        return int(round(float(val)))
    except (TypeError, ValueError):
        return None


def _parse_float(val) -> Optional[float]:
    if val is None or val == "" or val == "NA":
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _parse_date(val: str):
    if not val:
        return None
    try:
        return datetime.strptime(val.strip()[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def _moneyline_to_decimal(ml: Optional[float]) -> Optional[float]:
    """Convert US moneyline odds (e.g. -150 or +130) to decimal odds."""
    if ml is None or ml == 0:
        return None
    if ml > 0:
        return round(1.0 + (ml / 100.0), 3)
    return round(1.0 + (100.0 / abs(ml)), 3)


def download_nflverse_csvs(cache_dir: str, seasons: Tuple[int, ...] = DEFAULT_SEASONS) -> Dict[str, object]:
    """Download games.csv and per-season team stats CSVs to cache_dir if missing."""
    os.makedirs(cache_dir, exist_ok=True)

    games_path = os.path.join(cache_dir, "games.csv")
    if not os.path.exists(games_path):
        logger.info("Downloading nflverse games.csv from GitHub...")
        r = requests.get(GAMES_CSV_URL, timeout=60)
        r.raise_for_status()
        with open(games_path, "wb") as f:
            f.write(r.content)
        logger.info(f"Saved {games_path} ({len(r.content):,} bytes)")

    team_stats_paths = {}
    for season in seasons:
        path = os.path.join(cache_dir, f"stats_team_week_{season}.csv")
        if not os.path.exists(path):
            url = TEAM_STATS_URL_TEMPLATE.format(season=season)
            logger.info(f"Downloading stats_team_week_{season}.csv from nflverse...")
            r = requests.get(url, timeout=60)
            if r.status_code == 200:
                with open(path, "wb") as f:
                    f.write(r.content)
                logger.info(f"Saved {path} ({len(r.content):,} bytes)")
            else:
                logger.warning(f"stats_team_week_{season}.csv not available (HTTP {r.status_code})")
                continue
        team_stats_paths[season] = path

    return {"games": games_path, "team_stats": team_stats_paths}


def _extract_team_stats(row: Optional[Dict], prefix: str) -> Dict:
    if not row:
        return {}
    gross_pass = _parse_int(row.get("passing_yards"))
    sack_yards = _parse_int(row.get("sack_yards_lost")) or 0  # stored as negative in nflverse
    rush_yards = _parse_int(row.get("rushing_yards"))

    net_pass = (gross_pass + sack_yards) if gross_pass is not None else None
    total_yards = (net_pass + rush_yards) if (net_pass is not None and rush_yards is not None) else None

    ints = _parse_int(row.get("passing_interceptions")) or 0
    fumbles_lost = _parse_int(row.get("fumbles_lost_total"))
    if fumbles_lost is None:
        fumbles_lost = (_parse_int(row.get("rushing_fumbles_lost")) or 0) + (_parse_int(row.get("receiving_fumbles_lost")) or 0)
    turnovers = ints + fumbles_lost if (row.get("passing_interceptions") not in (None, "")) else None

    pass_fd = _parse_int(row.get("passing_first_downs")) or 0
    rush_fd = _parse_int(row.get("rushing_first_downs")) or 0
    first_downs = (pass_fd + rush_fd) if (row.get("passing_first_downs") not in (None, "")) else None

    return {
        f"{prefix}_total_yards": total_yards,
        f"{prefix}_passing_yards": net_pass,
        f"{prefix}_rushing_yards": rush_yards,
        f"{prefix}_turnovers": turnovers,
        f"{prefix}_sacks": _parse_int(row.get("def_sacks")),
        f"{prefix}_sacks_allowed": _parse_int(row.get("sacks_suffered")),
        f"{prefix}_penalties": _parse_int(row.get("penalties")),
        f"{prefix}_penalty_yards": _parse_int(row.get("penalty_yards")),
        f"{prefix}_first_downs": first_downs,
    }


def import_nflverse_data(
    games_csv_path: str,
    team_stats_paths: Dict[int, str],
    seasons: Tuple[int, ...] = DEFAULT_SEASONS,
    db_path: str = None,
) -> Dict:
    """Import NFL games and per-game team stats into american_football_matches."""
    # Load team stats indexed by (game_id, team_abbr)
    stats_lookup: Dict[Tuple[str, str], Dict] = {}
    for season, path in team_stats_paths.items():
        if not os.path.exists(path):
            continue
        with open(path, "r", encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                gid = (row.get("game_id") or "").strip()
                team = (row.get("team") or "").strip()
                if gid and team:
                    stats_lookup[(gid, team)] = row

    session = get_session(db_path)
    existing_ids = {r[0] for r in session.query(AmericanFootballMatch.external_id).all()}

    counts = {"imported": 0, "skipped": 0, "errors": 0, "missing_team_stats": 0}
    to_add = []
    season_set = set(seasons)

    with open(games_csv_path, "r", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            s_int = _parse_int(row.get("season"))
            if s_int not in season_set:
                continue

            gid = (row.get("game_id") or "").strip()
            if not gid:
                continue
            ext_id = f"nflverse_{gid}"
            if ext_id in existing_ids:
                counts["skipped"] += 1
                continue

            match_date = _parse_date(row.get("gameday"))
            home_abbr = (row.get("home_team") or "").strip()
            away_abbr = (row.get("away_team") or "").strip()
            home_team = normalize_nfl_team_name(home_abbr)
            away_team = normalize_nfl_team_name(away_abbr)

            home_score = _parse_int(row.get("home_score"))
            away_score = _parse_int(row.get("away_score"))

            # Skip unplayed games with no score unless they are current upcoming fixtures
            result = None
            if home_score is not None and away_score is not None:
                if home_score > away_score:
                    result = "H"
                elif away_score > home_score:
                    result = "A"
                else:
                    result = "T"

            if not match_date or not home_team or not away_team:
                counts["errors"] += 1
                continue

            home_stats_row = stats_lookup.get((gid, home_abbr))
            away_stats_row = stats_lookup.get((gid, away_abbr))
            if home_score is not None and (not home_stats_row or not away_stats_row):
                counts["missing_team_stats"] += 1

            payload = {
                "external_id": ext_id,
                "league": "NFL",
                "season": str(s_int),
                "season_type": (row.get("game_type") or "REG").strip(),
                "week": _parse_int(row.get("week")),
                "match_date": match_date,
                "match_time": (row.get("gametime") or "").strip() or None,
                "home_team": home_team,
                "away_team": away_team,
                "home_score": home_score,
                "away_score": away_score,
                "result": result,
                "home_rest_days": _parse_int(row.get("home_rest")),
                "away_rest_days": _parse_int(row.get("away_rest")),
                "home_odds": _moneyline_to_decimal(_parse_float(row.get("home_moneyline"))),
                "away_odds": _moneyline_to_decimal(_parse_float(row.get("away_moneyline"))),
                "spread_line": _parse_float(row.get("spread_line")),
                "total_line": _parse_float(row.get("total_line")),
            }
            payload.update(_extract_team_stats(home_stats_row, "home"))
            payload.update(_extract_team_stats(away_stats_row, "away"))

            to_add.append(AmericanFootballMatch(**payload))
            existing_ids.add(ext_id)
            counts["imported"] += 1

    if to_add:
        session.bulk_save_objects(to_add)
        session.commit()
    session.close()

    logger.info(
        f"nflverse import complete: {counts['imported']} imported, "
        f"{counts['skipped']} skipped, {counts['errors']} errors"
    )
    return counts

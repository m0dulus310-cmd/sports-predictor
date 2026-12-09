"""Import historical NBA team box-score data from NocturneBear/NBA-Data-2010-2024 CSVs."""

import csv
import os
import sys
from collections import defaultdict
from datetime import datetime
from typing import Dict, List, Optional, Tuple
import requests
from loguru import logger

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))))
from src.db.models import BasketballMatch, get_session, init_db
from src.sports.basketball.importers.team_names import normalize_nba_team_name

DEFAULT_SEASONS = ("2021-22", "2022-23", "2023-24")

CSV_SOURCES = {
    "Regular Season": (
        "regular_season_totals_2010_2024.csv",
        "https://raw.githubusercontent.com/NocturneBear/NBA-Data-2010-2024/main/regular_season_totals_2010_2024.csv",
    ),
    "Playoffs": (
        "play_off_totals_2010_2024.csv",
        "https://raw.githubusercontent.com/NocturneBear/NBA-Data-2010-2024/main/play_off_totals_2010_2024.csv",
    ),
}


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
        return round(float(val), 4)
    except (TypeError, ValueError):
        return None


def _parse_date(val: str):
    if not val:
        return None
    text = val.strip()[:10]
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def download_open_nba_csvs(cache_dir: str) -> Dict[str, str]:
    """Download NocturneBear NBA CSVs to cache_dir if not already present."""
    os.makedirs(cache_dir, exist_ok=True)
    paths = {}
    for season_type, (filename, url) in CSV_SOURCES.items():
        local_path = os.path.join(cache_dir, filename)
        if not os.path.exists(local_path):
            logger.info(f"Downloading {filename} from GitHub...")
            resp = requests.get(url, timeout=60)
            resp.raise_for_status()
            with open(local_path, "wb") as f:
                f.write(resp.content)
            logger.info(f"Saved {local_path} ({len(resp.content):,} bytes)")
        paths[season_type] = local_path
    return paths


def _extract_team_stats(row: Dict, prefix: str) -> Dict:
    return {
        f"{prefix}_fgm": _parse_int(row.get("FGM")),
        f"{prefix}_fga": _parse_int(row.get("FGA")),
        f"{prefix}_fg_pct": _parse_float(row.get("FG_PCT")),
        f"{prefix}_3pm": _parse_int(row.get("FG3M")),
        f"{prefix}_3pa": _parse_int(row.get("FG3A")),
        f"{prefix}_3p_pct": _parse_float(row.get("FG3_PCT")),
        f"{prefix}_ftm": _parse_int(row.get("FTM")),
        f"{prefix}_fta": _parse_int(row.get("FTA")),
        f"{prefix}_ft_pct": _parse_float(row.get("FT_PCT")),
        f"{prefix}_off_rebounds": _parse_int(row.get("OREB")),
        f"{prefix}_def_rebounds": _parse_int(row.get("DREB")),
        f"{prefix}_rebounds": _parse_int(row.get("REB")),
        f"{prefix}_assists": _parse_int(row.get("AST")),
        f"{prefix}_turnovers": _parse_int(row.get("TOV")),
        f"{prefix}_steals": _parse_int(row.get("STL")),
        f"{prefix}_blocks": _parse_int(row.get("BLK")),
        f"{prefix}_fouls": _parse_int(row.get("PF")),
    }


def import_nba_csv(
    csv_path: str,
    season_type: str = "Regular Season",
    seasons: Tuple[str, ...] = DEFAULT_SEASONS,
    db_path: str = None,
    dry_run: bool = False,
) -> Dict:
    """Import NBA games from a NocturneBear totals CSV file into basketball_matches."""
    if not os.path.exists(csv_path):
        return {"error": "file_not_found", "imported": 0, "skipped": 0, "errors": 0}

    grouped_rows = defaultdict(list)
    with open(csv_path, "r", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            season = (row.get("SEASON_YEAR") or "").strip()
            if seasons and season not in seasons:
                continue
            gid = (row.get("GAME_ID") or "").strip()
            if gid:
                grouped_rows[gid].append(row)

    session = get_session(db_path)
    existing_ids = {
        r[0] for r in session.query(BasketballMatch.external_id).all()
    }
    stats = {"imported": 0, "skipped": 0, "errors": 0, "total_games": len(grouped_rows)}
    to_add = []

    for gid, rows in grouped_rows.items():
        # Deduplicate duplicate rows in source CSV (e.g. duplicated 2023-24 playoff rows)
        unique_by_matchup = {}
        for r in rows:
            mkey = (r.get("MATCHUP") or "").strip()
            if mkey and mkey not in unique_by_matchup:
                unique_by_matchup[mkey] = r
        deduped = list(unique_by_matchup.values())

        if len(deduped) != 2:
            stats["errors"] += 1
            continue

        home_row = next((r for r in deduped if " vs. " in (r.get("MATCHUP") or "")), None)
        away_row = next((r for r in deduped if " @ " in (r.get("MATCHUP") or "")), None)
        if not home_row or not away_row:
            stats["errors"] += 1
            continue

        external_id = f"nba_csv_{gid}"
        if external_id in existing_ids:
            stats["skipped"] += 1
            continue

        match_date = _parse_date(home_row.get("GAME_DATE"))
        home_team = normalize_nba_team_name(home_row.get("TEAM_NAME"))
        away_team = normalize_nba_team_name(away_row.get("TEAM_NAME"))
        home_score = _parse_int(home_row.get("PTS"))
        away_score = _parse_int(away_row.get("PTS"))

        if not match_date or not home_team or not away_team or home_score is None or away_score is None:
            stats["errors"] += 1
            continue

        result = "H" if home_score > away_score else "A"
        if dry_run:
            stats["imported"] += 1
            continue

        payload = {
            "external_id": external_id,
            "league": "NBA",
            "season": (home_row.get("SEASON_YEAR") or "").strip(),
            "season_type": season_type,
            "match_date": match_date,
            "match_time": None,
            "home_team": home_team,
            "away_team": away_team,
            "home_score": home_score,
            "away_score": away_score,
            "result": result,
        }
        payload.update(_extract_team_stats(home_row, "home"))
        payload.update(_extract_team_stats(away_row, "away"))

        to_add.append(BasketballMatch(**payload))
        existing_ids.add(external_id)
        stats["imported"] += 1

    if to_add and not dry_run:
        session.bulk_save_objects(to_add)
        session.commit()

    session.close()
    logger.info(
        f"NBA CSV ({season_type}) import complete: "
        f"{stats['imported']} imported, {stats['skipped']} skipped, {stats['errors']} errors"
    )
    return stats

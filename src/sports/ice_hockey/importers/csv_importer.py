"""CSV importer for historical NHL games."""

import csv
from datetime import datetime
from typing import Dict, Optional

from src.db.models import IceHockeyMatch, get_session, init_db
from src.sports.ice_hockey.importers.team_names import normalize_nhl_team


def _to_int(val) -> Optional[int]:
    try:
        if val is None or str(val).strip() == "":
            return None
        return int(float(val))
    except (ValueError, TypeError):
        return None


def _to_float(val) -> Optional[float]:
    try:
        if val is None or str(val).strip() == "":
            return None
        return float(val)
    except (ValueError, TypeError):
        return None


def import_nhl_csv(csv_path: str, db_path: Optional[str] = None, league: str = "NHL") -> Dict[str, int]:
    init_db(db_path)
    session = get_session(db_path)
    added = 0
    updated = 0
    try:
        with open(csv_path, "r", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            for row in reader:
                raw_date = (row.get("date") or row.get("match_date") or "").strip()
                if not raw_date:
                    continue
                mdate = datetime.strptime(raw_date[:10], "%Y-%m-%d").date()
                home = normalize_nhl_team(row.get("home_team") or row.get("home") or "")
                away = normalize_nhl_team(row.get("away_team") or row.get("away") or "")
                if not home or not away:
                    continue
                season = (row.get("season") or f"{mdate.year}").strip()
                ext_id = (row.get("external_id") or f"nhl_{mdate.isoformat()}_{home}_{away}").strip()
                hs = _to_int(row.get("home_score"))
                as_ = _to_int(row.get("away_score"))
                res = None
                if hs is not None and as_ is not None:
                    res = "H" if hs > as_ else "A"

                existing = session.query(IceHockeyMatch).filter(IceHockeyMatch.external_id == ext_id).first()
                if existing:
                    existing.home_score = hs
                    existing.away_score = as_
                    existing.result = res
                    existing.fixture_status = "FT" if res else (row.get("status") or existing.fixture_status or "NS")
                    updated += 1
                else:
                    session.add(
                        IceHockeyMatch(
                            external_id=ext_id,
                            league=league,
                            season=season,
                            match_date=mdate,
                            fixture_status="FT" if res else (row.get("status") or "NS"),
                            home_team=home,
                            away_team=away,
                            home_score=hs,
                            away_score=as_,
                            home_reg_score=_to_int(row.get("home_reg_score")),
                            away_reg_score=_to_int(row.get("away_reg_score")),
                            result=res,
                            home_shots=_to_int(row.get("home_shots")),
                            away_shots=_to_int(row.get("away_shots")),
                            home_pp_goals=_to_int(row.get("home_pp_goals")),
                            away_pp_goals=_to_int(row.get("away_pp_goals")),
                            home_pim=_to_int(row.get("home_pim")),
                            away_pim=_to_int(row.get("away_pim")),
                            home_odds=_to_float(row.get("home_odds")),
                            away_odds=_to_float(row.get("away_odds")),
                            puck_line=_to_float(row.get("puck_line")) or -1.5,
                            total_line=_to_float(row.get("total_line")) or 5.5,
                        )
                    )
                    added += 1
        session.commit()
        return {"added": added, "updated": updated}
    finally:
        session.close()

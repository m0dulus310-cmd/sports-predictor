"""Cross-sport health census, status banners, and >24h staleness alerts."""

from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from src.core.settings import get_settings
from src.db.models import (
    AmericanFootballMatch,
    AmericanFootballPredictionLog,
    AmericanFootballTeamGameStats,
    BasketballMatch,
    BasketballPredictionLog,
    BasketballTeamGameStats,
    IceHockeyMatch,
    IceHockeyPredictionLog,
    IceHockeyTeamGameStats,
    Match,
    PredictionLog,
    TeamMatchStats,
    get_session,
)

WAT_TZ = timezone(timedelta(hours=1))

SPORT_ENDPOINTS = {
    "Football": "https://v3.football.api-sports.io",
    "Basketball": "https://v1.basketball.api-sports.io",
    "American Football": "https://v1.american-football.api-sports.io",
    "Ice Hockey": "https://v1.hockey.api-sports.io",
}


def get_sport_health_summary(
    db_path: str,
    now_dt: Optional[datetime] = None,
) -> List[Dict]:
    """Return per-sport health census (games, date range, upcoming 36h, stats, logs, status, stale >24h)."""
    settings = get_settings()
    ref_utc = now_dt or datetime.now(timezone.utc).replace(tzinfo=None)
    ref_wat = ref_utc.replace(tzinfo=timezone.utc).astimezone(WAT_TZ)
    end_wat_d = (ref_wat + timedelta(hours=36)).date()
    start_wat_d = ref_wat.date()

    specs = [
        ("Football", Match, TeamMatchStats, PredictionLog, bool(settings.get_football_api_key())),
        ("Basketball", BasketballMatch, BasketballTeamGameStats, BasketballPredictionLog, bool(settings.get_basketball_api_key())),
        ("American Football", AmericanFootballMatch, AmericanFootballTeamGameStats, AmericanFootballPredictionLog, bool(settings.get_american_football_api_key())),
        ("Ice Hockey", IceHockeyMatch, IceHockeyTeamGameStats, IceHockeyPredictionLog, bool(settings.get_ice_hockey_api_key())),
    ]

    session = get_session(db_path)
    out: List[Dict] = []
    try:
        for sport, m_cls, s_cls, l_cls, key_ok in specs:
            total_games = session.query(m_cls).count()
            min_d = session.query(m_cls.match_date).order_by(m_cls.match_date.asc()).limit(1).scalar()
            max_d = session.query(m_cls.match_date).order_by(m_cls.match_date.desc()).limit(1).scalar()
            upcoming_36h = (
                session.query(m_cls)
                .filter(
                    m_cls.home_score.is_(None),
                    m_cls.match_date >= start_wat_d,
                    m_cls.match_date <= end_wat_d,
                )
                .count()
            )
            stats_rows = session.query(s_cls).count()
            log_rows = session.query(l_cls).count()

            stale_24h = False
            if total_games == 0:
                status = "Not loaded"
                status_note = "Data loading (0 games saved yet)."
            elif sport == "American Football" and upcoming_36h == 0:
                status = "Out of season"
                status_note = f"Out of season (last saved game: {max_d}; free API-Sports plan covers 2022–2024)."
            elif upcoming_36h == 0 and max_d is not None and (ref_wat.date() - max_d).days >= 2:
                status = "Stale (>24h)"
                status_note = f"No fixtures downloaded since {max_d} (>24h old)."
                stale_24h = True
            else:
                status = "Working"
                status_note = f"Working ({upcoming_36h} upcoming in next 36h WAT)."

            out.append({
                "sport": sport,
                "endpoint": SPORT_ENDPOINTS[sport],
                "key_configured": key_ok,
                "games_saved": total_games,
                "min_date": str(min_d) if min_d else None,
                "max_date": str(max_d) if max_d else None,
                "upcoming_36h": upcoming_36h,
                "stats_rows": stats_rows,
                "log_rows": log_rows,
                "status": status,
                "status_note": status_note,
                "is_stale_24h": stale_24h,
            })
        return out
    finally:
        session.close()

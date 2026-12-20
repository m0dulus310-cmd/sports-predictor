"""Create a small, read-only SQLite snapshot (data/snapshot.db) for online hosting.

Includes ONLY what the Streamlit web app needs to display:
- Upcoming matches/games
- Last N completed matches per team (default 10) + their precomputed team stats
- All saved prediction_log entries across Football, Basketball, and American Football

Excludes full multi-year history, API keys, and any personal data.
"""

import os
import sqlite3
import sys
from collections import defaultdict
from typing import Dict, Set

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from src.db.models import init_db

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_FULL_DB = os.path.join(PROJECT_ROOT, "data", "matches.db")
DEFAULT_SNAPSHOT_DB = os.path.join(PROJECT_ROOT, "data", "snapshot.db")


def _select_match_ids(
    conn: sqlite3.Connection,
    match_table: str,
    log_table: str,
    recent_per_team: int = 10,
) -> Set[int]:
    """Select upcoming, prediction-logged, and recent-per-team completed match IDs."""
    cur = conn.cursor()
    ids: Set[int] = set()

    # 1. All upcoming / unfinished matches
    for (mid,) in cur.execute(
        f"SELECT id FROM {match_table} WHERE home_score IS NULL"
    ).fetchall():
        ids.add(mid)

    # 2. All matches referenced in the predictions log
    for (mid,) in cur.execute(f"SELECT DISTINCT match_id FROM {log_table}").fetchall():
        ids.add(mid)

    # 3. Last N completed matches per team (covers latest stats + L5/L10 displays)
    team_counts: Dict[str, int] = defaultdict(int)
    rows = cur.execute(
        f"""
        SELECT id, home_team, away_team
        FROM {match_table}
        WHERE home_score IS NOT NULL AND away_score IS NOT NULL
        ORDER BY match_date DESC, id DESC
        """
    ).fetchall()
    for mid, home, away in rows:
        if team_counts[home] < recent_per_team or team_counts[away] < recent_per_team:
            ids.add(mid)
            team_counts[home] += 1
            team_counts[away] += 1

    return ids


def _copy_rows(
    src_conn: sqlite3.Connection,
    dst_conn: sqlite3.Connection,
    table: str,
    where_clause: str = "",
):
    src_cur = src_conn.cursor()
    dst_cur = dst_conn.cursor()

    cols = [r[1] for r in dst_cur.execute(f"PRAGMA table_info({table})").fetchall()]
    src_cols = {r[1] for r in src_cur.execute(f"PRAGMA table_info({table})").fetchall()}
    common_cols = [c for c in cols if c in src_cols]
    if not common_cols:
        return 0

    col_list = ", ".join(common_cols)
    placeholders = ", ".join(["?"] * len(common_cols))
    query = f"SELECT {col_list} FROM {table}"
    if where_clause:
        query += f" WHERE {where_clause}"

    rows = src_cur.execute(query).fetchall()
    if rows:
        dst_cur.executemany(
            f"INSERT INTO {table} ({col_list}) VALUES ({placeholders})", rows
        )
    return len(rows)


def create_snapshot(
    full_db_path: str = DEFAULT_FULL_DB,
    snapshot_db_path: str = DEFAULT_SNAPSHOT_DB,
    recent_per_team: int = 10,
) -> Dict:
    """Build a compact, vacuumed SQLite snapshot at snapshot_db_path."""
    if not os.path.exists(full_db_path):
        raise FileNotFoundError(f"Full database not found at {full_db_path}")

    tmp_path = snapshot_db_path + ".tmp"
    if os.path.exists(tmp_path):
        os.remove(tmp_path)

    # Create clean schema on temp DB
    engine = init_db(tmp_path)
    engine.dispose()

    src = sqlite3.connect(full_db_path)
    dst = sqlite3.connect(tmp_path)

    counts = {}
    specs = [
        ("matches", "team_match_stats", "prediction_log"),
        ("basketball_matches", "basketball_team_game_stats", "basketball_prediction_log"),
        ("american_football_matches", "american_football_team_game_stats", "american_football_prediction_log"),
    ]

    for m_tbl, s_tbl, l_tbl in specs:
        m_ids = _select_match_ids(src, m_tbl, l_tbl, recent_per_team=recent_per_team)
        if m_ids:
            id_csv = ",".join(str(i) for i in sorted(m_ids))
            m_cnt = _copy_rows(src, dst, m_tbl, f"id IN ({id_csv})")
            s_cnt = _copy_rows(src, dst, s_tbl, f"match_id IN ({id_csv})")
            if m_tbl == "matches":
                _copy_rows(src, dst, "odds_snapshots", f"match_id IN ({id_csv})")
        else:
            m_cnt = 0
            s_cnt = 0
        l_cnt = _copy_rows(src, dst, l_tbl)
        counts[m_tbl] = {"matches": m_cnt, "stats": s_cnt, "logs": l_cnt}

    dst.commit()
    dst.execute("VACUUM")
    dst.close()
    src.close()

    if os.path.exists(snapshot_db_path):
        os.remove(snapshot_db_path)
    os.replace(tmp_path, snapshot_db_path)

    size_bytes = os.path.getsize(snapshot_db_path)
    counts["size_bytes"] = size_bytes
    counts["size_mb"] = round(size_bytes / (1024 * 1024), 2)
    return counts


if __name__ == "__main__":
    summary = create_snapshot()
    print(f"Created read-only snapshot at {DEFAULT_SNAPSHOT_DB} ({summary['size_mb']} MB)")
    for tbl in ("matches", "basketball_matches", "american_football_matches"):
        info = summary[tbl]
        print(f"  {tbl}: {info['matches']} games, {info['stats']} stat rows, {info['logs']} log rows")

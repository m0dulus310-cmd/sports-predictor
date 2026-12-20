"""CLI entry point for scheduled 90-minute odds refresh + snapshot rebuild."""

import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from src.core.daily_log import sanitize_secrets
from src.core.odds_refresh import run_odds_refresh
from src.core.telegram_notifier import send_odds_health_alert
from src.create_snapshot import DEFAULT_FULL_DB, DEFAULT_SNAPSHOT_DB, create_snapshot


def main():
    db_path = DEFAULT_FULL_DB if os.path.exists(DEFAULT_FULL_DB) else DEFAULT_SNAPSHOT_DB
    res = run_odds_refresh(db_path=db_path)
    print(
        f"[Odds Refresh] status={res['status']} requests={res['requests_used']} "
        f"games_updated={res['games_updated']} snapshots={res['snapshots_saved']} "
        f"budget_left={res['odds_budget_remaining']}"
    )
    if res.get("error"):
        print(f"[Odds Refresh] note={sanitize_secrets(res['error'])}")

    if os.path.exists(DEFAULT_FULL_DB) and res.get("games_updated", 0) > 0:
        snap = create_snapshot(DEFAULT_FULL_DB, DEFAULT_SNAPSHOT_DB)
        print(f"[Snapshot] Rebuilt {DEFAULT_SNAPSHOT_DB} ({snap['size_mb']} MB)")

    try:
        send_odds_health_alert(db_path=db_path)
    except Exception:
        pass


if __name__ == "__main__":
    main()

"""Daily laptop refresh script: update data, log/check picks, build snapshot, push to GitHub.

Usage:
    python src/daily_refresh.py            # Update data, build snapshot, commit & push
    python src/daily_refresh.py --no-push  # Update data & build snapshot locally only
"""

import argparse
import os
import subprocess
import sys
from datetime import date

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

from src.core.weekly_report import print_weekly_report
from src.create_snapshot import DEFAULT_FULL_DB, DEFAULT_SNAPSHOT_DB, create_snapshot
from src.db.models import init_db
from src.download_upcoming import download_upcoming_fixtures
from src.sports.american_football.backtest.predict import AmericanFootballBacktestEngine
from src.sports.american_football.picks.top_picks import find_top_nfl_picks
from src.sports.basketball.backtest.predict import BasketballBacktestEngine
from src.sports.basketball.picks.top_picks import find_top_basketball_picks
from src.sports.football.backtest.predict import BacktestEngine
from src.sports.football.picks.top_picks import find_top_picks


def run_daily_refresh(
    db_path: str = DEFAULT_FULL_DB,
    snapshot_path: str = DEFAULT_SNAPSHOT_DB,
    days_ahead: int = 7,
    push_to_github: bool = True,
) -> dict:
    init_db(db_path)

    print("=" * 60)
    print(f"DAILY REFRESH ({date.today()})")
    print("=" * 60)

    # 1. Download upcoming football fixtures & odds (respects 90/day cap)
    print("\n[1/5] Updating upcoming football fixtures & odds...")
    try:
        download_upcoming_fixtures(db_path=db_path, days_ahead=days_ahead)
    except Exception as exc:
        print(f"Warning: Upcoming fixtures download skipped/failed: {exc}")

    # 2. Check pending predictions against completed results first
    print("\n[2/5] Checking finished matches against logged predictions...")
    fb_eng = BacktestEngine(db_path)
    fb_check = fb_eng.check_predictions()
    fb_eng.close()

    bb_eng = BasketballBacktestEngine(db_path)
    bb_check = bb_eng.check_predictions()
    bb_eng.close()

    nf_eng = AmericanFootballBacktestEngine(db_path)
    nf_check = nf_eng.check_predictions()
    nf_eng.close()

    print(
        f"Newly resolved — Football: {fb_check['checked']}, "
        f"Basketball: {bb_check['checked']}, NFL: {nf_check['checked']}"
    )
    print_weekly_report(db_path=db_path)

    # 3. Generate & log picks before kickoff (paused bet types automatically excluded)
    print("\n[3/5] Logging qualified upcoming picks...")
    fb_picks = find_top_picks(db_path=db_path, days_ahead=days_ahead, log_predictions=True)
    bb_picks = find_top_basketball_picks(db_path=db_path, days_ahead=days_ahead, log_predictions=True)
    nf_picks = find_top_nfl_picks(db_path=db_path, days_ahead=days_ahead, log_predictions=True)
    print(f"Upcoming picks generated — Football: {len(fb_picks)}, Basketball: {len(bb_picks)}, NFL: {len(nf_picks)}")

    # 4. Create compact read-only snapshot for Streamlit Cloud
    print("\n[4/5] Building read-only snapshot (data/snapshot.db)...")
    snap_info = create_snapshot(full_db_path=db_path, snapshot_db_path=snapshot_path)
    print(f"Snapshot ready: {snap_info['size_mb']} MB")

    # 5. Commit & push ONLY snapshot (+ results if changed) to GitHub
    pushed = False
    if push_to_github:
        print("\n[5/5] Pushing snapshot to GitHub...")
        subprocess.run(
            ["git", "add", "data/snapshot.db", "results/"],
            cwd=PROJECT_ROOT,
            check=True,
        )
        diff_res = subprocess.run(
            ["git", "diff", "--cached", "--quiet"],
            cwd=PROJECT_ROOT,
        )
        if diff_res.returncode == 0:
            print("No snapshot changes to commit.")
        else:
            subprocess.run(
                ["git", "commit", "-m", f"Daily data snapshot update ({date.today()})"],
                cwd=PROJECT_ROOT,
                check=True,
            )
            subprocess.run(["git", "push", "origin", "main"], cwd=PROJECT_ROOT, check=True)
            pushed = True
            print("Snapshot pushed to origin/main.")
    else:
        print("\n[5/5] Skipped GitHub push (--no-push).")

    return {
        "snapshot": snap_info,
        "pushed": pushed,
        "checked": {
            "football": fb_check["checked"],
            "basketball": bb_check["checked"],
            "american_football": nf_check["checked"],
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Daily update, snapshot creation, and GitHub push")
    parser.add_argument("--days", type=int, default=7, help="Days ahead for upcoming matches")
    parser.add_argument("--no-push", action="store_true", help="Do not commit or push to GitHub")
    args = parser.parse_args()

    run_daily_refresh(days_ahead=args.days, push_to_github=not args.no_push)

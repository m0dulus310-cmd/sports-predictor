"""Daily refresh script: update data, check/log picks, build snapshot, log run, push to GitHub.

Safe to run multiple times a day or after missed days:
- Strictly respects the 90 requests/day API limit and stops politely if reached.
- Never stores duplicate matches or duplicate picks.
- Writes a sanitized run log to logs/daily_refresh.log (never logs API keys).
- Saves last-run status to results/last_daily_run.json so the Results page shows
  when the last run happened, whether it worked, and any errors.

Usage:
    python src/daily_refresh.py            # Update data, build snapshot, commit & push
    python src/daily_refresh.py --no-push  # Update data & build snapshot locally only
"""

import argparse
import os
import subprocess
import sys
from datetime import datetime
from typing import Callable, Dict, Optional

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

from src.core.daily_log import (
    DEFAULT_LOG_FILE,
    DEFAULT_STATUS_FILE,
    append_daily_log,
    sanitize_secrets,
    write_last_run_status,
)
from src.core.weekly_report import print_weekly_report
from src.create_snapshot import DEFAULT_FULL_DB, DEFAULT_SNAPSHOT_DB, create_snapshot
from src.db.models import (
    AmericanFootballPredictionLog,
    BasketballPredictionLog,
    PredictionLog,
    get_session,
    init_db,
)
from src.download_ucl import UCL_STATE_FILE, resume_active_ucl_download
from src.download_upcoming import DAILY_LIMIT, USAGE_FILE, download_upcoming_fixtures
from src.sports.american_football.backtest.predict import AmericanFootballBacktestEngine
from src.sports.american_football.picks.top_picks import find_top_nfl_picks
from src.sports.basketball.backtest.predict import BasketballBacktestEngine
from src.sports.basketball.picks.top_picks import find_top_basketball_picks
from src.sports.football.backtest.predict import BacktestEngine, run_ucl_backtest_and_save
from src.sports.football.picks.top_picks import find_top_picks


def _count_prediction_logs(db_path: str) -> int:
    session = get_session(db_path)
    try:
        return (
            session.query(PredictionLog).count()
            + session.query(BasketballPredictionLog).count()
            + session.query(AmericanFootballPredictionLog).count()
        )
    finally:
        session.close()


def run_daily_refresh(
    db_path: str = DEFAULT_FULL_DB,
    snapshot_path: str = DEFAULT_SNAPSHOT_DB,
    days_ahead: int = 7,
    lookback_days: int = 3,
    push_to_github: bool = True,
    log_path: str = DEFAULT_LOG_FILE,
    status_path: str = DEFAULT_STATUS_FILE,
    usage_file: str = USAGE_FILE,
    daily_limit: int = DAILY_LIMIT,
    download_fn: Optional[Callable] = None,
    ucl_state_file: str = UCL_STATE_FILE,
) -> Dict:
    init_db(db_path)
    started_at = datetime.now()
    ts_str = started_at.strftime("%Y-%m-%d %H:%M:%S")
    downloader = download_fn or download_upcoming_fixtures

    print("=" * 60)
    print(f"DAILY REFRESH ({ts_str})")
    print("=" * 60)

    errors = []
    dl_summary = {
        "new_fixtures": 0,
        "updated_scores": 0,
        "odds_updated": 0,
        "requests_used": 0,
        "used_today": 0,
        "limit_reached": False,
        "errors": [],
    }

    # 1. Download finished results + upcoming fixtures & odds (respects 90/day cap)
    print("\n[1/5] Updating results, upcoming fixtures & odds...")
    try:
        res = downloader(
            db_path=db_path,
            days_ahead=days_ahead,
            lookback_days=lookback_days,
            usage_file=usage_file,
            daily_limit=daily_limit,
        )
        if isinstance(res, dict):
            dl_summary.update(res)
            for err in res.get("errors") or []:
                errors.append(sanitize_secrets(err))
    except Exception as exc:
        err_msg = sanitize_secrets(f"Download failed: {exc}")
        errors.append(err_msg)
        print(f"Error: {err_msg}")

    # 2. Check pending predictions against completed results first
    print("\n[2/5] Checking finished matches against logged predictions...")
    checked_counts = {"football": 0, "basketball": 0, "american_football": 0}
    try:
        fb_eng = BacktestEngine(db_path)
        checked_counts["football"] = fb_eng.check_predictions()["checked"]
        fb_eng.close()

        bb_eng = BasketballBacktestEngine(db_path)
        checked_counts["basketball"] = bb_eng.check_predictions()["checked"]
        bb_eng.close()

        nf_eng = AmericanFootballBacktestEngine(db_path)
        checked_counts["american_football"] = nf_eng.check_predictions()["checked"]
        nf_eng.close()

        print(
            f"Newly resolved — Football: {checked_counts['football']}, "
            f"Basketball: {checked_counts['basketball']}, NFL: {checked_counts['american_football']}"
        )
        print_weekly_report(db_path=db_path)
    except Exception as exc:
        err_msg = sanitize_secrets(f"Prediction check failed: {exc}")
        errors.append(err_msg)
        print(f"Error: {err_msg}")

    total_checked = sum(checked_counts.values())

    # 3. Generate & log picks before kickoff (paused bet types automatically excluded)
    print("\n[3/5] Logging qualified upcoming picks...")
    picks_saved = 0
    generated_counts = {"football": 0, "basketball": 0, "american_football": 0}
    try:
        before_logs = _count_prediction_logs(db_path)
        fb_picks = find_top_picks(db_path=db_path, days_ahead=days_ahead, log_predictions=True)
        bb_picks = find_top_basketball_picks(db_path=db_path, days_ahead=days_ahead, log_predictions=True)
        nf_picks = find_top_nfl_picks(db_path=db_path, days_ahead=days_ahead, log_predictions=True)
        after_logs = _count_prediction_logs(db_path)

        generated_counts = {
            "football": len(fb_picks),
            "basketball": len(bb_picks),
            "american_football": len(nf_picks),
        }
        picks_saved = max(0, after_logs - before_logs)
        print(
            f"Upcoming picks generated — Football: {len(fb_picks)}, "
            f"Basketball: {len(bb_picks)}, NFL: {len(nf_picks)} "
            f"(new picks saved: {picks_saved})"
        )
    except Exception as exc:
        err_msg = sanitize_secrets(f"Pick logging failed: {exc}")
        errors.append(err_msg)
        print(f"Error: {err_msg}")

    # 4. Use leftover daily requests (<= 90/day total) for any active approved UCL season
    ucl_summary = None
    ucl_progress_str = None
    if download_fn is None:
        try:
            ucl_summary = resume_active_ucl_download(
                db_path=db_path,
                usage_file=usage_file,
                daily_limit=daily_limit,
                state_file=ucl_state_file,
            )
            if ucl_summary:
                dl_summary["requests_used"] += int(ucl_summary.get("requests_used", 0))
                dl_summary["used_today"] = int(ucl_summary.get("used_today", dl_summary.get("used_today", 0)))
                dl_summary["new_fixtures"] += int(ucl_summary.get("newly_saved", 0))
                if ucl_summary.get("limit_reached"):
                    dl_summary["limit_reached"] = True
                for err in ucl_summary.get("errors") or []:
                    errors.append(sanitize_secrets(err))
                ucl_progress_str = (
                    f"UCL {ucl_summary['season']}: {ucl_summary['saved']} of {ucl_summary['total']} matches saved "
                    f"({ucl_summary['remaining_matches']} left, ~{ucl_summary['days_left']} day(s) remaining)"
                )
                print(f"\n[UCL Backfill] {ucl_progress_str}")
                if ucl_summary.get("complete"):
                    print("[UCL] Season download complete — running separate Champions League accuracy test...")
                    run_ucl_backtest_and_save(db_path=db_path)
        except Exception as exc:
            err_msg = sanitize_secrets(f"UCL resume failed: {exc}")
            errors.append(err_msg)
            print(f"Error: {err_msg}")

    # 5. Create compact read-only snapshot for Streamlit Cloud
    print("\n[4/5] Building read-only snapshot (data/snapshot.db)...")
    snap_info = {"size_mb": None}
    try:
        snap_info = create_snapshot(full_db_path=db_path, snapshot_db_path=snapshot_path)
        print(f"Snapshot ready: {snap_info['size_mb']} MB")
    except Exception as exc:
        err_msg = sanitize_secrets(f"Snapshot build failed: {exc}")
        errors.append(err_msg)
        print(f"Error: {err_msg}")

    # Prepare status record before git commit/push so Results page on Cloud reflects this run
    limit_reached = bool(dl_summary.get("limit_reached", False))
    if errors:
        run_status = "failed"
    elif limit_reached:
        run_status = "stopped_limit"
    else:
        run_status = "success"

    record = {
        "timestamp": ts_str,
        "status": run_status,
        "requests_used": int(dl_summary.get("requests_used", 0)),
        "requests_today": int(dl_summary.get("used_today", 0)),
        "daily_limit": int(daily_limit),
        "limit_reached": limit_reached,
        "matches_added": int(dl_summary.get("new_fixtures", 0)),
        "scores_updated": int(dl_summary.get("updated_scores", 0)),
        "odds_updated": int(dl_summary.get("odds_updated", 0)),
        "picks_checked": total_checked,
        "picks_saved": picks_saved,
        "snapshot_mb": snap_info.get("size_mb"),
        "pushed": False,
        "ucl_progress": ucl_progress_str,
        "error": "; ".join(errors) if errors else None,
    }

    # 5. Write status file, commit & push snapshot + results to GitHub, then append log
    pushed = False
    if push_to_github and not errors:
        print("\n[5/5] Pushing snapshot and run status to GitHub...")
        try:
            record["pushed"] = True
            write_last_run_status(record, status_path=status_path)
            subprocess.run(
                ["git", "add", "data/snapshot.db", "results/"],
                cwd=PROJECT_ROOT,
                check=True,
                capture_output=True,
                text=True,
            )
            diff_res = subprocess.run(
                ["git", "diff", "--cached", "--quiet"],
                cwd=PROJECT_ROOT,
            )
            if diff_res.returncode == 0:
                print("No snapshot or results changes to commit.")
                pushed = False
                record["pushed"] = False
            else:
                subprocess.run(
                    ["git", "commit", "-m", f"Daily data snapshot update ({started_at.date()})"],
                    cwd=PROJECT_ROOT,
                    check=True,
                    capture_output=True,
                    text=True,
                )
                subprocess.run(
                    ["git", "push", "origin", "main"],
                    cwd=PROJECT_ROOT,
                    check=True,
                    capture_output=True,
                    text=True,
                )
                pushed = True
                print("Snapshot pushed to origin/main.")
        except subprocess.CalledProcessError as exc:
            detail = sanitize_secrets((exc.stderr or exc.stdout or str(exc)).strip())
            err_msg = f"Git push failed: {detail}"
            errors.append(err_msg)
            record["status"] = "failed"
            record["pushed"] = False
            record["error"] = "; ".join(errors)
            print(f"Error: {err_msg}")
    else:
        reason = "errors occurred" if errors else "--no-push"
        print(f"\n[5/5] Skipped GitHub push ({reason}).")

    write_last_run_status(record, status_path=status_path)
    append_daily_log(record, log_path=log_path)

    return {
        "status": record["status"],
        "snapshot": snap_info,
        "pushed": pushed,
        "checked": checked_counts,
        "generated": generated_counts,
        "picks_saved": picks_saved,
        "download": dl_summary,
        "ucl": ucl_summary,
        "error": record["error"],
        "record": record,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Daily update, snapshot creation, and GitHub push")
    parser.add_argument("--days", type=int, default=7, help="Days ahead for upcoming matches")
    parser.add_argument("--lookback", type=int, default=3, help="Days back to pull recent finished scores")
    parser.add_argument("--no-push", action="store_true", help="Do not commit or push to GitHub")
    args = parser.parse_args()

    result = run_daily_refresh(
        days_ahead=args.days,
        lookback_days=args.lookback,
        push_to_github=not args.no_push,
    )
    if result["status"] == "failed":
        sys.exit(1)

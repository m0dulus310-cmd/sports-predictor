"""Smart API Request Budget Scheduler for OddVault.

Allocates the daily 90-request cap fairly across:
  - live:     40 requests
  - upcoming: 10 requests
  - results:  20 requests
  - backfill: remainder (20+ requests, prioritized by LeagueRegistry.priority)

Resumable across days via data/scheduler_state.json and never downloads the same
league+season+stage twice.
"""

import json
import os
from datetime import date, datetime, timezone
from typing import Dict, List, Optional

from src.core.json_safe import to_json_safe
from src.core.usage_tracker import ApiUsageTracker
from src.db.models import LeagueRegistry, get_session, init_db

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFAULT_STATE_FILE = os.path.join(PROJECT_ROOT, "data", "scheduler_state.json")
DEFAULT_USAGE_FILE = os.path.join(PROJECT_ROOT, "data", "api_usage.json")

DEFAULT_BUDGET_SHARES = {
    "live": 40,
    "upcoming": 10,
    "results": 20,
    "backfill": 20,
}


class SmartScheduler:
    def __init__(
        self,
        daily_limit: int = 90,
        shares: Optional[Dict[str, int]] = None,
        usage_file: str = DEFAULT_USAGE_FILE,
        state_file: str = DEFAULT_STATE_FILE,
    ):
        self.daily_limit = int(daily_limit)
        self.shares = dict(shares or DEFAULT_BUDGET_SHARES)
        self.tracker = ApiUsageTracker(usage_file, daily_limit=self.daily_limit)
        self.state_file = state_file
        self.state = self._load_state()

    def _load_state(self) -> Dict:
        if os.path.exists(self.state_file):
            try:
                with open(self.state_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    data.setdefault("daily_buckets", {})
                    data.setdefault("completed_jobs", [])
                    data.setdefault("cursor", {})
                    return data
            except Exception:
                pass
        return {"daily_buckets": {}, "completed_jobs": [], "cursor": {}}

    def _save_state(self) -> None:
        os.makedirs(os.path.dirname(self.state_file), exist_ok=True)
        with open(self.state_file, "w", encoding="utf-8") as f:
            json.dump(to_json_safe(self.state), f, indent=2)

    def get_bucket_used_today(self, bucket: str) -> int:
        today = date.today().isoformat()
        return int(self.state.get("daily_buckets", {}).get(today, {}).get(bucket, 0))

    def get_bucket_remaining(self, bucket: str) -> int:
        total_rem = self.tracker.get_remaining()
        if total_rem <= 0:
            return 0
        if bucket == "backfill":
            # Backfill can use its share OR any leftover global budget at end of run
            return total_rem
        cap = int(self.shares.get(bucket, 0))
        used = self.get_bucket_used_today(bucket)
        return max(0, min(total_rem, cap - used))

    def can_spend(self, bucket: str, count: int = 1) -> bool:
        return self.tracker.can_make_request(count) and self.get_bucket_remaining(bucket) >= count

    def record_spend(self, bucket: str, count: int = 1) -> None:
        if not self.can_spend(bucket, count):
            raise RuntimeError(f"Budget exceeded for bucket={bucket} (count={count})")
        today = date.today().isoformat()
        self.state.setdefault("daily_buckets", {}).setdefault(today, {})
        self.state["daily_buckets"][today][bucket] = self.get_bucket_used_today(bucket) + count
        self.tracker.record_request(count)
        self._save_state()

    def is_job_completed(self, job_key: str) -> bool:
        return job_key in self.state.get("completed_jobs", [])

    def mark_job_completed(self, job_key: str) -> None:
        if job_key not in self.state.setdefault("completed_jobs", []):
            self.state["completed_jobs"].append(job_key)
            self._save_state()

    def next_backfill_queue(self, db_path: Optional[str] = None, seasons_per_league: int = 3) -> List[Dict]:
        """Return ordered priority queue of (api_id, name, season) backfill jobs not yet completed."""
        init_db(db_path)
        session = get_session(db_path)
        try:
            leagues = (
                session.query(LeagueRegistry)
                .filter(LeagueRegistry.status.in_(("Active", "Scores only")))
                .order_by(LeagueRegistry.priority.asc(), LeagueRegistry.matches_saved.asc(), LeagueRegistry.api_id.asc())
                .all()
            )
            queue: List[Dict] = []
            for lg in leagues:
                cur_s = int(lg.current_season or date.today().year)
                for offset in range(seasons_per_league):
                    season = cur_s - offset
                    job_key = f"league:{lg.api_id}:season:{season}:scores"
                    if not self.is_job_completed(job_key):
                        queue.append({
                            "job_key": job_key,
                            "api_id": lg.api_id,
                            "name": lg.name,
                            "country": lg.country,
                            "season": season,
                            "priority": lg.priority,
                            "status": lg.status,
                        })
            return queue
        finally:
            session.close()

    def daily_progress_summary(self) -> str:
        used = self.tracker.get_today_usage()
        rem = self.tracker.get_remaining()
        done_cnt = len(self.state.get("completed_jobs", []))
        return (
            f"API budget today: {used}/{self.daily_limit} used ({rem} remaining) | "
            f"Completed backfill jobs: {done_cnt}."
        )

"""Shared daily API request quota tracker."""

import json
import os
import sys
from datetime import date, datetime

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from src.core.json_safe import to_json_safe


class ApiUsageTracker:
    """Track daily API usage with persistence and a strict daily cap."""

    def __init__(self, usage_file: str, daily_limit: int = 90):
        self.usage_file = usage_file
        self.daily_limit = daily_limit
        self.data = self._load()

    def _load(self) -> dict:
        if os.path.exists(self.usage_file):
            try:
                with open(self.usage_file, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return {"daily_usage": {}, "last_run": None}

    def _save(self):
        os.makedirs(os.path.dirname(self.usage_file), exist_ok=True)
        with open(self.usage_file, "w", encoding="utf-8") as f:
            json.dump(to_json_safe(self.data), f, indent=2)

    def get_today_usage(self) -> int:
        today = date.today().isoformat()
        return self.data.get("daily_usage", {}).get(today, 0)

    def get_remaining(self) -> int:
        return max(0, self.daily_limit - self.get_today_usage())

    def can_make_request(self, count: int = 1) -> bool:
        return self.get_today_usage() + count <= self.daily_limit

    def record_request(self, count: int = 1):
        today = date.today().isoformat()
        if "daily_usage" not in self.data:
            self.data["daily_usage"] = {}
        self.data["daily_usage"][today] = self.data["daily_usage"].get(today, 0) + count
        self.data["last_run"] = datetime.now().isoformat()
        self._save()

    def print_status(self, label: str = "API USAGE TODAY"):
        used = self.get_today_usage()
        remaining = self.get_remaining()
        print(f"\n{'=' * 50}")
        print(label)
        print(f"{'=' * 50}")
        print(f"Used:      {used}/{self.daily_limit} requests")
        print(f"Remaining: {remaining} requests")
        print(f"{'=' * 50}")
        if used >= self.daily_limit:
            print("[STOP] Daily limit reached. Run again tomorrow.")
        elif remaining < 10:
            print(f"[WARN] Only {remaining} requests left today.")
        else:
            print(f"[OK] {remaining} requests available for this run.")

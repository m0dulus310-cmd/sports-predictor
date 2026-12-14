"""Helpers to make arbitrary Python data JSON-serializable.

Dates, datetimes, Decimals and numpy/pandas scalars are converted to
plain JSON types. Used by every json.dumps call in the project so the
"Object of type date is not JSON serializable" error cannot come back.
"""

from __future__ import annotations

import datetime
import decimal
import re
from typing import Any

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DATETIME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}")


def _to_json_safe(obj: Any) -> Any:
    if obj is None or isinstance(obj, (bool, int, float, str)):
        return obj
    if isinstance(obj, (datetime.datetime, datetime.date)):
        return obj.isoformat()
    if isinstance(obj, datetime.timedelta):
        return obj.total_seconds()
    if isinstance(obj, decimal.Decimal):
        return float(obj)
    if isinstance(obj, bytes):
        return obj.decode("utf-8", errors="replace")
    if hasattr(obj, "item"):
        try:
            return _to_json_safe(obj.item())
        except Exception:
            pass
    if isinstance(obj, dict):
        return {str(k): _to_json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [_to_json_safe(v) for v in obj]
    return str(obj)


def to_json_safe(obj: Any) -> Any:
    """Recursively convert obj into a JSON-serializable structure."""
    return _to_json_safe(obj)


def json_safe_default(obj: Any) -> Any:
    """json.dumps default= handler."""
    return _to_json_safe(obj)


def parse_date(value: Any) -> Any:
    """Convert an ISO date/datetime string back to date/datetime."""
    if not isinstance(value, str):
        return value
    try:
        if _DATE_RE.match(value):
            return datetime.datetime.strptime(value, "%Y-%m-%d").date()
        if _DATETIME_RE.match(value):
            return datetime.datetime.fromisoformat(value.replace(" ", "T"))
    except Exception:
        pass
    return value


def restore_chart_dates(data: Any) -> Any:
    """Recursively convert ISO date strings inside chart data back to date objects."""
    if isinstance(data, dict):
        return {k: restore_chart_dates(v) for k, v in data.items()}
    if isinstance(data, list):
        return [restore_chart_dates(v) for v in data]
    if isinstance(data, str):
        return parse_date(data)
    return data

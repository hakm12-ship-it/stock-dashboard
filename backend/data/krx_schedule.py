"""KRX regular session hours shared with the browser's market schedule."""

from datetime import date
import json
from pathlib import Path

_SCHEDULE_PATH = Path(__file__).resolve().parents[2] / "frontend" / "src" / "data" / "krxSchedule.json"
_SCHEDULE = json.loads(_SCHEDULE_PATH.read_text(encoding="utf-8"))


def regular_session(day: date) -> tuple[int, int] | None:
    """Return opening and closing minutes in KST, or None when unavailable."""
    key = day.isoformat()
    if (day.weekday() >= 5 or day.year not in _SCHEDULE["years"]
            or key in _SCHEDULE["holidays"] or key in _SCHEDULE["pendingHours"]):
        return None
    hours = _SCHEDULE["specialHours"].get(key, _SCHEDULE["regularHours"])
    return hours["open"], hours["close"]

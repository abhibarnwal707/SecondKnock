"""The only source of "now", so tests can fix the date."""
from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
_override: Callable[[], datetime] | None = None


def now() -> datetime:
    return _override() if _override else datetime.now(UTC)


def now_ist() -> datetime:
    return now().astimezone(IST)


def today_ist() -> date:
    return now_ist().date()


def set_clock(fn: Callable[[], datetime] | None) -> None:
    global _override
    _override = fn

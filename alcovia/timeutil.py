"""Date and time helpers. All instants are handled as aware datetimes in IST."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
DD_MM_YYYY_RE = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")

# Fixed offset for Asia/Kolkata (no daylight saving), used if meta.now has no offset.
_FALLBACK_IST = timezone(timedelta(hours=5, minutes=30))


def parse_meta_now(value: str) -> tuple[datetime, timezone]:
    """Parse meta.json's 'now'. Returns (aware datetime, programme timezone)."""
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_FALLBACK_IST)
    tz = dt.tzinfo
    return dt.astimezone(tz), tz


def parse_instant(value: str, tz) -> datetime:
    """Parse a stored ISO-8601 instant ('Z' or offset) and convert it to tz."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("empty instant")
    text = value.strip()
    if text[-1] in ("Z", "z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        raise ValueError(f"instant has no timezone: {value!r}")
    return dt.astimezone(tz)


def format_instant(dt: datetime, tz) -> str:
    """Canonical programme-time string, e.g. 2026-12-21T11:30:00+05:30."""
    return dt.astimezone(tz).isoformat(timespec="seconds")


def parse_user_datetime(value: str, tz) -> datetime:
    """Parse a user-supplied new datetime.

    Raises ValueError with a human-readable reason when the value is not an
    unambiguous instant (date only, no timezone, or not ISO-8601).
    """
    text = value.strip()
    if DATE_RE.match(text):
        raise ValueError("a date was given without a time of day")
    if text[-1] in ("Z", "z"):
        candidate = text[:-1] + "+00:00"
    else:
        candidate = text
    try:
        dt = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise ValueError("it is not an ISO-8601 date and time") from exc
    if dt.tzinfo is None:
        raise ValueError("no timezone offset was given")
    return dt.astimezone(tz)


def parse_date_arg(value: str) -> date:
    """Parse a YYYY-MM-DD argument strictly."""
    if not isinstance(value, str) or not DATE_RE.match(value.strip()):
        raise ValueError("expected YYYY-MM-DD")
    return date.fromisoformat(value.strip())


def parse_log_date(raw: str) -> date:
    """Parse a progress-log date, accepting YYYY-MM-DD or DD/MM/YYYY."""
    text = str(raw).strip()
    if DATE_RE.match(text):
        return date.fromisoformat(text)
    match = DD_MM_YYYY_RE.match(text)
    if match:
        day, month, year = (int(part) for part in match.groups())
        return date(year, month, day)  # validates impossible dates
    raise ValueError(f"unrecognised progress-log date: {raw!r}")


# "There are no sessions from 30 December to 3 January." (FAQ F016, inclusive.)
WINTER_BREAK_MONTH_DAYS = frozenset({(12, 30), (12, 31), (1, 1), (1, 2), (1, 3)})


def in_winter_break(local_date: date) -> bool:
    return (local_date.month, local_date.day) in WINTER_BREAK_MONTH_DAYS

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

LOCAL_TZ = ZoneInfo("Europe/London")

DATE_FORMATS = (
    "%d/%m/%y",
    "%d/%m/%Y",
    "%Y-%m-%d",
    "%d-%m-%y",
    "%d-%m-%Y",
    "%Y/%m/%d",
)

TIME_FORMATS = (
    "%H:%M",
    "%H:%M:%S",
    "%I:%M %p",
    "%I:%M%p",
    "%I:%M:%S %p",
)


def now_local() -> datetime:
    """Return the current timezone-aware datetime in Europe/London."""
    return datetime.now(LOCAL_TZ)


def today_local() -> date:
    """Return today's date in Europe/London."""
    return now_local().date()


def parse_date(value: date | datetime | str | None) -> date | None:
    """Parse a date string or date/datetime into a date object, or None."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value

    cleaned = " ".join(str(value).strip().split())
    if not cleaned:
        return None

    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(cleaned, fmt).date()
        except ValueError:
            continue
    return None


def require_date(value: date | datetime | str | None) -> date:
    """Parse a date value or raise ValueError if invalid/missing."""
    parsed = parse_date(value)
    if parsed is None:
        raise ValueError(f"Unrecognized date value: {value!r}")
    return parsed


def parse_time(value: time | datetime | str | None) -> time | None:
    """Parse a time string or time/datetime into a time object, or None."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.time()
    if isinstance(value, time):
        return value

    cleaned = " ".join(str(value).strip().split())
    if not cleaned:
        return None

    for fmt in TIME_FORMATS:
        try:
            return datetime.strptime(cleaned, fmt).time()
        except ValueError:
            continue
    return None


def combine_local(day: date, t: time) -> datetime:
    """Combine a date and time into a timezone-aware Europe/London datetime."""
    return datetime(
        day.year,
        day.month,
        day.day,
        t.hour,
        t.minute,
        t.second,
        tzinfo=LOCAL_TZ,
    )


def format_hhmm(dt: datetime | time) -> str:
    """Format a datetime or time as HH:MM."""
    return dt.strftime("%H:%M")


def hours_between(start: datetime, end: datetime) -> float:
    """Return elapsed hours between two datetimes, clamped at zero."""
    return max(0.0, (end - start).total_seconds() / 3600.0)


def subtract_hours(dt: datetime, hours: float) -> datetime:
    """Subtract a fractional hour duration from a datetime."""
    return dt - timedelta(hours=hours)

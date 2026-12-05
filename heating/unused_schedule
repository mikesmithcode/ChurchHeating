import bisect
import csv
import os
from datetime import date, datetime
from pathlib import Path

from heating.config import get_setting
from heating.date_and_time import (
    combine_local,
    format_hhmm,
    hours_between,
    parse_date,
    parse_time,
    subtract_hours,
)


def _bracket(axis: list[float], value: float) -> tuple[int, int, float]:
    """Return (lo_idx, hi_idx, fraction) clamped to axis bounds."""
    if value <= axis[0]:
        return 0, 0, 0.0
    if value >= axis[-1]:
        last = len(axis) - 1
        return last, last, 0.0
    hi = bisect.bisect_right(axis, value)
    lo = hi - 1
    frac = (value - axis[lo]) / (axis[hi] - axis[lo])
    return lo, hi, frac


def estimate_preheat_hours(
    inside_temp: float,
    outside_temp: float,
    csv_path: Path = Path(".cache/preheat_lookup.csv"),
) -> float:
    """Estimate pre-heat hours for given inside and outside temperatures."""
    with csv_path.open("r", newline="", encoding="utf-8") as f:
        rows = [r for r in csv.reader(f) if any(c.strip() for c in r)]

    outside_temps = [float(x) for x in rows[0][1:] if x.strip()]
    n_cols = len(outside_temps)

    entries = sorted(
        (float(r[0]), [float(r[i + 1]) for i in range(n_cols)])
        for r in rows[1:]
        if r and r[0].strip()
    )
    inside_temps = [t for t, _ in entries]
    grid = [vals for _, vals in entries]

    r0, r1, fr = _bracket(inside_temps, inside_temp)
    c0, c1, fc = _bracket(outside_temps, outside_temp)

    q00 = grid[r0][c0]
    q01 = grid[r0][c1]
    q10 = grid[r1][c0]
    q11 = grid[r1][c1]

    top = q00 + fc * (q01 - q00)
    bot = q10 + fc * (q11 - q10)
    return round(top + fr * (bot - top), 2)


def _normalize_date(value: date | datetime | str) -> date:
    parsed = parse_date(value)
    if parsed is None:
        raise ValueError(f"Unrecognized date: {value!r}")
    return parsed


def build_day_schedule(
    target_date: date | datetime | str,
    outside_temp: float,
    inside_temp: float,
    schedule_csv: Path = Path(".cache/schedule.csv"),
    preheat_csv: Path = Path(".cache/preheat_lookup.csv"),
    default_temp: float | None = None,
    off_value: float | str = -20.0,
    cooling_rate_c_per_hour: float = 0.5,
) -> dict[str, float | str]:
    """Return a {'HH:MM': temp_or_off} timetable, or {'00:00': off_value} if empty."""
    off_timetable: dict[str, float | str] = {"00:00": off_value}
    day = _normalize_date(target_date)
    raw_temp = default_temp if default_temp is not None else get_setting("DEFAULT_TEMP", 18.0)
    target_temp = float(raw_temp)

    if not schedule_csv.exists():
        return off_timetable

    with schedule_csv.open("r", newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))

    if len(rows) < 2:
        return off_timetable

    headers = [h.strip() for h in rows[0]]
    events: list[tuple[datetime, datetime]] = []

    for row in rows[1:]:
        if not any(c.strip() for c in row):
            continue
        padded = row + [""] * (len(headers) - len(row))
        rec = {h: v.strip() for h, v in zip(headers, padded)}

        if parse_date(rec.get("Date", "")) != day:
            continue

        start_t = parse_time(rec.get("Start Time", ""))
        if start_t is None:
            continue
        end_t = parse_time(rec.get("End Time", "")) or start_t

        start_dt = combine_local(day, start_t)
        end_dt = combine_local(day, end_t)
        if end_dt < start_dt:
            end_dt = start_dt

        events.append((start_dt, end_dt))

    if not events:
        return off_timetable

    events.sort(key=lambda item: item[0])

    first_start, first_end = events[0]
    initial_preheat = estimate_preheat_hours(
        inside_temp=inside_temp,
        outside_temp=outside_temp,
        csv_path=preheat_csv,
    )
    current_start = subtract_hours(first_start, initial_preheat)
    current_end = first_end

    timetable: dict[str, float | str] = {}

    for next_start, next_end in events[1:]:
        gap_hours = hours_between(current_end, next_start)
        projected_inside = target_temp - (cooling_rate_c_per_hour * gap_hours)
        reheat_hours = estimate_preheat_hours(
            inside_temp=projected_inside,
            outside_temp=outside_temp,
            csv_path=preheat_csv,
        )
        reheat_start = subtract_hours(next_start, reheat_hours)

        if reheat_start > current_end:
            timetable[format_hhmm(current_start)] = target_temp
            timetable[format_hhmm(current_end)] = off_value
            current_start = reheat_start
            current_end = next_end
        else:
            current_end = max(current_end, next_end)

    timetable[format_hhmm(current_start)] = target_temp
    timetable[format_hhmm(current_end)] = off_value

    return dict(sorted(timetable.items()))

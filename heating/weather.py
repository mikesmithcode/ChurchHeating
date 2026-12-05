from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import httpx

from heating.config import get_setting

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
LATITUDE, LONGITUDE = get_setting("LOCATION")
LONDON_TZ = ZoneInfo("Europe/London")


async def get_hourly_temps_next_week(
    start_time: datetime | None = None,
    latitude: float = LATITUDE,
    longitude: float = LONGITUDE,
    hours: int = 168,
    client: httpx.AsyncClient | None = None,
) -> list[tuple[datetime, float]]:
    """Asynchronously return hourly (timestamp, temperature_c) pairs for the next `hours`."""
    if start_time is None:
        start_dt = datetime.now(LONDON_TZ)
    elif start_time.tzinfo is None:
        start_dt = start_time.replace(tzinfo=LONDON_TZ)
    else:
        start_dt = start_time.astimezone(LONDON_TZ)

    anchor = start_dt.replace(minute=0, second=0, microsecond=0)
    end_dt = anchor + timedelta(hours=hours)

    params = {
        "latitude": latitude,
        "longitude": longitude,
        "hourly": "temperature_2m",
        "temperature_unit": "celsius",
        "timezone": "Europe/London",
        "forecast_days": 8,
    }

    if client is not None:
        response = await client.get(OPEN_METEO_URL, params=params)
        response.raise_for_status()
        payload = response.json()
    else:
        async with httpx.AsyncClient(timeout=15.0) as managed_client:
            response = await managed_client.get(OPEN_METEO_URL, params=params)
            response.raise_for_status()
            payload = response.json()

    times = payload["hourly"]["time"]
    temps = payload["hourly"]["temperature_2m"]

    results: list[tuple[datetime, float]] = []
    for ts_str, temp in zip(times, temps):
        if temp is None:
            continue
        ts = datetime.fromisoformat(ts_str).replace(tzinfo=LONDON_TZ)
        if anchor <= ts < end_dt:
            results.append((ts, float(temp)))
    return results

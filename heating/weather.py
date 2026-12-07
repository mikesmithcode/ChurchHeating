from __future__ import annotations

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
    anchor = _hour_anchor(start_time)
    end_dt = anchor + timedelta(hours=hours)

    params = {
        "latitude": latitude,
        "longitude": longitude,
        "hourly": "temperature_2m",
        "temperature_unit": "celsius",
        "timezone": "Europe/London",
        "forecast_days": 8,
    }

    payload = await _fetch_forecast(params, client)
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


async def get_current_weather(
    start_time: datetime | None = None,
    latitude: float = LATITUDE,
    longitude: float = LONGITUDE,
    client: httpx.AsyncClient | None = None,
) -> dict[str, float | None]:
    """Return the forecast for the current hour, including rain (mm) and wind (km/h)."""
    anchor = _hour_anchor(start_time)
    params = {
        "latitude": latitude,
        "longitude": longitude,
        "hourly": "temperature_2m,precipitation,wind_speed_10m",
        "temperature_unit": "celsius",
        "wind_speed_unit": "kmh",
        "timezone": "Europe/London",
        "forecast_days": 8,
    }

    payload = await _fetch_forecast(params, client)
    hourly = payload["hourly"]
    for index, ts_str in enumerate(hourly["time"]):
        ts = datetime.fromisoformat(ts_str).replace(tzinfo=LONDON_TZ)
        if ts >= anchor:
            return {
                "temperature_2m": _optional_float(hourly["temperature_2m"][index]),
                "precipitation": _optional_float(hourly["precipitation"][index]),
                "wind_speed_10m": _optional_float(hourly["wind_speed_10m"][index]),
            }

    raise IndexError("Open-Meteo returned no weather forecast for the current hour.")


def _hour_anchor(start_time: datetime | None) -> datetime:
    if start_time is None:
        start_dt = datetime.now(LONDON_TZ)
    elif start_time.tzinfo is None:
        start_dt = start_time.replace(tzinfo=LONDON_TZ)
    else:
        start_dt = start_time.astimezone(LONDON_TZ)
    return start_dt.replace(minute=0, second=0, microsecond=0)


def _optional_float(value: int | float | None) -> float | None:
    return None if value is None else float(value)


async def _fetch_forecast(
    params: dict[str, str | int | float], client: httpx.AsyncClient | None
) -> dict:
    if client is not None:
        response = await client.get(OPEN_METEO_URL, params=params)
        response.raise_for_status()
        return response.json()
    else:
        async with httpx.AsyncClient(timeout=15.0) as managed_client:
            response = await managed_client.get(OPEN_METEO_URL, params=params)
            response.raise_for_status()
            return response.json()

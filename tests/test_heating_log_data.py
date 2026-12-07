import os
import sys
from datetime import datetime
from pathlib import Path
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from zoneinfo import ZoneInfo

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from heating.logging import HeatCallTracker
from heating.weather import get_current_weather
from heating.wiser import WiserController


class HeatCallTrackerTests(unittest.TestCase):
    def test_fraction_is_weighted_by_time_between_samples(self) -> None:
        tracker = HeatCallTracker()
        tracker.record_sample(False, sampled_at=0)
        tracker.record_sample(True, sampled_at=300)
        tracker.record_sample(False, sampled_at=900)

        self.assertAlmostEqual(tracker.fraction(tracker.snapshot()), 2 / 3)

    def test_fraction_tracks_sampled_state_and_preserves_new_samples(self) -> None:
        tracker = HeatCallTracker()
        tracker.record_sample(False, sampled_at=0)
        tracker.record_sample(True, sampled_at=300)
        first_log = tracker.snapshot()

        self.assertEqual(tracker.fraction(first_log), 0.0)

        tracker.record_sample(False, sampled_at=600)
        tracker.discard(first_log)
        next_log = tracker.snapshot()

        self.assertEqual(tracker.fraction(next_log), 1.0)


class CurrentWeatherTests(unittest.IsolatedAsyncioTestCase):
    async def test_returns_weather_for_current_hour_with_expected_units(self) -> None:
        def respond(request: httpx.Request) -> httpx.Response:
            params = dict(request.url.params)
            self.assertEqual(
                params["hourly"], "temperature_2m,precipitation,wind_speed_10m"
            )
            self.assertEqual(params["wind_speed_unit"], "kmh")
            return httpx.Response(
                200,
                json={
                    "hourly": {
                        "time": ["2026-01-01T10:00", "2026-01-01T11:00"],
                        "temperature_2m": [4.5, 5.0],
                        "precipitation": [0.2, 0.0],
                        "wind_speed_10m": [17.0, 20.0],
                    }
                },
            )

        async with httpx.AsyncClient(
            transport=httpx.MockTransport(respond)
        ) as client:
            weather = await get_current_weather(
                start_time=datetime(
                    2026, 1, 1, 10, 37, tzinfo=ZoneInfo("Europe/London")
                ),
                latitude=51.5,
                longitude=-0.1,
                client=client,
            )

        self.assertEqual(
            weather,
            {
                "temperature_2m": 4.5,
                "precipitation": 0.2,
                "wind_speed_10m": 17.0,
            },
        )

    async def test_wiser_room_data_includes_the_weather_values(self) -> None:
        room = type(
            "Room",
            (),
            {
                "current_temperature": 18.0,
                "current_target_temperature": 19.0,
                "is_heating": True,
            },
        )()
        hub = SimpleNamespace(
            read_hub_data=AsyncMock(),
            rooms=SimpleNamespace(get_by_name=Mock(return_value=room)),
        )

        with (
            patch.dict(os.environ, {"WISER_IP": "127.0.0.1", "WISER_SECRET": "test"}),
            patch("heating.wiser.WiserAPI", return_value=hub),
            patch("heating.wiser.get_setting", return_value="MainChurch"),
            patch(
                "heating.wiser.get_current_weather",
                new=AsyncMock(
                    return_value={
                        "temperature_2m": 4.5,
                        "precipitation": 0.2,
                        "wind_speed_10m": 17.0,
                    }
                ),
            ),
        ):
            controller = WiserController()
            await controller.connect()
            room_data = await controller.get_room()

        self.assertEqual(room_data["outside_temp"], 4.5)
        self.assertEqual(room_data["rainfall_mm"], 0.2)
        self.assertEqual(room_data["wind_speed_kmh"], 17.0)


if __name__ == "__main__":
    unittest.main()

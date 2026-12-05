import asyncio
import sys
from datetime import datetime
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from main import AutomationController


class FakeBot:
    def __init__(self) -> None:
        self.messages: list[str] = []
        self.started = False

    async def start(self) -> None:
        self.started = True

    async def send_msg(self, message: str) -> None:
        self.messages.append(message)


class FakeHeating:
    def __init__(self, fail_first_battery_check: bool = False) -> None:
        self.fail_first_battery_check = fail_first_battery_check
        self.battery_checks = 0

    async def get_device_battery(self) -> list[dict[str, object]]:
        self.battery_checks += 1
        if self.fail_first_battery_check and self.battery_checks == 1:
            raise ConnectionError("heating system unavailable")
        return []


class ReconnectingHeating(FakeHeating):
    def __init__(self) -> None:
        super().__init__()
        self.connection_attempts = 0

    async def connect(self) -> None:
        self.connection_attempts += 1
        if self.connection_attempts == 1:
            raise ConnectionError("hub unavailable")


class UnavailableHeating(FakeHeating):
    async def connect(self) -> None:
        raise ConnectionError("hub unavailable")


class SetpointHeating:
    def __init__(self, room_data: list[dict[str, object]]) -> None:
        self.room_data = iter(room_data)

    async def get_room(self) -> dict[str, object]:
        return next(self.room_data)


class MonitorResilienceTests(unittest.IsolatedAsyncioTestCase):
    def _controller(
        self, heating: FakeHeating | None = None
    ) -> tuple[AutomationController, FakeBot]:
        bot = FakeBot()
        with (
            patch("main.CommsBot", return_value=bot),
            patch("main.WiserController", return_value=heating or FakeHeating()),
            patch("main.BoilerTemp"),
        ):
            controller = AutomationController()
        controller.is_running = True
        return controller, bot

    async def test_initial_wiser_failure_does_not_prevent_bot_startup(self) -> None:
        controller, bot = self._controller(UnavailableHeating())
        controller.is_running = False

        with patch("builtins.print"):
            await controller.initialize()

        self.assertTrue(bot.started)
        self.assertTrue(controller.is_running)
        self.assertTrue(
            any("Retrying every five minutes" in message for message in bot.messages)
        )
        self.assertIsNotNone(controller._wiser_reconnect_task)

        controller.is_running = False
        controller._wiser_reconnect_task.cancel()
        await asyncio.gather(
            controller._wiser_reconnect_task, return_exceptions=True
        )

    async def test_wiser_reconnect_retries_after_five_minutes_and_notifies_recovery(
        self,
    ) -> None:
        heating = ReconnectingHeating()
        controller, bot = self._controller(heating)
        reconnect_delays: list[float] = []

        async def sleep(delay: float) -> None:
            reconnect_delays.append(delay)

        with (
            patch("builtins.print"),
            patch("main.asyncio.sleep", new=sleep),
        ):
            await controller._report_failure(
                "Wiser",
                "⚠️ Could not check the room setpoint.",
                ConnectionError("hub unavailable"),
            )
            reconnect_task = controller._wiser_reconnect_task
            self.assertIsNotNone(reconnect_task)
            await reconnect_task

        self.assertEqual(heating.connection_attempts, 2)
        self.assertEqual(reconnect_delays, [300, 300])
        self.assertTrue(any("connection restored" in m for m in bot.messages))
        self.assertNotIn("Wiser", controller._reported_failures)

    async def test_setpoint_monitor_triggers_only_on_off_to_numeric_transition(
        self,
    ) -> None:
        heating = SetpointHeating(
            [
                {"setpoint_temp": "Off", "calling_for_heat": False},
                {"setpoint_temp": 14.5, "calling_for_heat": True},
                {"setpoint_temp": 14.5, "calling_for_heat": False},
                {"setpoint_temp": 14.5, "calling_for_heat": True},
                {"setpoint_temp": 18, "calling_for_heat": True},
                {"setpoint_temp": "Off", "calling_for_heat": False},
                {"setpoint_temp": 18, "calling_for_heat": True},
            ]
        )
        controller, _ = self._controller(heating)
        boiler_checks: list[None] = []
        controller._start_boiler_check = lambda: boiler_checks.append(None)
        polls = 0

        async def sleep(_delay: float) -> None:
            nonlocal polls
            polls += 1
            if polls == 7:
                controller.is_running = False

        with (
            patch("builtins.print"),
            patch("main.asyncio.sleep", new=sleep),
        ):
            await controller.monitor_setpoint()

        self.assertEqual(len(boiler_checks), 2)

    async def test_scheduled_tests_recover_from_invalid_settings(self) -> None:
        controller, bot = self._controller()
        settings_reads = 0
        days_reads = 0
        delays: list[float] = []

        def read_setting(key: str, _default: object = None) -> object:
            nonlocal settings_reads, days_reads
            settings_reads += 1
            if key == "TEST_DAYS":
                days_reads += 1
                if days_reads == 1:
                    raise ValueError("invalid settings file")
                if days_reads == 2:
                    return None
                return []
            if key == "TEST_TIME":
                return ""
            return _default

        async def sleep(delay: float) -> None:
            delays.append(delay)
            if delay == 3600:
                controller.is_running = False

        with (
            patch("builtins.print"),
            patch("main.get_setting", side_effect=read_setting),
            patch("main.asyncio.sleep", new=sleep),
        ):
            await controller.monitor_scheduled_tests()

        self.assertEqual(delays.count(60), 2)
        self.assertEqual(settings_reads, 5)
        self.assertTrue(any("scheduled boiler test" in message for message in bot.messages))

    async def test_heating_log_recovers_from_invalid_log_period(self) -> None:
        controller, bot = self._controller()
        settings_reads = 0
        delays: list[float] = []

        def read_setting(key: str, _default: object = None) -> object:
            nonlocal settings_reads
            settings_reads += 1
            if key == "LOG_PERIOD" and settings_reads == 1:
                return "not-a-number"
            if key == "LOG_PERIOD":
                return 0
            if key == "HEATING_LOG":
                return None
            return _default

        async def sleep(delay: float) -> None:
            delays.append(delay)
            if delay == 3600:
                controller.is_running = False

        with (
            patch("builtins.print"),
            patch("main.get_setting", side_effect=read_setting),
            patch("main.asyncio.sleep", new=sleep),
        ):
            await controller.monitor_heating_log()

        self.assertIn(60, delays)
        self.assertEqual(settings_reads, 3)
        self.assertTrue(any("Heating-log settings are invalid" in message for message in bot.messages))

    async def test_failed_battery_check_retries_after_five_minutes(self) -> None:
        heating = FakeHeating(fail_first_battery_check=True)
        controller, bot = self._controller(heating)
        delays: list[float] = []

        async def sleep(delay: float) -> None:
            delays.append(delay)
            if len(delays) == 3:
                raise asyncio.CancelledError

        with (
            patch("builtins.print"),
            patch("main.now_local", return_value=datetime(2025, 1, 1, 11)),
            patch("main.asyncio.sleep", new=sleep),
        ):
            await controller.monitor_battery_levels()

        self.assertEqual(heating.battery_checks, 2)
        self.assertIn(300, delays)
        self.assertTrue(any("connection restored" in m for m in bot.messages))


if __name__ == "__main__":
    unittest.main()

import sys
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from main import AutomationController


class FakeBot:
    def __init__(self) -> None:
        self.controller: AutomationController | None = None
        self.messages: list[str] = []

    async def get_msg(self) -> dict[str, str]:
        assert self.controller is not None
        self.controller.is_running = False
        return {"text": "/boost"}

    async def send_msg(self, message: str) -> None:
        self.messages.append(message)


class FakeHeating:
    def __init__(self, result: bool | Exception) -> None:
        self.result = result
        self.boost_call: tuple[str, float, int] | None = None

    async def boost_room(
        self, _room_name: str, _temp: float, _duration_minutes: int
    ) -> bool:
        self.boost_call = (_room_name, _temp, _duration_minutes)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result

    async def get_room(self, _room_name: str) -> dict[str, int]:
        if not _room_name:
            raise ValueError("room name is required")
        return {"current_temp": 20}


class FakeThermometer:
    def read(self) -> float:
        raise OSError("sensor unavailable")


class AutomationFailureNotificationTests(unittest.IsolatedAsyncioTestCase):
    async def _run_boost(self, result: bool | Exception) -> list[str]:
        bot = FakeBot()
        heating = FakeHeating(result)
        with (
            patch("main.CommsBot", return_value=bot),
            patch("main.WiserController", return_value=heating),
            patch("main.BoilerTemp"),
        ):
            controller = AutomationController()

        bot.controller = controller
        controller.is_running = True

        settings = {
            "DEFAULT_ROOM_NAME": "Lounge",
            "DEFAULT_TEMP": 17.0,
            "DEFAULT_BOOST_TIME": 120,
        }

        def read_setting(key: str, *args: object) -> object:
            if len(args) > 1:
                raise AssertionError("Unexpected get_setting arguments.")
            return settings[key]

        with (
            patch("builtins.print"),
            patch("main.get_setting", side_effect=read_setting),
        ):
            await controller.handle_telegram_messages()

        return bot.messages

    async def test_false_boost_result_reports_failure_without_success_message(self) -> None:
        messages = await self._run_boost(False)

        self.assertTrue(any("boost request failed" in message.lower() for message in messages))
        self.assertFalse(any("boosted" in message.lower() for message in messages))

    async def test_boost_exception_reports_failure_without_success_message(self) -> None:
        messages = await self._run_boost(ConnectionError("hub unavailable"))

        self.assertTrue(any("boost request failed" in message.lower() for message in messages))
        self.assertFalse(any("boosted" in message.lower() for message in messages))

    async def test_thermometer_read_failure_reports_failure(self) -> None:
        bot = FakeBot()
        heating = FakeHeating(True)
        with (
            patch("main.CommsBot", return_value=bot),
            patch("main.WiserController", return_value=heating),
            patch("main.BoilerTemp", return_value=FakeThermometer()),
        ):
            controller = AutomationController()

        with patch("builtins.print"):
            result = await controller.trigger_boiler_check(
                "Lounge", delay_seconds=0, max_attempts=1
            )

        self.assertFalse(result)
        self.assertTrue(any("thermometer" in message.lower() for message in bot.messages))


if __name__ == "__main__":
    unittest.main()

import sys
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from main import AutomationController


class FakeBot:
    def __init__(self, command: str = "/boost") -> None:
        self.controller: AutomationController | None = None
        self.messages: list[str] = []
        self.command = command

    async def get_msg(self) -> dict[str, str]:
        assert self.controller is not None
        self.controller.is_running = False
        return {"text": self.command}

    async def send_msg(self, message: str) -> None:
        self.messages.append(message)


class FakeHeating:
    def __init__(self, result: bool | Exception) -> None:
        self.result = result
        self.boost_call: tuple[float, int] | None = None

    async def boost_room(
        self, temp: float, duration_minutes: int
    ) -> bool:
        self.boost_call = (temp, duration_minutes)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result

    async def get_room(self) -> dict[str, int]:
        return {"current_temp": 20}


class FakeThermometer:
    def read(self) -> float:
        raise OSError("sensor unavailable")


class AutomationFailureNotificationTests(unittest.IsolatedAsyncioTestCase):
    async def _run_boost(
        self, result: bool | Exception, command: str = "/boost"
    ) -> tuple[list[str], FakeHeating]:
        bot = FakeBot(command)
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

        return bot.messages, heating

    async def test_false_boost_result_reports_failure_without_success_message(self) -> None:
        messages, _ = await self._run_boost(False)

        self.assertTrue(any("boost request failed" in message.lower() for message in messages))
        self.assertFalse(any("boosted" in message.lower() for message in messages))

    async def test_boost_exception_reports_failure_without_success_message(self) -> None:
        messages, _ = await self._run_boost(ConnectionError("hub unavailable"))

        self.assertTrue(any("boost request failed" in message.lower() for message in messages))
        self.assertFalse(any("boosted" in message.lower() for message in messages))

    async def test_boost_command_passes_numeric_temperature_and_duration(self) -> None:
        messages, heating = await self._run_boost(True, "/boost 10 15.0")

        self.assertEqual(heating.boost_call, (15.0, 10))
        self.assertIsInstance(heating.boost_call[0], float)
        self.assertTrue(any("15.0°C for 10 mins" in message for message in messages))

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
            result = await controller.trigger_boiler_check()

        self.assertFalse(result)
        self.assertTrue(any("thermometer" in message.lower() for message in bot.messages))


if __name__ == "__main__":
    unittest.main()

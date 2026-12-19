import argparse
import asyncio
from datetime import timedelta
from aioWiserHeatAPI.exceptions import WiserHubConnectionError
from heating.bot import CommsBot
from heating.config import CONFIG_DIR, GOOGLE_CREDENTIALS_DEFAULT, get_setting, load_config, set_test_mode
from heating.date_and_time import now_local
from heating.logging import HeatCallTracker, append_heating_log
from heating.wiser import WiserController  # Assuming your Wiser code is in wiser.py
from heating.temperature import BoilerTemp

load_config()

CONFIG_RETRY_SECONDS = 60
BATTERY_RETRY_SECONDS = 300
WISER_RECONNECT_SECONDS = 300


class AutomationController:
    """Master controller that unifies CommsBot and WiserController on a single event loop."""
    
    def __init__(self, config_path: str = ".config/bot.json"):
        self.bot = CommsBot(config_path=config_path)
        self.heating = WiserController()
        self.thermometer: BoilerTemp | None = None
        self.is_running = False
        self._active_task = None
        self._boiler_check_task: asyncio.Task | None = None
        self._wiser_reconnect_task: asyncio.Task | None = None
        self._reported_failures: set[str] = set()
        self._heat_call_tracker = HeatCallTracker()

    async def _report_failure(
        self, service: str, message: str, error: Exception
    ) -> None:
        print(f"⚠️ {service} request failed: {error}")
        if service.startswith("Wiser") and self._is_wiser_connection_error(error):
            self._start_wiser_reconnect()

        if service in self._reported_failures:
            return

        self._reported_failures.add(service)
        try:
            await self.bot.send_msg(f"🔧 Technical Issue: {message}")
        except Exception as notification_error:
            print(
                f"⚠️ Failed to notify Telegram about {service} failure: "
                f"{notification_error}"
            )

    def _clear_failure(self, service: str) -> None:
        self._reported_failures.discard(service)
        if service == "Wiser":
            task = self._wiser_reconnect_task
            if task is not None and task is not asyncio.current_task():
                if not task.done():
                    task.cancel()
                self._wiser_reconnect_task = None

    async def _clear_wiser_failure(self) -> None:
        task = self._wiser_reconnect_task
        was_reconnecting = task is not None and not task.done()
        self._clear_failure("Wiser")
        if was_reconnecting:
            try:
                await self.bot.send_msg("✅ Wiser Hub connection restored.")
            except Exception as ex:
                print(f"⚠️ Failed to notify Telegram that Wiser recovered: {ex}")

    @staticmethod
    def _is_wiser_connection_error(error: Exception) -> bool:
        return isinstance(
            error,
            (WiserHubConnectionError, ConnectionError, TimeoutError, OSError),
        )

    def _start_wiser_reconnect(self) -> None:
        if not self.is_running:
            return
        if (
            self._wiser_reconnect_task is None
            or self._wiser_reconnect_task.done()
        ):
            self._wiser_reconnect_task = asyncio.create_task(
                self._reconnect_wiser()
            )

    async def _reconnect_wiser(self) -> None:
        while self.is_running:
            await asyncio.sleep(WISER_RECONNECT_SECONDS)
            if not self.is_running:
                return

            try:
                await self.heating.connect()
            except asyncio.CancelledError:
                raise
            except Exception as ex:
                print(f"⚠️ Wiser reconnection attempt failed: {ex}")
                if not self._is_wiser_connection_error(ex):
                    return
                continue

            print("✅ Wiser Hub connection restored.")
            await self._clear_wiser_failure()
            return

    def _read_boiler_temp(self) -> float:
        """Lazily initialize BoilerTemp if needed and return the current pipe temperature."""
        if self.thermometer is None:
            self.thermometer = BoilerTemp()
        return self.thermometer.read()

    async def initialize(self):
        """Connects to the Wiser Hub, initializes the thermometer, and starts the Telegram bot."""
        print("Initializing Automation Controller...")
        
        # Connect to Wiser Hub first
        connection_error = None
        try:
            await self.heating.connect()
        except Exception as ex:
            if not self._is_wiser_connection_error(ex):
                raise
            connection_error = ex
            print(f"⚠️ Wiser connection failed during startup: {ex}")

        thermometer_error = None
        try:
            self.thermometer = BoilerTemp()
        except Exception as ex:
            thermometer_error = ex
            print(f"⚠️ Boiler thermometer initialization failed during startup: {ex}")
        
        # Start the Telegram Bot (performs handshake & polling)
        await self.bot.start()
        self.is_running = True
        if connection_error is not None:
            await self._report_failure(
                "Wiser",
                "⚠️ Could not connect to Wiser Hub. Retrying every five minutes.",
                connection_error,
            )
        if thermometer_error is not None:
            await self._report_failure(
                "Thermometer",
                "⚠️ Could not find the boiler thermometer on startup. Check 1-Wire and wiring.",
                thermometer_error,
            )
        print("🤖 SLHeating monitor active...")

    @staticmethod
    def _format_schedule(schedule: dict) -> str:
        """Format weekly schedule dict starting from today, omitting Off periods and empty days."""
        days = [
            "monday",
            "tuesday",
            "wednesday",
            "thursday",
            "friday",
            "saturday",
            "sunday",
        ]
        day_labels = {
            "monday": "Mon",
            "tuesday": "Tue",
            "wednesday": "Wed",
            "thursday": "Thu",
            "friday": "Fri",
            "saturday": "Sat",
            "sunday": "Sun",
        }
        today_idx = now_local().weekday()
        sections: list[str] = []

        for offset in range(7):
            day = days[(today_idx + offset) % 7]
            day_slots = schedule.get(day) or {}
            lines: list[str] = []

            for start_hhmm in sorted(day_slots.keys()):
                entry = day_slots[start_hhmm]
                temp = entry.get("temp")
                if temp is None or str(temp).lower() == "off":
                    continue

                finish_hhmm = entry.get("finish", start_hhmm)
                finish_day = entry.get("finish_day", day)
                temp_val = float(temp)
                temp_str = f"{int(temp_val)}" if temp_val.is_integer() else f"{temp_val:.1f}"

                if finish_day and finish_day != day:
                    finish_label = day_labels.get(finish_day, finish_day.capitalize())
                    lines.append(f"- {start_hhmm}-{finish_hhmm} ({finish_label}), {temp_str}°C")
                else:
                    lines.append(f"- {start_hhmm}-{finish_hhmm}, {temp_str}°C")

            if lines:
                sections.append(f"{day_labels[day]}:\n" + "\n".join(lines))

        if not sections:
            return "No heating is currently scheduled."
        return "\n\n".join(sections)

    async def handle_telegram_messages(self):
        """Continuous background loop processing incoming Telegram commands."""
        while self.is_running:
            try:
                # Wait for the next incoming packet from Telegram
                msg_packet = await self.bot.get_msg()
                text = msg_packet.get("text", "").strip()
                username = msg_packet.get("username", "User")
                
                print(f"\n📩 Message from {username}: {text}")

                # Command Routing
                if text.startswith("/temp"):
                    try:
                        room_data = await self.heating.get_room()
                    except Exception as ex:
                        await self._report_failure(
                            "Wiser",
                            "⚠️ Could not retrieve room data. Check the heating system and application logs.",
                            ex,
                        )
                        continue

                    await self._clear_wiser_failure()
                    heating_status = "Yes 🔥" if room_data["calling_for_heat"] else "No ❄️"
                    response_text = (
                        "Summary of Temperatures ({timestamp}):\n\n"
                        f"• Current Temp: {room_data['current_temp']}°C\n"
                        f"• Setpoint Temp: {room_data['setpoint_temp']}\n"
                        f"• Calling for Heat: {heating_status}\n"
                        f"• Outside Temp: {room_data['outside_temp']}"
                    )
                    await self.bot.send_msg(response_text)
                elif text.startswith("/schedule"):
                    try:
                        schedule = await self.heating.get_schedule()
                    except Exception as ex:
                        await self._report_failure(
                            "Wiser",
                            "⚠️ Could not retrieve schedule. Check the heating system and application logs.",
                            ex,
                        )
                        continue

                    await self._clear_wiser_failure()
                    await self.bot.send_msg(self._format_schedule(schedule))

                elif text.startswith("/battery"):
                    try:
                        battery_list = await self.heating.get_device_battery()
                    except Exception as ex:
                        await self._report_failure(
                            "Wiser",
                            "⚠️ Could not retrieve battery data. Check the heating system and application logs.",
                            ex,
                        )
                        continue

                    await self._clear_wiser_failure()
                    if not battery_list:
                        await self.bot.send_msg("🔋 No battery devices found.")
                    else:
                        battery_lines = [
                            f"• **{dev['room']}** ({dev['device_type']}): {dev['battery_percentage']}%"
                            for dev in battery_list
                        ]
                        response_text = "🔋 **Device Batteries:**\n" + "\n".join(battery_lines)
                        await self.bot.send_msg(response_text)

                elif text.startswith("/boost"):
                    parts = text.split()
                    
                    # Defaults
                    temp = float(get_setting("DEFAULT_TEMP", 17.0))
                    duration = int(get_setting("DEFAULT_BOOST_TIME", 180))
                    
                    try:
                        if len(parts) > 1:
                            duration = int(parts[1])
                        if len(parts) > 2:
                            temp = float(parts[2])
                        if len(parts) > 3:
                            raise ValueError("Too many arguments")

                    except ValueError:
                        await self.bot.send_msg(
                            "❌ **Invalid argument format.**\n"
                            "Examples:\n"
                            "• `/boost 60 18.0` (60mins at 18°C)\n"
                        )
                        continue

                    try:
                        success = await self.heating.boost_room(temp=temp, duration_minutes=duration)
                    except Exception as ex:
                        await self._report_failure(
                            "Wiser",
                            "⚠️ The boost request failed. Check the heating system and application logs.",
                            ex,
                        )
                        continue

                    if not success:
                        await self._report_failure(
                            "Wiser",
                            "⚠️ The boost request failed because Wiser did not confirm it.",
                            RuntimeError("Wiser did not confirm the boost."),
                        )
                        continue

                    await self._clear_wiser_failure()
                    await self.bot.send_msg(f"🔥 Boosted Temperature to {temp}°C for {duration} mins.")

                elif text.startswith("/cancel"):
                    try:
                        success = await self.heating.cancel_boost()
                    except Exception as ex:
                        await self._report_failure(
                            "Wiser",
                            "⚠️ The cancel request failed. Check the heating system and application logs.",
                            ex,
                        )
                        continue

                    if not success:
                        await self._report_failure(
                            "Wiser",
                            "⚠️ Wiser did not confirm the cancel request.",
                            RuntimeError("Wiser did not confirm the cancel request."),
                        )
                        continue

                    await self._clear_wiser_failure()
                    await self.bot.send_msg(f"🛑 Cancelled boost. Reverted to Auto schedule.")

                elif text.startswith("/test"):
                    boost_temp = float(get_setting("DEFAULT_TEMP", 17.0))
                    boost_duration = int(get_setting("DEFAULT_BOOST_TIME", 180))

                    async def run_checked_boost():
                        try:
                            await self.bot.send_msg(f"🔥 Boosting to {boost_temp}°C to test boiler...\n This can take a few minutes.")
                        except Exception as ex:
                            await self._report_failure(
                                "Telegram",
                                "⚠️ Telegram could not send the boiler-test update. Check the application logs.",
                                ex,
                            )

                        try:
                            success = await self.heating.boost_room(temp=boost_temp,duration_minutes=boost_duration,)
                            
                            if not success:
                                await self._report_failure(
                                    "Wiser",
                                    "⚠️ The boiler-test boost failed because Wiser did not confirm it.",
                                    RuntimeError("Wiser did not confirm the boiler-test boost."),
                                )
                                return

                            await self._clear_wiser_failure()
                            self._start_boiler_check()
                            if self._boiler_check_task is not None:
                                await self._boiler_check_task
                        except asyncio.CancelledError:
                            raise
                        except Exception as ex:
                            await self._report_failure(
                                "Wiser",
                                "⚠️ The boiler-test request failed. Check the heating system and application logs.",
                                ex,
                            )
                        finally:
                            try:
                                cancelled = await self.heating.cancel_boost()
                                if not cancelled:
                                    await self._report_failure(
                                        "Wiser cancellation",
                                        "⚠️ Wiser did not confirm cancellation of the boiler-test boost.",
                                        RuntimeError("Wiser did not confirm cancellation."),
                                    )
                            except Exception as ex:
                                await self._report_failure(
                                    "Wiser cancellation",
                                    "⚠️ Could not cancel the boiler-test boost. Check the heating system and application logs.",
                                    ex,
                                )

                    # Spawn the complete workflow as a background task so it doesn't block the bot
                    asyncio.create_task(run_checked_boost())
                else:
                    await self.bot.send_msg(f"❓ Unknown command: `{text}`. Type `/start` for info.")

            except asyncio.CancelledError:
                break
            except Exception as e:
                await self._report_failure(
                    "Automation",
                    "⚠️ The command could not be completed. Check the application logs.",
                    e,
                )
                await asyncio.sleep(1)

    async def trigger_boiler_check(self):
        """
        Triggers a deferred check that loops up to `max_attempts` times silently on failure. 
        Exits early if confirmed working, or sends the final check failed message after all attempts fail.
        """
        delay_seconds = get_setting("TRIGGER_DELAY_SECONDS", 180)
        threshold = get_setting("TRIGGER_THRESHOLD", 5.0)
        max_attempts = get_setting("TRIGGER_MAX_ATTEMPTS", 3)
        last_room_data = None
        last_boiler_temp = None
        
        for attempt in range(1, max_attempts + 1):
            # Wait for the warm-up/polling interval
            await asyncio.sleep(delay_seconds)

            try:
                room_data = await self.heating.get_room()
            except Exception as ex:
                await self._report_failure(
                    "Wiser",
                    "⚠️ The boiler check could not read room data. ",
                    ex,
                )
                continue

            room_temp = room_data.get("current_temp")
            if room_temp is None:
                await self._report_failure(
                    "Wiser",
                    "⚠️ The boiler check received no room-temperature reading.",
                    ValueError("Wiser returned no room temperature."),
                )
                continue
            await self._clear_wiser_failure()

            try:
                boiler_temp = await asyncio.to_thread(self._read_boiler_temp)
            except Exception as ex:
                await self._report_failure(
                    "Thermometer",
                    "⚠️ Could not read the boiler thermometer. ",
                    ex,
                )
                continue
            self._clear_failure("Thermometer")
            last_room_data = room_data
            last_boiler_temp = boiler_temp

            is_working = (boiler_temp - room_temp) > threshold
            if is_working:
                await self._append_log_row(room_data, boiler_temp, test_result="Success")
                try:
                    await self.bot.send_msg(
                        f"✅ **Boiler Status: WORKING** \n(Attempt {attempt}/{max_attempts})\n\n"
                        f"• Room Temperature: {room_temp}°C\n"
                        f"• Boiler Pipe Temp: {boiler_temp}°C\n"
                    )
                except Exception as ex:
                    await self._report_failure(
                        "Telegram",
                        "⚠️ Telegram could not send the boiler-check result.",
                        ex,
                    )
                return True

        # If the loop completes without ever returning True, all attempts failed
        if last_room_data is not None and last_boiler_temp is not None:
            await self._append_log_row(last_room_data, last_boiler_temp, test_result="Fail")
        try:
            await self.bot.send_msg(
                f"❌ **Boiler Status: Not Working** \n\n Could not confirm heat after {max_attempts} attempts"
            )
        except Exception as ex:
            await self._report_failure(
                "Telegram",
                "⚠️ Telegram could not send the boiler-check failure result. ",
                ex,
            )
        return False

    def _start_boiler_check(self) -> None:
        """Start a boiler check in the background if one is not already running."""
        if self._boiler_check_task is None or self._boiler_check_task.done():
            self._boiler_check_task = asyncio.create_task(
                self.trigger_boiler_check()
            )

    async def monitor_setpoint(self, poll_interval: int = 300):
        """Trigger a boiler check when the room setpoint changes from Off to a value."""
        was_setpoint_active: bool | None = None
        while self.is_running:
            try:
                room_data = await self.heating.get_room()
                calling_for_heat = room_data.get("calling_for_heat")
                if isinstance(calling_for_heat, bool):
                    self._heat_call_tracker.record_sample(calling_for_heat)

                is_setpoint_active = isinstance(
                    room_data.get("setpoint_temp"), (int, float)
                )

                if was_setpoint_active is False and is_setpoint_active:
                    print("🔥 room setpoint enabled; triggering boiler check.")
                    self._start_boiler_check()

                was_setpoint_active = is_setpoint_active
                await self._clear_wiser_failure()
            except asyncio.CancelledError:
                break
            except Exception as ex:
                await self._report_failure(
                    "Wiser",
                    "⚠️ Could not check the room setpoint. ",
                    ex,
                )

            await asyncio.sleep(poll_interval)

    async def monitor_battery_levels(self, threshold: int = 10):
        """Check device battery levels daily at 12:00 PM local time."""
        retry_pending = False
        while self.is_running:
            if not retry_pending:
                now = now_local()
                next_noon = now.replace(hour=12, minute=0, second=0, microsecond=0)
                if now >= next_noon:
                    next_noon += timedelta(days=1)
                sleep_seconds = max((next_noon - now).total_seconds(), 1.0)
                try:
                    await asyncio.sleep(sleep_seconds)
                except asyncio.CancelledError:
                    break

            try:
                battery_list = await self.heating.get_device_battery()
            except asyncio.CancelledError:
                break
            except Exception as ex:
                await self._report_failure(
                    "Wiser",
                    "⚠️ Could not check device batteries.",
                    ex,
                )
                retry_pending = True
                try:
                    await asyncio.sleep(BATTERY_RETRY_SECONDS)
                except asyncio.CancelledError:
                    break
                continue

            retry_pending = False
            await self._clear_wiser_failure()
            for dev in battery_list:
                pct = dev.get("battery_percentage")
                if pct is not None and pct < threshold:
                    room_name = dev.get("room", "Unknown")
                    try:
                        await self.bot.send_msg(
                            f"The battery in {room_name} is below {threshold}% and needs replacing"
                        )
                    except Exception as ex:
                        await self._report_failure(
                            "Telegram",
                            "⚠️ Telegram could not send a battery alert.",
                            ex,
                        )

    async def monitor_scheduled_tests(self):
        """Run trigger_boiler_check on configured test_days at test_time (24hr HH:MM)."""
        day_map = {
            "mon": 0, "monday": 0,
            "tue": 1, "tues": 1, "tuesday": 1,
            "wed": 2, "weds": 2, "wednesday": 2,
            "thu": 3, "thur": 3, "thurs": 3, "thursday": 3,
            "fri": 4, "friday": 4,
            "sat": 5, "saturday": 5,
            "sun": 6, "sunday": 6,
        }

        while self.is_running:
            try:
                raw_days = get_setting("TEST_DAYS", [])
                raw_time = get_setting("TEST_TIME", "")
                if not isinstance(raw_days, list):
                    raise TypeError("TEST_DAYS must be a list of weekday names.")

                target_weekdays = {
                    day_map[d.strip().lower()]
                    for d in raw_days
                    if isinstance(d, str) and d.strip().lower() in day_map
                }
                self._clear_failure("Configuration")

                if not target_weekdays or not raw_time:
                    await asyncio.sleep(3600)
                    continue

                hour_str, minute_str = str(raw_time).strip().split(":", 1)
                hour, minute = int(hour_str), int(minute_str)
                now = now_local()
                next_run = None
                for offset in range(0, 8):
                    candidate = (now + timedelta(days=offset)).replace(
                        hour=hour, minute=minute, second=0, microsecond=0
                    )
                    if candidate.weekday() in target_weekdays and candidate > now:
                        next_run = candidate
                        break

                if next_run is None:
                    await asyncio.sleep(3600)
                    continue

                sleep_seconds = max((next_run - now).total_seconds(), 1.0)
                await asyncio.sleep(sleep_seconds)
                if self.is_running:
                    self._start_boiler_check()
            except asyncio.CancelledError:
                break
            except Exception as ex:
                await self._report_failure(
                    "Configuration",
                    "⚠️ The scheduled boiler test could not run. ",
                    ex,
                )
                try:
                    await asyncio.sleep(CONFIG_RETRY_SECONDS)
                except asyncio.CancelledError:
                    break

    async def _append_log_row(
        self,
        room_data: dict,
        boiler_temp: float,
        test_result: str | None = None,
    ) -> None:
        """Build a telemetry row and append it to the HEATING_LOG Google Sheet."""
        heating_log_id = get_setting("HEATING_LOG")
        if not heating_log_id:
            return

        creds_setting = get_setting("GOOGLE_CREDENTIALS_PATH")
        creds_file = (
            str(CONFIG_DIR / creds_setting)
            if creds_setting
            else str(GOOGLE_CREDENTIALS_DEFAULT)
        )
        tab = get_setting("HEATING_LOG_TAB", "log_data")

        calling_for_heat = room_data.get("calling_for_heat")
        if isinstance(calling_for_heat, bool):
            self._heat_call_tracker.record_sample(calling_for_heat)

        heat_call_snapshot = self._heat_call_tracker.snapshot()
        row = [
            room_data.get("timestamp"),
            room_data.get("current_temp"),
            room_data.get("setpoint_temp"),
            room_data.get("calling_for_heat"),
            room_data.get("outside_temp"),
            boiler_temp,
            self._heat_call_tracker.fraction(heat_call_snapshot),
            room_data.get("rainfall_mm"),
            room_data.get("wind_speed_kmh"),
            test_result,
        ]
        try:
            await asyncio.to_thread(
                append_heating_log, creds_file, heating_log_id, row, tab
            )
            self._heat_call_tracker.discard(heat_call_snapshot)
            self._clear_failure("Google Sheets")
        except asyncio.CancelledError:
            raise
        except Exception as ex:
            await self._report_failure(
                "Google Sheets",
                "⚠️ Could not write the heating log to Google Sheets.",
                ex,
            )

    async def monitor_heating_log(self):
        """Log room and boiler temperatures to the HEATING_LOG Google Sheet every LOG_PERIOD minutes."""
        while self.is_running:
            try:
                log_period_mins = float(get_setting("LOG_PERIOD", 0) or 0)
                heating_log_id = get_setting("HEATING_LOG")
                if log_period_mins > 0 and heating_log_id:
                    creds_setting = get_setting("GOOGLE_CREDENTIALS_PATH")
                    creds_file = (
                        str(CONFIG_DIR / creds_setting)
                        if creds_setting
                        else str(GOOGLE_CREDENTIALS_DEFAULT)
                    )
                    tab = get_setting("HEATING_LOG_TAB", "Sheet1")
                self._clear_failure("Configuration")
            except Exception as ex:
                await self._report_failure(
                    "Configuration",
                    "⚠️ Heating-log settings are invalid. Check settings.json and application logs.",
                    ex,
                )
                try:
                    await asyncio.sleep(CONFIG_RETRY_SECONDS)
                except asyncio.CancelledError:
                    break
                continue

            if log_period_mins <= 0 or not heating_log_id:
                await asyncio.sleep(3600)
                continue

            room_data = None
            boiler_temp = None
            try:
                room_data = await self.heating.get_room()
                await self._clear_wiser_failure()
            except asyncio.CancelledError:
                break
            except Exception as ex:
                await self._report_failure(
                    "Wiser",
                    "⚠️ Could not read room data for the heating log.",
                    ex,
                )

            if room_data is not None:
                try:
                    boiler_temp = await asyncio.to_thread(self._read_boiler_temp)
                    self._clear_failure("Thermometer")
                except asyncio.CancelledError:
                    break
                except Exception as ex:
                    await self._report_failure(
                        "Thermometer",
                        "⚠️ Could not read the boiler thermometer for the heating log.",
                        ex,
                    )

            if room_data is not None and boiler_temp is not None:
                await self._append_log_row(room_data, boiler_temp, test_result=None)

            await asyncio.sleep(log_period_mins * 60)

    async def run(self):
        """Main entrypoint starting all concurrent background workers."""
        await self.initialize()

        # Start the message listener, heating monitor, daily battery check, scheduled test, and telemetry log tasks
        message_task = asyncio.create_task(self.handle_telegram_messages())
        monitor_task = asyncio.create_task(self.monitor_setpoint())
        battery_task = asyncio.create_task(self.monitor_battery_levels())
        scheduled_test_task = asyncio.create_task(self.monitor_scheduled_tests())
        log_task = asyncio.create_task(self.monitor_heating_log())

        try:
            # Keep the event loop running concurrently
            await asyncio.gather(
                message_task, monitor_task, battery_task, scheduled_test_task, log_task
            )
        except KeyboardInterrupt:
            print("\nShutting down controller gracefully...")
        finally:
            self.is_running = False
            if (
                self._wiser_reconnect_task is not None
                and not self._wiser_reconnect_task.done()
            ):
                self._wiser_reconnect_task.cancel()
                await asyncio.gather(
                    self._wiser_reconnect_task, return_exceptions=True
                )
            await self.bot.stop()
            print("👋 Controller stopped.")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Church Heating Automation Controller")
    parser.add_argument(
        "--test",
        action="store_true",
        help="Run in test mode using .config/test_settings.json and TEST_WISER_IP / TEST_WISER_SECRET.",
    )
    args = parser.parse_args()
    set_test_mode(args.test)

    controller = AutomationController()
    asyncio.run(controller.run())

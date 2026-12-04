import asyncio
from datetime import timedelta
import os
from heating.bot import CommsBot
from heating.config import CONFIG_DIR, GOOGLE_CREDENTIALS_DEFAULT, get_setting, load_config
from heating.date_and_time import now_local
from heating.gsheets_client import append_heating_log
from heating.wiser import WiserController  # Assuming your Wiser code is in wiser.py
from heating.boilertemp import BoilerTemp

load_config()

class AutomationController:
    """Master controller that unifies CommsBot and WiserController on a single event loop."""
    
    def __init__(self, config_path: str = ".config/bot.json"):
        self.bot = CommsBot(config_path=config_path)
        self.heating = WiserController()
        self.thermometer = BoilerTemp()
        self.is_running = False
        self._active_task = None
        self._boiler_check_task: asyncio.Task | None = None
        #Defaults
        self.default_room = get_setting("DEFAULT_ROOM_NAME", "Lounge")
        self.default_temp = float(get_setting("DEFAULT_TEMP", 17.0))
        self.default_boost_time = int(get_setting("DEFAULT_BOOST_TIME", 120))

    async def initialize(self):
        """Connects to the Wiser Hub and starts the Telegram bot listener."""
        print("Initializing Automation Controller...")
        
        # Connect to Wiser Hub first
        await self.heating.connect()
        
        # Start the Telegram Bot (performs handshake & polling)
        await self.bot.start()
        self.is_running = True
        print("🤖 CommsBot and Wiser Controller are fully initialized and linked.")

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
                    room_name = self.default_room

                    try:
                        room_data = await self.heating.get_room(room_name)
                        heating_status = "Yes 🔥" if room_data['calling_for_heat'] else "No ❄️"
                        response_text = (
                            f"🌡️ **Room:** {room_data['room']}\n"
                            f"• Current Temp: {room_data['current_temp']}°C\n"
                            f"• Setpoint: {room_data['setpoint_temp']}\n"
                            f"• Calling for Heat: {heating_status}"
                        )
                        await self.bot.send_msg(response_text)
                    except ValueError as ve:
                        await self.bot.send_msg(f"❌ Error: {ve}")
                    except Exception as ex:
                        await self.bot.send_msg(f"⚠️ Failed to retrieve room data: {ex}")

                elif text.startswith("/battery"):
                    try:
                        battery_list = await self.heating.get_device_battery()
                        if not battery_list:
                            await self.bot.send_msg("🔋 No battery devices found.")
                        else:
                            # Format each device in the battery status list
                            battery_lines = []
                            for dev in battery_list:
                                battery_lines.append(
                                    f"• **{dev['room']}** ({dev['device_type']}): {dev['battery_percentage']}%"
                                )
                            response_text = "🔋 **Device Batteries:**\n" + "\n".join(battery_lines)
                            await self.bot.send_msg(response_text)
                    except ValueError as ve:
                        await self.bot.send_msg(f"❌ Error: {ve}")
                    except Exception as ex:
                        await self.bot.send_msg(f"⚠️ Failed to retrieve battery data: {ex}")
                elif text.startswith("/boost"):
                    parts = text.split()
                    
                    # Defaults
                    room_name = self.default_room
                    temp = self.default_temp
                    duration = self.default_boost_time
                    
                    try:
                        if len(parts) > 1:
                            if parts[1].isalpha():
                                room_name = parts[1].strip()
                                if len(parts) > 2:
                                    val1 = float(parts[2])
                                    if len(parts) > 3:
                                        temp = val1
                                        duration = int(parts[3])
                                    else:
                                        temp = val1
                            else:
                                val1 = float(parts[1])
                                if len(parts) > 2:
                                    temp = val1
                                    duration = int(parts[2])
                                else:
                                    temp = val1

                    except ValueError:
                        await self.bot.send_msg(
                            "❌ **Invalid argument format.**\n"
                            "Examples:\n"
                            "• `/boost 18 60` ({self.default_room} at 18°C for 60mins)\n"
                        )
                        return

                    # Execute boost command
                    await self.heating.boost_room(room_name, temp=temp, duration_minutes=duration)
                    await self.bot.send_msg(f"🔥 Boosted **{room_name}** to {temp}°C for {duration} mins.")

                elif text.startswith("/cancel"):
                    parts = text.split(maxsplit=1)
                    room_name = parts[1].strip() if len(parts) > 1 and parts[1].strip() else self.default_room
                    try:
                        await self.heating.cancel_boost(room_name)
                        await self.bot.send_msg(f"🛑 Cancelled boost for **{room_name}**. Reverted to Auto schedule.")
                    except ValueError as ve:
                        await self.bot.send_msg(f"❌ Error: {ve}")
                    except Exception as ex:
                        await self.bot.send_msg(f"⚠️ Failed to cancel boost: {ex}")

                elif text.startswith("/test"):
                    boost_temp = self.default_temp
                    room_name = self.default_room
                    boost_duration = self.default_boost_time

                    async def run_checked_boost():
                        try:
                            await self.bot.send_msg(f"🔥 Boosting **{room_name}** to {boost_temp}°C to test boiler...\n This can take a few minutes.")
                            await self.heating.boost_room(room_name, temp=boost_temp, duration_minutes=boost_duration)
                            self._start_boiler_check(room_name)
                            if self._boiler_check_task is not None:
                                await self._boiler_check_task
                        finally:
                            await self.heating.cancel_boost(room_name)
                            await self.bot.send_msg(f"Test complete.")

                    # Spawn the complete workflow as a background task so it doesn't block the bot
                    asyncio.create_task(run_checked_boost())

                elif text.startswith("/start"):
                    await self.bot.send_msg("🤖 Bot is connected and active! Use `/temp <room>`, `/battery`, or `/check`.")

                else:
                    await self.bot.send_msg(f"❓ Unknown command: `{text}`. Type `/start` for info.")

            except asyncio.CancelledError:
                break
            except Exception as e:
                print(f"⚠️ Error in message handler loop: {e}")
                await asyncio.sleep(1)

    async def trigger_boiler_check(self, room_name: str | None = None, delay_seconds: int = 180, threshold: float = 5.0, max_attempts: int = 3):
        """
        Triggers a deferred check that loops up to `max_attempts` times silently on failure. 
        Exits early if confirmed working, or sends the final check failed message after all attempts fail.
        """
        room_name = room_name or self.default_room

        for attempt in range(1, max_attempts + 1):
            # Wait for the warm-up/polling interval
            await asyncio.sleep(delay_seconds)

            try:
                room_data = await self.heating.get_room(room_name)
                room_temp = room_data.get("current_temp")
                boiler_temp = await asyncio.to_thread(self.thermometer.read)

                if room_temp is not None and boiler_temp is not None:
                    delta = round(boiler_temp - room_temp, 1)
                    is_working = (boiler_temp - room_temp) > threshold

                    if is_working:
                        await self.bot.send_msg(
                            f"✅ **Boiler Status: WORKING** (Attempt {attempt}/{max_attempts})\n"
                            f"• Room ({room_name}): {room_temp}°C\n"
                            f"• Boiler Outlet: {boiler_temp}°C\n"
                        )
                        return True # Success! Exit loop early.

            except Exception as ex:
                print(f"Error during boiler check attempt {attempt}: {ex}")

        # If the loop completes without ever returning True, all attempts failed
        await self.bot.send_msg(
            f"❌ **Boiler Check Failed:** Could not confirm heat after {max_attempts} attempts "
            f"(threshold {threshold}°C not met for {room_name})."
        )
        return False

    def _start_boiler_check(self, room_name: str | None = None) -> None:
        """Start a boiler check in the background if one is not already running."""
        if self._boiler_check_task is None or self._boiler_check_task.done():
            self._boiler_check_task = asyncio.create_task(
                self.trigger_boiler_check(room_name=room_name)
            )

    async def monitor_calling_for_heat(self, poll_interval: int = 300):
        """Poll Wiser and trigger a boiler check when calling_for_heat toggles False -> True."""
        was_calling: bool | None = None
        while self.is_running:
            try:
                room_data = await self.heating.get_room(self.default_room)
                is_calling = bool(room_data.get("calling_for_heat", False))

                if was_calling is False and is_calling:
                    print(f"🔥 {self.default_room} started calling for heat; triggering boiler check.")
                    self._start_boiler_check(self.default_room)

                was_calling = is_calling
            except asyncio.CancelledError:
                break
            except Exception as ex:
                print(f"⚠️ Error monitoring calling_for_heat: {ex}")

            await asyncio.sleep(poll_interval)

    async def monitor_battery_levels(self, threshold: int = 10):
        """Check device battery levels daily at 12:00 PM local time."""
        while self.is_running:
            now = now_local()
            next_noon = now.replace(hour=12, minute=0, second=0, microsecond=0)
            if now >= next_noon:
                next_noon += timedelta(days=1)
            sleep_seconds = max((next_noon - now).total_seconds(), 1.0)
            try:
                await asyncio.sleep(sleep_seconds)
                battery_list = await self.heating.get_device_battery()
                for dev in battery_list:
                    pct = dev.get("battery_percentage")
                    if pct is not None and pct < threshold:
                        room_name = dev.get("room", "Unknown")
                        await self.bot.send_msg(
                            f"The battery in {room_name} is below {threshold}% and needs replacing"
                        )
            except asyncio.CancelledError:
                break
            except Exception as ex:
                print(f"⚠️ Error checking battery levels: {ex}")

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
            raw_days = get_setting("TEST_DAYS", [])
            raw_time = get_setting("TEST_TIME", "")
            target_weekdays = {
                day_map[d.strip().lower()]
                for d in raw_days
                if isinstance(d, str) and d.strip().lower() in day_map
            }

            if not target_weekdays or not raw_time:
                await asyncio.sleep(3600)
                continue

            try:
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
                self._start_boiler_check(self.default_room)
            except asyncio.CancelledError:
                break
            except Exception as ex:
                print(f"⚠️ Error in scheduled boiler test: {ex}")
                await asyncio.sleep(60)

    async def monitor_heating_log(self):
        """Log room and boiler temperatures to the HEATING_LOG Google Sheet every LOG_PERIOD minutes."""
        while self.is_running:
            log_period_mins = float(get_setting("LOG_PERIOD", 0) or 0)
            heating_log_id = get_setting("HEATING_LOG")
            if log_period_mins <= 0 or not heating_log_id:
                await asyncio.sleep(3600)
                continue

            creds_setting = get_setting("GOOGLE_CREDENTIALS_PATH")
            creds_file = (
                str(CONFIG_DIR / creds_setting)
                if creds_setting
                else str(GOOGLE_CREDENTIALS_DEFAULT)
            )
            tab = get_setting("HEATING_LOG_TAB", "Sheet1")

            try:
                room_data = await self.heating.get_room(self.default_room)
                boiler_temp = await asyncio.to_thread(self.thermometer.read)
                row = [
                    room_data.get("timestamp"),
                    room_data.get("current_temp"),
                    room_data.get("setpoint_temp"),
                    room_data.get("calling_for_heat"),
                    room_data.get("outside_temp"),
                    boiler_temp,
                ]
                await asyncio.to_thread(
                    append_heating_log, creds_file, heating_log_id, row, tab
                )
            except asyncio.CancelledError:
                break
            except Exception as ex:
                print(f"⚠️ Error logging heating telemetry: {ex}")

            await asyncio.sleep(log_period_mins * 60)

    async def run(self):
        """Main entrypoint starting all concurrent background workers."""
        await self.initialize()

        # Start the message listener, heating monitor, daily battery check, scheduled test, and telemetry log tasks
        message_task = asyncio.create_task(self.handle_telegram_messages())
        monitor_task = asyncio.create_task(self.monitor_calling_for_heat())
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
            await self.bot.stop()
            print("👋 Controller stopped.")

if __name__ == "__main__":
    controller = AutomationController()
    asyncio.run(controller.run())

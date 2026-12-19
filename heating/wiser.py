import os
import asyncio
from datetime import datetime
from aioWiserHeatAPI.wiserhub import WiserAPI
from aioWiserHeatAPI.helpers.temp import _WiserTemperatureFunctions as tf
from aioWiserHeatAPI.const import TEMP_OFF
import httpx

from heating.config import get_setting, is_test_mode, load_config
from heating.weather import get_current_weather

load_config()

class WiserController:
    """Streamlined wrapper class for Drayton Wiser Hub focused on rooms, batteries, and schedules."""
    
    def __init__(self):
        if is_test_mode():
            self.host = os.getenv("TEST_WISER_IP")
            self.secret = os.getenv("TEST_WISER_SECRET")
            if not self.host or not self.secret:
                raise ValueError("Missing TEST_WISER_IP or TEST_WISER_SECRET in environment variables or .env file.")
        else:
            self.host = os.getenv("WISER_IP")
            self.secret = os.getenv("WISER_SECRET")
            if not self.host or not self.secret:
                raise ValueError("Missing WISER_IP or WISER_SECRET in environment variables or .env file.")
        
        self.wiser: WiserAPI = None

    async def connect(self):
        """Establishes an async connection and reads initial state from the hub."""
        print(f"Connecting to Wiser Hub at {self.host}...")
        self.wiser = WiserAPI(self.host, self.secret)
        await self.wiser.read_hub_data()
        print("Successfully connected and synced hub state.")

    async def get_room(self) -> dict:
        """Returns a dict of room mapped to timestamp, current_temp, and setpoint_temp."""
        if not self.wiser:
            raise ConnectionError("Not connected to Wiser Hub. Call connect() first.")

        await self.wiser.read_hub_data()

        room_name = get_setting("DEFAULT_ROOM_NAME", "MainChurch")
        room_dict = {}
        timestamp = datetime.now().isoformat()

        room = self.wiser.rooms.get_by_name(room_name)
        
        if not room:
            raise ValueError(f"Room '{room_name}' not found on Wiser Hub.")
    
        current_temp = room.current_temperature if getattr(room, "current_temperature", None) is not None else None
        
        raw_setpoint = room.current_target_temperature if getattr(room, "current_target_temperature", None) is not None else None
        # Handle Wiser's off indicator (negative values like -20)
        setpoint_temp = raw_setpoint if raw_setpoint is not None and raw_setpoint >= 0 else "Off"

        calling_for_heat = getattr(room, "is_heating", False)
        
        try:
            weather = await get_current_weather()
            outside_temp = weather["temperature_2m"]
            rainfall_mm = weather["precipitation"]
            wind_speed_kmh = weather["wind_speed_10m"]
        except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as exc:
            print(f"Open-Meteo weather unavailable: {exc}")
            outside_temp = None
            rainfall_mm = None
            wind_speed_kmh = None

        room_dict = {
            "room": room_name,
            "timestamp": timestamp,
            "current_temp": current_temp,
            "setpoint_temp": setpoint_temp,
            "calling_for_heat": calling_for_heat,
            "outside_temp": outside_temp,
            "rainfall_mm": rainfall_mm,
            "wind_speed_kmh": wind_speed_kmh,
        }

        return room_dict

    async def get_schedule(self) -> dict:
        """
        Return the default room's full weekly schedule keyed by lowercase day name.
        Each day maps start time ('HH:MM') to {'finish': 'HH:MM', 'finish_day': str, 'temp': float | 'Off'}.
        All transitions (including 'Off') are kept.
        """
        if not self.wiser:
            raise ConnectionError("Not connected to Wiser Hub. Call connect() first.")

        await self.wiser.read_hub_data()

        room_name = get_setting("DEFAULT_ROOM_NAME", "MainChurch")
        room = self.wiser.rooms.get_by_name(room_name)
        if not room:
            raise ValueError(f"Room '{room_name}' not found on Wiser Hub.")
        if not room.schedule:
            raise ValueError(f"Room '{room_name}' does not have an associated schedule.")

        days = [
            "monday",
            "tuesday",
            "wednesday",
            "thursday",
            "friday",
            "saturday",
            "sunday",
        ]
        schedule_data = getattr(room.schedule, "_schedule_data", None)
        if not isinstance(schedule_data, dict):
            schedule_data = {}

        def _parse_hhmm(raw_time) -> str:
            text = str(raw_time).strip().replace(":", "")
            digits = text.zfill(4)
            return f"{digits[:2]}:{digits[2:]}"

        def _parse_temp(raw_temp) -> float | str:
            if raw_temp is None or str(raw_temp).strip().lower() == "off":
                return "Off"
            val = float(raw_temp)
            # Wiser raw values are tenths of degrees C (e.g. 170 -> 17.0, -200 -> Off)
            if val <= -200:
                return "Off"
            if abs(val) > 40:
                temp_c = tf._from_wiser_temp(int(val))
            else:
                temp_c = val
            if temp_c is None or temp_c <= -20:
                return "Off"
            return round(float(temp_c), 1)

        weekly: dict[str, dict] = {day: {} for day in days}
        transitions: list[tuple[int, str, str, float | str]] = []

        for day_idx, day in enumerate(days):
            day_data = schedule_data.get(day.capitalize()) or schedule_data.get(day) or {}
            day_entries: list[tuple[str, float | str]] = []

            if isinstance(day_data, dict) and "SetPoints" in day_data:
                for sp in day_data.get("SetPoints") or []:
                    if isinstance(sp, dict) and "Time" in sp:
                        day_entries.append((_parse_hhmm(sp["Time"]), _parse_temp(sp.get("DegreesC"))))
            elif isinstance(day_data, dict) and "Time" in day_data and "DegreesC" in day_data:
                for raw_t, raw_c in zip(day_data["Time"], day_data["DegreesC"]):
                    day_entries.append((_parse_hhmm(raw_t), _parse_temp(raw_c)))

            day_entries.sort(key=lambda item: item[0])
            for start_hhmm, temp in day_entries:
                transitions.append((day_idx, day, start_hhmm, temp))

        total = len(transitions)
        for i, (_, day, start_hhmm, temp) in enumerate(transitions):
            if total > 1:
                _, next_day, next_hhmm, _ = transitions[(i + 1) % total]
            else:
                next_day, next_hhmm = day, start_hhmm
            weekly[day][start_hhmm] = {
                "finish": next_hhmm,
                "finish_day": next_day,
                "temp": temp,
            }

        return weekly

    async def set_room_schedule(self, room_name: str, day_of_week: str, daily_timetable: dict):
        """
        Sets a native schedule timetable for a specified room on a given day 
        by routing directly through the Wiser REST controller with the correct schedule ID.
        THIS NEEDS UPDATING BEFORE ADDING SCHEDULING
        """
        if not self.wiser:
            raise ConnectionError("Not connected to Wiser Hub. Call connect() first.")

        await self.wiser.read_hub_data()
        room = next((r for r in self.wiser.rooms.all if r.name.lower() == room_name.lower()), None)
        if not room:
            raise ValueError(f"Room '{room_name}' not found on Wiser system.")

        if not room.schedule:
            raise ValueError(f"Room '{room_name}' does not have an associated schedule.")

        schedule_id = room.schedule.id
        print(f"Compiling schedule for room '{room.name}' (Schedule ID: {schedule_id}) on {day_of_week}...")

        sorted_times = sorted(daily_timetable.keys())
        times_list = []
        temps_list = []

        for time_str in sorted_times:
            temp = daily_timetable[time_str]
            time_str = time_str.strip()
            
            formatted_time = time_str.replace(":", "")
            times_list.append(formatted_time)

            if str(temp).lower() == "off" or temp == -20 or temp == -20.0:
                wiser_temp = tf._to_wiser_temp(TEMP_OFF)
            else:
                wiser_temp = tf._to_wiser_temp(float(temp))
                
            temps_list.append(wiser_temp)

        day_schedule_payload = {
            "Time": times_list,
            "DegreesC": temps_list
        }

        target_day = day_of_week.capitalize()
        
        # Get the underlying schedule dictionary
        payload = room.schedule._schedule_data
        if not isinstance(payload, dict):
            payload = {}

        payload["id"] = schedule_id
        payload["Name"] = room.schedule.name
        payload["Type"] = "Heating"
        payload[target_day] = day_schedule_payload

        # Clean elements before sending
        cleaned_payload = room.schedule._remove_schedule_elements(payload.copy())
        cleaned_payload["id"] = schedule_id
        cleaned_payload["Name"] = room.schedule.name
        cleaned_payload["Type"] = "Heating"

        # Directly invoke the lower-level REST command with the explicit schedule_id
        try:
            success = await room.schedule._wiser_rest_controller._send_schedule_command(
                "UPDATE", cleaned_payload, schedule_id, room.schedule._type
            )
            if success:
                print(f"Successfully updated and pushed schedule for {room.name} on {target_day}.")
            else:
                print(f"Failed to update schedule for {room.name}.")
        except Exception as ex:
            print(f"Error communicating with Wiser hub REST endpoint: {ex}")
            raise

    async def get_device_battery(self) -> list:
        """Extracts the numeric battery percentage from device battery objects safely."""
        if not self.wiser:
            raise ConnectionError("Not connected to Wiser Hub. Call connect() first.")
    
        await self.wiser.read_hub_data()
        battery_status_list = []
    
        for device in self.wiser.devices.all:
            battery_obj = getattr(device, "battery", None)
            battery_pct = None
            
            if battery_obj is not None:
                for attr in ("percent", "level", "battery_percent"):
                    if hasattr(battery_obj, attr):
                        battery_pct = getattr(battery_obj, attr)
                        break
            
            if battery_pct is None:
                for attr in ("battery_percent", "battery_level"):
                    if hasattr(device, attr):
                        battery_pct = getattr(device, attr)
                        break
    
            if battery_pct is not None:
                room_name = "Unassigned"
                if hasattr(device, "room_id") and device.room_id is not None:
                    room = self.wiser.rooms.get_by_id(device.room_id)
                    if room:
                        room_name = room.name

                
    
                battery_status_list.append({
                    "device_id": device.id,
                    "device_type": str(getattr(device, "product_type", "Unknown")),
                    "room": room_name,
                    "battery_percentage": battery_pct
                })
    
        return battery_status_list

    async def boost_room(self, temp: float = 17.0, duration_minutes: int = 180):
        """
        Boosts a specific room to a target temperature for a set duration (in minutes).
        """
        room_name = get_setting("DEFAULT_ROOM_NAME", "MainChurch")
        
        if not self.wiser:
            raise ConnectionError("Not connected to Wiser Hub. Call connect() first.")

        await self.wiser.read_hub_data()
        room = next((r for r in self.wiser.rooms.all if r.name.lower() == room_name.lower()), None)
        
        if not room:
            raise ValueError(f"Room '{room_name}' not found on Wiser Hub.")

        print(f"Boosting to {temp}°C for {duration_minutes} minutes...")
        
        # Wiser API native boost method takes temperature and duration in minutes
        try:
            success = await room.boost(temp, duration_minutes)
            if success:
                print(f"Successfully boosted {room.name}.")
            else:
                print(f"Failed to apply boost to {room.name}.")
            return success
        except Exception as ex:
            print(f"Error executing room boost: {ex}")
            raise

    async def cancel_boost(self):
        """Cancels any active boost or manual override on a specified room, returning to Auto schedule."""
        if not self.wiser:
            raise ConnectionError("Not connected to Wiser Hub. Call connect() first.")

        room_name = get_setting("DEFAULT_ROOM_NAME", "MainChurch")

        await self.wiser.read_hub_data()
        room = next((r for r in self.wiser.rooms.all if r.name.lower() == room_name.lower()), None)
        
        if not room:
            raise ValueError(f"Room '{room_name}' not found on Wiser Hub.")

        print(f"Cancelling boost/override for room '{room.name}'...")
        
        try:
            # Revert the room back to Auto mode, which clears active boosts and overrides
            await room.set_mode("Auto")
            await self.wiser.read_hub_data()
            return True
        except Exception as ex:
            print(f"Error cancelling boost: {ex}")
            raise

def create_timestamp(date_str: str, time_str: str) -> datetime:
    """
    Combines separate date and time strings into a single datetime object,
    supporting 2-digit or 4-digit years and partial time strings.
    """
    date_str = date_str.strip()
    time_str = time_str.strip()
    
    date_format = "%y-%m-%d" if len(date_str.split("-")[0]) == 2 else "%Y-%m-%d"
    parsed_date = datetime.strptime(date_str, date_format).date()
    
    time_parts = time_str.split(":")
    if len(time_parts) == 1:
        time_format = "%H"
    elif len(time_parts) == 2:
        time_format = "%H:%M"
    else:
        time_format = "%H:%M:%S"
        
    parsed_time = datetime.strptime(time_str, time_format).time()
    
    return datetime.combine(parsed_date, parsed_time)

# --- Example Test Execution Block ---
async def main():
    controller = WiserController()
    await controller.connect()
    
    # 1. Fetch rooms and thermal metrics
    #room = await controller.get_room("Lounge")
    #print("Room Status:", room)
    
    # 2. Check device battery levels
    #batteries = await controller.get_device_battery()
    #print("Device Batteries:", batteries)
    
    # # 3. Example schedule compilation test
    # friday_schedule = {
    #     "07:00": 19.5,
    #     "09:30": 12.0,  # Setback
    #     "17:00": 21.0,  # Pre-heat for evening event
    #     "22:00": "Off"  # Shutdown
    # }
    # await controller.set_room_schedule("Front Room", "Friday", friday_schedule)

if __name__ == "__main__":
    asyncio.run(main())

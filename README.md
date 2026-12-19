# Church Heating Automation & Telemetry

Automated heating control, boiler verification, Telegram bot interface, and Google Sheets telemetry for a Drayton Wiser heating system running on a Raspberry Pi.

## Project Structure

```text
heating/                  # Project root
├── main.py               # Entry point (AutomationController & background workers)
├── heating/              # Application package
│   ├── __init__.py
│   ├── boilertemp.py     # DS18B20 1-Wire boiler pipe temperature reader
│   ├── bot.py            # CommsBot (Telegram bot wrapper)
│   ├── config.py         # .env and settings.json / test_settings.json loader
│   ├── date_and_time.py  # Europe/London timezone and date/time helpers
│   ├── gsheets_client.py # Google Sheets schedule/preheat downloader
│   ├── logging.py        # Google Sheets telemetry logger & HeatCallTracker
│   ├── schedule.py       # Preheat estimation & day schedule builder
│   ├── weather.py        # Open-Meteo weather lookup
│   └── wiser.py          # WiserController (Drayton Wiser Hub API wrapper)
├── .config/              # Local configuration & secrets (gitignored)
│   ├── .env              # Secrets (WISER_IP, WISER_SECRET, TELEGRAM_API_KEY, etc.)
│   ├── settings.json     # Production settings
│   ├── test_settings.json# Test mode settings
│   ├── bot.json          # Telegram bot username, chat_id, and command definitions
│   └── google.json       # Google service account credentials
├── tests/                # Standalone hardware/API test scripts
├── notes/                # Architecture & Raspberry Pi setup notes
└── pyproject.toml        # Project dependencies (managed with uv)
```

---

Software for the pi lives at https://github.com/mikesmithcode/ChurchHeating
git clone https://github.com/mikesmithcode/ChurchHeating.git into the root of the rpi

The config files in the .config folder are backed up in the google drive SCART/RegularScart/Fabric/heating_control.
These will need manually copying. 

## Configuration

All configuration lives in `.config/`:

### 1. `.config/.env` (Secrets)
Rename `example_env` (if present) to `.config/.env` and populate:
- `WISER_IP` / `WISER_SECRET`: Production Wiser Hub IP and encryption secret.
  - To get `WISER_SECRET`, put the Wiser Hub in setup mode, connect to its Wi-Fi, and run from powershell:

    ```powershell
    Invoke-RestMethod -Method Get -UseBasicParsing -Uri http://192.168.8.1/secret/
    ```
- `TEST_WISER_IP` / `TEST_WISER_SECRET`: Wiser Hub IP and secret used when running with `--test`.
- `TELEGRAM_API_KEY`: Bot token from `@BotFather` in Telegram.

### 2. `.config/settings.json` (and `.config/test_settings.json`)
Non-secret settings:
- `DEFAULT_ROOM_NAME`: Target room name on the Wiser Hub (e.g. `"MainChurch"`).
- `DEFAULT_TEMP`: Default target temperature in °C (e.g. `17.0`).
- `DEFAULT_BOOST_TIME`: Default boost duration in minutes (e.g. `120`).
- `test_days` / `test_time`: Days (e.g. `["mon", "wed", "sat"]`) and 24-hour time (`"13:00"`) for scheduled boiler checks.
- `LOG_PERIOD`: Interval in minutes between Google Sheets telemetry rows.
- `HEATING_LOG` / `HEATING_LOG_TAB`: Google Sheet ID and tab name for telemetry logging.
- `GOOGLE_CREDENTIALS_PATH`: Path to service account JSON (relative to `.config/`, e.g. `"google.json"`).

### 3. `.config/bot.json`
Defines `bot_username`, `chat_id`, and `standard_commands` for Telegram.

---

## Running the Application

### Normal Mode
```bash
uv run python -u main.py
```
(`-u` disables stdout buffering so logs appear immediately in terminals and `systemd`.)

### Test Mode (`--test`)
Test mode uses `TEST_WISER_IP` / `TEST_WISER_SECRET` from `.config/.env` and `.config/test_settings.json` instead of `.config/settings.json`:
```bash
uv run python -u main.py --test
```

### Managing the Raspberry Pi Service
If the app runs at boot as a `systemd` service, stop it before running `--test` manually:
```bash
# Find the service name
systemctl list-units --type=service --state=running | grep -iE "heat|church|python|uv"

# Stop the service, run test mode, then restart
sudo systemctl stop <service-name>
uv run python -u main.py --test
sudo systemctl start <service-name>
```

---

## Telegram Commands

- `/temp` — Reports current room temperature, setpoint, `calling_for_heat` status, and outside temperature.
- `/schedule` — Summarises the next 7 days of heating from the Wiser Hub (starting from today, omitting `Off` periods).
- `/battery` — Lists battery percentages for all Wiser devices.
- `/boost [temp] [duration_minutes]` — Boosts the default room (e.g. `/boost`, `/boost 18 60`).
- `/cancel [room_name]` — Cancels any active boost and returns the room to `Auto` schedule.
- `/test` — Boosts the default room, polls the DS18B20 boiler pipe sensor to verify heat rise, reports Pass/Fail to Telegram, and reverts to `Auto`.

---

## Background Workers

`AutomationController.run()` runs five concurrent async tasks:
1. **Telegram Message Handler** (`handle_telegram_messages`): Processes incoming commands.
2. **Heat-Call Monitor** (`monitor_calling_for_heat`): Polls Wiser and automatically triggers `trigger_boiler_check()` when `calling_for_heat` transitions `False -> True`.
3. **Daily Battery Check** (`monitor_battery_levels`): Runs daily at 12:00 PM local time and alerts Telegram if any device is below 10%.
4. **Scheduled Boiler Tests** (`monitor_scheduled_tests`): Runs `trigger_boiler_check()` on configured `test_days` at `test_time`.
5. **Telemetry Logger** (`monitor_heating_log`): Logs room, weather, boiler pipe temp, heat-call fraction, and `test` status (`Success` / `Fail` / `None`) to Google Sheets every `LOG_PERIOD` minutes.

---

## Standalone Hardware & API Tests

Run individual checks from `tests/`:
```bash
cd tests
uv run test_thermometer.py   # Reads DS18B20 boiler pipe temperature
uv run test_wiser_room.py    # Connects to Wiser Hub and prints get_room()
```

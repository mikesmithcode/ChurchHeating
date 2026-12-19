# How It Works

## Startup & Configuration
- Configuration is loaded by `heating/config.py` from `.config/.env` (secrets) and `.config/settings.json` (or `.config/test_settings.json` when launched with `--test`).
- `AutomationController.initialize()` connects to the Wiser Hub (`WiserController`), attempts to initialize the DS18B20 sensor (`BoilerTemp`), and starts the Telegram bot (`CommsBot`).
- If Wiser or the DS18B20 fails at startup, the app still starts Telegram and sends a `🔧 Technical Issue:` alert via `_report_failure()`. Wiser reconnects automatically in the background, and `_read_boiler_temp()` lazily retries `BoilerTemp()` if the sensor wasn't ready at boot.

## Telegram Command Routing
- `CommsBot._handle_incoming()` handles `/help` directly and queues other addressed commands for `AutomationController.handle_telegram_messages()`.
- `main.py` routes `/temp`, `/schedule`, `/battery`, `/boost`, `/cancel`, and `/test`.

## Background Workers
1. **Heat-Call Monitor (`monitor_calling_for_heat`)**: Polls `get_room()` and triggers `trigger_boiler_check()` when `calling_for_heat` transitions from `False` to `True`.
2. **Boiler Check (`trigger_boiler_check`)**: Polls `get_room()` and `_read_boiler_temp()` up to `TRIGGER_MAX_ATTEMPTS` times at `TRIGGER_DELAY_SECONDS` intervals. If `(boiler_temp - room_temp) > TRIGGER_THRESHOLD`, it reports success to Telegram and logs a row with `test="Success"`; otherwise it reports failure and logs `test="Fail"`.
3. **Daily Battery Check (`monitor_battery_levels`)**: Runs at 12:00 PM `Europe/London` time and alerts Telegram if any device battery is below 10%.
4. **Scheduled Tests (`monitor_scheduled_tests`)**: Runs `trigger_boiler_check()` on `test_days` at `test_time` from settings.
5. **Telemetry Logger (`monitor_heating_log`)**: Every `LOG_PERIOD` minutes, reads `get_room()` and `_read_boiler_temp()`, then calls `append_heating_log()` (`heating/logging.py`) to append columns `A:J` to Google Sheets:
   - `Date and Time`, `Current Temp`, `Setpoint Temp`, `Calling Heat`, `Outside Temp`, `Boiler Pipe Temp`, `Heat Call Fraction`, `Rainfall (mm)`, `Wind Speed (km/h)`, `test` (`None` for regular rows).

## Weather & Error Deduplication
- `WiserController.get_room()` fetches current outside temperature, rainfall, and wind speed via `heating/weather.py` (Open-Meteo). If weather lookup fails, those fields are `None` while room readings still work.
- `_report_failure(service, message, error)` deduplicates Telegram alerts per service until `_clear_failure(service)` is called after a successful request.

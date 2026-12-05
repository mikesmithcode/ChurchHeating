# How it works

At startup, main.py loads the Wiser hub before starting the Telegram bot. Creating the controller also creates the thermometer, which checks for a DS18B20 sensor; if it is missing, startup fails. Configuration is read from .config/.env and settings.json via config.py.

The bot receives Telegram updates in _handle_incoming. It handles /help itself; other addressed commands are queued for the command loop in main.py. That loop routes /temp, /battery, /boost, /cancel, and /test.

The background workers run alongside the command handler: heat-demand polling, daily battery checks, scheduled boiler checks, and heating-log uploads. For a log entry, the app reads room data and the thermometer, then calls append_heating_log to append the row to Google Sheets.

Room data also depends on an Open-Meteo request: WiserController.get_room fetches a forecast using the configured LOCATION and uses its first hourly temperature as the outside temperature (weather.py). A weather failure therefore also makes the room-data request fail.

Failures are logged and sent to Telegram by _report_failure. Notifications are deduplicated per service until a successful request clears that service’s failure state.

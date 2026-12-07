# How it works

At startup, main.py loads the Wiser hub before starting the Telegram bot. Creating the controller also creates the thermometer, which checks for a DS18B20 sensor; if it is missing, startup fails. Configuration is read from .config/.env and settings.json via config.py.

The bot receives Telegram updates in _handle_incoming. It handles /help itself; other addressed commands are queued for the command loop in main.py. That loop routes /temp, /battery, /boost, /cancel, and /test.

The background workers run alongside the command handler: heat-demand polling, daily battery checks, scheduled boiler checks, and heating-log uploads. For a log entry, the app reads room data and the thermometer, then calls append_heating_log to append the row to Google Sheets. The existing six columns remain unchanged; columns G-I append heat-call fraction (0-1), hourly precipitation (mm), and 10 m wind speed (km/h). Add matching headers to the sheet. Heat-call fraction is estimated from successive five-minute status polls, with each observed state assumed to continue until the next sample.

Room data also depends on an Open-Meteo request: WiserController.get_room fetches the current-hour forecast using the configured LOCATION for outside temperature, precipitation, and 10 m wind speed (weather.py). A weather failure leaves these weather values blank while room readings remain available.

Failures are logged and sent to Telegram by _report_failure. Notifications are deduplicated per service until a successful request clears that service’s failure state.

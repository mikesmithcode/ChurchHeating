
## .env file

Many of the key parameters and keys are in a file called .env file which you create. example_env should be renamed .env once you've filled in appropriate values.

`WISER_IP` / `WISER_SECRET` is your heating controller's ip address and connection encryption key. If you put controller in setup mode it generates its own wifi. Connect to this, find ip. I then used powershell:

```powershell
Invoke-RestMethod -Method Get -UseBasicParsing -Uri http://192.168.8.1/secret/
```

`TELEGRAM_API_KEY` --> In telegram search for @BotFather and then use it to get your apikey

`DEFAULTS` are set here. Implemented when an optional variable not set.


## Telegram communication

The system communicates with users through Telegram using my comms_bot (https://github.com/mikesmithcode/comms_bot). The commands for the bot are specified in the `bot.json` file. Current commands include:

- /temp - get current room temp, target_temp, outside_temp, and heating status
- /battery - check battery level of all devices
- /boost - boost the heating. Defaults are applied or you can specify a duration in minutes, e.g. /boost 30 or duration + temp, e.g. /boost 30 22.5
- /test - this fires up the heating and then uses a thermometer on the output of the boiler to check it has actually started. It takes a few minutes but will report back either success or failure.

## Wiser communication script

wiser.py contains an api to control / monitor the heating system.


## Boiler monitor

boilertemp.py contains code to monitor a DS18B20 Thermometer which is attached to the heating pipes just after the boiler. The idea is that if the boiler is working then the temperature on this pipe should rise quickly and always be higher than the room temperature in the church. It provides a way to check the boiler is actually running.

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from heating.weather import get_hourly_temps_next_week
import asyncio

async def main() -> None:
    forecast = await get_hourly_temps_next_week()
    for ts, temp in forecast[:10]:
        print(f"{ts.isoformat()}  {temp:5.1f} °C")


if __name__ == "__main__":
    asyncio.run(main())

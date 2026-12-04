import asyncio
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from heating.config import get_setting, load_config
from heating.wiser import WiserController


async def main() -> None:
    load_config()
    room_name = get_setting("DEFAULT_ROOM_NAME", "Lounge")
    controller = WiserController()
    await controller.connect()
    room_dict = await controller.get_room(room_name)
    print(room_dict)


if __name__ == "__main__":
    asyncio.run(main())

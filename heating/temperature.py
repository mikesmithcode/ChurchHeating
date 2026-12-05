from pathlib import Path
import time



class BoilerTemp:
    _devices_dir = Path("/sys/bus/w1/devices")

    def __init__(self):
        devices = sorted(self._devices_dir.glob("28-*"))
        if not devices:
            raise FileNotFoundError(
                "No DS18B20 found. Enable 1-Wire on the Raspberry Pi and check the wiring."
            )
        self._sensor_file = devices[0] / "w1_slave"

    def read(self) -> float:
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            lines = self._sensor_file.read_text(encoding="ascii").splitlines()

            if len(lines) >= 2 and lines[0].rstrip().endswith("YES"):
                raw_temp = next(
                    (field[2:] for field in lines[1].split() if field.startswith("t=")),
                    None,
                )
                if raw_temp is None:
                    raise ValueError("DS18B20 response did not contain a temperature.")
                return int(raw_temp) / 1000.0

            time.sleep(0.2)

        raise TimeoutError("DS18B20 did not return a valid reading.")


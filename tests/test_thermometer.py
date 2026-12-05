from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from heating.temperature import BoilerTemp


def main() -> None:
    thermometer = BoilerTemp()
    temp = thermometer.read()
    print(f"Boiler pipe temperature: {temp:.2f}°C")


if __name__ == "__main__":
    main()

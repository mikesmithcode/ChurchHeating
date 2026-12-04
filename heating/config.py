import json
from pathlib import Path
from typing import Any
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = PROJECT_ROOT / ".config"
ENV_PATH = CONFIG_DIR / ".env"
SETTINGS_PATH = CONFIG_DIR / "settings.json"
GOOGLE_CREDENTIALS_DEFAULT = CONFIG_DIR / "google.json"


def load_config() -> None:
    """Load environment variables from .config/.env."""
    load_dotenv(ENV_PATH)


def load_settings() -> dict[str, Any]:
    """Load application settings from .config/settings.json."""
    if not SETTINGS_PATH.exists():
        return {}
    with SETTINGS_PATH.open("r", encoding="utf-8") as f:
        return json.load(f)


def get_setting(key: str, default: Any = None) -> Any:
    """Return a single setting value from .config/settings.json."""
    return load_settings().get(key, default)

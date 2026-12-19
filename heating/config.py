import json
from pathlib import Path
from typing import Any
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = PROJECT_ROOT / ".config"
ENV_PATH = CONFIG_DIR / ".env"
SETTINGS_PATH = CONFIG_DIR / "settings.json"
TEST_SETTINGS_PATH = CONFIG_DIR / "test_settings.json"
GOOGLE_CREDENTIALS_DEFAULT = CONFIG_DIR / "google.json"

_test_mode = False


def set_test_mode(enabled: bool) -> None:
    """Enable or disable test mode (uses test_settings.json and TEST_WISER_* env vars)."""
    global _test_mode
    _test_mode = enabled


def is_test_mode() -> bool:
    """Return True if test mode is enabled."""
    return _test_mode


def load_config() -> None:
    """Load environment variables from .config/.env."""
    load_dotenv(ENV_PATH)


def load_settings() -> dict[str, Any]:
    """Load application settings from .config/settings.json (or test_settings.json in test mode)."""
    path = TEST_SETTINGS_PATH if _test_mode else SETTINGS_PATH
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def get_setting(key: str, default: Any = None) -> Any:
    """Return a single setting value from .config/settings.json."""
    return load_settings().get(key, default)

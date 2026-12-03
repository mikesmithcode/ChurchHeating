from pathlib import Path
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = PROJECT_ROOT / ".config"
ENV_PATH = CONFIG_DIR / ".env"
GOOGLE_CREDENTIALS_DEFAULT = CONFIG_DIR / "google.json"


def load_config() -> None:
    """Load environment variables from .config/.env."""
    load_dotenv(ENV_PATH)

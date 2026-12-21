from pathlib import Path

from dotenv import load_dotenv


ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


def load_settings():
    """Load the private backend file without overriding the process environment."""
    load_dotenv(ENV_FILE, override=False)

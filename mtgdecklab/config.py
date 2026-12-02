"""Settings read from environment variables."""

import os
from pathlib import Path

USER_AGENT = "MTGDeckLab/0.1 (personal card site; github.com/the-ponderdome/mtg-deck-lab)"


def data_dir() -> Path:
    return Path(os.environ.get("MTG_DATA_DIR", "./data")).expanduser()


def db_path() -> Path:
    return data_dir() / "cards.db"


def host() -> str:
    return os.environ.get("MTG_HOST", "127.0.0.1")


def port() -> int:
    return int(os.environ.get("MTG_PORT", "8768"))

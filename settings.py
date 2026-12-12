"""Local-only settings; never load the Movie Night bot's config or token."""

import json
import os
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
SOURCE_ROOT = Path(r"C:\Bot Projects\MovieNight Discord Bot").resolve()


def load_local_env():
    # Adapted from the Movie Night bot, anchored to this project instead of cwd.
    env_path = PROJECT_ROOT / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key.startswith("SYSTEM_TRIGGER_"):
            os.environ.setdefault(key, value.strip().strip('"').strip("'"))


@dataclass(frozen=True)
class Settings:
    token: str
    database_path: Path
    entries_per_page: int
    card_layout: str
    test_guild_id: int | None


def load_settings():
    load_local_env()
    config_path = PROJECT_ROOT / "config.json"
    config = json.loads(config_path.read_text(encoding="utf-8-sig")) if config_path.exists() else {}
    if not isinstance(config, dict):
        raise ValueError("config.json must contain a JSON object.")

    def value(env_name, config_name, default):
        return os.getenv(f"SYSTEM_TRIGGER_{env_name}", config.get(config_name, default))

    raw_path = Path(value("DATABASE_PATH", "database_path", "database/system_trigger.db"))
    database_path = (PROJECT_ROOT / raw_path).resolve()
    if database_path == SOURCE_ROOT or SOURCE_ROOT in database_path.parents:
        raise ValueError("The System Trigger database cannot be inside the original Movie Night directory.")
    if database_path.suffix.lower() not in {".db", ".sqlite", ".sqlite3"}:
        raise ValueError("Use a .db, .sqlite, or .sqlite3 file for the System Trigger database.")

    entries_per_page = int(value("ENTRIES_PER_PAGE", "entries_per_page", 40))
    if not 1 <= entries_per_page <= 40:
        raise ValueError("SYSTEM_TRIGGER_ENTRIES_PER_PAGE must be between 1 and 40.")
    card_layout = str(value("CARD_LAYOUT", "card_layout", "rows")).lower()
    if card_layout not in {"rows", "inline", "table"}:
        raise ValueError("SYSTEM_TRIGGER_CARD_LAYOUT must be rows, inline, or table.")
    raw_guild = value("TEST_GUILD_ID", "test_guild_id", "")
    test_guild_id = int(raw_guild) if raw_guild else None
    if test_guild_id is not None and test_guild_id <= 0:
        raise ValueError("SYSTEM_TRIGGER_TEST_GUILD_ID must be a positive server ID.")
    return Settings(
        token=os.getenv("SYSTEM_TRIGGER_BOT_TOKEN", "").strip(),
        database_path=database_path,
        entries_per_page=entries_per_page,
        card_layout=card_layout,
        test_guild_id=test_guild_id,
    )

from __future__ import annotations

import os
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _truthy(value: str | None) -> bool:
    if value is None:
        return False
    return value.strip().lower() in {"1", "true", "yes", "y", "on"}


def is_testnet_enabled() -> bool:
    """Return whether BINANCE_TESTNET is enabled."""
    return _truthy(os.getenv("BINANCE_TESTNET"))


def resolve_profile_name() -> str:
    """Resolve normalized APP_PROFILE name."""
    return os.getenv("APP_PROFILE", "").strip().lower()


def _to_project_abs_path(path_value: str) -> Path:
    path = Path(path_value).expanduser()
    if path.is_absolute():
        return path
    return PROJECT_ROOT / path


def get_database_path() -> str:
    """Resolve SQLite database path for the current runtime environment."""
    db_path = os.getenv("DB_PATH", "").strip()
    if db_path:
        return str(_to_project_abs_path(db_path))

    profile = resolve_profile_name()
    if profile == "live":
        return str(PROJECT_ROOT / "data" / "trading_live.db")

    if profile == "testnet" or is_testnet_enabled():
        return str(PROJECT_ROOT / "data" / "trading_testnet.db")

    return str(PROJECT_ROOT / "data" / "trading_dev.db")


def ensure_database_parent_dir(db_path: str) -> None:
    """Create database parent directory if needed."""
    Path(db_path).expanduser().parent.mkdir(parents=True, exist_ok=True)

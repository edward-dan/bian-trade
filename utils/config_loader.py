from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from dotenv import dotenv_values


_ENV_LOADED = False

_PLACEHOLDER_VALUES = {
    "",
    "your_api_key",
    "your_api_secret",
    "your_key",
    "your_secret",
    "your_testnet_key",
    "your_testnet_secret",
    "your_testnet_api_key",
    "your_testnet_api_secret",
    "your_live_api_key",
    "your_live_api_secret",
    "dummy_key",
    "dummy_secret",
    "changeme",
    "replace_me",
}


def _project_root() -> Path:
    return Path(__file__).resolve().parents[1]


def load_project_env(
    *,
    example_path: str | Path | None = None,
    env_path: str | Path | None = None,
    force_reload: bool = False,
) -> None:
    """
    Load project env with precedence:
    .env.example < .env < OS environment variables.
    """
    global _ENV_LOADED
    if _ENV_LOADED and not force_reload:
        return

    root = _project_root()
    example_file = Path(example_path) if example_path else root / ".env.example"
    env_file = Path(env_path) if env_path else root / ".env"

    # Keep current process env as highest priority.
    protected = set(os.environ.keys())

    example_values = dotenv_values(example_file) if example_file.exists() else {}
    for key, value in example_values.items():
        if value is None:
            continue
        if key in protected:
            continue
        os.environ[key] = str(value)

    env_values = dotenv_values(env_file) if env_file.exists() else {}
    for key, value in env_values.items():
        if value is None:
            continue
        if key in protected:
            continue
        # .env overrides .env.example values loaded above.
        os.environ[key] = str(value)

    _ENV_LOADED = True


def get_env(key: str, default: Any = None) -> str | Any:
    load_project_env()
    return os.getenv(key, default)


def get_bool_env(key: str, default: bool = False) -> bool:
    load_project_env()
    value = os.getenv(key)
    if value is None:
        return default
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}


def get_int_env(key: str, default: int = 0) -> int:
    load_project_env()
    value = os.getenv(key)
    if value is None:
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def get_float_env(key: str, default: float = 0.0) -> float:
    load_project_env()
    value = os.getenv(key)
    if value is None:
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def is_placeholder_value(value: str | None) -> bool:
    if value is None:
        return True
    normalized = str(value).strip()
    if not normalized:
        return True

    lowered = normalized.lower()
    if lowered in _PLACEHOLDER_VALUES:
        return True

    if lowered.startswith("your_"):
        return True
    if lowered.startswith("dummy_"):
        return True
    if "changeme" in lowered or "replace_me" in lowered:
        return True

    return False

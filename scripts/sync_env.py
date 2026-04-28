from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any


ENV_KEY_RE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)\s*$")

SENSITIVE_KEYS = {
    "BINANCE_TESTNET_API_KEY",
    "BINANCE_TESTNET_API_SECRET",
    "BINANCE_LIVE_API_KEY",
    "BINANCE_LIVE_API_SECRET",
    "BINANCE_API_KEY",
    "BINANCE_API_SECRET",
    "TG_BOT_TOKEN",
    "TG_CHAT_ID",
}

PLACEHOLDER_VALUES = {
    "",
    "your_api_key",
    "your_api_secret",
    "your_testnet_key",
    "your_testnet_secret",
    "your_live_key",
    "your_live_secret",
    "dummy_key",
    "dummy_secret",
    "changeme",
    "replace_me",
}


def parse_key_value(line: str) -> tuple[str, str] | None:
    match = ENV_KEY_RE.match(line)
    if not match:
        return None
    key = match.group(1)
    value = match.group(2)
    return key, value


def normalize_value(value: str | None) -> str:
    if value is None:
        return ""
    normalized = str(value).strip()
    if len(normalized) >= 2 and normalized[0] == normalized[-1] and normalized[0] in {"'", '"'}:
        normalized = normalized[1:-1].strip()
    return normalized


def is_placeholder_value(value: str | None) -> bool:
    normalized = normalize_value(value).lower()
    return normalized in PLACEHOLDER_VALUES


def has_real_text(value: str | None) -> bool:
    return normalize_value(value) != ""


def load_env_map(lines: list[str]) -> tuple[dict[str, str], list[str]]:
    env_map: dict[str, str] = {}
    order: list[str] = []

    for line in lines:
        parsed = parse_key_value(line)
        if not parsed:
            continue
        key, value = parsed
        if key not in order:
            order.append(key)
        env_map[key] = value

    return env_map, order


def sync_env(example_path: Path, env_path: Path) -> dict[str, Any]:
    if not example_path.exists():
        raise FileNotFoundError(f"Missing template file: {example_path}")

    created_env = not env_path.exists()

    example_lines = example_path.read_text(encoding="utf-8").splitlines()
    env_lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []

    existing_map, existing_order = load_env_map(env_lines)

    added_keys: list[str] = []
    preserved_keys: list[str] = []
    copied_sensitive_keys: list[str] = []
    blanked_placeholder_sensitive_keys: list[str] = []

    output_lines: list[str] = []
    template_keys: set[str] = set()

    for line in example_lines:
        parsed = parse_key_value(line)
        if not parsed:
            output_lines.append(line)
            continue

        key, template_value = parsed
        template_keys.add(key)

        existing_value = existing_map.get(key)
        keep_existing = has_real_text(existing_value)

        if keep_existing:
            final_value = existing_value or ""
            preserved_keys.append(key)
        else:
            if key in SENSITIVE_KEYS and is_placeholder_value(template_value):
                final_value = ""
                blanked_placeholder_sensitive_keys.append(key)
            else:
                final_value = template_value
                if key in SENSITIVE_KEYS:
                    copied_sensitive_keys.append(key)

            if key not in existing_map:
                added_keys.append(key)

        output_lines.append(f"{key}={final_value}")

    extra_keys = [key for key in existing_order if key not in template_keys]
    if extra_keys:
        if output_lines and output_lines[-1].strip() != "":
            output_lines.append("")
        output_lines.append("# Existing keys not present in .env.example")
        for key in extra_keys:
            output_lines.append(f"{key}={existing_map.get(key, '')}")

    env_path.write_text("\n".join(output_lines) + "\n", encoding="utf-8")

    summary = {
        "created_env": created_env,
        "added_keys": added_keys,
        "preserved_keys": preserved_keys,
        "copied_sensitive_keys": copied_sensitive_keys,
        "blanked_placeholder_sensitive_keys": blanked_placeholder_sensitive_keys,
    }
    return summary


def main() -> int:
    root = Path.cwd()
    example_path = root / ".env.example"
    env_path = root / ".env"

    summary = sync_env(example_path=example_path, env_path=env_path)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

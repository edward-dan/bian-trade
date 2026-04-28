from __future__ import annotations

import os
import re
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
ENV_FILE = PROJECT_ROOT / ".env"
TARGET_KEY = "GLOBAL_TRADING_ENABLED"


def normalize_flag(value: str | None) -> str | None:
    if value is None:
        return None
    v = value.strip().lower()
    if v in {"true", "false"}:
        return v
    return None


def ensure_env_file(path: Path) -> None:
    if not path.exists():
        path.write_text("", encoding="utf-8")


def update_env_key(path: Path, key: str, value: str) -> tuple[bool, bool]:
    """
    Returns:
      (updated_existing, appended_new)
    """
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines(keepends=True)

    pattern = re.compile(rf"^\s*{re.escape(key)}\s*=")
    updated = False

    for i, line in enumerate(lines):
        if pattern.match(line):
            newline = "\n" if line.endswith("\n") else ""
            lines[i] = f"{key}={value}{newline}"
            updated = True
            break

    if not updated:
        if lines and not lines[-1].endswith("\n"):
            lines[-1] = lines[-1] + "\n"
        lines.append(f"{key}={value}\n")
        path.write_text("".join(lines), encoding="utf-8")
        return False, True

    path.write_text("".join(lines), encoding="utf-8")
    return True, False


def main() -> int:
    target_flag = normalize_flag(os.getenv("TARGET_FLAG"))
    if target_flag is None:
        print("Invalid TARGET_FLAG. Use: true or false", file=sys.stderr)
        return 1

    ensure_env_file(ENV_FILE)
    updated_existing, appended_new = update_env_key(ENV_FILE, TARGET_KEY, target_flag)

    status = "updated" if updated_existing else "appended"
    if appended_new:
        status = "appended"

    print(f"{TARGET_KEY}={target_flag}")
    print(f"status={status}")
    print(f"env_file={ENV_FILE}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

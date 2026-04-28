from __future__ import annotations

import logging
import os
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from db.database import Database
from db.db_path import get_database_path
from utils.config_loader import get_env, load_project_env


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("set_enabled_symbols")


def parse_enable_symbols(raw: str) -> list[str]:
    """Parse comma-separated symbols and normalize to upper-case unique list."""
    parts = [p.strip().upper() for p in raw.split(",") if p.strip()]
    seen: set[str] = set()
    result: list[str] = []
    for symbol in parts:
        if symbol not in seen:
            seen.add(symbol)
            result.append(symbol)
    return result


def build_in_clause_params(symbols: list[str]) -> tuple[str, tuple[Any, ...]]:
    """Build SQL IN placeholders and params tuple."""
    placeholders = ", ".join(["?"] * len(symbols))
    return placeholders, tuple(symbols)


def main() -> int:
    load_project_env(force_reload=True)

    enable_symbols_raw = str(get_env("ENABLE_SYMBOLS", "")).strip()
    if not enable_symbols_raw:
        logger.error("Refused: ENABLE_SYMBOLS is empty. Example: ENABLE_SYMBOLS=SOLUSDT,ETHUSDT")
        return 1

    enable_symbols = parse_enable_symbols(enable_symbols_raw)
    if not enable_symbols:
        logger.error("Refused: ENABLE_SYMBOLS has no valid symbol after parsing.")
        return 1

    db = Database()
    logger.info("Using database: %s", get_database_path())

    total_row = db.query_one("SELECT COUNT(1) AS cnt FROM symbol_config") or {"cnt": 0}
    total_symbols = int(total_row.get("cnt", 0) or 0)
    if total_symbols <= 0:
        logger.error("Refused: symbol_config has no rows.")
        return 1

    logger.info("Setting enabled symbols: %s", enable_symbols)

    db.execute("UPDATE symbol_config SET is_enabled = 0, updated_at = CURRENT_TIMESTAMP")

    placeholders, params = build_in_clause_params(enable_symbols)
    update_sql = (
        f"UPDATE symbol_config "
        f"SET is_enabled = 1, updated_at = CURRENT_TIMESTAMP "
        f"WHERE symbol IN ({placeholders})"
    )
    updated_count = db.execute(update_sql, params)

    rows = db.query_all(
        """
        SELECT symbol, is_enabled
        FROM symbol_config
        ORDER BY symbol ASC
        """
    )

    enabled_symbols = [str(r.get("symbol", "")).upper() for r in rows if int(r.get("is_enabled", 0) or 0) == 1]

    logger.info("Final symbol status:")
    for row in rows:
        logger.info("  symbol=%s is_enabled=%s", row.get("symbol"), row.get("is_enabled"))

    summary = {
        "total_symbols": total_symbols,
        "enabled_symbols": enabled_symbols,
        "enabled_count": len(enabled_symbols),
        "requested_count": len(enable_symbols),
        "updated_count": int(updated_count or 0),
    }
    logger.info("summary | %s", summary)

    missing = sorted(set(enable_symbols) - set(enabled_symbols))
    if missing:
        logger.warning("Some requested symbols were not found in symbol_config: %s", missing)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

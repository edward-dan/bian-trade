from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from exchange.binance_client import BinanceClient, BinanceClientError
from services.position_service import PositionService
from db.db_path import get_database_path
from utils.config_loader import get_bool_env, get_env, load_project_env


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("sync_positions_once")


def _mask_key(value: str | None) -> str:
    if not value:
        return ""
    if len(value) <= 8:
        return "*" * len(value)
    return f"{value[:4]}***{value[-4:]}"


def load_runtime_config() -> dict[str, Any]:
    """Load runtime config from env files and normalize fields."""
    load_project_env(force_reload=True)

    profile = "testnet" if get_bool_env("BINANCE_TESTNET", False) else "live"
    product_type = str(get_env("BINANCE_PRODUCT_TYPE", "")).strip().lower()
    sync_symbol_raw = str(get_env("SYNC_SYMBOL", "")).strip().upper()
    sync_symbol = sync_symbol_raw or None

    return {
        "profile": profile,
        "product_type": product_type,
        "sync_symbol": sync_symbol,
    }


def print_latest_positions(position_service: PositionService, sync_symbol: str | None) -> list[dict[str, Any]]:
    """Print local latest position rows and return them as preview."""
    if sync_symbol:
        rows = position_service.db.query_all(
            """
            SELECT id, symbol, position_side, quantity, avg_price, status, updated_at
            FROM position
            WHERE symbol = ?
            ORDER BY id DESC
            LIMIT 20
            """,
            (sync_symbol,),
        )
    else:
        rows = position_service.db.query_all(
            """
            SELECT id, symbol, position_side, quantity, avg_price, status, updated_at
            FROM position
            ORDER BY id DESC
            LIMIT 20
            """
        )

    if not rows:
        logger.info("latest_local_positions: []")
        return []

    for row in rows:
        logger.info("latest_local_position | %s", row)
    return rows


def main() -> int:
    cfg = load_runtime_config()
    profile = cfg["profile"]
    product_type = cfg["product_type"]
    sync_symbol = cfg["sync_symbol"]

    if product_type != "usdm_futures":
        logger.error("Unsupported product_type=%s. This script only supports usdm_futures.", product_type)
        return 1

    try:
        client = BinanceClient()
        position_service = PositionService(client=client)
    except BinanceClientError as exc:
        logger.error("init_failed: %s", exc)
        return 1
    except Exception as exc:
        logger.exception("init_failed: %s", exc)
        return 1

    logger.info(
        "runtime | profile=%s product_type=%s sync_symbol=%s db_path=%s api_key=%s",
        profile,
        product_type,
        sync_symbol or "ALL",
        get_database_path(),
        _mask_key(getattr(client, "api_key", "")),
    )

    try:
        sync_summary = position_service.sync_positions_from_exchange(symbol=sync_symbol)
    except BinanceClientError as exc:
        logger.error("sync_failed: %s", exc)
        return 1
    except Exception as exc:
        logger.exception("sync_failed: %s", exc)
        return 1

    logger.info("sync_summary | %s", sync_summary)

    local_rows = print_latest_positions(position_service, sync_symbol)

    final_summary = {
        "symbol": sync_symbol or "ALL",
        "synced_count": int(sync_summary.get("upserted", 0)),
        "closed_count": int(sync_summary.get("closed", 0)),
        "updated_count": int(sync_summary.get("upserted", 0)),
        "local_rows_preview": len(local_rows),
    }
    logger.info("final_summary | %s", final_summary)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

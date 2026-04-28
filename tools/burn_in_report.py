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
logger = logging.getLogger("burn_in_report")


def _to_int(value: Any, default: int) -> int:
    try:
        iv = int(value)
        return iv if iv > 0 else default
    except (TypeError, ValueError):
        return default


def _table_has_column(db: Database, table_name: str, column_name: str) -> bool:
    rows = db.query_all(f"PRAGMA table_info({table_name})")
    return any(str(row.get("name", "")).lower() == column_name.lower() for row in rows)


def query_signals(db: Database, symbol: str | None, limit: int) -> list[dict[str, Any]]:
    base_sql = """
    SELECT id, symbol, strategy_code, signal_type, signal_price, signal_time, created_at
    FROM trade_signal
    """
    if symbol:
        sql = base_sql + "WHERE symbol = ? ORDER BY id DESC LIMIT ?"
        return db.query_all(sql, (symbol, limit))
    sql = base_sql + "ORDER BY id DESC LIMIT ?"
    return db.query_all(sql, (limit,))


def query_orders(db: Database, symbol: str | None, limit: int) -> list[dict[str, Any]]:
    base_sql = """
    SELECT id, symbol, side, quantity, executed_qty, avg_fill_price, status, exchange_order_id, created_at, updated_at
    FROM trade_order
    """
    if symbol:
        sql = base_sql + "WHERE symbol = ? ORDER BY id DESC LIMIT ?"
        return db.query_all(sql, (symbol, limit))
    sql = base_sql + "ORDER BY id DESC LIMIT ?"
    return db.query_all(sql, (limit,))


def query_fills(db: Database, symbol: str | None, limit: int) -> list[dict[str, Any]]:
    has_symbol = _table_has_column(db, "trade_fill", "symbol")

    if has_symbol:
        base_sql = """
        SELECT id, order_id, symbol, side, fill_price, fill_qty, fee_asset, fee_amount, fill_time
        FROM trade_fill
        """
        if symbol:
            sql = base_sql + "WHERE symbol = ? ORDER BY id DESC LIMIT ?"
            return db.query_all(sql, (symbol, limit))
        sql = base_sql + "ORDER BY id DESC LIMIT ?"
        return db.query_all(sql, (limit,))

    base_sql = """
    SELECT id, order_id, fill_price, fill_qty, fill_time
    FROM trade_fill
    """
    if symbol:
        sql = (
            "SELECT f.id, f.order_id, o.symbol, o.side, f.fill_price, f.fill_qty, f.fill_time "
            "FROM trade_fill f "
            "LEFT JOIN trade_order o ON o.id = f.order_id "
            "WHERE o.symbol = ? "
            "ORDER BY f.id DESC LIMIT ?"
        )
        return db.query_all(sql, (symbol, limit))
    sql = (
        "SELECT f.id, f.order_id, o.symbol, o.side, f.fill_price, f.fill_qty, f.fill_time "
        "FROM trade_fill f "
        "LEFT JOIN trade_order o ON o.id = f.order_id "
        "ORDER BY f.id DESC LIMIT ?"
    )
    return db.query_all(sql, (limit,))


def query_positions(db: Database, symbol: str | None, limit: int) -> list[dict[str, Any]]:
    base_sql = """
    SELECT id, symbol, position_side, quantity, avg_price, status, updated_at
    FROM position
    """
    if symbol:
        sql = base_sql + "WHERE symbol = ? ORDER BY id DESC LIMIT ?"
        return db.query_all(sql, (symbol, limit))
    sql = base_sql + "ORDER BY id DESC LIMIT ?"
    return db.query_all(sql, (limit,))


def print_section(title: str, rows: list[dict[str, Any]]) -> None:
    logger.info("%s (count=%d)", title, len(rows))
    if not rows:
        logger.info("  []")
        return
    for row in rows:
        logger.info("  %s", row)


def main() -> int:
    load_project_env(force_reload=True)

    symbol_raw = str(get_env("REPORT_SYMBOL", "")).strip().upper()
    symbol = symbol_raw or None
    limit = _to_int(get_env("REPORT_LIMIT", "20"), 20)

    logger.info(
        "burn_in_report start | symbol=%s limit=%d db_path=%s",
        symbol or "ALL",
        limit,
        get_database_path(),
    )

    db = Database()

    signals = query_signals(db=db, symbol=symbol, limit=limit)
    orders = query_orders(db=db, symbol=symbol, limit=limit)
    fills = query_fills(db=db, symbol=symbol, limit=limit)
    positions = query_positions(db=db, symbol=symbol, limit=limit)

    print_section("Recent Signals", signals)
    print_section("Recent Orders", orders)
    print_section("Recent Fills", fills)
    print_section("Recent Positions", positions)

    summary = {
        "signals_count": len(signals),
        "orders_count": len(orders),
        "fills_count": len(fills),
        "positions_count": len(positions),
    }
    logger.info("summary | %s", summary)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

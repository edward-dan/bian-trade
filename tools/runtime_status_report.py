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
logger = logging.getLogger("runtime_status_report")


def _to_int(value: Any, default: int = 20) -> int:
    try:
        parsed = int(value)
        return parsed if parsed > 0 else default
    except (TypeError, ValueError):
        return default


def _table_columns(db: Database, table_name: str) -> set[str]:
    rows = db.query_all(f"PRAGMA table_info({table_name})")
    return {str(row.get("name")) for row in rows if row.get("name")}


def query_recent_orders(db: Database, limit: int, symbol: str | None) -> list[dict[str, Any]]:
    sql = """
    SELECT id, symbol, side, quantity, executed_qty, avg_fill_price, status, exchange_order_id, created_at, updated_at
    FROM trade_order
    """
    if symbol:
        sql += "WHERE symbol = ? ORDER BY id DESC LIMIT ?"
        return db.query_all(sql, (symbol, limit))
    sql += "ORDER BY id DESC LIMIT ?"
    return db.query_all(sql, (limit,))


def query_recent_fills(db: Database, limit: int, symbol: str | None) -> list[dict[str, Any]]:
    cols = _table_columns(db, "trade_fill")

    if "symbol" in cols:
        sql = """
        SELECT id, order_id, symbol, side, fill_price, fill_qty, fee_asset, fee_amount, fill_time
        FROM trade_fill
        """
        if symbol:
            sql += "WHERE symbol = ? ORDER BY id DESC LIMIT ?"
            return db.query_all(sql, (symbol, limit))
        sql += "ORDER BY id DESC LIMIT ?"
        return db.query_all(sql, (limit,))

    sql = """
    SELECT f.id, f.order_id, o.symbol, o.side, f.fill_price, f.fill_qty, f.fill_time
    FROM trade_fill f
    LEFT JOIN trade_order o ON o.id = f.order_id
    """
    if symbol:
        sql += "WHERE o.symbol = ? ORDER BY f.id DESC LIMIT ?"
        return db.query_all(sql, (symbol, limit))
    sql += "ORDER BY f.id DESC LIMIT ?"
    return db.query_all(sql, (limit,))


def query_open_positions(db: Database, symbol: str | None, limit: int) -> list[dict[str, Any]]:
    sql = """
    SELECT id, symbol, position_side, quantity, avg_price, status, updated_at
    FROM position
    WHERE status = 'OPEN'
    """
    if symbol:
        sql += "AND symbol = ? ORDER BY updated_at DESC, id DESC LIMIT ?"
        return db.query_all(sql, (symbol, limit))
    sql += "ORDER BY updated_at DESC, id DESC LIMIT ?"
    return db.query_all(sql, (limit,))


def query_recent_errors(db: Database, limit: int, symbol: str | None) -> list[dict[str, Any]]:
    sql = """
    SELECT id, level, module, message, detail_json, created_at
    FROM runtime_log
    WHERE UPPER(level) IN ('ERROR', 'CRITICAL', 'FATAL')
    """
    if symbol:
        like_symbol = f"%{symbol}%"
        sql += (
            "AND (message LIKE ? OR detail_json LIKE ?) "
            "ORDER BY id DESC LIMIT ?"
        )
        return db.query_all(sql, (like_symbol, like_symbol, limit))

    sql += "ORDER BY id DESC LIMIT ?"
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

    report_symbol = str(get_env("REPORT_SYMBOL", "")).strip().upper() or None
    report_limit = _to_int(get_env("REPORT_LIMIT", "20"), 20)

    logger.info(
        "runtime_status_report start | symbol=%s limit=%d db_path=%s",
        report_symbol or "ALL",
        report_limit,
        get_database_path(),
    )

    db = Database()

    recent_orders = query_recent_orders(db=db, limit=report_limit, symbol=report_symbol)
    recent_fills = query_recent_fills(db=db, limit=report_limit, symbol=report_symbol)
    open_positions = query_open_positions(db=db, symbol=report_symbol, limit=report_limit)
    recent_errors = query_recent_errors(db=db, limit=report_limit, symbol=report_symbol)

    print_section("Recent Orders", recent_orders)
    print_section("Recent Fills", recent_fills)
    print_section("Open Positions", open_positions)
    print_section("Recent Errors", recent_errors)

    summary = {
        "open_positions_count": len(open_positions),
        "recent_orders_count": len(recent_orders),
        "recent_fills_count": len(recent_fills),
        "recent_errors_count": len(recent_errors),
    }
    logger.info("summary | %s", summary)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

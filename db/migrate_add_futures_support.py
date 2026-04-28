import sqlite3
import sys
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from db.db_path import ensure_database_parent_dir, get_database_path


SYMBOL_CONFIG_COLUMNS = [
    ("market_type", "TEXT NOT NULL DEFAULT 'spot'"),
    ("contract_type", "TEXT"),
    ("margin_asset", "TEXT"),
    ("default_leverage", "INTEGER"),
    ("default_margin_type", "TEXT"),
    ("default_position_mode", "TEXT"),
]

TRADE_ORDER_COLUMNS = [
    ("market_type", "TEXT NOT NULL DEFAULT 'spot'"),
    ("position_side", "TEXT"),
    ("reduce_only", "INTEGER NOT NULL DEFAULT 0"),
    ("close_position", "INTEGER NOT NULL DEFAULT 0"),
    ("stop_price", "REAL"),
    ("working_type", "TEXT"),
    ("activation_price", "REAL"),
    ("callback_rate", "REAL"),
]

TRADE_FILL_COLUMNS = [
    ("position_side", "TEXT"),
    ("realized_pnl", "REAL NOT NULL DEFAULT 0"),
]

POSITION_COLUMNS = [
    ("market_type", "TEXT NOT NULL DEFAULT 'spot'"),
    ("leverage", "INTEGER"),
    ("margin_type", "TEXT"),
    ("entry_price", "REAL"),
    ("break_even_price", "REAL"),
    ("liquidation_price", "REAL"),
    ("margin_asset", "TEXT"),
]

INDEX_SQL_LIST = [
    "CREATE INDEX IF NOT EXISTS idx_symbol_config_market_type ON symbol_config (market_type)",
    "CREATE INDEX IF NOT EXISTS idx_symbol_config_market_enabled ON symbol_config (market_type, is_enabled)",
    "CREATE INDEX IF NOT EXISTS idx_trade_order_market_status_created ON trade_order (market_type, status, created_at)",
    "CREATE INDEX IF NOT EXISTS idx_trade_order_symbol_market_status ON trade_order (symbol, market_type, status)",
    "CREATE INDEX IF NOT EXISTS idx_trade_order_position_side_created ON trade_order (position_side, created_at)",
    "CREATE INDEX IF NOT EXISTS idx_trade_fill_position_side_time ON trade_fill (position_side, fill_time)",
    "CREATE INDEX IF NOT EXISTS idx_position_market_symbol_status ON position (market_type, symbol, status)",
    "CREATE INDEX IF NOT EXISTS idx_position_symbol_market_side ON position (symbol, market_type, position_side)",
]


def column_exists(conn: sqlite3.Connection, table_name: str, column_name: str) -> bool:
    rows = conn.execute(f"PRAGMA table_info({table_name})").fetchall()
    return any(row[1] == column_name for row in rows)


def add_column_if_missing(
    conn: sqlite3.Connection,
    table_name: str,
    column_name: str,
    column_def: str,
) -> None:
    if column_exists(conn, table_name, column_name):
        print(f"[SKIP] {table_name}.{column_name} already exists")
        return

    sql = f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_def}"
    conn.execute(sql)
    print(f"[ADD ] {table_name}.{column_name}")


def migrate_columns(conn: sqlite3.Connection) -> None:
    for name, col_def in SYMBOL_CONFIG_COLUMNS:
        add_column_if_missing(conn, "symbol_config", name, col_def)

    for name, col_def in TRADE_ORDER_COLUMNS:
        add_column_if_missing(conn, "trade_order", name, col_def)

    for name, col_def in TRADE_FILL_COLUMNS:
        add_column_if_missing(conn, "trade_fill", name, col_def)

    for name, col_def in POSITION_COLUMNS:
        add_column_if_missing(conn, "position", name, col_def)


def migrate_indexes(conn: sqlite3.Connection) -> None:
    for sql in INDEX_SQL_LIST:
        conn.execute(sql)
    print(f"[DONE] ensured {len(INDEX_SQL_LIST)} indexes")


def migrate() -> None:
    db_path = get_database_path()
    ensure_database_parent_dir(db_path)

    with sqlite3.connect(db_path) as conn:
        conn.execute("PRAGMA foreign_keys = ON;")
        try:
            migrate_columns(conn)
            migrate_indexes(conn)
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    print(f"Migration completed successfully: {db_path}")


def main() -> None:
    try:
        migrate()
    except Exception as exc:
        print(f"Migration failed: {exc}")
        raise SystemExit(1)


if __name__ == "__main__":
    main()

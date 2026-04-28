from __future__ import annotations

from datetime import datetime
from typing import Any

from db.database import Database


def _now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def ensure_core_schema(db: Database) -> None:
    """Ensure minimal core tables exist for strategy import and runtime."""
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS symbol_config (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL UNIQUE,
            market_type TEXT NOT NULL DEFAULT 'usdm_futures',
            market TEXT NOT NULL DEFAULT 'futures_um',
            contract_type TEXT NOT NULL DEFAULT 'PERPETUAL',
            margin_asset TEXT NOT NULL DEFAULT 'USDT',
            default_leverage INTEGER NOT NULL DEFAULT 3,
            default_margin_type TEXT NOT NULL DEFAULT 'ISOLATED',
            default_position_mode TEXT NOT NULL DEFAULT 'one_way',
            interval TEXT NOT NULL DEFAULT '15m',
            enabled INTEGER NOT NULL DEFAULT 1,
            is_enabled INTEGER NOT NULL DEFAULT 1,
            status TEXT NOT NULL DEFAULT 'enabled',
            strategy_code TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    symbol_cols = {row["name"] for row in db.query_all("PRAGMA table_info(symbol_config)")}
    symbol_additions = {
        "market_type": "TEXT NOT NULL DEFAULT 'usdm_futures'",
        "market": "TEXT NOT NULL DEFAULT 'futures_um'",
        "contract_type": "TEXT NOT NULL DEFAULT 'PERPETUAL'",
        "margin_asset": "TEXT NOT NULL DEFAULT 'USDT'",
        "default_leverage": "INTEGER NOT NULL DEFAULT 3",
        "default_margin_type": "TEXT NOT NULL DEFAULT 'ISOLATED'",
        "default_position_mode": "TEXT NOT NULL DEFAULT 'one_way'",
        "interval": "TEXT NOT NULL DEFAULT '15m'",
        "enabled": "INTEGER NOT NULL DEFAULT 1",
        "is_enabled": "INTEGER NOT NULL DEFAULT 1",
        "status": "TEXT NOT NULL DEFAULT 'enabled'",
        "strategy_code": "TEXT NOT NULL DEFAULT ''",
        "created_at": "TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP",
        "updated_at": "TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP",
    }
    for col, ddl in symbol_additions.items():
        if col not in symbol_cols:
            db.execute(f"ALTER TABLE symbol_config ADD COLUMN {col} {ddl}")
    db.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_symbol_config_symbol ON symbol_config(symbol)")

    db.execute(
        """
        CREATE TABLE IF NOT EXISTS strategy_config (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            strategy_code TEXT NOT NULL,
            strategy_name TEXT NOT NULL DEFAULT '',
            params_json TEXT NOT NULL DEFAULT '{}',
            strategy_version TEXT NOT NULL DEFAULT 'v1',
            symbol TEXT NOT NULL DEFAULT '',
            interval TEXT NOT NULL DEFAULT '15m',
            short_window INTEGER NOT NULL DEFAULT 10,
            long_window INTEGER NOT NULL DEFAULT 30,
            rsi_period INTEGER NOT NULL DEFAULT 14,
            buy_threshold REAL NOT NULL DEFAULT 35,
            sell_threshold REAL NOT NULL DEFAULT 70,
            take_profit_pct REAL NOT NULL DEFAULT 0,
            stop_loss_pct REAL NOT NULL DEFAULT 0,
            same_bar_policy TEXT NOT NULL DEFAULT 'conservative',
            cooldown_scope TEXT NOT NULL DEFAULT 'symbol',
            cooldown_bars_after_loss INTEGER NOT NULL DEFAULT 0,
            cooldown_bars_after_stop_loss INTEGER NOT NULL DEFAULT 12,
            max_consecutive_stop_losses INTEGER NOT NULL DEFAULT 3,
            cooldown_bars_after_consecutive_stop_losses INTEGER NOT NULL DEFAULT 24,
            atr_period INTEGER NOT NULL DEFAULT 14,
            tuning_enabled INTEGER NOT NULL DEFAULT 0,
            source TEXT NOT NULL DEFAULT 'manual',
            status TEXT NOT NULL DEFAULT 'candidate',
            param_hash TEXT NOT NULL DEFAULT '',
            evaluation_json TEXT NOT NULL DEFAULT '{}',
            backtest_report_id INTEGER,
            is_enabled INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    _migrate_strategy_config_if_legacy_unique(db)
    strategy_cols = {row["name"] for row in db.query_all("PRAGMA table_info(strategy_config)")}
    strategy_additions = {
        "strategy_name": "TEXT NOT NULL DEFAULT ''",
        "params_json": "TEXT NOT NULL DEFAULT '{}'",
        "strategy_version": "TEXT NOT NULL DEFAULT 'v1'",
        "symbol": "TEXT NOT NULL DEFAULT ''",
        "interval": "TEXT NOT NULL DEFAULT '15m'",
        "short_window": "INTEGER NOT NULL DEFAULT 10",
        "long_window": "INTEGER NOT NULL DEFAULT 30",
        "rsi_period": "INTEGER NOT NULL DEFAULT 14",
        "buy_threshold": "REAL NOT NULL DEFAULT 35",
        "sell_threshold": "REAL NOT NULL DEFAULT 70",
        "take_profit_pct": "REAL NOT NULL DEFAULT 0",
        "stop_loss_pct": "REAL NOT NULL DEFAULT 0",
        "same_bar_policy": "TEXT NOT NULL DEFAULT 'conservative'",
        "cooldown_scope": "TEXT NOT NULL DEFAULT 'symbol'",
        "cooldown_bars_after_loss": "INTEGER NOT NULL DEFAULT 0",
        "cooldown_bars_after_stop_loss": "INTEGER NOT NULL DEFAULT 12",
        "max_consecutive_stop_losses": "INTEGER NOT NULL DEFAULT 3",
        "cooldown_bars_after_consecutive_stop_losses": "INTEGER NOT NULL DEFAULT 24",
        "atr_period": "INTEGER NOT NULL DEFAULT 14",
        "tuning_enabled": "INTEGER NOT NULL DEFAULT 0",
        "source": "TEXT NOT NULL DEFAULT 'manual'",
        "status": "TEXT NOT NULL DEFAULT 'candidate'",
        "param_hash": "TEXT NOT NULL DEFAULT ''",
        "evaluation_json": "TEXT NOT NULL DEFAULT '{}'",
        "backtest_report_id": "INTEGER",
        "is_enabled": "INTEGER NOT NULL DEFAULT 1",
        "created_at": "TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP",
        "updated_at": "TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP",
    }
    for col, ddl in strategy_additions.items():
        if col not in strategy_cols:
            db.execute(f"ALTER TABLE strategy_config ADD COLUMN {col} {ddl}")
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS strategy_evaluation (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            strategy_code TEXT NOT NULL DEFAULT '',
            strategy_version TEXT NOT NULL DEFAULT 'v1',
            symbol TEXT NOT NULL DEFAULT '',
            interval TEXT NOT NULL DEFAULT '15m',
            param_hash TEXT NOT NULL DEFAULT '',
            evaluation_type TEXT NOT NULL DEFAULT 'walk_forward',
            source_report TEXT NOT NULL DEFAULT '',
            window_ids TEXT NOT NULL DEFAULT '[]',
            avg_test_return_pct REAL NOT NULL DEFAULT 0,
            avg_test_profit_factor REAL NOT NULL DEFAULT 0,
            avg_test_max_drawdown_pct REAL NOT NULL DEFAULT 0,
            negative_test_window_ratio REAL NOT NULL DEFAULT 0,
            overfit_warning INTEGER NOT NULL DEFAULT 0,
            sample_sufficient INTEGER NOT NULL DEFAULT 0,
            report_path TEXT NOT NULL DEFAULT '',
            total_bars INTEGER NOT NULL DEFAULT 0,
            total_trades INTEGER NOT NULL DEFAULT 0,
            win_rate REAL NOT NULL DEFAULT 0,
            total_return_pct REAL NOT NULL DEFAULT 0,
            net_pnl REAL NOT NULL DEFAULT 0,
            max_drawdown_pct REAL NOT NULL DEFAULT 0,
            sharpe_ratio REAL NOT NULL DEFAULT 0,
            profit_factor REAL NOT NULL DEFAULT 0,
            expectancy REAL NOT NULL DEFAULT 0,
            max_consecutive_losses INTEGER NOT NULL DEFAULT 0,
            fee_rate REAL NOT NULL DEFAULT 0,
            slippage_bps REAL NOT NULL DEFAULT 0,
            create_time TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    eval_cols = {row["name"] for row in db.query_all("PRAGMA table_info(strategy_evaluation)")}
    eval_additions = {
        "source_report": "TEXT NOT NULL DEFAULT ''",
        "window_ids": "TEXT NOT NULL DEFAULT '[]'",
        "avg_test_return_pct": "REAL NOT NULL DEFAULT 0",
        "avg_test_profit_factor": "REAL NOT NULL DEFAULT 0",
        "avg_test_max_drawdown_pct": "REAL NOT NULL DEFAULT 0",
        "negative_test_window_ratio": "REAL NOT NULL DEFAULT 0",
        "created_at": "TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP",
    }
    for col, ddl in eval_additions.items():
        if col not in eval_cols:
            db.execute(f"ALTER TABLE strategy_evaluation ADD COLUMN {col} {ddl}")

    db.execute(
        """
        CREATE TABLE IF NOT EXISTS trade_signal (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            strategy_code TEXT NOT NULL,
            signal_type TEXT NOT NULL DEFAULT 'HOLD',
            signal_price REAL,
            signal_time TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            extra_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS local_order (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            client_order_id TEXT NOT NULL DEFAULT '',
            exchange_order_id TEXT NOT NULL DEFAULT '',
            symbol TEXT NOT NULL,
            side TEXT NOT NULL DEFAULT '',
            order_type TEXT NOT NULL DEFAULT 'MARKET',
            quantity REAL NOT NULL DEFAULT 0,
            price REAL NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'NEW',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS position (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            position_side TEXT NOT NULL DEFAULT 'BOTH',
            quantity REAL NOT NULL DEFAULT 0,
            avg_price REAL NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'OPEN',
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    # normalize legacy rows where timestamps may be NULL
    now = _now_str()
    db.execute("UPDATE symbol_config SET updated_at = COALESCE(updated_at, ?) WHERE updated_at IS NULL", (now,))
    db.execute("UPDATE strategy_config SET updated_at = COALESCE(updated_at, ?) WHERE updated_at IS NULL", (now,))
    db.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS idx_strategy_config_param_hash
        ON strategy_config(param_hash)
        WHERE param_hash <> ''
        """
    )
    db.execute("CREATE INDEX IF NOT EXISTS idx_strategy_config_status ON strategy_config(strategy_code, status)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_strategy_evaluation_hash ON strategy_evaluation(param_hash)")


def _migrate_strategy_config_if_legacy_unique(db: Database) -> None:
    """Migrate legacy strategy_config(strategy_code UNIQUE) to non-unique layout."""
    idx_rows = db.query_all("PRAGMA index_list(strategy_config)")
    has_unique_strategy_code = False
    for idx in idx_rows:
        if int(idx.get("unique", 0)) != 1:
            continue
        idx_name = str(idx.get("name") or "")
        cols = db.query_all(f"PRAGMA index_info('{idx_name}')")
        col_names = [str(c.get("name") or "") for c in cols]
        if col_names == ["strategy_code"]:
            has_unique_strategy_code = True
            break
    if not has_unique_strategy_code:
        return

    db.execute("ALTER TABLE strategy_config RENAME TO strategy_config_legacy_unique")
    db.execute(
        """
        CREATE TABLE strategy_config (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            strategy_code TEXT NOT NULL,
            strategy_name TEXT NOT NULL DEFAULT '',
            params_json TEXT NOT NULL DEFAULT '{}',
            strategy_version TEXT NOT NULL DEFAULT 'v1',
            symbol TEXT NOT NULL DEFAULT '',
            interval TEXT NOT NULL DEFAULT '15m',
            short_window INTEGER NOT NULL DEFAULT 10,
            long_window INTEGER NOT NULL DEFAULT 30,
            rsi_period INTEGER NOT NULL DEFAULT 14,
            buy_threshold REAL NOT NULL DEFAULT 35,
            sell_threshold REAL NOT NULL DEFAULT 70,
            take_profit_pct REAL NOT NULL DEFAULT 0,
            stop_loss_pct REAL NOT NULL DEFAULT 0,
            same_bar_policy TEXT NOT NULL DEFAULT 'conservative',
            cooldown_scope TEXT NOT NULL DEFAULT 'symbol',
            cooldown_bars_after_loss INTEGER NOT NULL DEFAULT 0,
            cooldown_bars_after_stop_loss INTEGER NOT NULL DEFAULT 12,
            max_consecutive_stop_losses INTEGER NOT NULL DEFAULT 3,
            cooldown_bars_after_consecutive_stop_losses INTEGER NOT NULL DEFAULT 24,
            atr_period INTEGER NOT NULL DEFAULT 14,
            tuning_enabled INTEGER NOT NULL DEFAULT 0,
            source TEXT NOT NULL DEFAULT 'manual',
            status TEXT NOT NULL DEFAULT 'candidate',
            param_hash TEXT NOT NULL DEFAULT '',
            evaluation_json TEXT NOT NULL DEFAULT '{}',
            backtest_report_id INTEGER,
            is_enabled INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    new_cols = {r["name"] for r in db.query_all("PRAGMA table_info(strategy_config)")}
    old_cols = {r["name"] for r in db.query_all("PRAGMA table_info(strategy_config_legacy_unique)")}
    common_cols = [c for c in new_cols if c in old_cols]
    if common_cols:
        cols_sql = ", ".join(common_cols)
        db.execute(
            f"""
            INSERT INTO strategy_config ({cols_sql})
            SELECT {cols_sql}
            FROM strategy_config_legacy_unique
            """
        )
    db.execute("DROP TABLE IF EXISTS strategy_config_legacy_unique")

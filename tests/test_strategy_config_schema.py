from __future__ import annotations

import sqlite3
from pathlib import Path

from db.database import Database
from services.strategy_config_service import StrategyConfigService


def test_ensure_schema_creates_strategy_config_on_empty_db(tmp_path: Path) -> None:
    db_path = tmp_path / "empty_schema.db"
    db = Database(db_path=db_path)
    service = StrategyConfigService(db)

    table = db.query_one(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='strategy_config' LIMIT 1"
    )
    assert table is not None

    cols = {r["name"] for r in db.query_all("PRAGMA table_info(strategy_config)")}
    required = {
        "id",
        "strategy_code",
        "strategy_version",
        "symbol",
        "interval",
        "short_window",
        "long_window",
        "rsi_period",
        "buy_threshold",
        "sell_threshold",
        "take_profit_pct",
        "stop_loss_pct",
        "same_bar_policy",
        "cooldown_scope",
        "cooldown_bars_after_loss",
        "cooldown_bars_after_stop_loss",
        "max_consecutive_stop_losses",
        "cooldown_bars_after_consecutive_stop_losses",
        "source",
        "status",
        "param_hash",
        "evaluation_json",
        "created_at",
        "updated_at",
    }
    assert required.issubset(cols)

    # idempotent
    service.ensure_schema()
    service.ensure_schema()
    idx = db.query_one(
        "SELECT name FROM sqlite_master WHERE type='index' AND name='idx_strategy_config_param_hash' LIMIT 1"
    )
    assert idx is not None


def test_ensure_schema_migrates_legacy_table(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy_schema.db"
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE strategy_config (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            strategy_code TEXT NOT NULL
        )
        """
    )
    conn.commit()
    conn.close()

    db = Database(db_path=db_path)
    service = StrategyConfigService(db)
    service.ensure_schema()

    cols = {r["name"] for r in db.query_all("PRAGMA table_info(strategy_config)")}
    assert "symbol" in cols
    assert "interval" in cols
    assert "param_hash" in cols
    assert "evaluation_json" in cols

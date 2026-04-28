from __future__ import annotations

from pathlib import Path

from db.database import Database
from services.schema_service import ensure_core_schema


def test_ensure_core_schema_creates_required_tables(tmp_path: Path) -> None:
    db_path = tmp_path / "core_schema.db"
    db = Database(db_path=db_path)
    ensure_core_schema(db)

    tables = {r["name"] for r in db.query_all("SELECT name FROM sqlite_master WHERE type='table'")}
    required = {
        "symbol_config",
        "strategy_config",
        "strategy_evaluation",
        "trade_signal",
        "local_order",
        "position",
    }
    assert required.issubset(tables)


def test_ensure_core_schema_is_idempotent(tmp_path: Path) -> None:
    db_path = tmp_path / "core_schema_idempotent.db"
    db = Database(db_path=db_path)
    ensure_core_schema(db)
    ensure_core_schema(db)
    ensure_core_schema(db)

    idx = db.query_one(
        "SELECT name FROM sqlite_master WHERE type='index' AND name='idx_strategy_config_param_hash' LIMIT 1"
    )
    assert idx is not None

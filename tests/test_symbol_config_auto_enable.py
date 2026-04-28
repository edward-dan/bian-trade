from __future__ import annotations

import csv
from pathlib import Path

from db.database import Database
from tools.import_walk_forward_candidates import import_walk_forward_candidates


def _write_success_report(path: Path) -> None:
    headers = [
        "window_id",
        "window_status",
        "overfit_warning",
        "symbol",
        "interval",
        "selected_short_window",
        "selected_long_window",
        "selected_buy_threshold",
        "selected_sell_threshold",
        "test_profit_factor",
        "test_total_return_pct",
        "test_max_drawdown_pct",
        "test_total_trades",
    ]
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=headers)
        writer.writeheader()
        writer.writerow(
            {
                "window_id": "1",
                "window_status": "SUCCESS",
                "overfit_warning": "false",
                "symbol": "ETHUSDT",
                "interval": "1h",
                "selected_short_window": "10",
                "selected_long_window": "60",
                "selected_buy_threshold": "35",
                "selected_sell_threshold": "65",
                "test_profit_factor": "1.2",
                "test_total_return_pct": "2.0",
                "test_max_drawdown_pct": "8.0",
                "test_total_trades": "20",
            }
        )


def _args(report: Path, auto_enable_symbol: str):
    return type(
        "Args",
        (),
        {
            "source_report": str(report),
            "target_status": "candidate",
            "strategy_code": "striker_v1",
            "symbol": "ETHUSDT",
            "interval": "1h",
            "rsi_period": 14,
            "atr_period": 14,
            "tuning_enabled": "false",
            "min_total_trades": 10,
            "auto_enable_symbol": auto_enable_symbol,
        },
    )()


def test_auto_enable_symbol_true(monkeypatch, tmp_path: Path) -> None:
    db_path = tmp_path / "auto_symbol_true.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    report = tmp_path / "wf.csv"
    _write_success_report(report)

    result = import_walk_forward_candidates(_args(report, auto_enable_symbol="true"))
    assert result["success"] is True
    db = Database(db_path=db_path)
    row = db.query_one("SELECT * FROM symbol_config WHERE symbol = 'ETHUSDT' LIMIT 1")
    assert row is not None


def test_auto_enable_symbol_false_with_missing_symbol(monkeypatch, tmp_path: Path) -> None:
    db_path = tmp_path / "auto_symbol_false.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    report = tmp_path / "wf.csv"
    _write_success_report(report)

    result = import_walk_forward_candidates(_args(report, auto_enable_symbol="false"))
    assert result["success"] is False
    assert result["reason"] == "SYMBOL_NOT_ENABLED"
    assert "尚未在 symbol_config 中启用" in str(result.get("message", ""))

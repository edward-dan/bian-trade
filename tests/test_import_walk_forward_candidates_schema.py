from __future__ import annotations

import csv
from pathlib import Path

from db.database import Database
from tools.import_walk_forward_candidates import import_walk_forward_candidates


def _write_report(path: Path, rows: list[dict[str, str]]) -> None:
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
        writer.writerows(rows)


def _args(source_report: Path):
    return type(
        "Args",
        (),
        {
            "source_report": str(source_report),
            "target_status": "candidate",
            "strategy_code": "striker_v1",
            "symbol": "ETHUSDT",
            "interval": "1h",
            "rsi_period": 14,
            "atr_period": 14,
            "tuning_enabled": "false",
            "min_total_trades": 10,
        },
    )()


def test_import_creates_schema_and_deduplicates(monkeypatch, tmp_path: Path) -> None:
    db_path = tmp_path / "wf_import.db"
    monkeypatch.setenv("DB_PATH", str(db_path))

    report = tmp_path / "walk_forward_ETHUSDT_1h.csv"
    _write_report(
        report,
        [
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
                "test_profit_factor": "1.20",
                "test_total_return_pct": "2.5",
                "test_max_drawdown_pct": "8.1",
                "test_total_trades": "20",
            },
            {
                "window_id": "2",
                "window_status": "NO_VALID_PARAM",
                "overfit_warning": "false",
                "symbol": "ETHUSDT",
                "interval": "1h",
                "selected_short_window": "10",
                "selected_long_window": "60",
                "selected_buy_threshold": "35",
                "selected_sell_threshold": "65",
                "test_profit_factor": "0",
                "test_total_return_pct": "0",
                "test_max_drawdown_pct": "0",
                "test_total_trades": "0",
            },
            {
                "window_id": "3",
                "window_status": "SUCCESS",
                "overfit_warning": "true",
                "symbol": "ETHUSDT",
                "interval": "1h",
                "selected_short_window": "20",
                "selected_long_window": "80",
                "selected_buy_threshold": "40",
                "selected_sell_threshold": "70",
                "test_profit_factor": "1.50",
                "test_total_return_pct": "5.0",
                "test_max_drawdown_pct": "7.0",
                "test_total_trades": "20",
            },
        ],
    )

    first = import_walk_forward_candidates(_args(report))
    second = import_walk_forward_candidates(_args(report))

    assert first["success"] is True
    assert first["imported_count"] == 1
    assert first["skipped_no_valid_param"] == 1
    assert first["skipped_overfit"] == 1
    assert second["success"] is True

    db = Database(db_path=db_path)
    strategy_rows = db.query_all("SELECT * FROM strategy_config")
    assert len(strategy_rows) == 1
    assert strategy_rows[0]["status"] == "candidate"
    assert strategy_rows[0]["source"] == "walk_forward"
    assert str(strategy_rows[0]["param_hash"]).strip() != ""
    symbol_row = db.query_one("SELECT * FROM symbol_config WHERE symbol = 'ETHUSDT' LIMIT 1")
    assert symbol_row is not None


def test_import_does_not_insert_only_invalid_rows(monkeypatch, tmp_path: Path) -> None:
    db_path = tmp_path / "wf_import_invalid.db"
    monkeypatch.setenv("DB_PATH", str(db_path))

    report = tmp_path / "walk_forward_invalid.csv"
    _write_report(
        report,
        [
            {
                "window_id": "1",
                "window_status": "NO_VALID_PARAM",
                "overfit_warning": "false",
                "symbol": "ETHUSDT",
                "interval": "1h",
                "selected_short_window": "10",
                "selected_long_window": "60",
                "selected_buy_threshold": "35",
                "selected_sell_threshold": "65",
                "test_profit_factor": "0",
                "test_total_return_pct": "0",
                "test_max_drawdown_pct": "0",
                "test_total_trades": "0",
            }
        ],
    )
    result = import_walk_forward_candidates(_args(report))
    assert result["success"] is True
    assert result["imported_count"] == 0
    db = Database(db_path=db_path)
    count = db.query_one("SELECT COUNT(1) AS c FROM strategy_config")
    assert int(count["c"]) == 0

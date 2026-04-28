from __future__ import annotations

import csv
from pathlib import Path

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


def _args(source_report: Path, target_status: str = "candidate"):
    return type(
        "Args",
        (),
        {
            "source_report": str(source_report),
            "target_status": target_status,
            "strategy_code": "striker_v1",
            "symbol": "ETHUSDT",
            "interval": "1h",
            "rsi_period": 14,
            "atr_period": 14,
            "tuning_enabled": "false",
            "min_total_trades": 10,
        },
    )()


def test_import_skips_no_valid_and_overfit(db, tmp_path) -> None:
    db.execute("INSERT OR IGNORE INTO symbol_config (symbol, is_enabled) VALUES ('ETHUSDT', 1)")
    report = tmp_path / "wf.csv"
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
                "test_profit_factor": "1.2",
                "test_total_return_pct": "2.1",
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
                "test_profit_factor": "1.6",
                "test_total_return_pct": "7.0",
                "test_max_drawdown_pct": "11.0",
                "test_total_trades": "20",
            },
        ],
    )
    result = import_walk_forward_candidates(_args(report))
    assert result["success"] is True
    assert result["imported_count"] == 1
    assert result["skipped_no_valid_param"] == 1
    assert result["skipped_overfit"] == 1


def test_import_forbids_live_enabled(db, tmp_path) -> None:
    db.execute("INSERT OR IGNORE INTO symbol_config (symbol, is_enabled) VALUES ('ETHUSDT', 1)")
    report = tmp_path / "wf.csv"
    _write_report(report, [])
    result = import_walk_forward_candidates(_args(report, target_status="live_enabled"))
    assert result["success"] is False
    assert result["reason"] == "LIVE_IMPORT_FORBIDDEN"

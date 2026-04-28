from __future__ import annotations

import argparse
import csv

from tools.promote_strategy_params import promote_from_report


def _enable_symbol(db) -> None:
    cols = {r["name"] for r in db.query_all("PRAGMA table_info(symbol_config)")}
    if "market_type" not in cols:
        db.execute("ALTER TABLE symbol_config ADD COLUMN market_type TEXT NOT NULL DEFAULT 'spot'")
    db.execute("INSERT INTO symbol_config (symbol, market_type, is_enabled) VALUES ('ETHUSDT', 'usdm_futures', 1)")


def test_promote_skips_overfit_by_default(tmp_path, db) -> None:
    _enable_symbol(db)
    report = tmp_path / "walk_forward_summary.csv"
    with report.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "symbol",
                "interval",
                "selected_short_window",
                "selected_long_window",
                "selected_buy_threshold",
                "selected_sell_threshold",
                "rsi_period",
                "test_total_trades",
                "test_max_drawdown_pct",
                "test_sharpe",
                "test_return_pct",
                "overfit_warning",
            ],
        )
        writer.writeheader()
        writer.writerow(
            {
                "symbol": "ETHUSDT",
                "interval": "15m",
                "selected_short_window": "9",
                "selected_long_window": "21",
                "selected_buy_threshold": "35",
                "selected_sell_threshold": "65",
                "rsi_period": "14",
                "test_total_trades": "20",
                "test_max_drawdown_pct": "5",
                "test_sharpe": "1.2",
                "test_return_pct": "3",
                "overfit_warning": "true",
            }
        )

    imported = promote_from_report(
        argparse.Namespace(
            source_report=str(report),
            top_n=5,
            min_total_trades=10,
            max_drawdown_pct=15,
            min_sharpe=0.5,
            target_status="candidate",
            allow_overfit=False,
            symbol="ETHUSDT",
            interval="15m",
        )
    )

    assert imported == []

from __future__ import annotations

import pandas as pd

from tools.backtester import Backtester


def _build_backtester(tmp_path, export_trades: bool = True) -> Backtester:
    bt = Backtester(
        symbol="ETHUSDT",
        interval="15m",
        limit=100,
        params={
            "short_window": 9,
            "long_window": 21,
            "rsi_period": 14,
            "buy_threshold": 45,
            "sell_threshold": 55,
        },
        initial_balance=1000.0,
        fee_rate=0.0,
        slippage_bps=0.0,
        allow_short=False,
        export_trades=export_trades,
    )
    bt.reports_dir = tmp_path
    return bt


def test_export_trades_csv_contains_qty(tmp_path):
    df = pd.DataFrame(
        [
            {"close": 100.0, "close_time": "2024-01-01 00:00:00", "sma_9": 90.0, "sma_21": 80.0, "rsi": 30.0},
            {"close": 110.0, "close_time": "2024-01-01 00:15:00", "sma_9": 80.0, "sma_21": 90.0, "rsi": 60.0},
        ]
    )

    bt = _build_backtester(tmp_path)
    result = bt.run_on_dataframe(df)

    trades_file = tmp_path / "backtest_trades_ETHUSDT_15m_20230101_20261231.csv"
    equity_file = tmp_path / "backtest_equity_ETHUSDT_15m_20230101_20261231.csv"

    assert result.trade_count == 1
    assert trades_file.exists()
    assert equity_file.exists()

    trades_df = pd.read_csv(trades_file)
    assert "qty" in trades_df.columns
    assert float(trades_df.loc[0, "qty"]) == 10.0
    assert float(trades_df.loc[0, "entry_price"]) == 100.0
    assert float(trades_df.loc[0, "exit_price"]) == 110.0


def test_export_empty_trades_csv_without_error(tmp_path):
    df = pd.DataFrame(
        [
            {"close": 100.0, "close_time": "2024-01-01 00:00:00", "sma_9": 90.0, "sma_21": 100.0, "rsi": 50.0},
            {"close": 101.0, "close_time": "2024-01-01 00:15:00", "sma_9": 91.0, "sma_21": 100.0, "rsi": 50.0},
        ]
    )

    bt = _build_backtester(tmp_path)
    result = bt.run_on_dataframe(df)

    trades_file = tmp_path / "backtest_trades_ETHUSDT_15m_20230101_20261231.csv"
    equity_file = tmp_path / "backtest_equity_ETHUSDT_15m_20230101_20261231.csv"

    assert result.trade_count == 0
    assert trades_file.exists()
    assert equity_file.exists()

    trades_df = pd.read_csv(trades_file)
    assert "qty" in trades_df.columns
    assert trades_df.empty

from __future__ import annotations

import argparse

import pandas as pd

from tools import walk_forward


def _fake_df(rows: int = 80) -> pd.DataFrame:
    base = pd.Timestamp("2026-01-01")
    data = []
    for i in range(rows):
        close = 100 + (i % 10) - (i // 20)
        data.append(
            {
                "open_time": base + pd.Timedelta(minutes=15 * i),
                "open": close - 0.2,
                "high": close + 0.5,
                "low": close - 0.5,
                "close": close,
                "volume": 100 + i,
                "close_time": base + pd.Timedelta(minutes=15 * i + 14),
            }
        )
    return pd.DataFrame(data)


def test_walk_forward_writes_rows(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(walk_forward, "BASE_DIR", tmp_path)

    class FakeBacktester:
        def __init__(self, *args, **kwargs) -> None:
            self.symbol = kwargs.get("symbol", "ETHUSDT")
            self.interval = kwargs.get("interval", "15m")

        def fetch_historical_data(self):
            return _fake_df()

        def run_on_dataframe(self, df):
            from tools.backtester import BacktestResult

            return BacktestResult(
                symbol=self.symbol,
                interval=self.interval,
                params={},
                total_bars=len(df),
                trade_count=6,
                win_rate=50.0,
                total_return_pct=2.0,
                net_pnl=20.0,
                max_drawdown_pct=3.0,
                sharpe_ratio=1.0,
                profit_factor=1.5,
                expectancy=1.0,
            )

    class FakeBaseBacktester(FakeBacktester):
        def __init__(self, *args, **kwargs) -> None:
            pass

        def fetch_historical_data(self):
            return _fake_df()

    monkeypatch.setattr(walk_forward, "Backtester", FakeBacktester)

    args = argparse.Namespace(
        symbol="ETHUSDT",
        interval="15m",
        limit=80,
        start="2024-01-01",
        end="2025-01-01",
        data_source="local",
        initial_balance=1000.0,
        train_bars=30,
        test_bars=20,
        step_bars=20,
        short_windows="3,5",
        long_windows="8,12",
        buy_thresholds="45",
        sell_thresholds="55",
        take_profit_pcts="0.0",
        stop_loss_pcts="0.0",
        same_bar_policy="conservative",
        enable_tp_sl=False,
        enable_cooldown=False,
        cooldown_bars_after_loss=6,
        cooldown_bars_after_stop_loss=12,
        max_consecutive_stop_losses=3,
        cooldown_bars_after_consecutive_stop_losses=24,
        cooldown_scope="symbol",
        cooldown_bars_after_stop_loss_list=None,
        max_consecutive_stop_losses_list=None,
        cooldown_bars_after_consecutive_stop_losses_list=None,
        cooldown_scopes=None,
        rsi_period=14,
        fee_rate=0.0004,
        slippage_bps=2.0,
        no_short=False,
    )

    rows = walk_forward.run_walk_forward(args)

    assert len(rows) >= 1
    assert "train_start_time" in rows[0]
    assert "test_start_time" in rows[0]
    assert int(rows[0]["train_start_ts"]) > 0
    assert int(rows[0]["train_end_ts"]) > 0
    assert int(rows[0]["test_start_ts"]) > 0
    assert int(rows[0]["test_end_ts"]) > 0
    assert (tmp_path / "reports" / "walk_forward_ETHUSDT_15m.csv").exists()

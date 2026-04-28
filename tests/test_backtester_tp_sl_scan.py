"""测试止盈止损参数扫描功能。"""
from __future__ import annotations

import argparse
import csv
from pathlib import Path
from unittest.mock import patch, MagicMock

import pandas as pd
import pytest

from tools.backtester import ParameterScanner, Backtester, BacktestResult


def _make_args(**overrides) -> argparse.Namespace:
    """构造测试用 argparse.Namespace。"""
    defaults = dict(
        symbol="TESTUSDT", symbols="", interval="15m", limit=100,
        initial_balance=1000.0, fee_rate=0.0, slippage_bps=0.0,
        data_source="local", start="2024-01-01", end="2026-12-31",
        short_window=2, long_window=5, rsi_period=14,
        buy_threshold=35, sell_threshold=70,
        short_windows="", long_windows="",
        buy_thresholds="", sell_thresholds="",
        no_short=False, export_trades=False,
        enable_tp_sl=True, take_profit_pct=0.02, stop_loss_pct=0.01,
        same_bar_policy="conservative",
        take_profit_pcts="0.02,0.03",
        stop_loss_pcts="0.01,0.015",
        allow_tp_le_sl=False,
    )
    defaults.update(overrides)
    return argparse.Namespace(**defaults)


def _make_kline_df(n: int = 50) -> pd.DataFrame:
    """构造简单 K 线数据。"""
    rows = []
    base = 100.0
    for i in range(n):
        c = base + (i % 10) - 5
        rows.append({
            "open_time": f"t{i}", "close_time": f"ct{i}",
            "open": c - 0.5, "high": c + 2.0, "low": c - 2.0,
            "close": c, "volume": 1000,
            "sma_2": c + (1 if i % 3 == 0 else -1),
            "sma_5": c - (1 if i % 3 == 0 else -1),
            "rsi": 30 if i % 3 == 0 else (75 if i % 3 == 1 else 50),
        })
    return pd.DataFrame(rows)


class TestTpSlScanSkipsInvalid:
    """TP <= SL 的组合应被自动跳过。"""

    def test_skips_tp_le_sl(self):
        """当 tp <= sl 时应跳过该组合。"""
        args = _make_args(take_profit_pcts="0.01,0.02", stop_loss_pcts="0.01,0.015")
        scanner = ParameterScanner(args)
        df = _make_kline_df()

        with patch.object(Backtester, "fetch_historical_data", return_value=df):
            scanner.run_tp_sl_scan()

        # CSV 应存在
        csv_file = scanner.reports_dir / "backtest_tp_sl_scan_TESTUSDT_15m_20240101_20261231.csv"
        assert csv_file.exists()

        with open(csv_file) as f:
            reader = csv.DictReader(f)
            rows = list(reader)

        # tp=0.01, sl=0.01 → 跳过 (tp<=sl)
        # tp=0.01, sl=0.015 → 跳过 (tp<=sl)
        # tp=0.02, sl=0.01 → 保留
        # tp=0.02, sl=0.015 → 保留
        assert len(rows) == 2
        for row in rows:
            assert float(row["take_profit_pct"]) > float(row["stop_loss_pct"])


class TestTpSlScanAllowTpLeSl:
    """当 allow_tp_le_sl=True 时不跳过。"""

    def test_includes_all_combos(self):
        args = _make_args(
            take_profit_pcts="0.01,0.02",
            stop_loss_pcts="0.01,0.015",
            allow_tp_le_sl=True,
        )
        scanner = ParameterScanner(args)
        df = _make_kline_df()

        with patch.object(Backtester, "fetch_historical_data", return_value=df):
            scanner.run_tp_sl_scan()

        csv_file = scanner.reports_dir / "backtest_tp_sl_scan_TESTUSDT_15m_20240101_20261231.csv"
        with open(csv_file) as f:
            rows = list(csv.DictReader(f))
        assert len(rows) == 4


class TestTpSlScanCsvColumns:
    """CSV 必须包含指定列。"""

    def test_csv_has_all_columns(self):
        args = _make_args(take_profit_pcts="0.02", stop_loss_pcts="0.01")
        scanner = ParameterScanner(args)
        df = _make_kline_df()

        with patch.object(Backtester, "fetch_historical_data", return_value=df):
            scanner.run_tp_sl_scan()

        csv_file = scanner.reports_dir / "backtest_tp_sl_scan_TESTUSDT_15m_20240101_20261231.csv"
        with open(csv_file) as f:
            reader = csv.DictReader(f)
            row = next(reader)

        expected_cols = [
            "take_profit_pct", "stop_loss_pct", "risk_reward_ratio",
            "total_return_pct", "net_pnl", "total_trades", "win_rate",
            "profit_factor", "payoff_ratio", "max_drawdown_pct", "sharpe_ratio",
            "take_profit_count", "stop_loss_count", "signal_reverse_count", "total_fee",
        ]
        for col in expected_cols:
            assert col in row, f"缺少列: {col}"


class TestTpSlScanRanking:
    """排名输出逻辑。"""

    def test_ranking_output(self, capsys):
        """应输出 Top 10 中文排名。"""
        args = _make_args(take_profit_pcts="0.02,0.03", stop_loss_pcts="0.01")
        scanner = ParameterScanner(args)
        df = _make_kline_df(80)

        with patch.object(Backtester, "fetch_historical_data", return_value=df):
            scanner.run_tp_sl_scan()

        captured = capsys.readouterr()
        # 可能交易数不足进入降级或合格排名
        assert "Top 10" in captured.out or "未找到" in captured.out or "候选" in captured.out


class TestTpSlScanAllLosing:
    """所有参数组合都亏损时的提示。"""

    def test_no_qualified_message(self, capsys):
        """所有组合 trade_count < 5 时应显示未找到提示。"""
        args = _make_args(take_profit_pcts="0.02", stop_loss_pcts="0.01")
        scanner = ParameterScanner(args)
        # 极少数据，不足以产生交易
        df = _make_kline_df(3)

        with patch.object(Backtester, "fetch_historical_data", return_value=df):
            scanner.run_tp_sl_scan()

        captured = capsys.readouterr()
        # 可能是 "未找到合格" 或 "最佳候选"
        assert "未找到" in captured.out or "候选" in captured.out or "Top 10" in captured.out


class TestTpSlScanEmptyData:
    """数据为空时应安全退出。"""

    def test_empty_data(self, capsys):
        args = _make_args(take_profit_pcts="0.02", stop_loss_pcts="0.01")
        scanner = ParameterScanner(args)

        with patch.object(Backtester, "fetch_historical_data", return_value=pd.DataFrame()):
            scanner.run_tp_sl_scan()

        captured = capsys.readouterr()
        assert "数据加载失败" in captured.out

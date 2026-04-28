"""测试回测引擎止盈止损逻辑。"""
from __future__ import annotations

import csv
from io import StringIO
from pathlib import Path

import pandas as pd
import pytest

from tools.backtester import Backtester, Trade


def _make_bt(**overrides) -> Backtester:
    """创建测试用 Backtester，禁用网络与文件读取。"""
    defaults = dict(
        symbol="TESTUSDT", interval="15m", limit=100,
        params={"short_window": 2, "long_window": 5, "rsi_period": 14,
                "buy_threshold": 35, "sell_threshold": 70},
        initial_balance=1000.0, fee_rate=0.0, slippage_bps=0.0,
        allow_short=True, export_trades=False,
        enable_tp_sl=True, take_profit_pct=0.02, stop_loss_pct=0.01,
        same_bar_policy="conservative",
    )
    defaults.update(overrides)
    return Backtester(**defaults)


def _make_df(rows: list[dict]) -> pd.DataFrame:
    """构造最小 K 线 DataFrame，包含 sma/rsi 列以便触发信号。"""
    df = pd.DataFrame(rows)
    for col in ["open", "high", "low", "close", "volume"]:
        if col not in df.columns:
            df[col] = df.get("close", 100.0)
    if "high" not in rows[0]:
        df["high"] = df["close"]
    if "low" not in rows[0]:
        df["low"] = df["close"]
    return df


class TestBuyTakeProfit:
    """BUY 方向止盈触发。"""

    def test_long_tp_triggered(self):
        """做多后 high 达到止盈价，应以 tp_price 平仓。"""
        bt = _make_bt()
        # bar0: 触发 BUY (sma_2 > sma_5 且 rsi <= 35)
        # bar1: high 达到 entry * 1.02
        entry = 100.0
        tp = entry * 1.02  # 102
        rows = [
            {"close": entry, "high": entry, "low": entry,
             "sma_2": 110, "sma_5": 90, "rsi": 30, "open_time": "t0"},
            {"close": 101.0, "high": tp + 1, "low": 99.5,
             "sma_2": 110, "sma_5": 90, "rsi": 50, "open_time": "t1"},
        ]
        df = _make_df(rows)
        res = bt.run_on_dataframe(df)
        assert res.trade_count >= 1
        t = res.trades[0]
        assert t.exit_reason == "take_profit"
        assert t.exit_price == pytest.approx(tp, abs=0.01)
        assert t.take_profit_price == pytest.approx(tp, abs=0.01)
        assert t.net_pnl > 0


class TestBuyStopLoss:
    """BUY 方向止损触发。"""

    def test_long_sl_triggered(self):
        """做多后 low 达到止损价，应以 sl_price 平仓。"""
        bt = _make_bt()
        entry = 100.0
        sl = entry * 0.99  # 99
        rows = [
            {"close": entry, "high": entry, "low": entry,
             "sma_2": 110, "sma_5": 90, "rsi": 30, "open_time": "t0"},
            {"close": 99.0, "high": 100.5, "low": sl - 1,
             "sma_2": 110, "sma_5": 90, "rsi": 50, "open_time": "t1"},
        ]
        df = _make_df(rows)
        res = bt.run_on_dataframe(df)
        assert res.trade_count >= 1
        t = res.trades[0]
        assert t.exit_reason == "stop_loss"
        assert t.exit_price == pytest.approx(sl, abs=0.01)
        assert t.stop_loss_price == pytest.approx(sl, abs=0.01)
        assert t.net_pnl < 0


class TestSellTakeProfit:
    """SELL 方向止盈触发。"""

    def test_short_tp_triggered(self):
        """做空后 low 达到止盈价，应以 tp_price 平仓。"""
        bt = _make_bt()
        entry = 100.0
        tp = entry * 0.98  # 98
        rows = [
            {"close": entry, "high": entry, "low": entry,
             "sma_2": 80, "sma_5": 110, "rsi": 75, "open_time": "t0"},
            {"close": 99.0, "high": 100.5, "low": tp - 1,
             "sma_2": 80, "sma_5": 110, "rsi": 50, "open_time": "t1"},
        ]
        df = _make_df(rows)
        res = bt.run_on_dataframe(df)
        assert res.trade_count >= 1
        t = res.trades[0]
        assert t.exit_reason == "take_profit"
        assert t.exit_price == pytest.approx(tp, abs=0.01)
        assert t.net_pnl > 0


class TestSellStopLoss:
    """SELL 方向止损触发。"""

    def test_short_sl_triggered(self):
        """做空后 high 达到止损价，应以 sl_price 平仓。"""
        bt = _make_bt()
        entry = 100.0
        sl = entry * 1.01  # 101
        rows = [
            {"close": entry, "high": entry, "low": entry,
             "sma_2": 80, "sma_5": 110, "rsi": 75, "open_time": "t0"},
            {"close": 100.5, "high": sl + 1, "low": 99.5,
             "sma_2": 80, "sma_5": 110, "rsi": 50, "open_time": "t1"},
        ]
        df = _make_df(rows)
        res = bt.run_on_dataframe(df)
        assert res.trade_count >= 1
        t = res.trades[0]
        assert t.exit_reason == "stop_loss"
        assert t.exit_price == pytest.approx(sl, abs=0.01)
        assert t.net_pnl < 0


class TestSameBarPolicy:
    """同一根 K 线同时触发 TP 和 SL。"""

    def test_conservative_prefers_sl(self):
        """conservative 策略优先止损。"""
        bt = _make_bt(same_bar_policy="conservative")
        entry = 100.0
        tp = entry * 1.02
        sl = entry * 0.99
        rows = [
            {"close": entry, "high": entry, "low": entry,
             "sma_2": 110, "sma_5": 90, "rsi": 30, "open_time": "t0"},
            # 同时触发：high >= tp 且 low <= sl
            {"close": 100.0, "high": tp + 1, "low": sl - 1,
             "sma_2": 110, "sma_5": 90, "rsi": 50, "open_time": "t1"},
        ]
        df = _make_df(rows)
        res = bt.run_on_dataframe(df)
        t = res.trades[0]
        assert t.exit_reason == "stop_loss"

    def test_optimistic_prefers_tp(self):
        """optimistic 策略优先止盈。"""
        bt = _make_bt(same_bar_policy="optimistic")
        entry = 100.0
        tp = entry * 1.02
        sl = entry * 0.99
        rows = [
            {"close": entry, "high": entry, "low": entry,
             "sma_2": 110, "sma_5": 90, "rsi": 30, "open_time": "t0"},
            {"close": 100.0, "high": tp + 1, "low": sl - 1,
             "sma_2": 110, "sma_5": 90, "rsi": 50, "open_time": "t1"},
        ]
        df = _make_df(rows)
        res = bt.run_on_dataframe(df)
        t = res.trades[0]
        assert t.exit_reason == "take_profit"


class TestExitReasonStats:
    """exit_reason 统计。"""

    def test_tp_sl_counts(self):
        """验证 tp_count 和 sl_count 统计正确。"""
        bt = _make_bt()
        entry = 100.0
        tp = entry * 1.02
        sl = entry * 0.99
        rows = [
            # 开多
            {"close": entry, "high": entry, "low": entry,
             "sma_2": 110, "sma_5": 90, "rsi": 30, "open_time": "t0"},
            # 止盈
            {"close": 101.0, "high": tp + 1, "low": 99.5,
             "sma_2": 100, "sma_5": 100, "rsi": 50, "open_time": "t1"},
            # 再开多
            {"close": entry, "high": entry, "low": entry,
             "sma_2": 110, "sma_5": 90, "rsi": 30, "open_time": "t2"},
            # 止损
            {"close": 99.0, "high": 100.5, "low": sl - 1,
             "sma_2": 100, "sma_5": 100, "rsi": 50, "open_time": "t3"},
        ]
        df = _make_df(rows)
        res = bt.run_on_dataframe(df)
        assert res.tp_count == 1
        assert res.sl_count == 1


class TestTradeFields:
    """Trade 对象字段完整性。"""

    def test_trade_has_tp_sl_rr(self):
        """每笔 Trade 包含 take_profit_price / stop_loss_price / risk_reward_ratio。"""
        bt = _make_bt()
        entry = 100.0
        rows = [
            {"close": entry, "high": entry, "low": entry,
             "sma_2": 110, "sma_5": 90, "rsi": 30, "open_time": "t0"},
            {"close": 101.0, "high": entry * 1.02 + 1, "low": 99.5,
             "sma_2": 100, "sma_5": 100, "rsi": 50, "open_time": "t1"},
        ]
        df = _make_df(rows)
        res = bt.run_on_dataframe(df)
        t = res.trades[0]
        assert t.take_profit_price > 0
        assert t.stop_loss_price > 0
        assert t.risk_reward_ratio == pytest.approx(2.0, abs=0.1)


class TestEndOfData:
    """数据末尾自动平仓。"""

    def test_end_of_data_close(self):
        """数据结束时未平仓应自动以 end_of_data 平仓。"""
        bt = _make_bt()
        rows = [
            {"close": 100.0, "high": 100.0, "low": 100.0,
             "sma_2": 110, "sma_5": 90, "rsi": 30, "open_time": "t0"},
            # 不触发 TP/SL，也不触发反向信号
            {"close": 100.5, "high": 100.5, "low": 100.0,
             "sma_2": 110, "sma_5": 90, "rsi": 40, "open_time": "t1"},
        ]
        df = _make_df(rows)
        res = bt.run_on_dataframe(df)
        assert res.trade_count >= 1
        last = res.trades[-1]
        assert last.exit_reason == "end_of_data"


class TestSignalReverse:
    """信号反转平仓（未启用 TP/SL 时的默认逻辑）。"""

    def test_signal_reverse_exit(self):
        """策略信号反转时应以 signal_reverse 平仓。"""
        bt = _make_bt(enable_tp_sl=False)
        rows = [
            {"close": 100.0, "high": 100.0, "low": 100.0,
             "sma_2": 110, "sma_5": 90, "rsi": 30, "open_time": "t0"},
            # SELL 信号：sma_2 < sma_5 且 rsi >= 70
            {"close": 101.0, "high": 101.0, "low": 101.0,
             "sma_2": 80, "sma_5": 110, "rsi": 75, "open_time": "t1"},
        ]
        df = _make_df(rows)
        res = bt.run_on_dataframe(df)
        assert any(t.exit_reason == "signal_reverse" for t in res.trades)

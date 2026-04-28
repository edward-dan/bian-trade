"""测试 ADX 震荡过滤逻辑。"""
from __future__ import annotations

import pandas as pd
import pytest
import json
from tools.backtester import Backtester
from strategy.striker_v1 import StrikerV1Strategy

def _make_bt(**overrides) -> Backtester:
    defaults = dict(
        symbol="TESTUSDT", interval="15m", limit=100,
        params={"short_window": 2, "long_window": 5, "rsi_period": 14,
                "buy_threshold": 35, "sell_threshold": 70},
        initial_balance=1000.0, fee_rate=0.0, slippage_bps=0.0,
        allow_short=True, export_trades=False,
        enable_tp_sl=False,
        enable_trend_filter=False,
        enable_adx_filter=True, adx_period=14, min_adx=20.0
    )
    defaults.update(overrides)
    return Backtester(**defaults)

def _make_df(rows: list[dict]) -> pd.DataFrame:
    df = pd.DataFrame(rows)
    for col in ["open", "high", "low", "close", "volume"]:
        if col not in df.columns:
            df[col] = df.get("close", 100.0)
    return df

class TestADXFilterLogic:
    """测试 ADX 过滤核心逻辑。"""

    def test_adx_allowed_when_high(self):
        """当 ADX > min_adx 时，允许信号通过。"""
        bt = _make_bt(min_adx=20.0)
        # ADX = 25 (> 20)
        rows = [
            {"close": 105.0, "adx": 25.0, "sma_2": 110, "sma_5": 90, "rsi": 30, "open_time": "t1"},
        ]
        df = _make_df(rows)
        res = bt.run_on_dataframe(df)
        assert any(t.side == "LONG" for t in res.trades)
        assert res.adx_filter_blocked == 0

    def test_adx_blocked_when_low(self):
        """当 ADX < min_adx 时，拦截信号。"""
        bt = _make_bt(min_adx=25.0)
        # ADX = 20 (< 25)
        rows = [
            {"close": 105.0, "adx": 20.0, "sma_2": 110, "sma_5": 90, "rsi": 30, "open_time": "t1"},
        ]
        df = _make_df(rows)
        res = bt.run_on_dataframe(df)
        assert not any(t.side == "LONG" for t in res.trades)
        assert res.adx_filter_blocked == 1

    def test_adx_not_ready_blocked(self):
        """当 ADX 数据缺失时，默认拦截信号。"""
        bt = _make_bt(enable_adx_filter=True)
        # 无 adx 列或 adx 为 None
        rows = [
            {"close": 105.0, "sma_2": 110, "sma_5": 90, "rsi": 30, "open_time": "t1"},
        ]
        df = _make_df(rows)
        res = bt.run_on_dataframe(df)
        assert not any(t.side == "LONG" for t in res.trades)
        assert res.adx_filter_blocked == 1

    def test_strategy_consistency(self):
        """验证 StrikerV1Strategy 类的 ADX 逻辑。"""
        params = {
            "short_window": 2, "long_window": 5, "rsi_period": 14,
            "buy_threshold": 35, "sell_threshold": 70,
            "enable_adx_filter": True, "adx_period": 14, "min_adx": 25.0
        }
        strategy = StrikerV1Strategy(params=params)
        
        # ADX < 25，拦截
        rows = [
            {"close": 105.0, "adx": 20.0, "sma_2": 110, "sma_5": 90, "rsi": 30, "close_time": "t1"},
        ]
        df = _make_df(rows)
        signal = strategy.generate_signal("TEST", df)
        extra = json.loads(signal["extra_json"])
        assert signal["signal_type"] == "HOLD"
        assert extra["adx_filter_passed"] is False
        assert extra["filter_reason"] == "ADX_FILTER_BLOCKED"

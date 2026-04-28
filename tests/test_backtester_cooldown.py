"""测试回测引擎信号冷却机制。"""
from __future__ import annotations

import pandas as pd
import pytest
from tools.backtester import Backtester

def _make_df(rows: list[dict]) -> pd.DataFrame:
    df = pd.DataFrame(rows)
    for col in ["open", "high", "low", "close", "volume"]:
        if col not in df.columns:
            df[col] = df.get("close", 100.0)
    return df

class TestBacktesterCooldown:
    """测试信号冷却逻辑。"""

    def test_cooldown_after_loss(self):
        """测试亏损平仓后的冷却。"""
        bt = Backtester(
            symbol="TEST", interval="1h", limit=100, params={},
            enable_tp_sl=True, take_profit_pct=0.1, stop_loss_pct=0.01,
            enable_cooldown=True, cooldown_bars_after_loss=2,
            cooldown_bars_after_stop_loss=2 # 显式设置，避免默认 12 干扰
        )
        # t0: 开多 100
        # t1: 价格 90 -> 触发止损 (亏损)
        # t2: 冷却中 (i=2 <= 1+2)
        # t3: 冷却中 (i=3 <= 1+2)
        # t4: 冷却结束 (i=4 > 3) -> 开多
        rows = [
            {"close": 100.0, "sma_10": 110, "sma_30": 90, "rsi": 30, "open_time": "t0"},
            {"close": 90.0, "sma_10": 110, "sma_30": 90, "rsi": 30, "open_time": "t1"},
            {"close": 95.0, "sma_10": 110, "sma_30": 90, "rsi": 30, "open_time": "t2"},
            {"close": 96.0, "sma_10": 110, "sma_30": 90, "rsi": 30, "open_time": "t3"},
            {"close": 97.0, "sma_10": 110, "sma_30": 90, "rsi": 30, "open_time": "t4"},
            {"close": 98.0, "sma_10": 110, "sma_30": 90, "rsi": 30, "open_time": "t5"},
        ]
        df = _make_df(rows)
        res = bt.run_on_dataframe(df)
        
        assert len(res.trades) == 2
        assert res.cooldown_blocked_count == 2
        assert res.trades[1].entry_time == "t4"

    def test_cooldown_scope_direction(self):
        """测试方向级冷却。"""
        bt = Backtester(
            symbol="TEST", interval="1h", limit=100, params={},
            enable_tp_sl=True, take_profit_pct=0.1, stop_loss_pct=0.01,
            enable_cooldown=True, cooldown_bars_after_loss=5, cooldown_scope="direction",
            cooldown_bars_after_stop_loss=5
        )
        rows = [
            {"close": 100.0, "sma_10": 110, "sma_30": 90, "rsi": 30, "open_time": "t0"},
            {"close": 90.0, "sma_10": 80, "sma_30": 110, "rsi": 75, "open_time": "t1"},
            {"close": 91.0, "sma_10": 80, "sma_30": 110, "rsi": 75, "open_time": "t2"},
            {"close": 92.0, "sma_10": 80, "sma_30": 110, "rsi": 75, "open_time": "t3"},
        ]
        df = _make_df(rows)
        res = bt.run_on_dataframe(df)
        
        assert any(t.side == "SHORT" and t.entry_time == "t2" for t in res.trades)

    def test_consecutive_stop_loss_long_cooldown(self):
        """测试连续止损触发的长冷却。"""
        bt = Backtester(
            symbol="TEST", interval="1h", limit=100, params={},
            enable_tp_sl=True, take_profit_pct=0.1, stop_loss_pct=0.01,
            enable_cooldown=True, cooldown_bars_after_stop_loss=1,
            cooldown_bars_after_loss=1,
            max_consecutive_stop_losses=2, cooldown_bars_after_consecutive_stop_losses=10
        )
        # t0: 开多 -> t1 止损 (SL count = 1)
        # t2: 正常止损冷却期 (until=1+1=2)
        # t3: 冷却结束 -> 开多
        # t4: 价格 90 -> t4 止损 (SL count = 2 -> 触发长冷却 10 根)
        # t5: 被长冷却拦截
        rows = [
            {"close": 100.0, "sma_10": 110, "sma_30": 90, "rsi": 30, "open_time": "t0"},
            {"close": 90.0, "sma_10": 90, "sma_30": 110, "rsi": 50, "open_time": "t1"},
            {"close": 100.0, "sma_10": 110, "sma_30": 90, "rsi": 30, "open_time": "t2"},
            {"close": 100.0, "sma_10": 110, "sma_30": 90, "rsi": 30, "open_time": "t3"},
            {"close": 90.0, "sma_10": 90, "sma_30": 110, "rsi": 50, "open_time": "t4"},
            {"close": 100.0, "sma_10": 110, "sma_30": 90, "rsi": 30, "open_time": "t5"},
            {"close": 100.0, "sma_10": 110, "sma_30": 90, "rsi": 30, "open_time": "t6"},
        ]
        df = _make_df(rows)
        res = bt.run_on_dataframe(df)
        
        assert res.max_consecutive_stop_losses_observed == 2
        # t5 被拦截
        assert not any(t.entry_time == "t5" for t in res.trades)
        assert res.cooldown_blocked_count >= 1

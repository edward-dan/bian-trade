"""测试回测引擎多重过滤器集成。"""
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

class TestBacktesterFilters:
    """测试回测引擎集成过滤逻辑。"""

    def test_default_filters_off(self):
        """验证默认关闭过滤时，结果不受影响。"""
        # 构造一个本应被过滤的场景
        # Trend DOWN (ema 100 -> 99), ADX LOW (15)
        # 信号 BUY (sma_2 110 > sma_5 90, rsi 30)
        rows = [
            {"close": 100.0, "ema_200": 100.0, "adx": 15.0, "sma_10": 90, "sma_30": 110, "rsi": 50, "open_time": "t0"},
            {"close": 105.0, "ema_200": 99.0, "adx": 15.0, "sma_10": 110, "sma_30": 90, "rsi": 30, "open_time": "t1"},
        ]
        df = _make_df(rows)
        
        # 默认配置（过滤关闭）
        bt = Backtester(symbol="TEST", interval="1h", limit=100, params={})
        res = bt.run_on_dataframe(df)
        
        # 应该允许 BUY
        assert any(t.side == "LONG" for t in res.trades)
        assert res.trend_filter_blocked == 0
        assert res.adx_filter_blocked == 0

    def test_combined_filters(self):
        """验证趋势和 ADX 过滤器同时启用时的优先级。"""
        # 场景 1: 趋势拦截 (即使 ADX OK)
        bt = Backtester(
            symbol="TEST", interval="1h", limit=100, params={},
            enable_trend_filter=True, trend_window=200, trend_slope_bars=1,
            enable_adx_filter=True, min_adx=20
        )
        # Trend DOWN, ADX HIGH (30)
        rows = [
            {"close": 100.0, "ema_200": 100.0, "adx": 30.0, "sma_10": 90, "sma_30": 110, "rsi": 50, "open_time": "t0"},
            {"close": 105.0, "ema_200": 99.0, "adx": 30.0, "sma_10": 110, "sma_30": 90, "rsi": 30, "open_time": "t1"},
        ]
        df = _make_df(rows)
        res = bt.run_on_dataframe(df)
        assert not any(t.side == "LONG" for t in res.trades)
        assert res.trend_filter_blocked == 1
        assert res.adx_filter_blocked == 0 # 趋势拦截优先，不再进入 ADX 检查

        # 场景 2: 趋势 OK, ADX 拦截
        # Trend UP, ADX LOW (15)
        rows_2 = [
            {"close": 100.0, "ema_200": 100.0, "adx": 15.0, "sma_10": 90, "sma_30": 110, "rsi": 50, "open_time": "t0"},
            {"close": 105.0, "ema_200": 101.0, "adx": 15.0, "sma_10": 110, "sma_30": 90, "rsi": 30, "open_time": "t1"},
        ]
        df_2 = _make_df(rows_2)
        res_2 = bt.run_on_dataframe(df_2)
        assert not any(t.side == "LONG" for t in res_2.trades)
        assert res_2.trend_filter_blocked == 0
        assert res_2.adx_filter_blocked == 1

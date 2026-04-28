"""测试趋势过滤逻辑。"""
from __future__ import annotations

import pandas as pd
import pytest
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
        enable_trend_filter=True, trend_ma_type="ema", trend_window=10, trend_slope_bars=1
    )
    defaults.update(overrides)
    return Backtester(**defaults)

def _make_df(rows: list[dict]) -> pd.DataFrame:
    df = pd.DataFrame(rows)
    for col in ["open", "high", "low", "close", "volume"]:
        if col not in df.columns:
            df[col] = df.get("close", 100.0)
    return df

class TestTrendFilterLogic:
    """测试趋势过滤核心逻辑。"""

    def test_buy_allowed_when_trend_up(self):
        """当价格在均线之上且均线向上时，允许 BUY。"""
        bt = _make_bt(trend_window=5, trend_slope_bars=1)
        # ema_5: t0=100, t1=101 (向上)
        # close: t1=105 (在 ema 之上)
        # 信号: sma_2 > sma_5 且 rsi <= 35
        rows = [
            {"close": 100.0, "ema_5": 100.0, "sma_2": 90, "sma_5": 110, "rsi": 50, "open_time": "t0"},
            {"close": 105.0, "ema_5": 101.0, "sma_2": 110, "sma_5": 90, "rsi": 30, "open_time": "t1"},
        ]
        df = _make_df(rows)
        res = bt.run_on_dataframe(df)
        # 应该产生 1 笔交易 (开多)
        assert any(t.side == "LONG" for t in res.trades)

    def test_buy_blocked_when_trend_down(self):
        """当均线向下时，拦截 BUY。"""
        bt = _make_bt(trend_window=5, trend_slope_bars=1)
        # ema_5: t0=100, t1=99 (向下)
        # close: t1=105 (在 ema 之上，但均线向下)
        rows = [
            {"close": 100.0, "ema_5": 100.0, "sma_2": 90, "sma_5": 110, "rsi": 50, "open_time": "t0"},
            {"close": 105.0, "ema_5": 99.0, "sma_2": 110, "sma_5": 90, "rsi": 30, "open_time": "t1"},
        ]
        df = _make_df(rows)
        res = bt.run_on_dataframe(df)
        assert not any(t.side == "LONG" for t in res.trades)
        assert res.trend_filter_blocked == 1

    def test_sell_allowed_when_trend_down(self):
        """当价格在均线之下且均线向下时，允许 SELL。"""
        bt = _make_bt(trend_window=5, trend_slope_bars=1)
        # ema_5: t0=100, t1=99 (向下)
        # close: t1=95 (在 ema 之下)
        rows = [
            {"close": 100.0, "ema_5": 100.0, "sma_2": 110, "sma_5": 90, "rsi": 50, "open_time": "t0"},
            {"close": 95.0, "ema_5": 99.0, "sma_2": 80, "sma_5": 110, "rsi": 75, "open_time": "t1"},
        ]
        df = _make_df(rows)
        res = bt.run_on_dataframe(df)
        assert any(t.side == "SHORT" for t in res.trades)

    def test_sell_blocked_when_trend_up(self):
        """当均线向上时，拦截 SELL。"""
        bt = _make_bt(trend_window=5, trend_slope_bars=1)
        # ema_5: t0=100, t1=101 (向上)
        # close: t1=95 (在 ema 之下，但均线向上)
        rows = [
            {"close": 100.0, "ema_5": 100.0, "sma_2": 110, "sma_5": 90, "rsi": 50, "open_time": "t0"},
            {"close": 95.0, "ema_5": 101.0, "sma_2": 80, "sma_5": 110, "rsi": 75, "open_time": "t1"},
        ]
        df = _make_df(rows)
        res = bt.run_on_dataframe(df)
        assert not any(t.side == "SHORT" for t in res.trades)
        assert res.trend_filter_blocked == 1

    def test_trade_count_reduction(self):
        """验证开启趋势过滤后交易次数下降。"""
        # 构造一个震荡市，均线走平或反向
        rows = []
        for i in range(10):
            # 奇数步产生 BUY 信号，但均线向下
            if i % 2 == 1:
                rows.append({"close": 100 + i, "ema_5": 110 - i, "sma_2": 110, "sma_5": 90, "rsi": 30, "open_time": f"t{i}"})
            else:
                rows.append({"close": 100 + i, "ema_5": 110 - i, "sma_2": 90, "sma_5": 110, "rsi": 50, "open_time": f"t{i}"})
        
        df = _make_df(rows)
        
        # 不开趋势过滤
        bt_off = _make_bt(enable_trend_filter=False)
        res_off = bt_off.run_on_dataframe(df)
        
        # 开趋势过滤
        bt_on = _make_bt(enable_trend_filter=True, trend_window=5, trend_slope_bars=1)
        res_on = bt_on.run_on_dataframe(df)
        
        assert res_on.trade_count < res_off.trade_count
        assert res_on.trend_filter_blocked > 0

    def test_strategy_consistency(self):
        """验证 StrikerV1Strategy 类的逻辑与回测引擎一致。"""
        params = {
            "short_window": 2, "long_window": 5, "rsi_period": 14,
            "buy_threshold": 35, "sell_threshold": 70,
            "enable_trend_filter": True, "trend_ma_type": "ema", "trend_window": 5, "trend_slope_bars": 1
        }
        strategy = StrikerV1Strategy(params=params)
        
        # 均线向下，拦截 BUY
        rows = [
            {"close": 100.0, "ema_5": 100.0, "sma_2": 90, "sma_5": 110, "rsi": 50, "close_time": "t0"},
            {"close": 105.0, "ema_5": 99.0, "sma_2": 110, "sma_5": 90, "rsi": 30, "close_time": "t1"},
        ]
        import json
        df = _make_df(rows)
        signal = strategy.generate_signal("TEST", df)
        extra = json.loads(signal["extra_json"])
        assert signal["signal_type"] == "HOLD"
        assert extra["trend_filter_passed"] is False
        assert extra["filter_reason"] == "TREND_FILTER_BLOCKED"

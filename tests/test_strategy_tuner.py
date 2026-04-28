from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from services.strategy_tuner import StrategyTuner


@pytest.fixture()
def tuner() -> StrategyTuner:
    """创建 StrategyTuner 测试实例。"""
    t = StrategyTuner()
    t.enabled = True
    t.volatility_high_threshold = 2.0
    t.volatility_low_threshold = 0.8
    return t


@pytest.fixture()
def baseline_params() -> dict:
    """基线策略参数。"""
    return {
        "short_window": 10,
        "long_window": 30,
        "rsi_period": 14,
        "buy_threshold": 35,
        "sell_threshold": 70,
    }


def _make_kline_df(closes: list[float], atr_pct: float = 1.0) -> pd.DataFrame:
    """生成模拟 K 线 DataFrame。

    根据给定的收盘价和 ATR 百分比构造 high/low 列，
    使 ATR 约等于 close * atr_pct / 100。

    Args:
        closes: 收盘价序列。
        atr_pct: 期望的 ATR 百分比。

    Returns:
        包含 open_time, open, high, low, close, volume, close_time 列的 DataFrame。
    """
    n = len(closes)
    half_range_pct = atr_pct / 100 / 2
    data = {
        "open_time": pd.date_range("2026-01-01", periods=n, freq="15min"),
        "open": closes,
        "high": [c * (1 + half_range_pct) for c in closes],
        "low": [c * (1 - half_range_pct) for c in closes],
        "close": closes,
        "volume": [1000.0] * n,
        "close_time": pd.date_range("2026-01-01", periods=n, freq="15min"),
    }
    return pd.DataFrame(data)


class TestComputeVolatility:
    """测试波动率计算。"""

    def test_normal_volatility(self, tuner: StrategyTuner) -> None:
        """正常波动率场景。"""
        closes = [100.0] * 30
        df = _make_kline_df(closes, atr_pct=1.2)
        vol = tuner.compute_volatility(df, period=14)
        assert vol is not None
        assert 0.5 < vol < 2.0

    def test_high_volatility(self, tuner: StrategyTuner) -> None:
        """高波动率场景。"""
        closes = [100.0] * 30
        df = _make_kline_df(closes, atr_pct=3.0)
        vol = tuner.compute_volatility(df, period=14)
        assert vol is not None
        assert vol > 2.0

    def test_low_volatility(self, tuner: StrategyTuner) -> None:
        """低波动率场景。"""
        closes = [100.0] * 30
        df = _make_kline_df(closes, atr_pct=0.5)
        vol = tuner.compute_volatility(df, period=14)
        assert vol is not None
        assert vol < 0.8

    def test_empty_df_returns_none(self, tuner: StrategyTuner) -> None:
        """空 DataFrame 返回 None。"""
        df = pd.DataFrame()
        vol = tuner.compute_volatility(df)
        assert vol is None

    def test_insufficient_data_returns_none(self, tuner: StrategyTuner) -> None:
        """数据不足时返回 None。"""
        closes = [100.0] * 5
        df = _make_kline_df(closes, atr_pct=1.0)
        vol = tuner.compute_volatility(df, period=14)
        assert vol is None

    def test_missing_columns_returns_none(self, tuner: StrategyTuner) -> None:
        """缺少必要列时返回 None。"""
        df = pd.DataFrame({"close": [100.0] * 30})
        vol = tuner.compute_volatility(df)
        assert vol is None


class TestClassifyVolatility:
    """测试波动率等级分类。"""

    def test_high_level(self, tuner: StrategyTuner) -> None:
        assert tuner.classify_volatility(2.5) == StrategyTuner.LEVEL_HIGH

    def test_normal_level(self, tuner: StrategyTuner) -> None:
        assert tuner.classify_volatility(1.2) == StrategyTuner.LEVEL_NORMAL

    def test_low_level(self, tuner: StrategyTuner) -> None:
        assert tuner.classify_volatility(0.5) == StrategyTuner.LEVEL_LOW

    def test_none_returns_normal(self, tuner: StrategyTuner) -> None:
        assert tuner.classify_volatility(None) == StrategyTuner.LEVEL_NORMAL

    def test_boundary_high(self, tuner: StrategyTuner) -> None:
        """边界值：等于阈值不算 HIGH。"""
        assert tuner.classify_volatility(2.0) == StrategyTuner.LEVEL_NORMAL

    def test_boundary_low(self, tuner: StrategyTuner) -> None:
        """边界值：等于阈值不算 LOW。"""
        assert tuner.classify_volatility(0.8) == StrategyTuner.LEVEL_NORMAL


class TestAdjustParams:
    """测试策略参数调整。"""

    def test_normal_no_change(self, tuner: StrategyTuner, baseline_params: dict) -> None:
        """NORMAL 等级不调整参数。"""
        result = tuner.adjust_params(baseline_params, StrategyTuner.LEVEL_NORMAL)
        assert result["short_window"] == 10
        assert result["long_window"] == 30
        assert result["buy_threshold"] == 35
        assert result["sell_threshold"] == 70
        assert result["_tuned"] is False

    def test_high_volatility_adjusts_shorter(self, tuner: StrategyTuner, baseline_params: dict) -> None:
        """HIGH 等级：窗口缩短，阈值更宽。"""
        result = tuner.adjust_params(baseline_params, StrategyTuner.LEVEL_HIGH)
        assert result["short_window"] == 7  # floor(10 * 0.7) = 7
        assert result["long_window"] == 21  # floor(30 * 0.7) = 21
        assert result["buy_threshold"] == 40  # 35 + 5
        assert result["sell_threshold"] == 65  # 70 - 5
        assert result["_tuned"] is True
        assert result["_volatility_level"] == "HIGH"

    def test_low_volatility_adjusts_longer(self, tuner: StrategyTuner, baseline_params: dict) -> None:
        """LOW 等级：窗口延长，阈值更窄。"""
        result = tuner.adjust_params(baseline_params, StrategyTuner.LEVEL_LOW)
        assert result["short_window"] == 13  # floor(10 * 1.3) = 13
        assert result["long_window"] == 39  # floor(30 * 1.3) = 39
        assert result["buy_threshold"] == 30  # 35 - 5
        assert result["sell_threshold"] == 75  # 70 + 5
        assert result["_tuned"] is True

    def test_min_short_window_guard(self, tuner: StrategyTuner) -> None:
        """short_window 不低于最小值 3。"""
        params = {"short_window": 3, "long_window": 10, "rsi_period": 14, "buy_threshold": 35, "sell_threshold": 70}
        result = tuner.adjust_params(params, StrategyTuner.LEVEL_HIGH)
        assert result["short_window"] >= StrategyTuner.MIN_SHORT_WINDOW

    def test_long_window_gap_guard(self, tuner: StrategyTuner) -> None:
        """long_window >= short_window + MIN_LONG_WINDOW_GAP。"""
        params = {"short_window": 5, "long_window": 6, "rsi_period": 14, "buy_threshold": 35, "sell_threshold": 70}
        result = tuner.adjust_params(params, StrategyTuner.LEVEL_HIGH)
        assert result["long_window"] >= result["short_window"] + StrategyTuner.MIN_LONG_WINDOW_GAP

    def test_buy_threshold_clamp(self, tuner: StrategyTuner) -> None:
        """buy_threshold 限制在 [20, 45]。"""
        params = {"short_window": 10, "long_window": 30, "rsi_period": 14, "buy_threshold": 44, "sell_threshold": 70}
        result = tuner.adjust_params(params, StrategyTuner.LEVEL_HIGH)
        assert result["buy_threshold"] <= StrategyTuner.BUY_THRESHOLD_MAX

    def test_sell_threshold_clamp(self, tuner: StrategyTuner) -> None:
        """sell_threshold 限制在 [55, 85]。"""
        params = {"short_window": 10, "long_window": 30, "rsi_period": 14, "buy_threshold": 35, "sell_threshold": 56}
        result = tuner.adjust_params(params, StrategyTuner.LEVEL_HIGH)
        assert result["sell_threshold"] >= StrategyTuner.SELL_THRESHOLD_MIN

    def test_rsi_period_unchanged(self, tuner: StrategyTuner, baseline_params: dict) -> None:
        """rsi_period 始终不变。"""
        for level in [StrategyTuner.LEVEL_HIGH, StrategyTuner.LEVEL_LOW, StrategyTuner.LEVEL_NORMAL]:
            result = tuner.adjust_params(baseline_params, level)
            assert result["rsi_period"] == 14

    def test_original_params_preserved(self, tuner: StrategyTuner, baseline_params: dict) -> None:
        """调整后保留原始参数备份。"""
        result = tuner.adjust_params(baseline_params, StrategyTuner.LEVEL_HIGH)
        assert "_original_params" in result
        assert result["_original_params"]["short_window"] == 10
        assert result["_original_params"]["long_window"] == 30


class TestComputeAverageVolatility:
    """测试多交易对平均波动率。"""

    def test_multiple_symbols(self, tuner: StrategyTuner) -> None:
        """多个交易对的平均波动率计算。"""
        df_map = {
            "BTCUSDT": _make_kline_df([50000.0] * 30, atr_pct=1.5),
            "ETHUSDT": _make_kline_df([3000.0] * 30, atr_pct=2.5),
        }
        result = tuner.compute_average_volatility(df_map)
        assert result["sample_count"] == 2
        assert result["avg_atr_pct"] is not None
        assert result["volatility_level"] in {"HIGH", "NORMAL", "LOW"}

    def test_empty_map(self, tuner: StrategyTuner) -> None:
        """空映射返回 NORMAL。"""
        result = tuner.compute_average_volatility({})
        assert result["volatility_level"] == StrategyTuner.LEVEL_NORMAL
        assert result["sample_count"] == 0

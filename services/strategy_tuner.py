from __future__ import annotations

import logging
import math
from typing import Any

import pandas as pd

from utils.config_loader import get_bool_env, get_float_env, load_project_env


class StrategyTuner:
    """根据市场波动率动态调整策略参数。

    通过计算 K 线数据的 ATR%（Average True Range / close × 100）衡量市场波动性，
    并根据波动率等级（HIGH / NORMAL / LOW）自动调整 short_window、long_window、
    buy_threshold、sell_threshold 等策略参数。

    波动率等级判定规则：
        - HIGH:   atr_pct > volatility_high_threshold
        - LOW:    atr_pct < volatility_low_threshold
        - NORMAL: 其他

    参数调整规则：
        - HIGH: 窗口 × 0.7 (更敏感)，buy_threshold + 5，sell_threshold - 5
        - LOW:  窗口 × 1.3 (更稳健)，buy_threshold - 5，sell_threshold + 5
        - NORMAL: 保持 baseline 不变
    """

    LEVEL_HIGH = "HIGH"
    LEVEL_NORMAL = "NORMAL"
    LEVEL_LOW = "LOW"

    # 窗口参数的安全下限
    MIN_SHORT_WINDOW = 3
    MIN_LONG_WINDOW_GAP = 2  # long_window >= short_window + gap

    # 阈值参数的安全范围
    BUY_THRESHOLD_MIN = 20
    BUY_THRESHOLD_MAX = 45
    SELL_THRESHOLD_MIN = 55
    SELL_THRESHOLD_MAX = 85

    def __init__(self) -> None:
        load_project_env()

        self.logger = logging.getLogger(self.__class__.__name__)
        if not self.logger.handlers:
            logging.basicConfig(
                level=logging.INFO,
                format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
            )

        self.enabled = get_bool_env("ENABLE_STRATEGY_TUNING", False)
        self.volatility_high_threshold = get_float_env("VOLATILITY_HIGH_THRESHOLD", 2.0)
        self.volatility_low_threshold = get_float_env("VOLATILITY_LOW_THRESHOLD", 0.8)

    @staticmethod
    def compute_atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
        """计算 Average True Range (ATR)。

        Args:
            df: 包含 high, low, close 列的 DataFrame。
            period: ATR 计算周期，默认 14。

        Returns:
            ATR 的 pandas Series。
        """
        high = df["high"]
        low = df["low"]
        close = df["close"]
        prev_close = close.shift(1)

        tr1 = high - low
        tr2 = (high - prev_close).abs()
        tr3 = (low - prev_close).abs()

        true_range = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
        atr = true_range.rolling(window=period, min_periods=period).mean()
        return atr

    def compute_volatility(self, df: pd.DataFrame, period: int = 14) -> float | None:
        """计算市场波动率（ATR%）。

        使用 ATR / close × 100 衡量波动率，取最新一根 K 线的值。

        Args:
            df: 包含 high, low, close 列的 DataFrame。
            period: ATR 计算周期，默认 14。

        Returns:
            ATR 百分比值，或 None（数据不足时）。
        """
        if df is None or df.empty:
            return None

        required_cols = {"high", "low", "close"}
        if not required_cols.issubset(df.columns):
            self.logger.warning("compute_volatility: missing columns %s", required_cols - set(df.columns))
            return None

        if len(df) < period + 1:
            self.logger.debug("compute_volatility: insufficient data rows=%d period=%d", len(df), period)
            return None

        atr = self.compute_atr(df, period=period)
        latest_atr = atr.iloc[-1]
        latest_close = df["close"].iloc[-1]

        if pd.isna(latest_atr) or pd.isna(latest_close) or latest_close <= 0:
            return None

        atr_pct = (latest_atr / latest_close) * 100
        return float(atr_pct)

    def classify_volatility(self, atr_pct: float | None) -> str:
        """根据 ATR% 判断波动率等级。

        Args:
            atr_pct: ATR 百分比值。

        Returns:
            波动率等级：HIGH / NORMAL / LOW。
        """
        if atr_pct is None:
            return self.LEVEL_NORMAL

        if atr_pct > self.volatility_high_threshold:
            return self.LEVEL_HIGH
        if atr_pct < self.volatility_low_threshold:
            return self.LEVEL_LOW
        return self.LEVEL_NORMAL

    def compute_average_volatility(
        self,
        df_map: dict[str, pd.DataFrame],
        period: int = 14,
    ) -> dict[str, Any]:
        """计算多个交易对的平均波动率。

        Args:
            df_map: 交易对到 DataFrame 的映射（已包含 high, low, close）。
            period: ATR 计算周期。

        Returns:
            包含 avg_atr_pct、volatility_level、各交易对波动率详情的字典。
        """
        volatilities: dict[str, float] = {}
        for symbol, df in df_map.items():
            atr_pct = self.compute_volatility(df, period=period)
            if atr_pct is not None:
                volatilities[symbol] = atr_pct

        if not volatilities:
            return {
                "avg_atr_pct": None,
                "volatility_level": self.LEVEL_NORMAL,
                "symbol_volatilities": {},
                "sample_count": 0,
            }

        avg_atr_pct = sum(volatilities.values()) / len(volatilities)
        level = self.classify_volatility(avg_atr_pct)

        return {
            "avg_atr_pct": round(avg_atr_pct, 4),
            "volatility_level": level,
            "symbol_volatilities": {k: round(v, 4) for k, v in volatilities.items()},
            "sample_count": len(volatilities),
        }

    def adjust_params(
        self,
        baseline_params: dict[str, Any],
        volatility_level: str,
    ) -> dict[str, Any]:
        """根据波动率等级调整策略参数。

        Args:
            baseline_params: 数据库中的原始策略参数（baseline）。
            volatility_level: 波动率等级（HIGH / NORMAL / LOW）。

        Returns:
            调整后的策略参数字典，包含 _tuned 标记和原始参数备份。
        """
        params = dict(baseline_params)

        if volatility_level == self.LEVEL_NORMAL:
            params["_tuned"] = False
            params["_volatility_level"] = volatility_level
            return params

        short_window = int(params.get("short_window", 10))
        long_window = int(params.get("long_window", 30))
        rsi_period = int(params.get("rsi_period", 14))
        buy_threshold = float(params.get("buy_threshold", 35))
        sell_threshold = float(params.get("sell_threshold", 70))

        # 保存原始值用于日志
        original = {
            "short_window": short_window,
            "long_window": long_window,
            "buy_threshold": buy_threshold,
            "sell_threshold": sell_threshold,
        }

        if volatility_level == self.LEVEL_HIGH:
            # 高波动：更短窗口，更宽阈值
            short_window = max(self.MIN_SHORT_WINDOW, int(math.floor(short_window * 0.7)))
            long_window = int(math.floor(long_window * 0.7))
            buy_threshold = buy_threshold + 5
            sell_threshold = sell_threshold - 5
        elif volatility_level == self.LEVEL_LOW:
            # 低波动：更长窗口，更窄阈值
            short_window = int(math.floor(short_window * 1.3))
            long_window = int(math.floor(long_window * 1.3))
            buy_threshold = buy_threshold - 5
            sell_threshold = sell_threshold + 5

        # 安全边界保护
        short_window = max(self.MIN_SHORT_WINDOW, short_window)
        long_window = max(short_window + self.MIN_LONG_WINDOW_GAP, long_window)
        buy_threshold = max(self.BUY_THRESHOLD_MIN, min(self.BUY_THRESHOLD_MAX, buy_threshold))
        sell_threshold = max(self.SELL_THRESHOLD_MIN, min(self.SELL_THRESHOLD_MAX, sell_threshold))

        params["short_window"] = short_window
        params["long_window"] = long_window
        params["rsi_period"] = rsi_period
        params["buy_threshold"] = buy_threshold
        params["sell_threshold"] = sell_threshold
        params["_tuned"] = True
        params["_volatility_level"] = volatility_level
        params["_original_params"] = original

        self.logger.info(
            "Strategy params adjusted | level=%s original=%s adjusted={short_window=%d, "
            "long_window=%d, buy_threshold=%.1f, sell_threshold=%.1f}",
            volatility_level,
            original,
            short_window,
            long_window,
            buy_threshold,
            sell_threshold,
        )

        return params

from __future__ import annotations

import logging
from typing import Any

import pandas as pd

from strategy.base_strategy import BaseStrategy


class StrikerV1Strategy(BaseStrategy):
    """Minimal SMA + RSI strategy for single-symbol signal generation."""

    strategy_code = "striker_v1"

    def __init__(self, params: dict[str, Any] | None = None) -> None:
        super().__init__(params=params)
        self.logger = logging.getLogger(self.__class__.__name__)
        if not self.logger.handlers:
            logging.basicConfig(
                level=logging.INFO,
                format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
            )

        self.short_window = int(self.params.get("short_window", 10))
        self.long_window = int(self.params.get("long_window", 30))
        self.rsi_period = int(self.params.get("rsi_period", 14))
        self.buy_threshold = float(self.params.get("buy_threshold", 35))
        self.sell_threshold = float(self.params.get("sell_threshold", 70))

        self.short_sma_col = f"sma_{self.short_window}"
        self.long_sma_col = f"sma_{self.long_window}"
        self.rsi_col = "rsi"

        # 趋势过滤参数
        self.enable_trend_filter = self.params.get("enable_trend_filter", False)
        self.trend_ma_type = self.params.get("trend_ma_type", "ema")
        self.trend_window = int(self.params.get("trend_window", 200))
        self.trend_slope_bars = int(self.params.get("trend_slope_bars", 5))
        self.trend_col = f"{self.trend_ma_type}_{self.trend_window}"

        # ADX 震荡过滤参数
        self.enable_adx_filter = self.params.get("enable_adx_filter", False)
        self.adx_period = int(self.params.get("adx_period", 14))
        self.min_adx = float(self.params.get("min_adx", 20))
        self.adx_col = "adx"

    @staticmethod
    def _to_float_or_none(value: Any) -> float | None:
        try:
            if value is None or pd.isna(value):
                return None
            return float(value)
        except Exception:
            return None

    def _build_hold_signal(
        self,
        symbol: str,
        signal_price: float | None,
        reason: str,
        latest_short_sma: float | None = None,
        latest_long_sma: float | None = None,
        latest_rsi: float | None = None,
        extra_info: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        extra = {
            "reason": reason,
            "short_window": self.short_window,
            "long_window": self.long_window,
            "rsi_period": self.rsi_period,
            "buy_threshold": self.buy_threshold,
            "sell_threshold": self.sell_threshold,
            "latest_short_sma": latest_short_sma,
            "latest_long_sma": latest_long_sma,
            "latest_rsi": latest_rsi,
        }
        if extra_info:
            extra.update(extra_info)
        return self.build_signal(
            symbol=symbol,
            signal_type="HOLD",
            signal_price=signal_price,
            extra=extra,
        )

    def generate_signal(self, symbol: str, df: pd.DataFrame) -> dict[str, Any]:
        """
        Generate BUY/SELL/HOLD signal for one symbol based on latest SMA and RSI values.
        """
        try:
            if not self.validate_dataframe(df):
                self.logger.warning("Invalid dataframe for symbol=%s, return HOLD.", symbol)
                return self._build_hold_signal(
                    symbol=symbol,
                    signal_price=None,
                    reason="invalid_dataframe",
                )

            required_cols = ["close", self.short_sma_col, self.long_sma_col, self.rsi_col]
            if self.enable_trend_filter:
                required_cols.append(self.trend_col)
            if self.enable_adx_filter:
                required_cols.append(self.adx_col)

            missing_cols = [col for col in required_cols if col not in df.columns]
            if missing_cols:
                self.logger.warning(
                    "Missing columns for symbol=%s: %s, return HOLD.",
                    symbol,
                    missing_cols,
                )
                latest_close = self._to_float_or_none(df["close"].iloc[-1]) if "close" in df.columns else None
                return self._build_hold_signal(
                    symbol=symbol,
                    signal_price=latest_close,
                    reason=f"missing_columns:{','.join(missing_cols)}",
                )

            latest = self.get_latest_row(df)
            if latest is None:
                self.logger.warning("Latest row unavailable for symbol=%s, return HOLD.", symbol)
                return self._build_hold_signal(
                    symbol=symbol,
                    signal_price=None,
                    reason="latest_row_unavailable",
                )

            latest_close = self._to_float_or_none(latest.get("close"))
            latest_short_sma = self._to_float_or_none(latest.get(self.short_sma_col))
            latest_long_sma = self._to_float_or_none(latest.get(self.long_sma_col))
            latest_rsi = self._to_float_or_none(latest.get(self.rsi_col))
            latest_time = latest.get("close_time") or latest.get("open_time")

            if latest_close is None:
                self.logger.warning("Latest close is invalid for symbol=%s, return HOLD.", symbol)
                return self._build_hold_signal(
                    symbol=symbol,
                    signal_price=None,
                    reason="invalid_latest_close",
                    latest_short_sma=latest_short_sma,
                    latest_long_sma=latest_long_sma,
                    latest_rsi=latest_rsi,
                )

            if latest_short_sma is None or latest_long_sma is None or latest_rsi is None:
                self.logger.info(
                    "Indicators not ready for symbol=%s short=%s long=%s rsi=%s, return HOLD.",
                    symbol,
                    latest_short_sma,
                    latest_long_sma,
                    latest_rsi,
                )
                return self._build_hold_signal(
                    symbol=symbol,
                    signal_price=latest_close,
                    reason="indicator_not_ready",
                    latest_short_sma=latest_short_sma,
                    latest_long_sma=latest_long_sma,
                    latest_rsi=latest_rsi,
                )

            if latest_short_sma > latest_long_sma and latest_rsi <= self.buy_threshold:
                signal_type = "BUY"
            elif latest_short_sma < latest_long_sma and latest_rsi >= self.sell_threshold:
                signal_type = "SELL"
            else:
                signal_type = "HOLD"

            # ── 过滤逻辑 ──
            trend_filter_passed = True
            adx_filter_passed = True
            filter_reason = None
            trend_val = None
            adx_val = None

            if signal_type in ("BUY", "SELL"):
                # 1. 趋势过滤
                if self.enable_trend_filter:
                    trend_val = self._to_float_or_none(latest.get(self.trend_col))
                    trend_prev = None
                    if len(df) > self.trend_slope_bars:
                        trend_prev = self._to_float_or_none(df.iloc[-(self.trend_slope_bars + 1)].get(self.trend_col))

                    if trend_val is None or trend_prev is None:
                        trend_filter_passed = False
                        filter_reason = "TREND_MA_NOT_READY"
                    else:
                        if signal_type == "BUY":
                            if latest_close <= trend_val or trend_val <= trend_prev:
                                trend_filter_passed = False
                                filter_reason = "TREND_FILTER_BLOCKED"
                        elif signal_type == "SELL":
                            if latest_close >= trend_val or trend_val >= trend_prev:
                                trend_filter_passed = False
                                filter_reason = "TREND_FILTER_BLOCKED"

                # 2. ADX 过滤
                if trend_filter_passed and self.enable_adx_filter:
                    adx_val = self._to_float_or_none(latest.get(self.adx_col))
                    if adx_val is None:
                        adx_filter_passed = False
                        filter_reason = "ADX_NOT_READY"
                    elif adx_val < self.min_adx:
                        adx_filter_passed = False
                        filter_reason = "ADX_FILTER_BLOCKED"

                if not trend_filter_passed or not adx_filter_passed:
                    self.logger.info(
                        "Signal %s blocked by filter: reason=%s trend=%s adx=%s",
                        signal_type, filter_reason, trend_val, adx_val
                    )
                    signal_type = "HOLD"

            extra = {
                "short_window": self.short_window,
                "long_window": self.long_window,
                "rsi_period": self.rsi_period,
                "buy_threshold": self.buy_threshold,
                "sell_threshold": self.sell_threshold,
                "latest_short_sma": latest_short_sma,
                "latest_long_sma": latest_long_sma,
                "latest_rsi": latest_rsi,
                "trend_filter_passed": trend_filter_passed,
                "adx_filter_passed": adx_filter_passed,
                "filter_reason": filter_reason,
                "ema_trend_value": trend_val,
                "adx_value": adx_val,
            }

            signal = self.build_signal(
                symbol=symbol,
                signal_type=signal_type,
                signal_price=latest_close,
                signal_time=latest_time,
                extra=extra,
            )

            self.logger.info(
                "Signal generated symbol=%s signal=%s price=%s trend_pass=%s adx_pass=%s reason=%s",
                symbol, signal_type, latest_close,
                trend_filter_passed, adx_filter_passed, filter_reason
            )
            return signal

        except Exception as exc:
            self.logger.exception("generate_signal failed for symbol=%s: %s", symbol, exc)
            return self._build_hold_signal(
                symbol=symbol,
                signal_price=None,
                reason=f"exception:{exc}",
            )


# Backward-compatible alias for existing imports.
StrikerV1 = StrikerV1Strategy

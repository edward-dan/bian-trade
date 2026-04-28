from __future__ import annotations

import logging
from typing import Any, Mapping

import pandas as pd


class IndicatorEngine:
    """Convert Binance raw klines into DataFrame and enrich technical indicators."""

    REQUIRED_COLUMNS = ["open_time", "open", "high", "low", "close", "volume", "close_time"]
    KLINE_COLUMNS = [
        "open_time",
        "open",
        "high",
        "low",
        "close",
        "volume",
        "close_time",
        "quote_asset_volume",
        "number_of_trades",
        "taker_buy_base_asset_volume",
        "taker_buy_quote_asset_volume",
        "ignore",
    ]

    def __init__(self, logger: logging.Logger | None = None) -> None:
        self.logger = logger or logging.getLogger(self.__class__.__name__)
        if not self.logger.handlers:
            logging.basicConfig(
                level=logging.INFO,
                format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
            )

    def klines_to_dataframe(self, klines: list[list[Any]]) -> pd.DataFrame:
        """Convert Binance raw kline list to normalized DataFrame."""
        if not klines:
            self.logger.warning("klines_to_dataframe received empty klines.")
            return pd.DataFrame(columns=self.REQUIRED_COLUMNS)

        width = min(len(self.KLINE_COLUMNS), len(klines[0]))
        df = pd.DataFrame(klines, columns=self.KLINE_COLUMNS[:width]).copy()

        for col in self.REQUIRED_COLUMNS:
            if col not in df.columns:
                df[col] = pd.NA

        df["open_time"] = pd.to_datetime(df["open_time"], unit="ms", errors="coerce")
        df["close_time"] = pd.to_datetime(df["close_time"], unit="ms", errors="coerce")

        for col in ["open", "high", "low", "close", "volume"]:
            df[col] = pd.to_numeric(df[col], errors="coerce")

        df = df[self.REQUIRED_COLUMNS].sort_values("open_time", ascending=True).reset_index(drop=True)

        self.logger.debug("Converted klines to DataFrame rows=%d", len(df))
        return df

    def validate_dataframe(self, df: pd.DataFrame) -> bool:
        """Validate DataFrame has required fields and non-empty rows."""
        if df is None or df.empty:
            self.logger.warning("validate_dataframe failed: dataframe is empty.")
            return False

        missing = [c for c in self.REQUIRED_COLUMNS if c not in df.columns]
        if missing:
            self.logger.warning("validate_dataframe failed: missing columns=%s", missing)
            return False

        return True

    def add_sma(self, df: pd.DataFrame, period: int, column_name: str | None = None) -> pd.DataFrame:
        """Add Simple Moving Average column."""
        if period <= 0:
            raise ValueError("period must be > 0")

        out = df.copy()
        col = column_name or f"sma_{period}"
        out[col] = out["close"].rolling(window=period, min_periods=period).mean()
        self.logger.debug("Added SMA column=%s period=%d", col, period)
        return out

    def add_ema(self, df: pd.DataFrame, period: int, column_name: str | None = None) -> pd.DataFrame:
        """Add Exponential Moving Average column."""
        if period <= 0:
            raise ValueError("period must be > 0")

        out = df.copy()
        col = column_name or f"ema_{period}"
        out[col] = out["close"].ewm(span=period, adjust=False).mean()
        self.logger.debug("Added EMA column=%s period=%d", col, period)
        return out

    def add_rsi(self, df: pd.DataFrame, period: int = 14, column_name: str = "rsi") -> pd.DataFrame:
        """Add RSI column."""
        if period <= 0:
            raise ValueError("period must be > 0")

        out = df.copy()
        delta = out["close"].diff()

        gain = delta.clip(lower=0)
        loss = -delta.clip(upper=0)

        avg_gain = gain.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
        avg_loss = loss.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()

        rs = avg_gain / avg_loss
        rsi = 100 - (100 / (1 + rs))

        # Handle zero-loss / flat-market edge cases explicitly.
        rsi = rsi.where(~((avg_loss == 0) & (avg_gain > 0)), 100.0)
        rsi = rsi.where(~((avg_loss == 0) & (avg_gain == 0)), 50.0)

        out[column_name] = rsi

        self.logger.debug("Added RSI column=%s period=%d", column_name, period)
        return out

    def add_adx(self, df: pd.DataFrame, period: int = 14, column_name: str = "adx") -> pd.DataFrame:
        """Add ADX (Average Directional Index) column."""
        if period <= 0:
            raise ValueError("period must be > 0")

        out = df.copy()
        high = out["high"]
        low = out["low"]
        close = out["close"]

        # 1. TR (True Range)
        tr1 = high - low
        tr2 = (high - close.shift(1)).abs()
        tr3 = (low - close.shift(1)).abs()
        tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)

        # 2. DM (Directional Movement)
        up_move = high.diff()
        down_move = low.shift(1) - low
        
        plus_dm = up_move.where((up_move > down_move) & (up_move > 0), 0.0)
        minus_dm = down_move.where((down_move > up_move) & (down_move > 0), 0.0)

        # 3. Smoothing (Wilder's smoothing approx with EWM)
        alpha = 1 / period
        atr = tr.ewm(alpha=alpha, min_periods=period, adjust=False).mean()
        plus_di = 100 * plus_dm.ewm(alpha=alpha, min_periods=period, adjust=False).mean() / atr
        minus_di = 100 * minus_dm.ewm(alpha=alpha, min_periods=period, adjust=False).mean() / atr

        # 4. DX and ADX
        dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di)
        # Handle division by zero
        dx = dx.fillna(0.0)
        
        out[column_name] = dx.ewm(alpha=alpha, min_periods=period, adjust=False).mean()
        
        self.logger.debug("Added ADX column=%s period=%d", column_name, period)
        return out

    def enrich_indicators(self, df: pd.DataFrame, params: dict[str, Any] | None = None) -> pd.DataFrame:
        """Enrich DataFrame with default/custom indicators."""
        if not self.validate_dataframe(df):
            return df.copy()

        p = params or {}
        short_window = p.get("short_window")
        long_window = p.get("long_window")
        rsi_period = int(p.get("rsi_period", 14))

        out = df.copy()

        if short_window is not None and long_window is not None:
            sw = int(short_window)
            lw = int(long_window)
            out = self.add_sma(out, period=sw, column_name=f"sma_{sw}")
            out = self.add_sma(out, period=lw, column_name=f"sma_{lw}")
            out = self.add_rsi(out, period=rsi_period, column_name="rsi")
        else:
            out = self.add_sma(out, period=10, column_name="sma_10")
            out = self.add_sma(out, period=30, column_name="sma_30")
            out = self.add_ema(out, period=10, column_name="ema_10")
            out = self.add_rsi(out, period=14, column_name="rsi")

        self.logger.debug("Indicators enriched rows=%d", len(out))
        return out

    def process_symbol_klines(
        self, klines: list[list[Any]], params: dict[str, Any] | None = None
    ) -> pd.DataFrame:
        """Process one symbol raw klines into enriched DataFrame."""
        df = self.klines_to_dataframe(klines)
        if not self.validate_dataframe(df):
            self.logger.warning("process_symbol_klines skipped: invalid dataframe.")
            return pd.DataFrame(columns=self.REQUIRED_COLUMNS)
        return self.enrich_indicators(df, params=params)

    def process_multi_symbol_klines(
        self,
        data_map: Mapping[str, Mapping[str, Any]],
        params: dict[str, Any] | None = None,
    ) -> dict[str, pd.DataFrame]:
        """Process multi-symbol kline payload from MarketService."""
        result: dict[str, pd.DataFrame] = {}
        total = len(data_map)
        success_count = 0
        skipped_count = 0

        for symbol, payload in data_map.items():
            is_success = bool(payload.get("success"))
            klines = payload.get("data") or []

            if not is_success or not klines:
                skipped_count += 1
                self.logger.warning(
                    "Skip symbol=%s success=%s error=%s",
                    symbol,
                    is_success,
                    payload.get("error"),
                )
                continue

            df = self.process_symbol_klines(klines=klines, params=params)
            if self.validate_dataframe(df):
                result[symbol] = df
                success_count += 1
            else:
                skipped_count += 1

        self.logger.info(
            "process_multi_symbol_klines done total=%d success=%d skipped=%d",
            total,
            success_count,
            skipped_count,
        )
        return result

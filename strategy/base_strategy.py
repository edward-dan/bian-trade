from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
import json
import logging
from typing import Any

import pandas as pd


class BaseStrategy(ABC):
    """Abstract base class for all trading strategies."""

    VALID_SIGNAL_TYPES = {"BUY", "SELL", "HOLD"}

    def __init__(self, params: dict[str, Any] | None = None) -> None:
        self.params: dict[str, Any] = params or {}
        self.logger = logging.getLogger(self.__class__.__name__)
        if not self.logger.handlers:
            logging.basicConfig(
                level=logging.INFO,
                format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
            )

        strategy_code = getattr(self, "strategy_code", None)
        if not strategy_code or not isinstance(strategy_code, str):
            raise ValueError(
                f"{self.__class__.__name__} must define class attribute 'strategy_code' as non-empty string."
            )
        self.strategy_code: str = strategy_code

    def build_signal(
        self,
        symbol: str,
        signal_type: str,
        signal_price: float | None = None,
        signal_time: str | datetime | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """
        Build normalized signal payload.

        signal_type must be one of BUY/SELL/HOLD.
        """
        normalized_type = str(signal_type).upper().strip()
        if normalized_type not in self.VALID_SIGNAL_TYPES:
            raise ValueError(f"Invalid signal_type: {signal_type}. Must be one of {self.VALID_SIGNAL_TYPES}")

        if signal_time is None:
            signal_time_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        elif isinstance(signal_time, datetime):
            signal_time_str = signal_time.strftime("%Y-%m-%d %H:%M:%S")
        else:
            signal_time_str = str(signal_time)

        signal: dict[str, Any] = {
            "symbol": symbol,
            "strategy_code": self.strategy_code,
            "signal_type": normalized_type,
            "signal_price": float(signal_price) if signal_price is not None else None,
            "signal_time": signal_time_str,
            "extra_json": json.dumps(extra or {}, ensure_ascii=False),
        }
        return signal

    def validate_dataframe(self, df: pd.DataFrame | None) -> bool:
        """Validate DataFrame input for strategy calculation."""
        if df is None or df.empty:
            self.logger.warning("Invalid dataframe: dataframe is empty.")
            return False
        if "close" not in df.columns:
            self.logger.warning("Invalid dataframe: missing required column 'close'.")
            return False
        return True

    def get_latest_row(self, df: pd.DataFrame | None) -> pd.Series | None:
        """Get latest row from DataFrame, or None if invalid."""
        if not self.validate_dataframe(df):
            return None
        return df.iloc[-1]

    @abstractmethod
    def generate_signal(self, symbol: str, df: pd.DataFrame) -> dict[str, Any]:
        """
        Generate a normalized signal dict for one symbol based on indicator DataFrame.
        Must return dict from build_signal().
        """
        raise NotImplementedError

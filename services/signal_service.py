from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Any

from db.database import Database
from services.strategy_config_service import StrategyConfigService
from strategy.striker_v1 import StrikerV1Strategy
from utils.config_loader import get_env, load_project_env


class SignalService:
    """Load strategy config, generate signals, and persist them."""

    def __init__(
        self,
        db: Database | None = None,
        default_strategy_code: str | None = None,
    ) -> None:
        load_project_env()

        self.db = db or Database()
        self.config_service = StrategyConfigService(self.db)
        self.default_strategy_code = (
            default_strategy_code
            or str(get_env("DEFAULT_STRATEGY_CODE", "striker_v1"))
        ).strip()
        self.order_mode = str(get_env("ORDER_MODE", "signal_only")).strip().lower()

        self.logger = logging.getLogger(self.__class__.__name__)
        if not self.logger.handlers:
            logging.basicConfig(
                level=logging.INFO,
                format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
            )

    def load_strategy_config(self, strategy_code: str | None = None) -> dict[str, Any] | None:
        """Load enabled strategy config from strategy_config."""
        code = (strategy_code or self.default_strategy_code).strip()

        row = self.config_service.load_config(
            strategy_code=code,
            order_mode=self.order_mode,
        )

        if row:
            self.logger.info(
                "Strategy config loaded: strategy_code=%s status=%s version=%s",
                code,
                row.get("status"),
                row.get("strategy_version"),
            )
            return row

        self.logger.info("Strategy config not found or disabled: strategy_code=%s", code)
        if self.order_mode == "live":
            raise RuntimeError(
                f"No live_enabled strategy config found for {code}; live mode refuses default fallback."
            )
        return None

    def parse_strategy_params(self, params_json: str | None) -> dict[str, Any]:
        """Parse params_json into dict."""
        if not params_json:
            return {}
        try:
            data = json.loads(params_json)
            return data if isinstance(data, dict) else {}
        except Exception as exc:
            self.logger.warning("Invalid params_json, fallback to {}: %s", exc)
            return {}

    def build_strategy(self, strategy_code: str | None = None) -> StrikerV1Strategy:
        """Build strategy instance. Current version supports striker_v1 only."""
        code = (strategy_code or self.default_strategy_code).strip().lower()
        if code != "striker_v1":
            raise ValueError(f"Unsupported strategy_code: {code}")

        cfg = self.load_strategy_config(code)
        if cfg is None and self.order_mode in {"paper", "live"}:
            raise RuntimeError(
                f"No eligible strategy config for {code} in mode={self.order_mode}; fallback is disabled."
            )

        params: dict[str, Any] = {}
        if cfg:
            params = self.config_service.row_to_params(cfg)

        strategy = StrikerV1Strategy(params=params)
        self.logger.info("Strategy built: strategy_code=%s", strategy.strategy_code)
        return strategy

    def _generate_signal_with_strategy(
        self,
        strategy: StrikerV1Strategy,
        symbol: str,
        df: Any,
    ) -> dict[str, Any]:
        try:
            signal = strategy.generate_signal(symbol=symbol, df=df)
            
            # 去重保护：防止同一根 K 线重复生成可执行订单
            signal_type = signal.get("signal_type")
            if signal_type in {"BUY", "SELL"}:
                signal_time = signal.get("signal_time")
                if signal_time:
                    sql = """
                    SELECT 1 FROM trade_signal 
                    WHERE symbol = ? AND strategy_code = ? AND signal_time = ? AND signal_type = ?
                    LIMIT 1
                    """
                    params = (symbol, strategy.strategy_code, signal_time, signal_type)
                    if self.db.query_one(sql, params):
                        self.logger.info(
                            "Duplicate signal detected symbol=%s time=%s type=%s, converting to HOLD", 
                            symbol, signal_time, signal_type
                        )
                        signal["signal_type"] = "HOLD"
                        extra = json.loads(signal.get("extra_json", "{}"))
                        extra["reason"] = "duplicate_signal"
                        signal["extra_json"] = json.dumps(extra)

            self.logger.debug(
                "Signal generated: symbol=%s strategy=%s signal_type=%s",
                symbol,
                signal.get("strategy_code"),
                signal.get("signal_type"),
            )
            return signal
        except Exception as exc:
            self.logger.exception("Generate signal failed: symbol=%s error=%s", symbol, exc)
            fallback_strategy = StrikerV1Strategy(params={})
            return fallback_strategy.build_signal(
                symbol=symbol,
                signal_type="HOLD",
                signal_price=None,
                signal_time=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                extra={"reason": f"generate_signal_error:{exc}"},
            )

    def generate_signal_for_symbol(
        self,
        symbol: str,
        df: Any,
        strategy_code: str | None = None,
    ) -> dict[str, Any]:
        """Generate one signal for one symbol."""
        strategy = self.build_strategy(strategy_code=strategy_code)
        return self._generate_signal_with_strategy(strategy=strategy, symbol=symbol, df=df)

    def generate_signals_for_all(
        self,
        data_map: dict[str, Any],
        strategy_code: str | None = None,
    ) -> list[dict[str, Any]]:
        """Generate signals for all symbols in data_map."""
        signals: list[dict[str, Any]] = []

        strategy = self.build_strategy(strategy_code=strategy_code)
        for symbol, df in data_map.items():
            signal = self._generate_signal_with_strategy(
                strategy=strategy,
                symbol=symbol,
                df=df,
            )
            signals.append(signal)
        return signals

    def save_signal(self, signal: dict[str, Any]) -> int:
        """Save one signal to trade_signal table."""
        sql = """
        INSERT INTO trade_signal (
            symbol,
            strategy_code,
            signal_type,
            signal_price,
            signal_time,
            extra_json
        ) VALUES (?, ?, ?, ?, ?, ?)
        """

        raw_price = signal.get("signal_price")
        signal_price = float(raw_price) if raw_price is not None else None

        params = (
            signal.get("symbol"),
            signal.get("strategy_code"),
            signal.get("signal_type"),
            signal_price,
            signal.get("signal_time") or datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            signal.get("extra_json") or "{}",
        )

        try:
            affected = self.db.execute(sql, params)
            self._update_signal_stats(signal)
            return affected
        except Exception as exc:
            self.logger.error("Save signal failed: signal=%s error=%s", signal, exc)
            return 0

    def _update_signal_stats(self, signal: dict[str, Any]) -> None:
        """Best-effort signal quality counter; never break main trading flow."""
        try:
            extra = self.parse_strategy_params(signal.get("extra_json"))
            strategy_code = str(signal.get("strategy_code") or self.default_strategy_code)
            strategy_version = str(extra.get("strategy_version", "v1"))
            symbol = str(signal.get("symbol") or "").upper()
            interval = str(extra.get("interval", get_env("DEFAULT_INTERVAL", "15m")))
            param_hash = str(extra.get("param_hash", ""))
            signal_type = str(signal.get("signal_type") or "HOLD").upper()
            col = "hold_count"
            if signal_type == "BUY":
                col = "buy_count"
            elif signal_type == "SELL":
                col = "sell_count"

            existing = self.db.query_one(
                """
                SELECT id
                FROM strategy_signal_stats
                WHERE strategy_code = ? AND strategy_version = ? AND symbol = ? AND interval = ? AND param_hash = ?
                LIMIT 1
                """,
                (strategy_code, strategy_version, symbol, interval, param_hash),
            )
            if existing:
                self.db.execute(
                    f"""
                    UPDATE strategy_signal_stats
                    SET {col} = {col} + 1,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """,
                    (existing["id"],),
                )
            else:
                self.db.execute(
                    f"""
                    INSERT INTO strategy_signal_stats (
                        strategy_code, strategy_version, symbol, interval, param_hash, {col}
                    ) VALUES (?, ?, ?, ?, ?, 1)
                    """,
                    (strategy_code, strategy_version, symbol, interval, param_hash),
                )
        except Exception as exc:
            self.logger.debug("Signal stats update skipped: %s", exc)

    def save_signals(self, signals: list[dict[str, Any]]) -> int:
        """Save multiple signals and return success count."""
        success_count = 0
        for signal in signals:
            if self.save_signal(signal) > 0:
                success_count += 1
        return success_count

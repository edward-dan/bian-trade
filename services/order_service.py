from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from db.database import Database
from exchange.binance_client import BinanceClient, BinanceClientError
from services.exchange_rule_service import ExchangeRuleService
from services.risk_service import RiskService
from utils.config_loader import get_bool_env, get_env, get_float_env, load_project_env


class OrderService:
    """Handle signal-to-order flow for signal_only/paper/live modes."""

    def __init__(
        self,
        db: Database | None = None,
        client: BinanceClient | None = None,
        rule_service: ExchangeRuleService | None = None,
        risk_service: RiskService | None = None,
    ) -> None:
        load_project_env()

        self.db = db or Database()

        self.logger = logging.getLogger(self.__class__.__name__)
        if not self.logger.handlers:
            logging.basicConfig(
                level=logging.INFO,
                format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
            )

        self.order_mode = str(get_env("ORDER_MODE", "signal_only")).strip().lower()
        self.enable_live_trading = get_bool_env("ENABLE_LIVE_TRADING", False)
        self.default_order_type = str(get_env("DEFAULT_ORDER_TYPE", "MARKET")).strip().upper()
        self.order_quote_amount = get_float_env("ORDER_QUOTE_AMOUNT", 20.0)
        self.max_symbol_position = get_float_env("MAX_SYMBOL_POSITION", 0.0)
        self.live_order_quote_amount = get_float_env("LIVE_ORDER_QUOTE_AMOUNT", 0.0)
        self.live_max_symbol_position = get_float_env("LIVE_MAX_SYMBOL_POSITION", 0.0)
        self.live_max_total_exposure = get_float_env("LIVE_MAX_TOTAL_EXPOSURE", 0.0)
        self.product_type = str(get_env("BINANCE_PRODUCT_TYPE", "usdm_futures")).strip().lower()
        self.position_mode = str(get_env("BINANCE_FUTURES_POSITION_MODE", "one_way")).strip().lower()
        self.allow_short = get_bool_env("ALLOW_SHORT", True)
        self.default_reduce_only = get_bool_env("DEFAULT_REDUCE_ONLY", False)

        if client is not None:
            self.client = client
        else:
            try:
                self.client = BinanceClient(
                    public_only=self.order_mode != "live",
                    client_role="trading" if self.order_mode == "live" else "paper_rules",
                )
            except TypeError:
                # Backward compatibility for test stubs that don't accept new kwargs.
                self.client = BinanceClient()
        self.rule_service = rule_service or ExchangeRuleService(client=self.client)
        self.risk_service = risk_service or RiskService(self.db)

        if self.product_type != "usdm_futures":
            raise ValueError(
                f"OrderService only supports BINANCE_PRODUCT_TYPE=usdm_futures for now, got {self.product_type}"
            )
        if self.order_mode not in {"signal_only", "paper", "live"}:
            raise ValueError("ORDER_MODE must be one of: signal_only, paper, live")
        if self.default_order_type != "MARKET":
            raise ValueError("Current version only supports DEFAULT_ORDER_TYPE=MARKET")

        # Live mode can use stricter dedicated defaults without affecting paper/signal_only.
        if self.order_mode == "live" and self.live_order_quote_amount > 0:
            self.order_quote_amount = self.live_order_quote_amount

        self._table_columns_cache: dict[str, set[str]] = {}

    @staticmethod
    def _to_bool(value: str | bool | None) -> bool:
        if isinstance(value, bool):
            return value
        if value is None:
            return False
        return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}

    @staticmethod
    def _now_str() -> str:
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    @staticmethod
    def _to_float(value: Any, default: float = 0.0) -> float:
        try:
            if value is None:
                return default
            return float(value)
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _extract_signal_type(signal: dict[str, Any]) -> str:
        return str(signal.get("signal_type", "")).strip().upper()

    def _get_table_columns(self, table_name: str) -> set[str]:
        cached = self._table_columns_cache.get(table_name)
        if cached is not None:
            return cached

        rows = self.db.query_all(f"PRAGMA table_info({table_name})")
        cols = {str(row.get("name")) for row in rows if row.get("name")}
        self._table_columns_cache[table_name] = cols
        return cols

    @staticmethod
    def _extract_exchange_raw(exchange_order: dict[str, Any] | None) -> dict[str, Any]:
        if not exchange_order:
            return {}
        raw = exchange_order.get("raw")
        if isinstance(raw, dict):
            return raw
        return exchange_order

    def _extract_execution_values(
        self,
        exchange_order: dict[str, Any] | None,
        fallback_qty: float = 0.0,
        fallback_price: float = 0.0,
    ) -> dict[str, Any]:
        raw = self._extract_exchange_raw(exchange_order)

        order_id = (
            raw.get("orderId")
            or raw.get("order_id")
            or (exchange_order or {}).get("order_id")
            or (exchange_order or {}).get("orderId")
        )
        status = (
            raw.get("status")
            or (exchange_order or {}).get("status")
            or "UNKNOWN"
        )

        executed_qty = self._to_float(
            raw.get("executedQty", (exchange_order or {}).get("executed_qty")),
            fallback_qty,
        )
        avg_price = self._to_float(
            raw.get("avgPrice", (exchange_order or {}).get("avg_fill_price")),
            fallback_price,
        )

        return {
            "order_id": order_id,
            "status": str(status),
            "executed_qty": executed_qty,
            "avg_price": avg_price,
            "raw": raw,
        }

    def _is_filled_execution(self, exec_vals: dict[str, Any] | None) -> bool:
        """Return True only when exchange execution is confirmed filled with valid qty/price."""
        if not exec_vals:
            return False
        status = str(exec_vals.get("status", "")).upper()
        executed_qty = self._to_float(exec_vals.get("executed_qty"), 0.0)
        avg_price = self._to_float(exec_vals.get("avg_price"), 0.0)
        return status == "FILLED" and executed_qty > 0 and avg_price > 0

    def _extract_position_state(self, current_position: dict[str, Any] | None) -> dict[str, float]:
        """
        Normalize position snapshot into long_qty / short_qty / net_qty.
        Accepts flexible keys for compatibility.
        """
        if not current_position:
            return {"long_qty": 0.0, "short_qty": 0.0, "net_qty": 0.0}

        long_qty = self._to_float(current_position.get("long_qty"), 0.0)
        short_qty = self._to_float(current_position.get("short_qty"), 0.0)

        qty = self._to_float(
            current_position.get("quantity", current_position.get("position_amt", 0.0)),
            0.0,
        )
        pos_side = str(current_position.get("position_side", "")).upper()

        if pos_side == "LONG":
            long_qty = qty if qty > 0 else long_qty
        elif pos_side == "SHORT":
            short_qty = abs(qty) if qty < 0 else (qty if qty > 0 else short_qty)
        elif long_qty == 0.0 and short_qty == 0.0:
            if qty > 0:
                long_qty = qty
            elif qty < 0:
                short_qty = abs(qty)

        net_qty = long_qty - short_qty
        return {"long_qty": long_qty, "short_qty": short_qty, "net_qty": net_qty}

    def _validate_max_symbol_position(
        self,
        current_position: dict[str, Any] | None,
        quantity: float,
        signal_price: Any,
    ) -> dict[str, Any]:
        """
        Validate symbol position notional cap.
        Uses current position notional + new order notional <= MAX_SYMBOL_POSITION.
        """
        cap = self._to_float(self.max_symbol_position, 0.0)
        if self.order_mode == "live" and self.live_max_symbol_position > 0:
            cap = self._to_float(self.live_max_symbol_position, 0.0)
        if cap <= 0:
            return {"valid": True, "reason": "max_symbol_position_not_enabled"}

        price = self._to_float(signal_price, 0.0)
        if price <= 0:
            return {
                "valid": False,
                "reason": "max_symbol_position_exceeded:invalid_signal_price",
            }

        pos_state = self._extract_position_state(current_position)
        existing_abs_qty = abs(self._to_float(pos_state.get("long_qty"), 0.0)) + abs(
            self._to_float(pos_state.get("short_qty"), 0.0)
        )
        existing_notional = existing_abs_qty * price
        new_notional = self._to_float(quantity, 0.0) * price
        projected_notional = existing_notional + new_notional

        if projected_notional > cap:
            return {
                "valid": False,
                "reason": (
                    "max_symbol_position_exceeded:"
                    f"projected={projected_notional:.8f}>cap={cap:.8f}"
                ),
                "existing_notional": existing_notional,
                "new_notional": new_notional,
                "projected_notional": projected_notional,
                "cap": cap,
            }

        return {
            "valid": True,
            "existing_notional": existing_notional,
            "new_notional": new_notional,
            "projected_notional": projected_notional,
            "cap": cap,
        }

    def _validate_live_total_exposure(
        self,
        symbol: str,
        quantity: float,
        signal_price: Any,
    ) -> dict[str, Any]:
        """
        Validate projected total open exposure notional for live mode.
        projected_total = current_open_total_notional + new_order_notional
        """
        if self.order_mode != "live":
            return {"valid": True, "reason": "not_live_mode"}

        cap = self._to_float(self.live_max_total_exposure, 0.0)
        if cap <= 0:
            return {"valid": True, "reason": "live_max_total_exposure_not_enabled"}

        price = self._to_float(signal_price, 0.0)
        if price <= 0:
            return {
                "valid": False,
                "reason": "total_exposure_exceeded:invalid_signal_price",
                "cap": cap,
            }

        rows = self.db.query_all(
            """
            SELECT symbol, quantity, avg_price, status
            FROM position
            WHERE status = 'OPEN'
            """
        )

        symbol_u = str(symbol).strip().upper()
        current_total_notional = 0.0
        current_symbol_notional = 0.0

        for row in rows:
            row_symbol = str(row.get("symbol", "")).strip().upper()
            qty = abs(self._to_float(row.get("quantity"), 0.0))
            if qty <= 0:
                continue

            row_price = self._to_float(row.get("avg_price"), 0.0)
            if row_symbol == symbol_u and price > 0:
                row_price = price
            if row_price <= 0:
                continue

            notional = qty * row_price
            current_total_notional += notional
            if row_symbol == symbol_u:
                current_symbol_notional += notional

        new_order_notional = self._to_float(quantity, 0.0) * price
        projected_total_notional = current_total_notional + new_order_notional

        if projected_total_notional > cap:
            return {
                "valid": False,
                "reason": (
                    "total_exposure_exceeded:"
                    f"projected={projected_total_notional:.8f}>cap={cap:.8f}"
                ),
                "current_total_notional": current_total_notional,
                "current_symbol_notional": current_symbol_notional,
                "new_order_notional": new_order_notional,
                "projected_total_notional": projected_total_notional,
                "cap": cap,
            }

        return {
            "valid": True,
            "current_total_notional": current_total_notional,
            "current_symbol_notional": current_symbol_notional,
            "new_order_notional": new_order_notional,
            "projected_total_notional": projected_total_notional,
            "cap": cap,
        }

    def should_place_order(
        self,
        signal: dict[str, Any],
        current_position: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """
        Decide whether to place order from signal.
        Returns structured result with reason.
        """
        signal_type = self._extract_signal_type(signal)

        if signal_type not in {"BUY", "SELL", "HOLD"}:
            return {"should_place": False, "reason": f"invalid_signal_type:{signal_type}"}

        if signal_type == "HOLD":
            return {"should_place": False, "reason": "hold_signal"}

        if signal_type == "BUY":
            return {"should_place": True, "reason": "buy_signal"}

        if self.allow_short:
            return {"should_place": True, "reason": "sell_signal_short_allowed"}

        pos = self._extract_position_state(current_position)
        if pos["long_qty"] > 0:
            return {"should_place": True, "reason": "sell_signal_close_long_only"}

        return {"should_place": False, "reason": "sell_signal_but_no_long_and_short_disallowed"}

    @staticmethod
    def resolve_order_side(signal: dict[str, Any]) -> str:
        """Resolve exchange order side from signal_type."""
        signal_type = str(signal.get("signal_type", "")).strip().upper()
        if signal_type == "BUY":
            return "BUY"
        if signal_type == "SELL":
            return "SELL"
        raise ValueError(f"Unsupported signal_type for order side: {signal_type}")

    def resolve_position_side(
        self,
        signal: dict[str, Any],
        current_position: dict[str, Any] | None = None,
    ) -> str:
        """
        Resolve futures positionSide.
        one_way -> BOTH
        hedge   -> LONG/SHORT by signal direction (conservative default)
        """
        if self.position_mode == "one_way":
            return "BOTH"

        if self.position_mode != "hedge":
            raise ValueError(f"Unsupported position mode: {self.position_mode}")

        signal_type = self._extract_signal_type(signal)
        if signal_type == "BUY":
            return "LONG"
        if signal_type == "SELL":
            if not self.allow_short:
                pos = self._extract_position_state(current_position)
                if pos["long_qty"] > 0:
                    return "LONG"
            return "SHORT"

        raise ValueError(f"Unsupported signal_type in hedge mode: {signal_type}")

    def calculate_order_quantity(self, symbol: str, signal_price: Any) -> float:
        """Backward-compatible wrapper for quantity preparation."""
        result = self.prepare_order_quantity(symbol=symbol, signal_price=signal_price)
        normalized_qty = self._to_float(result.get("normalized_quantity"), 0.0)
        if not result.get("valid") or normalized_qty <= 0:
            reasons = result.get("reasons") or []
            raise ValueError(
                f"Order quantity validation failed for {symbol}: {', '.join(str(x) for x in reasons)}"
            )
        return normalized_qty

    def prepare_order_quantity(
        self,
        symbol: str,
        signal_price: Any,
        quantity_override: Any | None = None,
    ) -> dict[str, Any]:
        """
        Prepare and validate quantity through ExchangeRuleService.
        Returns full rule-validation payload.
        """
        if quantity_override is not None:
            rule_validation = self.rule_service.validate_market_order(
                symbol=symbol,
                quantity=quantity_override,
                reference_price=signal_price,
            )
            rule_validation = {
                **rule_validation,
                "quote_amount": None,
                "raw_quantity": str(quantity_override),
            }
        else:
            rule_validation = self.rule_service.prepare_market_order(
                symbol=symbol,
                quote_amount=self.order_quote_amount,
                reference_price=signal_price,
            )

        raw_qty = self._to_float(rule_validation.get("raw_quantity"), 0.0)
        normalized_qty = self._to_float(rule_validation.get("normalized_quantity"), 0.0)
        reference_price = self._to_float(rule_validation.get("reference_price"), 0.0)
        notional = self._to_float(rule_validation.get("notional"), normalized_qty * reference_price)

        reasons = list(rule_validation.get("reasons") or [])
        valid = bool(rule_validation.get("valid", False))

        # Budget protection: normalized notional should not exceed quote amount significantly.
        # Explicit quantity overrides are used for reduce-only closing and should not be
        # capped by ORDER_QUOTE_AMOUNT.
        if quantity_override is None:
            quote_amount_dec = Decimal(str(self.order_quote_amount))
            notional_dec = Decimal(str(notional))
            if normalized_qty > 0 and reference_price > 0 and notional_dec > (quote_amount_dec * Decimal("1.001")):
                valid = False
                reasons.append("normalized_notional_exceeds_quote_amount")

        return {
            **rule_validation,
            "valid": valid,
            "reasons": reasons,
            "raw_quantity": rule_validation.get("raw_quantity"),
            "normalized_quantity": rule_validation.get("normalized_quantity"),
            "notional": rule_validation.get("notional"),
        }

    def create_local_order_record(
        self,
        signal: dict[str, Any],
        side: str,
        quantity: float,
        position_side: str | None = None,
        mode: str | None = None,
        status: str = "NEW",
        exchange_order: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Insert local order into trade_order and return saved row."""
        now = self._now_str()
        client_order_id = str(signal.get("client_order_id") or f"local_{uuid.uuid4().hex[:24]}")

        signal_price = signal.get("signal_price")
        price = self._to_float(signal_price, 0.0) if signal_price is not None else 0.0

        exec_vals = self._extract_execution_values(
            exchange_order,
            fallback_qty=0.0,
            fallback_price=0.0,
        )

        exchange_order_id = str(exec_vals["order_id"]) if exec_vals["order_id"] is not None else None
        executed_qty = exec_vals["executed_qty"]
        avg_fill_price = exec_vals["avg_price"]

        reduce_only = int(bool(signal.get("reduce_only", self.default_reduce_only)))

        sql = """
        INSERT INTO trade_order (
            client_order_id,
            exchange_order_id,
            symbol,
            side,
            order_type,
            price,
            quantity,
            executed_qty,
            avg_fill_price,
            status,
            strategy_code,
            market_type,
            position_side,
            reduce_only,
            entry_price,
            take_profit_price,
            stop_loss_price,
            risk_reward_ratio,
            extra_json,
            created_at,
            updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """
        
        # 计算止盈止损（如果信号中没有）
        from utils.telegram_notifier import TelegramNotifier
        entry_p = avg_fill_price if avg_fill_price > 0 else price
        calc = TelegramNotifier._calculate_tp_sl_rr(
            side, 
            entry_p,
            signal.get("take_profit_price") or signal.get("tp_price"),
            signal.get("stop_loss_price") or signal.get("sl_price")
        )
        
        tp_p = float(calc["tp"]) if calc["tp"] != "无法计算" else None
        sl_p = float(calc["sl"]) if calc["sl"] != "无法计算" else None
        rr = float(calc["rr"]) if calc["rr"] != "无法计算" else None
        
        extra_data = signal.get("extra_json", "{}")
        if isinstance(extra_data, dict):
            extra_data = json.dumps(extra_data)

        params = (
            client_order_id,
            exchange_order_id,
            signal.get("symbol"),
            side,
            "MARKET",
            price,
            quantity,
            executed_qty,
            avg_fill_price,
            status,
            signal.get("strategy_code"),
            self.product_type,
            position_side,
            reduce_only,
            entry_p,
            tp_p,
            sl_p,
            rr,
            extra_data,
            now,
            now,
        )
        self.db.execute(sql, params)

        row = self.db.query_one(
            """
            SELECT *
            FROM trade_order
            WHERE client_order_id = ?
            LIMIT 1
            """,
            (client_order_id,),
        )
        return row or {
            "client_order_id": client_order_id,
            "exchange_order_id": exchange_order_id,
            "symbol": signal.get("symbol"),
            "side": side,
            "status": status,
        }

    def mark_order_failed(self, local_order_id: int, error_message: str | None = None) -> int:
        """Mark local order as FAILED."""
        sql = """
        UPDATE trade_order
        SET status = 'FAILED',
            updated_at = ?
        WHERE id = ?
        """
        affected = self.db.execute(sql, (self._now_str(), local_order_id))
        self.logger.warning(
            "Marked order failed local_order_id=%s error=%s",
            local_order_id,
            error_message,
        )
        return affected

    def update_order_after_execution(
        self,
        local_order_id: int,
        exchange_order: dict[str, Any],
    ) -> int:
        """Update local order with exchange execution result."""
        exec_vals = self._extract_execution_values(exchange_order)

        exchange_order_id = str(exec_vals["order_id"]) if exec_vals["order_id"] is not None else None
        status = exec_vals["status"]
        executed_qty = exec_vals["executed_qty"]
        avg_fill_price = exec_vals["avg_price"]
        now = self._now_str()

        sql = """
        UPDATE trade_order
        SET exchange_order_id = ?,
            status = ?,
            executed_qty = ?,
            avg_fill_price = ?,
            updated_at = ?
        WHERE id = ?
        """
        return self.db.execute(
            sql,
            (
                exchange_order_id,
                status,
                executed_qty,
                avg_fill_price,
                now,
                local_order_id,
            ),
        )

    def save_trade_fill(
        self,
        order_id: int,
        symbol: str,
        side: str,
        fill_price: float,
        fill_qty: float,
        fee_asset: str = "",
        fee_amount: float = 0.0,
        fill_time: str | None = None,
        position_side: str | None = None,
        realized_pnl: float = 0.0,
    ) -> int:
        """
        Save fill record into trade_fill.
        Adapts to current SQLite schema (optional columns inserted only when present).
        """
        cols = self._get_table_columns("trade_fill")

        payload: dict[str, Any] = {
            "order_id": order_id,
            "fill_price": fill_price,
            "fill_qty": fill_qty,
            "fee_asset": fee_asset,
            "fee_amount": fee_amount,
            "fill_time": fill_time or self._now_str(),
            "position_side": position_side,
            "realized_pnl": realized_pnl,
            # Optional fields if schema includes them:
            "symbol": symbol,
            "side": side,
        }

        insert_columns = [k for k in payload.keys() if k in cols]
        if not insert_columns:
            self.logger.warning("trade_fill has no compatible columns, skip save_trade_fill")
            return 0

        placeholders = ", ".join(["?" for _ in insert_columns])
        col_sql = ", ".join(insert_columns)
        sql = f"INSERT INTO trade_fill ({col_sql}) VALUES ({placeholders})"
        params = tuple(payload[c] for c in insert_columns)

        return self.db.execute(sql, params)

    def place_order_from_signal(
        self,
        signal: dict[str, Any],
        current_position: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """
        Convert signal to order flow by mode:
        signal_only -> skip exchange
        paper       -> local simulated filled order
        live        -> real exchange market order
        """
        symbol = str(signal.get("symbol", "")).strip()
        signal_type = self._extract_signal_type(signal)

        resolved_side: str | None = None
        quantity = 0.0
        raw_quantity = 0.0
        normalized_quantity = 0.0
        rule_validation: dict[str, Any] | None = None
        close_long_capped = False
        close_long_qty = 0.0
        local_order: dict[str, Any] | None = None

        try:
            gate = self.should_place_order(signal=signal, current_position=current_position)
            if not gate["should_place"]:
                self.logger.info("Skip order symbol=%s reason=%s", symbol, gate["reason"])
                return {
                    "success": True,
                    "mode": self.order_mode,
                    "symbol": symbol,
                    "signal_type": signal_type,
                    "side": None,
                    "quantity": 0.0,
                    "raw_quantity": 0.0,
                    "normalized_quantity": 0.0,
                    "rule_validation": None,
                    "order_status": "SKIPPED",
                    "local_order_id": None,
                    "exchange_order_id": None,
                    "message": gate["reason"],
                    "raw": None,
                }

            resolved_side = self.resolve_order_side(signal)
            position_side = self.resolve_position_side(signal, current_position=current_position)
            rule_validation = self.prepare_order_quantity(
                symbol=symbol,
                signal_price=signal.get("signal_price"),
                quantity_override=signal.get("quantity_override"),
            )
            raw_quantity = self._to_float(rule_validation.get("raw_quantity"), 0.0)
            normalized_quantity = self._to_float(rule_validation.get("normalized_quantity"), 0.0)

            # When short is disallowed, SELL must not exceed existing long position.
            if resolved_side == "SELL" and not self.allow_short:
                pos_state = self._extract_position_state(current_position)
                close_long_qty = self._to_float(pos_state.get("long_qty"), 0.0)
                if close_long_qty > 0 and normalized_quantity > (close_long_qty + 1e-12):
                    close_long_capped = True
                    capped_input_qty = close_long_qty
                    capped_validation = self.rule_service.validate_market_order(
                        symbol=symbol,
                        quantity=capped_input_qty,
                        reference_price=signal.get("signal_price"),
                    )

                    capped_reasons = list(capped_validation.get("reasons") or [])
                    capped_reasons.append("capped_to_long_position")
                    capped_norm_qty = self._to_float(capped_validation.get("normalized_quantity"), 0.0)

                    capped_valid = bool(capped_validation.get("valid", False))
                    if capped_norm_qty <= 0:
                        capped_valid = False
                        capped_reasons.append("capped_quantity_non_positive")
                    if capped_norm_qty > (close_long_qty + 1e-12):
                        capped_valid = False
                        capped_reasons.append("capped_quantity_still_exceeds_long_qty")
                    if not capped_valid:
                        capped_reasons.append("close_long_quantity_invalid_after_rule_validation")

                    rule_validation = {
                        **capped_validation,
                        "valid": capped_valid,
                        "reasons": capped_reasons,
                        "raw_quantity": str(capped_input_qty),
                        "requested_raw_quantity": rule_validation.get("raw_quantity"),
                        "requested_normalized_quantity": rule_validation.get("normalized_quantity"),
                        "close_long_capped": True,
                        "capped_to_long_position": True,
                        "close_long_qty": str(close_long_qty),
                    }
                    raw_quantity = capped_input_qty
                    normalized_quantity = capped_norm_qty

            if not rule_validation.get("valid") or normalized_quantity <= 0:
                reasons = rule_validation.get("reasons") or ["rule_validation_failed"]
                prefix = (
                    "close_long_quantity_invalid_after_rule_validation"
                    if close_long_capped
                    else "rule validation failed"
                )
                message = f"{prefix}: {', '.join(str(x) for x in reasons)}"
                self.logger.warning("Reject order symbol=%s reason=%s", symbol, message)
                return {
                    "success": False,
                    "mode": self.order_mode,
                    "symbol": symbol,
                    "signal_type": signal_type,
                    "side": resolved_side,
                    "quantity": 0.0,
                    "raw_quantity": raw_quantity,
                    "normalized_quantity": normalized_quantity,
                    "rule_validation": rule_validation,
                    "order_status": "REJECTED",
                    "local_order_id": None,
                    "exchange_order_id": None,
                    "message": message,
                    "raw": None,
                }

            quantity = normalized_quantity

            if self.order_mode == "signal_only":
                self.logger.info(
                    "Signal-only mode skip exchange symbol=%s signal_type=%s side=%s qty=%s",
                    symbol,
                    signal_type,
                    resolved_side,
                    quantity,
                )
                return {
                    "success": True,
                    "mode": self.order_mode,
                    "symbol": symbol,
                    "signal_type": signal_type,
                    "side": resolved_side,
                    "quantity": quantity,
                    "raw_quantity": raw_quantity,
                    "normalized_quantity": normalized_quantity,
                    "rule_validation": rule_validation,
                    "order_status": "SKIPPED",
                    "local_order_id": None,
                    "exchange_order_id": None,
                    "message": (
                        "signal_only mode, not placing order (capped_to_long_position)"
                        if close_long_capped
                        else "signal_only mode, not placing order"
                    ),
                    "raw": None,
                }

            # ---------------------------------------------------------
            # Enhanced Risk Control (evaluate_order_risk)
            # ---------------------------------------------------------
            pos_state = self._extract_position_state(current_position)
            intent = "UNKNOWN"
            if resolved_side == "BUY":
                if pos_state["short_qty"] > 0:
                    intent = "CLOSE_SHORT" if quantity >= pos_state["short_qty"] else "REDUCE_SHORT"
                elif pos_state["long_qty"] > 0:
                    intent = "ADD_LONG"
                else:
                    intent = "OPEN_LONG"
            else: # SELL
                if pos_state["long_qty"] > 0:
                    intent = "CLOSE_LONG" if quantity >= pos_state["long_qty"] else "REDUCE_LONG"
                elif pos_state["short_qty"] > 0:
                    intent = "ADD_SHORT"
                else:
                    intent = "OPEN_SHORT"

            # Check new risk rules
            avail_bal = None
            initial_bal = None
            if self.order_mode == "live":
                try:
                    balances = self.client.get_account_balances()
                    for b in balances:
                        if b.get("asset") == "USDT":
                            avail_bal = float(b.get("free", 0.0))
                            initial_bal = float(b.get("balance", avail_bal))
                            break
                except Exception as e:
                    self.logger.warning("Failed to fetch balance for risk check: %s", e)
            
            risk_res = self.risk_service.evaluate_order_risk(
                order_mode=self.order_mode,
                symbol=symbol,
                intent=intent,
                qty=quantity,
                price=signal.get("signal_price") or 0.0,
                strategy_code=signal.get("strategy_code", "UNKNOWN"),
                kline_row=None,
                available_balance=avail_bal,
                initial_balance=initial_bal
            )

            if not risk_res["allowed"]:
                self.risk_service.record_risk_event(
                    symbol=symbol,
                    order_mode=self.order_mode,
                    strategy_code=signal.get("strategy_code", "UNKNOWN"),
                    risk_type="ORDER_REJECTED",
                    allowed=False,
                    reason=risk_res["reason"],
                    message=risk_res["message"],
                    context={"intent": intent, "quantity": quantity, "price": signal.get("signal_price")}
                )
                self.logger.warning("RiskService rejected order: %s", risk_res["message"])
                
                # 如果是 live 并且启用了风控通知
                if self.order_mode == "live" and get_bool_env("TG_NOTIFY_RISK", True):
                    from utils.telegram_notifier import TelegramNotifier
                    notifier = TelegramNotifier()
                    notifier.send_risk(
                        title=f"风控拦截 - {symbol}",
                        detail=f"原因: {risk_res['reason']}\n细节: {risk_res['message']}"
                    )

                return {
                    "success": False,
                    "mode": self.order_mode,
                    "symbol": symbol,
                    "signal_type": signal_type,
                    "side": resolved_side,
                    "quantity": 0.0,
                    "raw_quantity": raw_quantity,
                    "normalized_quantity": normalized_quantity,
                    "rule_validation": rule_validation,
                    "order_status": "REJECTED",
                    "risk_rejected": True,
                    "local_order_id": None,
                    "exchange_order_id": None,
                    "message": f"Risk rejected: {risk_res['reason']}",
                    "raw": risk_res,
                }

            if self.order_mode == "paper":
                paper_exchange = {
                    "status": "FILLED",
                    "executedQty": quantity,
                    "avgPrice": signal.get("signal_price") or 0.0,
                }
                local_order = self.create_local_order_record(
                    signal=signal,
                    side=resolved_side,
                    quantity=quantity,
                    position_side=position_side,
                    mode=self.order_mode,
                    status="FILLED",
                    exchange_order=paper_exchange,
                )

                self.save_trade_fill(
                    order_id=int(local_order.get("id")),
                    symbol=symbol,
                    side=resolved_side,
                    fill_price=self._to_float(signal.get("signal_price"), 0.0),
                    fill_qty=quantity,
                    fee_asset="",
                    fee_amount=0.0,
                    fill_time=self._now_str(),
                    position_side=position_side,
                    realized_pnl=0.0,
                )

                self.logger.info(
                    "Paper order created symbol=%s side=%s qty=%s local_id=%s",
                    symbol,
                    resolved_side,
                    quantity,
                    local_order.get("id"),
                )
                return {
                    "success": True,
                    "mode": self.order_mode,
                    "symbol": symbol,
                    "signal_type": signal_type,
                    "side": resolved_side,
                    "quantity": quantity,
                    "raw_quantity": raw_quantity,
                    "normalized_quantity": normalized_quantity,
                    "rule_validation": rule_validation,
                    "order_status": local_order.get("status", "FILLED"),
                    "local_order_id": local_order.get("id"),
                    "local_order": local_order,
                    "exchange_order_id": local_order.get("exchange_order_id"),
                    "message": (
                        "paper order simulated (capped_to_long_position)"
                        if close_long_capped
                        else "paper order simulated"
                    ),
                    "raw": local_order,
                }

            if self.order_mode == "live":
                if not self.enable_live_trading:
                    return {
                        "success": False,
                        "mode": self.order_mode,
                        "symbol": symbol,
                        "signal_type": signal_type,
                        "side": resolved_side,
                        "quantity": quantity,
                        "raw_quantity": raw_quantity,
                        "normalized_quantity": normalized_quantity,
                        "rule_validation": rule_validation,
                        "order_status": "REJECTED",
                        "local_order_id": None,
                        "exchange_order_id": None,
                        "message": "ENABLE_LIVE_TRADING is false",
                        "raw": None,
                    }

                local_order = self.create_local_order_record(
                    signal=signal,
                    side=resolved_side,
                    quantity=quantity,
                    position_side=position_side,
                    mode=self.order_mode,
                    status="NEW",
                    exchange_order=None,
                )

                reduce_only = bool(signal.get("reduce_only", self.default_reduce_only))
                if self.position_mode == "hedge":
                    reduce_only = False

                try:
                    exchange_order = self.client.create_market_order(
                        symbol=symbol,
                        side=resolved_side,
                        quantity=quantity,
                        position_side=position_side,
                        reduce_only=reduce_only,
                        client_order_id=local_order.get("client_order_id"),
                    )
                except Exception as exchange_exc:
                    if local_order and local_order.get("id") is not None:
                        self.mark_order_failed(int(local_order["id"]), error_message=str(exchange_exc))
                    raise

                self.update_order_after_execution(
                    local_order_id=int(local_order["id"]),
                    exchange_order=exchange_order,
                )

                exec_vals = self._extract_execution_values(
                    exchange_order,
                    fallback_qty=0.0,
                    fallback_price=0.0,
                )
                fill_ready = self._is_filled_execution(exec_vals)
                latest_order = exchange_order

                if not fill_ready:
                    try:
                        latest_order = self.client.get_order(
                            symbol=symbol,
                            order_id=exec_vals.get("order_id"),
                            client_order_id=local_order.get("client_order_id"),
                        )
                        self.update_order_after_execution(
                            local_order_id=int(local_order["id"]),
                            exchange_order=latest_order,
                        )
                        exec_vals = self._extract_execution_values(
                            latest_order,
                            fallback_qty=0.0,
                            fallback_price=0.0,
                        )
                        fill_ready = self._is_filled_execution(exec_vals)
                    except Exception as query_exc:
                        self.logger.warning(
                            "Live order post-check failed symbol=%s local_id=%s error=%s",
                            symbol,
                            local_order.get("id"),
                            query_exc,
                        )

                refreshed = self.db.query_one(
                    "SELECT * FROM trade_order WHERE id = ? LIMIT 1",
                    (local_order["id"],),
                ) or local_order

                if not fill_ready:
                    return {
                        "success": True,
                        "mode": self.order_mode,
                        "symbol": symbol,
                        "signal_type": signal_type,
                        "side": resolved_side,
                        "quantity": quantity,
                        "raw_quantity": raw_quantity,
                        "normalized_quantity": normalized_quantity,
                        "rule_validation": rule_validation,
                        "order_status": refreshed.get("status"),
                        "local_order_id": refreshed.get("id"),
                        "local_order": refreshed,
                        "exchange_order_id": refreshed.get("exchange_order_id"),
                        "message": "order accepted but not filled yet",
                        "raw": latest_order,
                    }

                fill_qty = self._to_float(exec_vals.get("executed_qty"), 0.0)
                fill_price = self._to_float(exec_vals.get("avg_price"), 0.0)
                self.save_trade_fill(
                    order_id=int(local_order.get("id")),
                    symbol=symbol,
                    side=resolved_side,
                    fill_price=fill_price,
                    fill_qty=fill_qty,
                    fee_asset="",
                    fee_amount=0.0,
                    fill_time=self._now_str(),
                    position_side=position_side,
                    realized_pnl=0.0,
                )

                self.logger.info(
                    "Live order placed symbol=%s side=%s qty=%s local_id=%s ex_order_id=%s",
                    symbol,
                    resolved_side,
                    quantity,
                    refreshed.get("id"),
                    refreshed.get("exchange_order_id"),
                )
                return {
                    "success": True,
                    "mode": self.order_mode,
                    "symbol": symbol,
                    "signal_type": signal_type,
                    "side": resolved_side,
                    "quantity": quantity,
                    "raw_quantity": raw_quantity,
                    "normalized_quantity": normalized_quantity,
                    "rule_validation": rule_validation,
                    "order_status": refreshed.get("status"),
                    "local_order_id": refreshed.get("id"),
                    "local_order": refreshed,
                    "exchange_order_id": refreshed.get("exchange_order_id"),
                    "message": (
                        "live order placed and filled (capped_to_long_position)"
                        if close_long_capped
                        else "live order placed and filled"
                    ),
                    "raw": latest_order,
                }

            return {
                "success": False,
                "mode": self.order_mode,
                "symbol": symbol,
                "signal_type": signal_type,
                "side": resolved_side,
                "quantity": quantity,
                "raw_quantity": raw_quantity,
                "normalized_quantity": normalized_quantity,
                "rule_validation": rule_validation,
                "order_status": "REJECTED",
                "local_order_id": None,
                "exchange_order_id": None,
                "message": f"unsupported ORDER_MODE={self.order_mode}",
                "raw": None,
            }

        except BinanceClientError as exc:
            self.logger.exception("Exchange order failed symbol=%s error=%s", symbol, exc)
            return {
                "success": False,
                "mode": self.order_mode,
                "symbol": symbol,
                "signal_type": signal_type,
                "side": resolved_side,
                "quantity": quantity,
                "raw_quantity": raw_quantity,
                "normalized_quantity": normalized_quantity,
                "rule_validation": rule_validation,
                "order_status": "FAILED",
                "local_order_id": local_order.get("id") if local_order else None,
                "exchange_order_id": None,
                "message": str(exc),
                "raw": None,
            }
        except Exception as exc:
            self.logger.exception("place_order_from_signal failed symbol=%s error=%s", symbol, exc)
            return {
                "success": False,
                "mode": self.order_mode,
                "symbol": symbol,
                "signal_type": signal_type,
                "side": resolved_side,
                "quantity": quantity,
                "raw_quantity": raw_quantity,
                "normalized_quantity": normalized_quantity,
                "rule_validation": rule_validation,
                "order_status": "FAILED",
                "local_order_id": local_order.get("id") if local_order else None,
                "exchange_order_id": None,
                "message": str(exc),
                "raw": None,
            }

    def place_orders_from_signals(
        self,
        signals: list[dict[str, Any]],
        positions_map: dict[str, dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        """Batch place orders from signal list. One failure will not stop others."""
        results: list[dict[str, Any]] = []
        positions_map = positions_map or {}

        for signal in signals:
            symbol = str(signal.get("symbol", "")).strip()
            current_position = positions_map.get(symbol)
            result = self.place_order_from_signal(signal=signal, current_position=current_position)
            results.append(result)

        success_count = sum(1 for item in results if item.get("success"))
        failed_count = len(results) - success_count
        self.logger.info(
            "Batch order processing done total=%d success=%d failed=%d",
            len(results),
            success_count,
            failed_count,
        )
        return results

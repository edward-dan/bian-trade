from __future__ import annotations

import json
import logging
import random
import string
import time
from typing import Any

from db.database import Database
from exchange.binance_client import BinanceClient
from services.order_service import OrderService
from services.position_service import PositionService
from services.risk_service import RiskService
from utils.config_loader import (
    get_bool_env,
    get_env,
    get_float_env,
    get_int_env,
    is_placeholder_value,
    load_project_env,
)


class BurnInService:
    """Small live burn-in guardrail and event recorder."""

    CONFIRMATION_CODE = "I_UNDERSTAND_THE_RISK"

    def __init__(
        self,
        db: Database | None = None,
        client: BinanceClient | None = None,
        order_service: OrderService | None = None,
        position_service: PositionService | None = None,
        risk_service: RiskService | None = None,
        notifier: Any | None = None,
    ) -> None:
        load_project_env()

        self.db = db or Database()
        self.client = client or BinanceClient()
        self.order_service = order_service or OrderService(db=self.db, client=self.client)
        self.position_service = position_service or PositionService(db=self.db, client=self.client)
        self.risk_service = risk_service or getattr(self.order_service, "risk_service", None) or RiskService(self.db)
        self.notifier = notifier

        self.logger = logging.getLogger(self.__class__.__name__)
        if not self.logger.handlers:
            logging.basicConfig(
                level=logging.INFO,
                format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
            )

        self.enabled = get_bool_env("BURN_IN_ENABLED", False)
        self.max_loops = get_int_env("BURN_IN_MAX_LOOPS", get_int_env("BURN_IN_MAX_CYCLES", 3))
        self.max_live_orders = get_int_env("BURN_IN_MAX_LIVE_ORDERS", 1)
        self.max_order_notional = get_float_env("BURN_IN_MAX_ORDER_NOTIONAL", 6.0)
        self.max_total_notional = get_float_env("BURN_IN_MAX_TOTAL_NOTIONAL", 6.0)
        self.allow_open = get_bool_env("BURN_IN_ALLOW_OPEN", True)
        self.auto_close = get_bool_env("BURN_IN_AUTO_CLOSE", True)
        self.exit_after_done = get_bool_env("BURN_IN_EXIT_AFTER_DONE", True)
        self.require_confirmation = get_bool_env("BURN_IN_REQUIRE_CONFIRMATION", True)
        symbols_raw = str(get_env("BURN_IN_SYMBOLS", "ETHUSDT")).strip()
        self.symbols = {
            item.strip().upper()
            for item in symbols_raw.split(",")
            if item.strip()
        }

        self.order_mode = str(get_env("ORDER_MODE", "signal_only")).strip().lower()
        self.app_profile = str(get_env("APP_PROFILE", "testnet")).strip().lower()
        self.product_type = str(get_env("BINANCE_PRODUCT_TYPE", "usdm_futures")).strip().lower()
        self.position_mode = str(get_env("BINANCE_FUTURES_POSITION_MODE", "one_way")).strip().lower()
        self.global_trading_enabled = get_bool_env("GLOBAL_TRADING_ENABLED", False)
        self.enable_live_trading = get_bool_env("ENABLE_LIVE_TRADING", False)
        self.require_live_confirmation = get_bool_env("REQUIRE_LIVE_CONFIRMATION", True)
        self.live_confirmation_code = str(get_env("LIVE_CONFIRMATION_CODE", "")).strip()
        self.min_available_balance = get_float_env("MIN_AVAILABLE_BALANCE", 0.0)

        self.loop_count = 0
        self.live_order_count = 0
        self.total_live_notional = 0.0
        self.position_sync_count = 0
        self.telegram_sent = False

        self.ensure_event_table()

    @staticmethod
    def _now_ms() -> int:
        return int(time.time() * 1000)

    @staticmethod
    def _to_float(value: Any, default: float = 0.0) -> float:
        try:
            if value is None:
                return default
            return float(value)
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _result(
        allowed: bool,
        reason: str,
        message: str,
        **extra: Any,
    ) -> dict[str, Any]:
        return {
            "allowed": allowed,
            "reason": reason,
            "message": message,
            **extra,
        }

    def ensure_event_table(self) -> None:
        """Create burn_in_event table when older databases do not have it yet."""
        self.db.execute(
            """
            CREATE TABLE IF NOT EXISTS burn_in_event (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts_ms INTEGER NOT NULL DEFAULT 0,
                event_type TEXT NOT NULL DEFAULT '',
                symbol TEXT NOT NULL DEFAULT '',
                order_id INTEGER,
                client_order_id TEXT,
                allowed INTEGER NOT NULL DEFAULT 0 CHECK (allowed IN (0, 1)),
                reason TEXT NOT NULL DEFAULT '',
                message TEXT NOT NULL DEFAULT '',
                context_json TEXT NOT NULL DEFAULT '{}',
                create_time DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        self.db.execute("CREATE INDEX IF NOT EXISTS idx_burn_in_event_time ON burn_in_event (create_time)")
        self.db.execute(
            "CREATE INDEX IF NOT EXISTS idx_burn_in_event_type_time ON burn_in_event (event_type, create_time)"
        )
        self.db.execute(
            "CREATE INDEX IF NOT EXISTS idx_burn_in_event_symbol_time ON burn_in_event (symbol, create_time)"
        )

    def record_event(
        self,
        event_type: str,
        symbol: str = "",
        order_id: int | str | None = None,
        client_order_id: str | None = None,
        allowed: bool = False,
        reason: str = "",
        message: str = "",
        context: dict[str, Any] | None = None,
    ) -> None:
        """Persist a burn-in audit event."""
        context_json = json.dumps(context or {}, ensure_ascii=False, default=str)
        try:
            self.db.execute(
                """
                INSERT INTO burn_in_event (
                    ts_ms,
                    event_type,
                    symbol,
                    order_id,
                    client_order_id,
                    allowed,
                    reason,
                    message,
                    context_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    self._now_ms(),
                    event_type,
                    symbol.upper() if symbol else "",
                    int(order_id) if str(order_id or "").isdigit() else None,
                    client_order_id,
                    1 if allowed else 0,
                    reason,
                    message,
                    context_json,
                ),
            )
        except Exception as exc:
            self.logger.warning("Failed to record burn-in event type=%s error=%s", event_type, exc)

    def get_event_count(self) -> int:
        row = self.db.query_one("SELECT COUNT(1) AS cnt FROM burn_in_event")
        return int(row.get("cnt") or 0) if row else 0

    def is_enabled(self) -> bool:
        return bool(self.enabled)

    def make_client_order_id(self, symbol: str) -> str:
        suffix = "".join(random.choice(string.ascii_uppercase + string.digits) for _ in range(6))
        return f"BURNIN_{symbol.upper()}_{self._now_ms()}_{suffix}"

    def start(self) -> dict[str, Any]:
        """Record burn-in startup and validate static guards."""
        result = self.validate_static_guards()
        self.record_event(
            "BURN_IN_START",
            allowed=bool(result.get("allowed")),
            reason=str(result.get("reason", "")),
            message=str(result.get("message", "")),
            context=self.get_runtime_snapshot(),
        )
        if result.get("allowed") and self.notifier is not None:
            try:
                self.notifier.send_startup(
                    "Burn-in started\n"
                    f"symbols={','.join(sorted(self.symbols))}\n"
                    f"max_loops={self.max_loops}\n"
                    f"max_live_orders={self.max_live_orders}\n"
                    f"max_order_notional={self.max_order_notional}"
                )
                self.telegram_sent = True
            except Exception as exc:
                self.logger.warning("Burn-in startup Telegram notification failed: %s", exc)
                self.record_event(
                    "BURN_IN_TELEGRAM_WARNING",
                    allowed=True,
                    reason="telegram_startup_failed",
                    message=str(exc),
                )
        return result

    def start_loop(self) -> dict[str, Any]:
        """Increment loop counter and enforce max loop count."""
        self.loop_count += 1
        allowed = self.loop_count <= self.max_loops
        result = self._result(
            allowed,
            "PASS" if allowed else "BURN_IN_MAX_LOOPS_REACHED",
            f"burn-in loop {self.loop_count}/{self.max_loops}",
            loop_count=self.loop_count,
            max_loops=self.max_loops,
        )
        self.record_event(
            "BURN_IN_LOOP_START",
            allowed=allowed,
            reason=str(result["reason"]),
            message=str(result["message"]),
            context={"loop_count": self.loop_count, "max_loops": self.max_loops},
        )
        return result

    def finish(self, message: str = "burn-in completed") -> dict[str, Any]:
        result = self._result(True, "BURN_IN_DONE", message)
        self.record_event(
            "BURN_IN_DONE",
            allowed=True,
            reason=str(result["reason"]),
            message=message,
            context=self.get_runtime_snapshot(),
        )
        return result

    def fail(self, reason: str, message: str, context: dict[str, Any] | None = None) -> dict[str, Any]:
        result = self._result(False, reason, message)
        self.record_event(
            "BURN_IN_EXCEPTION_EXIT",
            allowed=False,
            reason=reason,
            message=message,
            context=context,
        )
        return result

    def get_runtime_snapshot(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "order_mode": self.order_mode,
            "app_profile": self.app_profile,
            "product_type": self.product_type,
            "position_mode": self.position_mode,
            "symbols": sorted(self.symbols),
            "max_loops": self.max_loops,
            "max_live_orders": self.max_live_orders,
            "live_order_count": self.live_order_count,
            "max_order_notional": self.max_order_notional,
            "max_total_notional": self.max_total_notional,
            "total_live_notional": self.total_live_notional,
            "allow_open": self.allow_open,
            "auto_close": self.auto_close,
            "exit_after_done": self.exit_after_done,
        }

    def validate_static_guards(self) -> dict[str, Any]:
        """Validate static live/burn-in guardrails before any order can be placed."""
        checks: list[str] = []

        if not self.enabled:
            checks.append("BURN_IN_ENABLED must be true")
        if self.order_mode != "live":
            checks.append("ORDER_MODE must be live")
        if not self.global_trading_enabled:
            checks.append("GLOBAL_TRADING_ENABLED must be true")
        if not self.enable_live_trading:
            checks.append("ENABLE_LIVE_TRADING must be true")
        if self.app_profile != "live":
            checks.append("APP_PROFILE must be live")
        if self.product_type != "usdm_futures":
            checks.append("BINANCE_PRODUCT_TYPE must be usdm_futures")
        if get_bool_env("BINANCE_TESTNET", True):
            checks.append("BINANCE_TESTNET must be false for live burn-in")
        if self.position_mode != "one_way":
            checks.append("BINANCE_FUTURES_POSITION_MODE must be one_way")
        if self.require_live_confirmation and self.live_confirmation_code != self.CONFIRMATION_CODE:
            checks.append("LIVE_CONFIRMATION_CODE mismatch")
        if self.require_confirmation and self.live_confirmation_code != self.CONFIRMATION_CODE:
            checks.append("BURN_IN_REQUIRE_CONFIRMATION requires live confirmation code")
        if not self.symbols:
            checks.append("BURN_IN_SYMBOLS must not be empty")
        if self.max_live_orders <= 0:
            checks.append("BURN_IN_MAX_LIVE_ORDERS must be > 0")
        if self.max_order_notional <= 0:
            checks.append("BURN_IN_MAX_ORDER_NOTIONAL must be > 0")
        if self.max_total_notional <= 0:
            checks.append("BURN_IN_MAX_TOTAL_NOTIONAL must be > 0")

        api_key = (
            str(get_env("BINANCE_LIVE_API_KEY", "")).strip()
            if not get_bool_env("BINANCE_TESTNET", True)
            else str(get_env("BINANCE_TESTNET_API_KEY", "")).strip()
        )
        if is_placeholder_value(api_key):
            checks.append("Binance API key is missing or placeholder")

        if checks:
            return self._result(False, "BURN_IN_STATIC_GUARD_FAILED", " | ".join(checks), checks=checks)
        return self._result(True, "PASS", "burn-in static guards passed")

    def validate_symbol(self, symbol: str) -> dict[str, Any]:
        target = str(symbol).strip().upper()
        if target not in self.symbols:
            return self._result(False, "BURN_IN_SYMBOL_NOT_ALLOWED", f"{target} is not in BURN_IN_SYMBOLS")
        return self._result(True, "PASS", f"{target} is allowed")

    def _available_usdt_balance(self) -> float:
        balances = self.client.get_account_balances()
        for item in balances:
            asset = str(item.get("asset", "")).upper()
            if asset != "USDT":
                continue
            for key in ("available_balance", "free", "balance", "wallet_balance"):
                value = item.get(key)
                if value is not None:
                    return self._to_float(value, 0.0)
        return 0.0

    def _current_total_notional(self) -> float:
        rows = self.db.query_all(
            """
            SELECT quantity, avg_price
            FROM position
            WHERE status = 'OPEN'
            """
        )
        total = 0.0
        for row in rows:
            total += abs(self._to_float(row.get("quantity"), 0.0)) * self._to_float(row.get("avg_price"), 0.0)
        return total

    def _is_open_intent(self, signal: dict[str, Any], current_position: dict[str, Any] | None = None) -> bool:
        signal_type = str(signal.get("signal_type", "")).upper()
        state = self.order_service._extract_position_state(current_position)  # noqa: SLF001 - intentional adapter reuse
        net_qty = self._to_float(state.get("net_qty"), 0.0)
        if signal_type == "BUY":
            return net_qty >= 0
        if signal_type == "SELL":
            return net_qty <= 0
        return False

    def preflight(
        self,
        symbol: str,
        reference_price: float | None = None,
        quantity: float | None = None,
        signal: dict[str, Any] | None = None,
        current_position: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Run live burn-in preflight before allowing a real order."""
        target = str(symbol).strip().upper()
        failures: list[str] = []
        details: dict[str, Any] = {}

        static = self.validate_static_guards()
        if not static.get("allowed"):
            failures.append(str(static.get("reason")))
            details["static"] = static

        symbol_check = self.validate_symbol(target)
        if not symbol_check.get("allowed"):
            failures.append(str(symbol_check.get("reason")))

        if self.live_order_count >= self.max_live_orders:
            failures.append("BURN_IN_MAX_LIVE_ORDERS_REACHED")

        try:
            available_balance = self._available_usdt_balance()
            details["available_balance"] = available_balance
            if available_balance < self.min_available_balance:
                failures.append("MIN_AVAILABLE_BALANCE_NOT_MET")
        except Exception as exc:
            failures.append("ACCOUNT_BALANCE_CHECK_FAILED")
            details["balance_error"] = str(exc)

        try:
            rules = self.order_service.rule_service.parse_symbol_rules(target)
            details["rules"] = {
                "status": rules.get("status"),
                "min_notional": str(rules.get("min_notional")),
                "market_step_size": str(rules.get("market_step_size")),
                "price_tick_size": str(rules.get("price_tick_size")),
            }
            if rules.get("status") != "TRADING":
                failures.append("SYMBOL_NOT_TRADING")
            if "MARKET" not in {str(x).upper() for x in rules.get("order_types", [])}:
                failures.append("MARKET_ORDER_NOT_ALLOWED")
        except Exception as exc:
            failures.append("EXCHANGE_RULE_CHECK_FAILED")
            details["rules_error"] = str(exc)

        notional = 0.0
        if reference_price is not None and quantity is not None:
            notional = max(0.0, self._to_float(reference_price, 0.0) * self._to_float(quantity, 0.0))
            details["order_notional"] = notional
            if notional > self.max_order_notional:
                failures.append("BURN_IN_MAX_ORDER_NOTIONAL_EXCEEDED")
            if self.total_live_notional + notional > self.max_total_notional:
                failures.append("BURN_IN_MAX_TOTAL_NOTIONAL_EXCEEDED")
            if self._current_total_notional() + notional > self.max_total_notional:
                failures.append("BURN_IN_CURRENT_TOTAL_NOTIONAL_EXCEEDED")

        if signal and not self.allow_open and self._is_open_intent(signal, current_position):
            failures.append("BURN_IN_OPEN_DISABLED")

        if reference_price is not None and quantity is not None and signal:
            risk = self.risk_service.evaluate_order_risk(
                order_mode="live",
                symbol=target,
                intent="OPEN_LONG" if str(signal.get("signal_type", "")).upper() == "BUY" else "OPEN_SHORT",
                qty=self._to_float(quantity, 0.0),
                price=self._to_float(reference_price, 0.0),
                strategy_code=str(signal.get("strategy_code", "UNKNOWN")),
                available_balance=details.get("available_balance"),
                initial_balance=details.get("available_balance"),
            )
            details["risk"] = risk
            if not risk.get("allowed"):
                failures.append(f"RISK_REJECTED:{risk.get('reason')}")

        allowed = not failures
        reason = "PASS" if allowed else failures[0]
        message = "burn-in preflight passed" if allowed else " | ".join(failures)
        result = self._result(allowed, reason, message, failures=failures, details=details)
        self.record_event(
            "BURN_IN_PREFLIGHT",
            symbol=target,
            allowed=allowed,
            reason=reason,
            message=message,
            context=result,
        )
        return result

    def validate_order_intent(
        self,
        signal: dict[str, Any],
        quantity: float,
        reference_price: float,
        current_position: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Validate a concrete burn-in order after ExchangeRuleService normalization."""
        symbol = str(signal.get("symbol", "")).strip().upper()
        notional = self._to_float(quantity, 0.0) * self._to_float(reference_price, 0.0)
        result = self.preflight(
            symbol=symbol,
            reference_price=reference_price,
            quantity=quantity,
            signal=signal,
            current_position=current_position,
        )
        if result.get("allowed"):
            result["notional"] = notional
        self.record_event(
            "BURN_IN_ORDER_PRECHECK",
            symbol=symbol,
            allowed=bool(result.get("allowed")),
            reason=str(result.get("reason")),
            message=str(result.get("message")),
            context={"signal": signal, "quantity": quantity, "reference_price": reference_price, "result": result},
        )
        return result

    def register_order_result(self, order_result: dict[str, Any]) -> None:
        """Record successful or rejected order result and update burn-in counters."""
        symbol = str(order_result.get("symbol", "")).upper()
        status = str(order_result.get("order_status", "")).upper()
        local_order_id = order_result.get("local_order_id")
        client_order_id = (order_result.get("local_order") or {}).get("client_order_id")
        quantity = self._to_float(order_result.get("quantity"), 0.0)
        price = self._to_float((order_result.get("local_order") or {}).get("price"), 0.0)
        notional = quantity * price
        created = local_order_id is not None and status not in {"SKIPPED", "REJECTED", "FAILED"}

        if created:
            self.live_order_count += 1
            self.total_live_notional += notional

        self.record_event(
            "BURN_IN_ORDER_CREATED" if created else "BURN_IN_ORDER_RESULT",
            symbol=symbol,
            order_id=local_order_id,
            client_order_id=client_order_id,
            allowed=bool(order_result.get("success")),
            reason=status,
            message=str(order_result.get("message", "")),
            context=order_result,
        )
        self.record_event(
            "BURN_IN_ORDER_STATUS",
            symbol=symbol,
            order_id=local_order_id,
            client_order_id=client_order_id,
            allowed=status == "FILLED",
            reason=status,
            message=f"order status updated: {status}",
            context=order_result,
        )

    def sync_positions(self, symbol: str | None = None) -> dict[str, Any]:
        """Sync exchange positions and record the result."""
        result = self.position_service.sync_positions_from_exchange(symbol=symbol)
        self.position_sync_count += 1
        self.record_event(
            "BURN_IN_POSITION_SYNC",
            symbol=symbol or "",
            allowed=bool(result.get("success", True)),
            reason="PASS" if result.get("success", True) else "POSITION_SYNC_FAILED",
            message="position sync completed",
            context=result,
        )
        return result

    def auto_close_positions(self, symbols: set[str] | None = None) -> dict[str, Any]:
        """Close burn-in positions using reduce-only market orders."""
        if not self.auto_close:
            result = {"success": True, "skipped": True, "reason": "BURN_IN_AUTO_CLOSE=false"}
            self.record_event("BURN_IN_AUTO_CLOSE", allowed=True, reason="SKIPPED", message=result["reason"])
            return result

        target_symbols = symbols or set(self.symbols)
        closed: list[dict[str, Any]] = []
        errors: list[dict[str, Any]] = []

        for symbol in sorted(target_symbols):
            try:
                positions = self.client.get_futures_positions(symbol=symbol)
                position_amt = 0.0
                reference_price = 0.0
                for item in positions:
                    if str(item.get("symbol", "")).upper() == symbol.upper():
                        position_amt = self._to_float(item.get("position_amt", item.get("positionAmt")), 0.0)
                        reference_price = self._to_float(
                            item.get("mark_price", item.get("markPrice", item.get("entry_price", item.get("entryPrice")))),
                            0.0,
                        )
                        if abs(position_amt) > 1e-12:
                            break

                if abs(position_amt) <= 1e-12:
                    self.record_event(
                        "BURN_IN_AUTO_CLOSE",
                        symbol=symbol,
                        allowed=True,
                        reason="NO_OPEN_POSITION",
                        message="no open position to close",
                    )
                    continue

                side = "SELL" if position_amt > 0 else "BUY"
                quantity = abs(position_amt)
                client_order_id = self.make_client_order_id(symbol)
                if reference_price <= 0:
                    reference_price = self._to_float(
                        self.order_service.rule_service.get_symbol_info(symbol).get("lastPrice"),
                        0.0,
                    )
                if reference_price <= 0:
                    reference_price = self._to_float(
                        item.get("entry_price", item.get("entryPrice", 0.0)) if positions else 0.0,
                        0.0,
                    )

                signal = {
                    "symbol": symbol,
                    "strategy_code": str(get_env("DEFAULT_STRATEGY_CODE", "striker_v1")),
                    "signal_type": "SELL" if side == "SELL" else "BUY",
                    "signal_price": reference_price,
                    "signal_time": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "extra_json": json.dumps({"burn_in_auto_close": True}),
                    "reduce_only": True,
                    "client_order_id": client_order_id,
                    "quantity_override": quantity,
                }
                positions_map = self.position_service.build_positions_map()
                order_result = self.order_service.place_order_from_signal(
                    signal=signal,
                    current_position=positions_map.get(symbol),
                )
                sync_result = self.sync_positions(symbol=symbol)
                payload = {
                    "symbol": symbol,
                    "side": side,
                    "quantity": quantity,
                    "order_result": order_result,
                    "sync_result": sync_result,
                }
                closed.append(payload)
                self.record_event(
                    "BURN_IN_AUTO_CLOSE",
                    symbol=symbol,
                    order_id=order_result.get("local_order_id"),
                    client_order_id=client_order_id,
                    allowed=bool(order_result.get("success")),
                    reason="AUTO_CLOSE_SENT",
                    message="reduce-only close order sent",
                    context=payload,
                )
            except Exception as exc:
                error = {"symbol": symbol, "error": str(exc)}
                errors.append(error)
                self.logger.exception("Burn-in auto close failed symbol=%s error=%s", symbol, exc)
                self.record_event(
                    "BURN_IN_AUTO_CLOSE_FAILED",
                    symbol=symbol,
                    allowed=False,
                    reason="AUTO_CLOSE_FAILED",
                    message=str(exc),
                    context=error,
                )
                if self.notifier is not None:
                    try:
                        self.notifier.send_error(
                            "Burn-in Auto Close Failed",
                            f"{symbol}: {exc}\nManual position check is required.",
                        )
                    except Exception as notify_exc:
                        self.logger.warning("Auto-close error notification failed: %s", notify_exc)

        return {
            "success": len(errors) == 0,
            "closed_count": len(closed),
            "error_count": len(errors),
            "closed": closed,
            "errors": errors,
        }

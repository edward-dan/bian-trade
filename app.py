from __future__ import annotations

import logging
import time
from typing import Any

from utils.logger import setup_file_logging

from db.database import Database
from db.init_db import init_db
from indicators.indicator_engine import IndicatorEngine
from services.market_service import MarketService
from services.order_service import OrderService
from services.position_service import PositionService
from services.schema_service import ensure_core_schema
from services.signal_service import SignalService
from services.strategy_tuner import StrategyTuner
from utils.config_loader import (
    get_bool_env,
    get_env,
    get_float_env,
    get_int_env,
    load_project_env,
)


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("app")


class TradingApp:
    """Main runtime app for market -> indicators -> signals -> orders -> positions."""

    def __init__(self) -> None:
        load_project_env()

        # Runtime config
        self.auto_init_db = get_bool_env("AUTO_INIT_DB", True)
        self.auto_seed_data = get_bool_env("AUTO_SEED_DATA", False)
        self.check_binance_on_startup = get_bool_env("CHECK_BINANCE_ON_STARTUP", False)
        self.startup_ping_enabled = get_bool_env("STARTUP_PING_ENABLED", True)
        self.paper_startup_ping_enabled = get_bool_env("PAPER_STARTUP_PING_ENABLED", False)

        self.default_interval = str(get_env("DEFAULT_INTERVAL", "15m"))
        self.default_kline_limit = get_int_env("DEFAULT_KLINE_LIMIT", 200)
        self.default_strategy_code = str(get_env("DEFAULT_STRATEGY_CODE", "striker_v1"))
        self.loop_sleep_seconds = get_float_env("LOOP_SLEEP_SECONDS", 60.0)
        self.run_once_only = get_bool_env("RUN_ONCE_ONLY", False)

        self.tg_enabled = get_bool_env("TG_ENABLED", False)
        self.tg_notify_signal = get_bool_env("TG_NOTIFY_SIGNAL", False)
        self.tg_notify_order = get_bool_env("TG_NOTIFY_ORDER", False)
        self.tg_notify_fill = get_bool_env("TG_NOTIFY_FILL", False)
        self.tg_notify_error = get_bool_env("TG_NOTIFY_ERROR", True)
        self.tg_notify_risk = get_bool_env("TG_NOTIFY_RISK", False)
        self.tg_notify_heartbeat = get_bool_env("TG_NOTIFY_HEARTBEAT", False)
        self.tg_heartbeat_minutes = get_int_env("TG_HEARTBEAT_MINUTES", 60)
        self.send_startup_notification = get_bool_env("SEND_STARTUP_NOTIFICATION", False)

        self.order_mode = str(get_env("ORDER_MODE", "signal_only")).strip().lower()
        self.enable_live_trading = get_bool_env("ENABLE_LIVE_TRADING", False)
        self.app_profile = str(get_env("APP_PROFILE", "testnet")).strip().lower()
        self.require_live_confirmation = get_bool_env("REQUIRE_LIVE_CONFIRMATION", True)
        self.live_confirmation_code = str(get_env("LIVE_CONFIRMATION_CODE", "")).strip()
        self.require_app_profile_live_for_real_trading = get_bool_env(
            "REQUIRE_APP_PROFILE_LIVE_FOR_REAL_TRADING",
            True,
        )

        self.max_orders_per_cycle = get_int_env("MAX_ORDERS_PER_CYCLE", 3)
        self.max_consecutive_runtime_errors = get_int_env("MAX_CONSECUTIVE_RUNTIME_ERRORS", 5)
        self.stop_on_position_sync_error = get_bool_env("STOP_ON_POSITION_SYNC_ERROR", False)

        # final live safety switches
        self.global_trading_enabled = get_bool_env("GLOBAL_TRADING_ENABLED", True)
        self.allow_new_positions = get_bool_env("ALLOW_NEW_POSITIONS", True)
        self.allow_close_positions = get_bool_env("ALLOW_CLOSE_POSITIONS", True)
        self.stop_on_sync_mismatch = get_bool_env("STOP_ON_SYNC_MISMATCH", False)
        self.stop_on_runtime_circuit_break = get_bool_env("STOP_ON_RUNTIME_CIRCUIT_BREAK", True)
        self.stop_on_manual_disable = get_bool_env("STOP_ON_MANUAL_DISABLE", True)

        self.consecutive_runtime_errors = 0
        self.burn_in_enabled = get_bool_env("BURN_IN_ENABLED", False)
        self.burn_in_max_cycles = get_int_env("BURN_IN_MAX_LOOPS", get_int_env("BURN_IN_MAX_CYCLES", 10))
        self.burn_in_max_live_orders = get_int_env("BURN_IN_MAX_LIVE_ORDERS", 1)
        self.burn_in_live_order_count = 0
        self.burn_in_check_sync_every = get_int_env("BURN_IN_CHECK_SYNC_EVERY", 3)
        self.burn_in_exit_on_mismatch = get_bool_env("BURN_IN_EXIT_ON_MISMATCH", True)
        burn_in_symbols_raw = str(get_env("BURN_IN_SYMBOLS", "")).strip()
        self.burn_in_symbols = {
            s.strip().upper()
            for s in burn_in_symbols_raw.split(",")
            if s.strip()
        }

        # startup steps before DB object creation
        if self.auto_init_db:
            init_db()
            logger.info("Database initialized (AUTO_INIT_DB=true)")

        if self.auto_seed_data:
            self._run_seed_data_safe()

        # services
        self.db = Database()
        ensure_core_schema(self.db)
        self.market_service = MarketService(
            db=self.db,
            default_interval=self.default_interval,
            default_kline_limit=self.default_kline_limit,
        )
        self.indicator_engine = IndicatorEngine()
        self.signal_service = SignalService(
            db=self.db,
            default_strategy_code=self.default_strategy_code,
        )

        # optional notifier
        self.notifier = self._build_notifier()
        self._validate_live_startup_guard()

        self.order_service = OrderService(db=self.db)
        self.position_service = PositionService(db=self.db)
        self.strategy_tuner = StrategyTuner()

        # 文件日志初始化
        log_path = setup_file_logging()
        if log_path:
            logger.info("File logging enabled: %s", log_path)

        # 心跳计时器
        self._last_heartbeat_time = time.time()
        self._total_cycle_count = 0
        self._app_start_time = time.time()

    @staticmethod
    def _is_zero(value: float | None, tol: float = 1e-8) -> bool:
        if value is None:
            return True
        return abs(value) <= tol

    @staticmethod
    def _to_float_any(value: Any) -> float | None:
        if value is None:
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    def _load_latest_local_positions_map(self, symbols: set[str]) -> dict[str, dict[str, Any]]:
        if not symbols:
            return {}
        placeholders = ", ".join(["?" for _ in symbols])
        rows = self.db.query_all(
            f"""
            SELECT id, symbol, quantity, avg_price, status, updated_at
            FROM position
            WHERE symbol IN ({placeholders})
            ORDER BY id DESC
            """,
            tuple(symbols),
        )
        latest: dict[str, dict[str, Any]] = {}
        for row in rows:
            symbol = str(row.get("symbol") or "").strip().upper()
            if symbol and symbol not in latest:
                latest[symbol] = row
        return latest

    def _run_consistency_check_for_symbols(self, symbols: set[str]) -> dict[str, Any]:
        """Lightweight in-app consistency check for specific symbols."""
        if not symbols:
            return {
                "checked": 0,
                "mismatched": 0,
                "mismatch_symbols": [],
                "details": [],
            }

        local_map = self._load_latest_local_positions_map(symbols)
        details: list[dict[str, Any]] = []
        mismatch_symbols: list[str] = []

        for symbol in sorted(symbols):
            local_row = local_map.get(symbol) or {}
            local_status = str(local_row.get("status") or "").upper()
            local_qty_raw = self._to_float_any(local_row.get("quantity"))
            local_price = self._to_float_any(local_row.get("avg_price"))
            local_qty = (
                local_qty_raw
                if local_status == "OPEN" and not self._is_zero(local_qty_raw)
                else 0.0
            )

            exchange_positions = self.position_service.client.get_futures_positions(symbol=symbol)
            exchange_qty = 0.0
            exchange_entry_price: float | None = None
            exchange_position_side = "NET"

            for p in exchange_positions:
                qty = self._to_float_any(p.get("position_amt"))
                if not self._is_zero(qty):
                    exchange_qty = float(qty or 0.0)
                    exchange_entry_price = self._to_float_any(p.get("entry_price"))
                    exchange_position_side = str(p.get("position_side") or "NET")
                    break

            quantity_match = abs((local_qty or 0.0) - (exchange_qty or 0.0)) <= 1e-8
            if self._is_zero(local_qty) and self._is_zero(exchange_qty):
                price_match = True
            elif (local_price is None) != (exchange_entry_price is None):
                price_match = False
            elif local_price is None and exchange_entry_price is None:
                price_match = False
            else:
                price_match = abs(float(local_price) - float(exchange_entry_price)) <= 1e-6

            overall_match = quantity_match and price_match
            if not overall_match:
                mismatch_symbols.append(symbol)

            details.append(
                {
                    "symbol": symbol,
                    "local_quantity": local_qty,
                    "exchange_quantity": exchange_qty,
                    "local_avg_price": local_price,
                    "exchange_entry_price": exchange_entry_price,
                    "local_status": local_status,
                    "exchange_position_side": exchange_position_side,
                    "quantity_match": quantity_match,
                    "price_match": price_match,
                    "overall_match": overall_match,
                }
            )

        return {
            "checked": len(symbols),
            "mismatched": len(mismatch_symbols),
            "mismatch_symbols": mismatch_symbols,
            "details": details,
        }

    def _run_burn_in_consistency_check(self) -> dict[str, Any]:
        """Burn-in consistency check wrapper."""
        return self._run_consistency_check_for_symbols(set(self.burn_in_symbols))

    def _notify_startup_guard_failed(self, message: str) -> None:
        if self.notifier is None:
            return
        self._safe_notify("send_error", "Startup Guard Failed", message)
        self._safe_notify("send_startup", f"启动拦截\n{message}")

    def _validate_live_startup_guard(self) -> None:
        """Validate startup guard rails for live mode."""
        if self.order_mode != "live":
            return

        reasons: list[str] = []
        if not self.enable_live_trading:
            reasons.append("ENABLE_LIVE_TRADING must be true when ORDER_MODE=live")

        if self.require_app_profile_live_for_real_trading and self.app_profile != "live":
            reasons.append(
                "APP_PROFILE must be live when REQUIRE_APP_PROFILE_LIVE_FOR_REAL_TRADING=true"
            )

        if self.require_live_confirmation and self.live_confirmation_code != "I_UNDERSTAND_THE_RISK":
            reasons.append(
                "LIVE_CONFIRMATION_CODE mismatch; expected I_UNDERSTAND_THE_RISK"
            )
        if not self.global_trading_enabled:
            reasons.append("GLOBAL_TRADING_ENABLED must be true when ORDER_MODE=live")

        if reasons:
            message = " | ".join(reasons)
            logger.error("Live startup guard rejected: %s", message)
            self._notify_startup_guard_failed(message)
            raise RuntimeError(f"Live startup guard rejected: {message}")

    def _build_skipped_order_result(self, signal: dict[str, Any], reason: str) -> dict[str, Any]:
        symbol = str(signal.get("symbol", "")).strip()
        signal_type = str(signal.get("signal_type", "")).strip().upper()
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
            "message": reason,
            "raw": None,
        }

    def _extract_net_qty(self, state: dict[str, Any] | None) -> float:
        if not state:
            return 0.0
        net = self._to_float_any(state.get("net_qty"))
        if net is not None:
            return float(net)
        long_qty = self._to_float_any(state.get("long_qty")) or 0.0
        short_qty = self._to_float_any(state.get("short_qty")) or 0.0
        return float(long_qty - short_qty)

    def _is_opening_or_closing(self, signal_type: str, net_qty: float) -> tuple[bool, bool]:
        """Return (is_opening, is_closing) for one-way style lightweight gating."""
        st = signal_type.upper()
        if st == "BUY":
            return net_qty >= 0, net_qty < 0
        if st == "SELL":
            return net_qty <= 0, net_qty > 0
        return False, False

    def _run_seed_data_safe(self) -> None:
        try:
            from db.seed_data import seed_data

            seed_data()
            logger.info("Seed data completed (AUTO_SEED_DATA=true)")
        except Exception as exc:
            logger.warning("Seed data failed or unavailable: %s", exc)

    def _build_notifier(self) -> Any | None:
        if not self.tg_enabled:
            return None
        try:
            from utils.telegram_notifier import TelegramNotifier

            notifier = TelegramNotifier()
            logger.info("Telegram notifier enabled")
            return notifier
        except Exception as exc:
            logger.warning("Telegram notifier unavailable: %s", exc)
            return None

    def _safe_notify(self, method: str, *args: Any, **kwargs: Any) -> None:
        if self.notifier is None:
            return
        try:
            fn = getattr(self.notifier, method, None)
            if callable(fn):
                fn(*args, **kwargs)
        except Exception as exc:
            logger.warning("Telegram notify failed method=%s error=%s", method, exc)

    def startup_checks(self) -> None:
        """Run startup checks and notifications."""
        startup_profile_msg = (
            "Startup profile | APP_PROFILE=%s ORDER_MODE=%s BINANCE_TESTNET=%s "
            "ORDER_QUOTE_AMOUNT=%s MAX_SYMBOL_POSITION=%s MAX_ORDERS_PER_CYCLE=%s "
            "GLOBAL_TRADING_ENABLED=%s ALLOW_NEW_POSITIONS=%s ALLOW_CLOSE_POSITIONS=%s"
        )
        logger.info(
            startup_profile_msg,
            self.app_profile,
            self.order_mode,
            getattr(self.market_service.client, "testnet", None),
            self.order_service.order_quote_amount,
            self.order_service.max_symbol_position,
            self.max_orders_per_cycle,
            self.global_trading_enabled,
            self.allow_new_positions,
            self.allow_close_positions,
        )
        logger.info(
            "客户端状态 | 交易客户端：%s | 行情客户端：public",
            "已初始化" if self.order_mode == "live" else "未初始化",
        )
        if self.order_mode == "live":
            logger.warning("LIVE MODE ACTIVE")

        logger.info(
            "Burn-in config | BURN_IN_ENABLED=%s BURN_IN_MAX_LOOPS=%s "
            "BURN_IN_MAX_LIVE_ORDERS=%s BURN_IN_CHECK_SYNC_EVERY=%s BURN_IN_SYMBOLS=%s",
            self.burn_in_enabled,
            self.burn_in_max_cycles,
            self.burn_in_max_live_orders,
            self.burn_in_check_sync_every,
            ",".join(sorted(self.burn_in_symbols)) if self.burn_in_symbols else "",
        )

        should_ping = (
            self.startup_ping_enabled
            and self.check_binance_on_startup
            and (self.order_mode != "paper" or self.paper_startup_ping_enabled)
        )
        if should_ping:
            try:
                pong = self.market_service.client.ping()
                logger.info("Binance startup ping ok: %s", pong)
            except Exception as exc:
                logger.warning("Binance startup ping failed: %s", exc)

        if self.send_startup_notification:
            msg = (
                f"启动配置\n"
                f"APP_PROFILE={self.app_profile}\n"
                f"ORDER_MODE={self.order_mode}\n"
                f"BINANCE_TESTNET={getattr(self.market_service.client, 'testnet', None)}\n"
                f"ORDER_QUOTE_AMOUNT={self.order_service.order_quote_amount}\n"
                f"MAX_SYMBOL_POSITION={self.order_service.max_symbol_position}\n"
                f"MAX_ORDERS_PER_CYCLE={self.max_orders_per_cycle}\n"
                f"GLOBAL_TRADING_ENABLED={self.global_trading_enabled}\n"
                f"ALLOW_NEW_POSITIONS={self.allow_new_positions}\n"
                f"ALLOW_CLOSE_POSITIONS={self.allow_close_positions}\n"
                f"PRODUCT_TYPE={self.market_service.product_type}"
            )
            if self.order_mode == "live":
                msg += "\nLIVE MODE ACTIVE"
            self._safe_notify("send_startup", msg)

    def run_once(self) -> dict[str, int]:
        """Execute one full cycle and return summary metrics."""
        logger.info(
            "Cycle start | ORDER_MODE=%s ENABLE_LIVE_TRADING=%s GLOBAL_TRADING_ENABLED=%s",
            self.order_mode,
            self.order_service.enable_live_trading,
            self.global_trading_enabled,
        )
        symbol_names = self.market_service.get_enabled_symbol_names()
        if self.burn_in_enabled:
            if not self.burn_in_symbols:
                logger.warning("Burn-in enabled but BURN_IN_SYMBOLS is empty; no symbols will be processed.")
                symbol_names = []
            else:
                symbol_names = [s for s in symbol_names if s in self.burn_in_symbols]
        total_symbols = len(symbol_names)

        if total_symbols == 0:
            logger.warning("No enabled symbols found.")
            return {
                "total_symbols": 0,
                "fetched_success": 0,
                "generated_signals": 0,
                "saved_signals": 0,
                "placed_orders": 0,
                "applied_positions": 0,
            }

        strategy_cfg = self.signal_service.load_strategy_config(self.default_strategy_code)
        if self.order_mode == "paper" and not strategy_cfg:
            symbols_text = ",".join(symbol_names)
            msg = (
                "【策略参数状态】\n"
                f"交易对：{symbols_text}\n"
                f"周期：{self.default_interval}\n"
                "状态：无合格参数\n"
                "处理：保持观望，不交易"
            )
            logger.warning("Paper mode no qualified params; keep watching. symbols=%s interval=%s", symbols_text, self.default_interval)
            if self.tg_enabled:
                self._safe_notify("send_text", msg)
            return {
                "total_symbols": total_symbols,
                "fetched_success": 0,
                "generated_signals": 0,
                "saved_signals": 0,
                "placed_orders": 0,
                "applied_positions": 0,
            }

        strategy_params = {}
        if strategy_cfg:
            strategy_params = self.signal_service.parse_strategy_params(strategy_cfg.get("params_json"))
        strategy_code = (strategy_cfg or {}).get("strategy_code", self.default_strategy_code)
        strategy_version = (strategy_cfg or {}).get("strategy_version", "")
        strategy_source = (strategy_cfg or {}).get("source", "")
        strategy_status = (strategy_cfg or {}).get("status", "")
        strategy_param_hash = (strategy_cfg or {}).get("param_hash", "")
        runtime_interval = str((strategy_cfg or {}).get("interval") or self.default_interval)
        take_profit_pct = strategy_params.get("take_profit_pct", 0.03)
        stop_loss_pct = strategy_params.get("stop_loss_pct", 0.01)
        cooldown_bars_after_stop_loss = strategy_params.get("cooldown_bars_after_stop_loss", 12)
        max_consecutive_stop_losses = strategy_params.get("max_consecutive_stop_losses", 2)
        cooldown_bars_after_consecutive_stop_losses = strategy_params.get(
            "cooldown_bars_after_consecutive_stop_losses",
            24,
        )
        logger.info(
            "Run strategy params | strategy_code=%s short_window=%s long_window=%s rsi_period=%s",
            strategy_code,
            strategy_params.get("short_window"),
            strategy_params.get("long_window"),
            strategy_params.get("rsi_period"),
        )
        if self.order_mode == "paper":
            mode_zh = "模拟盘"
            source_zh = "Walk-forward" if str(strategy_source).lower() == "walk_forward" else strategy_source
            status_zh = "模拟盘启用" if str(strategy_status).lower() == "paper_enabled" else str(strategy_status)
            symbols_text = ",".join(symbol_names)
            paper_simulation_enabled = "是" if self.global_trading_enabled else "否"
            logger.info(
                "当前模式：%s | 交易对：%s | 周期：%s | 策略：%s | 策略版本：%s | 参数来源：%s | 参数状态：%s | 真实下单：否 | 模拟下单：%s",
                mode_zh,
                symbols_text,
                runtime_interval,
                strategy_code,
                strategy_version,
                source_zh,
                status_zh,
                paper_simulation_enabled,
            )
            logger.info(
                "加载参数 | param_hash=%s 止盈比例=%.2f%% 止损比例=%.2f%% 止损后冷却=%s 连续止损阈值=%s 连续止损后冷却=%s",
                strategy_param_hash,
                float(take_profit_pct) * 100.0,
                float(stop_loss_pct) * 100.0,
                cooldown_bars_after_stop_loss,
                max_consecutive_stop_losses,
                cooldown_bars_after_consecutive_stop_losses,
            )

        fetched_map = self.market_service.fetch_klines_for_symbols(
            symbols=symbol_names,
            interval=runtime_interval,
            limit=self.default_kline_limit,
        )
        fetched_success = sum(1 for item in fetched_map.values() if bool(item.get("success")))

        # 动态策略参数调整：基于市场波动率
        if self.strategy_tuner.enabled:
            # 先将原始 K 线转为 DataFrame 以计算波动率
            raw_df_map = self.indicator_engine.process_multi_symbol_klines(
                data_map=fetched_map,
                params=None,
            )
            vol_result = self.strategy_tuner.compute_average_volatility(raw_df_map)
            volatility_level = vol_result.get("volatility_level", "NORMAL")
            logger.info(
                "Strategy tuning | avg_atr_pct=%s level=%s samples=%s",
                vol_result.get("avg_atr_pct"),
                volatility_level,
                vol_result.get("sample_count"),
            )
            strategy_params = self.strategy_tuner.adjust_params(
                baseline_params=strategy_params,
                volatility_level=volatility_level,
            )
            logger.info(
                "Tuned strategy params | short_window=%s long_window=%s "
                "buy_threshold=%s sell_threshold=%s tuned=%s",
                strategy_params.get("short_window"),
                strategy_params.get("long_window"),
                strategy_params.get("buy_threshold"),
                strategy_params.get("sell_threshold"),
                strategy_params.get("_tuned"),
            )

        df_map = self.indicator_engine.process_multi_symbol_klines(
            data_map=fetched_map,
            params=strategy_params,
        )

        signals = self.signal_service.generate_signals_for_all(
            data_map=df_map,
            strategy_code=self.default_strategy_code,
        )
        generated_signals = len(signals)

        saved_signals = self.signal_service.save_signals(signals)

        positions_map = self.position_service.build_positions_map()

        executable_signals: list[dict[str, Any]] = []
        skipped_by_app_gate: list[dict[str, Any]] = []

        if not self.global_trading_enabled:
            reason = "global_trading_disabled"
            logger.warning("GLOBAL_TRADING_ENABLED=false, skip all order execution.")
            skipped_by_app_gate = [self._build_skipped_order_result(signal=s, reason=reason) for s in signals]
            if self.order_mode == "live" and self.stop_on_manual_disable:
                raise RuntimeError("GLOBAL_TRADING_ENABLED=false and STOP_ON_MANUAL_DISABLE=true")
        else:
            for signal in signals:
                signal_type = str(signal.get("signal_type", "")).strip().upper()
                symbol = str(signal.get("symbol", "")).strip().upper()

                if signal_type not in {"BUY", "SELL"}:
                    executable_signals.append(signal)
                    continue

                state = positions_map.get(symbol)
                net_qty = self._extract_net_qty(state)
                is_opening, is_closing = self._is_opening_or_closing(signal_type, net_qty)

                if is_opening and not self.allow_new_positions:
                    skipped_by_app_gate.append(
                        self._build_skipped_order_result(signal, "new_positions_disabled")
                    )
                    logger.warning(
                        "Skip signal due to ALLOW_NEW_POSITIONS=false | symbol=%s signal_type=%s net_qty=%s",
                        symbol,
                        signal_type,
                        net_qty,
                    )
                    continue

                if is_closing and not self.allow_close_positions:
                    skipped_by_app_gate.append(
                        self._build_skipped_order_result(signal, "close_positions_disabled")
                    )
                    logger.warning(
                        "Skip signal due to ALLOW_CLOSE_POSITIONS=false | symbol=%s signal_type=%s net_qty=%s",
                        symbol,
                        signal_type,
                        net_qty,
                    )
                    continue

                executable_signals.append(signal)

        effective_max_orders_per_cycle = self.max_orders_per_cycle
        if self.order_mode == "live" and self.burn_in_enabled:
            remaining_burn_in_orders = max(0, self.burn_in_max_live_orders - self.burn_in_live_order_count)
            if self.max_orders_per_cycle < 0:
                effective_max_orders_per_cycle = remaining_burn_in_orders
            else:
                effective_max_orders_per_cycle = min(self.max_orders_per_cycle, remaining_burn_in_orders)

        if self.order_mode == "live" and effective_max_orders_per_cycle >= 0:
            allowed_live_orders = 0
            live_executable_signals: list[dict[str, Any]] = []
            skipped_by_cycle_limit: list[dict[str, Any]] = []

            for signal in executable_signals:
                symbol = str(signal.get("symbol", "")).strip()
                gate = self.order_service.should_place_order(
                    signal=signal,
                    current_position=positions_map.get(symbol),
                )
                should_place = bool(gate.get("should_place"))
                if should_place and allowed_live_orders >= effective_max_orders_per_cycle:
                    reason = f"max_orders_per_cycle_exceeded:{effective_max_orders_per_cycle}"
                    logger.warning(
                        "Skip order due to MAX_ORDERS_PER_CYCLE | symbol=%s reason=%s",
                        symbol,
                        reason,
                    )
                    skipped_by_cycle_limit.append(
                        self._build_skipped_order_result(signal=signal, reason=reason)
                    )
                    continue

                live_executable_signals.append(signal)
                if should_place:
                    allowed_live_orders += 1

            order_results = self.order_service.place_orders_from_signals(
                signals=live_executable_signals,
                positions_map=positions_map,
            )
            order_results.extend(skipped_by_cycle_limit)
            order_results.extend(skipped_by_app_gate)
        else:
            order_results = self.order_service.place_orders_from_signals(
                signals=executable_signals,
                positions_map=positions_map,
            )
            order_results.extend(skipped_by_app_gate)

        created_order_results = [
            r
            for r in order_results
            if r.get("local_order_id") is not None
            and str(r.get("order_status", "")).upper() not in {"SKIPPED"}
        ]
        placed_orders = len(created_order_results)
        if self.order_mode == "live" and self.burn_in_enabled:
            self.burn_in_live_order_count += placed_orders

        applied_positions = 0
        for order_result in order_results:
            apply_result = self.position_service.apply_order_result(order_result)
            if bool(apply_result.get("applied")):
                applied_positions += 1

        if self.order_mode == "live":
            try:
                sync_summary = self.position_service.sync_positions_from_exchange()
                logger.info("Live position sync summary: %s", sync_summary)
            except Exception as exc:
                logger.error("Live position sync failed: %s", exc)
                if self.stop_on_position_sync_error:
                    raise RuntimeError(f"Live position sync failed: {exc}") from exc

            try:
                live_check = self._run_consistency_check_for_symbols(set(symbol_names))
                logger.info(
                    "Live consistency check | checked=%s mismatched=%s symbols=%s",
                    live_check.get("checked"),
                    live_check.get("mismatched"),
                    live_check.get("mismatch_symbols"),
                )
                if live_check.get("mismatched", 0) > 0:
                    logger.error("Live consistency mismatch details=%s", live_check.get("details"))
                    if self.stop_on_sync_mismatch:
                        raise RuntimeError("Live sync mismatch detected and STOP_ON_SYNC_MISMATCH=true")
            except Exception:
                raise

        # console output and notifications
        signal_map = {s.get("symbol"): s for s in signals if s.get("symbol")}
        actionable_count = sum(1 for s in signals if str(s.get("signal_type", "")).upper() in {"BUY", "SELL"})
        if actionable_count == 0:
            logger.info("当前无有效交易信号，保持观望。")
        for signal in signals:
            print(
                f"{signal.get('symbol')} | "
                f"{signal.get('signal_type')} | "
                f"{signal.get('signal_price')} | "
                f"{signal.get('signal_time')}"
            )
            if self.tg_notify_signal:
                self._safe_notify("send_signal", signal)

        if self.tg_notify_order:
            for order_result in created_order_results:
                symbol = order_result.get("symbol")
                base_signal = signal_map.get(symbol, {})
                order_payload = {
                    "id": order_result.get("local_order_id"),
                    "order_id": order_result.get("exchange_order_id"),
                    "mode": order_result.get("mode"),
                    "symbol": symbol,
                    "side": order_result.get("side"),
                    "order_type": "MARKET",
                    "quantity": order_result.get("quantity"),
                    "price": base_signal.get("signal_price"),
                    "status": order_result.get("order_status"),
                }
                self._safe_notify("send_order", order_payload)

        # 成交通知：对已 FILLED 的订单发送成交明细
        if self.tg_notify_fill:
            for order_result in created_order_results:
                status = str(order_result.get("order_status", "")).upper()
                if status == "FILLED":
                    local_order = order_result.get("local_order") or {}
                    fill_payload = {
                        "order_id": order_result.get("local_order_id"),
                        "symbol": order_result.get("symbol"),
                        "side": order_result.get("side"),
                        "fill_price": local_order.get("avg_fill_price", order_result.get("quantity")),
                        "fill_qty": local_order.get("executed_qty", order_result.get("quantity")),
                        "fee_asset": "",
                        "fee_amount": 0.0,
                        "position_side": local_order.get("position_side", ""),
                    }
                    self._safe_notify("send_fill", fill_payload)

        # 风控通知：对被风控拒绝的订单发送预警
        if self.tg_notify_risk:
            for order_result in order_results:
                if bool(order_result.get("risk_rejected")):
                    risk_symbol = str(order_result.get("symbol", ""))
                    risk_reason = str(order_result.get("message", "unknown_risk"))
                    self._safe_notify(
                        "send_risk",
                        f"Order Rejected: {risk_symbol}",
                        risk_reason,
                    )

        summary = {
            "total_symbols": total_symbols,
            "fetched_success": fetched_success,
            "generated_signals": generated_signals,
            "saved_signals": saved_signals,
            "placed_orders": placed_orders,
            "applied_positions": applied_positions,
        }
        return summary

    def _should_send_heartbeat(self) -> bool:
        """判断是否应发送心跳通知。"""
        if not self.tg_notify_heartbeat or self.tg_heartbeat_minutes <= 0:
            return False
        elapsed = time.time() - self._last_heartbeat_time
        return elapsed >= self.tg_heartbeat_minutes * 60

    def _send_heartbeat_if_due(self, summary: dict[str, int]) -> None:
        """如果达到心跳间隔，发送心跳通知。"""
        if not self._should_send_heartbeat():
            return
        uptime_minutes = round((time.time() - self._app_start_time) / 60, 1)
        heartbeat_payload = {
            "cycle_count": self._total_cycle_count,
            "uptime_minutes": uptime_minutes,
            **summary,
        }
        self._safe_notify("send_heartbeat", heartbeat_payload)
        self._last_heartbeat_time = time.time()
        logger.info("Heartbeat sent | cycles=%d uptime=%.1f min", self._total_cycle_count, uptime_minutes)

    def run_forever(self) -> None:
        """Run infinite loop with resilient per-round exception handling."""
        self.startup_checks()
        cycle_no = 0

        while True:
            cycle_no += 1
            self._total_cycle_count = cycle_no
            try:
                summary = self.run_once()
                logger.info("run_once summary: %s", summary)
                self.consecutive_runtime_errors = 0

                # 心跳通知
                self._send_heartbeat_if_due(summary)

                if self.burn_in_enabled:
                    logger.info("Burn-in cycle complete | cycle_no=%s summary=%s", cycle_no, summary)
                    if self.burn_in_check_sync_every > 0 and cycle_no % self.burn_in_check_sync_every == 0:
                        check_result = self._run_burn_in_consistency_check()
                        logger.info(
                            "Burn-in consistency check | cycle_no=%s checked=%s mismatched=%s symbols=%s",
                            cycle_no,
                            check_result.get("checked"),
                            check_result.get("mismatched"),
                            check_result.get("mismatch_symbols"),
                        )
                        if check_result.get("mismatched", 0) > 0:
                            logger.error(
                                "Burn-in mismatch detected | cycle_no=%s details=%s",
                                cycle_no,
                                check_result.get("details"),
                            )
                            if self.stop_on_sync_mismatch:
                                msg = "STOP_ON_SYNC_MISMATCH=true and burn-in mismatch detected. Stopping process."
                                logger.critical(msg)
                                self._safe_notify("send_error", "Sync Mismatch Fatal", msg)
                                break
                            if self.burn_in_exit_on_mismatch:
                                logger.warning("Burn-in exiting due to mismatch.")
                                break

                    if cycle_no >= self.burn_in_max_cycles:
                        logger.info(
                            "Burn-in finished | total_cycles=%s max_cycles=%s",
                            cycle_no,
                            self.burn_in_max_cycles,
                        )
                        break
                    if self.burn_in_live_order_count >= self.burn_in_max_live_orders:
                        logger.info(
                            "Burn-in finished | live_orders=%s max_live_orders=%s",
                            self.burn_in_live_order_count,
                            self.burn_in_max_live_orders,
                        )
                        break

            except KeyboardInterrupt:
                logger.info("KeyboardInterrupt received. Gracefully shutting down.")
                raise
            except Exception as exc:
                self.consecutive_runtime_errors += 1
                logger.exception("run_once failed: %s", exc)
                if self.tg_notify_error:
                    self._safe_notify("send_error", "RunOnce Error", str(exc))

                if (
                    self.order_mode == "live"
                    and self.stop_on_position_sync_error
                    and "Live position sync failed" in str(exc)
                ):
                    msg = "STOP_ON_POSITION_SYNC_ERROR=true and live position sync failed. Stopping process."
                    logger.critical(msg)
                    self._safe_notify("send_error", "Position Sync Fatal", msg)
                    break

                if self.consecutive_runtime_errors >= self.max_consecutive_runtime_errors:
                    msg = (
                        "Consecutive runtime errors reached threshold "
                        f"{self.max_consecutive_runtime_errors}."
                    )
                    logger.critical(msg)
                    self._safe_notify("send_error", "Runtime Circuit Breaker", msg)
                    if self.stop_on_runtime_circuit_break:
                        logger.critical("STOP_ON_RUNTIME_CIRCUIT_BREAK=true, stopping process.")
                        break
                    logger.error("STOP_ON_RUNTIME_CIRCUIT_BREAK=false, continue running after circuit breaker reset.")
                    self.consecutive_runtime_errors = 0

                if self.burn_in_enabled and cycle_no >= self.burn_in_max_cycles:
                    logger.info(
                        "Burn-in finished after error cycles | total_cycles=%s max_cycles=%s",
                        cycle_no,
                        self.burn_in_max_cycles,
                    )
                    break

            time.sleep(self.loop_sleep_seconds)


def main() -> None:
    try:
        app = TradingApp()
        if app.run_once_only:
            app.startup_checks()
            summary = app.run_once()
            logger.info("run_once summary: %s", summary)
            print(summary)
            return
        app.run_forever()
    except RuntimeError as exc:
        logger.error("Application startup/runtime blocked: %s", exc)
    except KeyboardInterrupt:
        logger.info("Application stopped by user.")


if __name__ == "__main__":
    main()

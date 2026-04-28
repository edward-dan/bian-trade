from __future__ import annotations

import logging
import sys
import time
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from db.database import Database
from exchange.binance_client import BinanceClient
from indicators.indicator_engine import IndicatorEngine
from services.burn_in_service import BurnInService
from services.market_service import MarketService
from services.order_service import OrderService
from services.position_service import PositionService
from services.signal_service import SignalService
from utils.config_loader import get_bool_env, get_env, get_int_env, load_project_env


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("run_burn_in")


def _build_notifier() -> Any | None:
    if not get_bool_env("TG_ENABLED", False):
        return None
    try:
        from utils.telegram_notifier import TelegramNotifier

        return TelegramNotifier()
    except Exception as exc:
        logger.warning("Telegram notifier unavailable: %s", exc)
        return None


def _safe_notify(notifier: Any | None, method: str, *args: Any, **kwargs: Any) -> bool:
    if notifier is None:
        return False
    try:
        fn = getattr(notifier, method, None)
        if callable(fn):
            fn(*args, **kwargs)
            return True
    except Exception as exc:
        logger.warning("Telegram notify failed method=%s error=%s", method, exc)
    return False


def _count_rows(db: Database, table: str) -> int:
    try:
        row = db.query_one(f"SELECT COUNT(1) AS cnt FROM {table}")
        return int(row.get("cnt") or 0) if row else 0
    except Exception:
        return 0


def _load_strategy_params(signal_service: SignalService, strategy_code: str) -> dict[str, Any]:
    cfg = signal_service.load_strategy_config(strategy_code)
    if not cfg:
        return {}
    return signal_service.parse_strategy_params(cfg.get("params_json"))


def _has_open_exchange_positions(client: BinanceClient, symbols: set[str]) -> list[dict[str, Any]]:
    positions = client.get_futures_positions(symbol=None)
    out: list[dict[str, Any]] = []
    for item in positions:
        symbol = str(item.get("symbol", "")).upper()
        if symbol not in symbols:
            continue
        qty = float(item.get("position_amt", item.get("positionAmt", 0)) or 0)
        if abs(qty) > 1e-12:
            out.append(item)
    return out


def _finalize_report_counts(db: Database, burn_in_service: BurnInService, report: dict[str, Any]) -> None:
    """Refresh local counters before returning from any exit path."""
    report["local_order_rows_after"] = _count_rows(db, "trade_order")
    report["position_sync_count"] = burn_in_service.position_sync_count
    report["burn_in_event_count_after"] = burn_in_service.get_event_count()
    report["risk_event_count"] = _count_rows(db, "risk_event")
    report["burn_in_event_count"] = (
        report["burn_in_event_count_after"] - report["burn_in_event_count_before"]
    )


def run_burn_in() -> dict[str, Any]:
    """Run bounded live burn-in flow."""
    load_project_env(force_reload=True)

    db = Database()
    client = BinanceClient()
    notifier = _build_notifier()

    market_service = MarketService(db=db, client=client)
    indicator_engine = IndicatorEngine()
    signal_service = SignalService(db=db)
    order_service = OrderService(db=db, client=client)
    position_service = PositionService(db=db, client=client)
    burn_in_service = BurnInService(
        db=db,
        client=client,
        order_service=order_service,
        position_service=position_service,
        notifier=notifier,
    )

    interval = str(get_env("DEFAULT_INTERVAL", "15m"))
    limit = int(get_env("DEFAULT_KLINE_LIMIT", "200"))
    strategy_code = str(get_env("DEFAULT_STRATEGY_CODE", "striker_v1"))

    logger.warning("============================================================")
    logger.warning("LIVE BURN-IN MODE: this can create real Binance futures orders.")
    logger.warning("Burn-in is for tiny-chain verification, not profit seeking.")
    logger.warning("============================================================")
    logger.info(
        "Burn-in config | profile=%s testnet=%s order_mode=%s symbols=%s max_loops=%s "
        "max_live_orders=%s max_order_notional=%s max_total_notional=%s auto_close=%s",
        get_env("APP_PROFILE"),
        get_env("BINANCE_TESTNET"),
        get_env("ORDER_MODE"),
        ",".join(sorted(burn_in_service.symbols)),
        burn_in_service.max_loops,
        burn_in_service.max_live_orders,
        burn_in_service.max_order_notional,
        burn_in_service.max_total_notional,
        burn_in_service.auto_close,
    )

    report: dict[str, Any] = {
        "started": False,
        "preflight_passed": False,
        "loops": 0,
        "processed_symbols": 0,
        "live_orders": 0,
        "auto_close_executed": False,
        "auto_close_success": None,
        "local_order_rows_before": _count_rows(db, "trade_order"),
        "local_order_rows_after": 0,
        "position_sync_count": 0,
        "burn_in_event_count_before": burn_in_service.get_event_count(),
        "burn_in_event_count_after": 0,
        "telegram_sent": False,
        "open_positions": [],
        "manual_check_required": False,
        "errors": [],
    }

    start_result = burn_in_service.start()
    report["started"] = bool(start_result.get("allowed"))
    report["telegram_sent"] = bool(burn_in_service.telegram_sent)
    if not start_result.get("allowed"):
        report["errors"].append(start_result)
        logger.error("Burn-in startup rejected: %s", start_result)
        _finalize_report_counts(db, burn_in_service, report)
        return report

    startup_notify_sent = _safe_notify(
        notifier,
        "send_startup",
        "Live burn-in preflight started\n"
        f"symbols={','.join(sorted(burn_in_service.symbols))}\n"
        f"max_orders={burn_in_service.max_live_orders}",
    )
    report["telegram_sent"] = bool(report["telegram_sent"] or startup_notify_sent)

    for symbol in sorted(burn_in_service.symbols):
        preflight = burn_in_service.preflight(symbol=symbol)
        if not preflight.get("allowed"):
            report["errors"].append(preflight)
            logger.error("Burn-in preflight failed symbol=%s result=%s", symbol, preflight)
            _finalize_report_counts(db, burn_in_service, report)
            return report
    report["preflight_passed"] = True

    strategy_params = _load_strategy_params(signal_service, strategy_code)

    while True:
        loop_gate = burn_in_service.start_loop()
        if not loop_gate.get("allowed"):
            break

        report["loops"] = burn_in_service.loop_count
        symbols = sorted(burn_in_service.symbols)
        report["processed_symbols"] = len(symbols)

        fetched_map = market_service.fetch_klines_for_symbols(
            symbols=symbols,
            interval=interval,
            limit=limit,
        )
        df_map = indicator_engine.process_multi_symbol_klines(
            data_map=fetched_map,
            params=strategy_params,
        )
        signals = signal_service.generate_signals_for_all(
            data_map=df_map,
            strategy_code=strategy_code,
        )
        signal_service.save_signals(signals)
        positions_map = position_service.build_positions_map()

        for signal in signals:
            symbol = str(signal.get("symbol", "")).upper()
            signal_type = str(signal.get("signal_type", "")).upper()
            if signal_type not in {"BUY", "SELL"}:
                burn_in_service.record_event(
                    "BURN_IN_ORDER_PRECHECK",
                    symbol=symbol,
                    allowed=False,
                    reason="NON_ACTION_SIGNAL",
                    message=f"signal_type={signal_type}",
                    context={"signal": signal},
                )
                continue

            if burn_in_service.live_order_count >= burn_in_service.max_live_orders:
                burn_in_service.record_event(
                    "BURN_IN_ORDER_PRECHECK",
                    symbol=symbol,
                    allowed=False,
                    reason="BURN_IN_MAX_LIVE_ORDERS_REACHED",
                    message="burn-in live order limit reached",
                    context={"signal": signal},
                )
                break

            quantity_plan = order_service.prepare_order_quantity(
                symbol=symbol,
                signal_price=signal.get("signal_price"),
            )
            quantity = float(quantity_plan.get("normalized_quantity") or 0)
            reference_price = float(quantity_plan.get("reference_price") or signal.get("signal_price") or 0)
            pre_order = burn_in_service.validate_order_intent(
                signal=signal,
                quantity=quantity,
                reference_price=reference_price,
                current_position=positions_map.get(symbol),
            )
            if not pre_order.get("allowed"):
                logger.warning("Burn-in order rejected before OrderService: %s", pre_order)
                continue

            signal["client_order_id"] = burn_in_service.make_client_order_id(symbol)
            result = order_service.place_order_from_signal(
                signal=signal,
                current_position=positions_map.get(symbol),
            )
            burn_in_service.register_order_result(result)
            if result.get("local_order_id") is not None:
                report["live_orders"] += 1
                sync_result = burn_in_service.sync_positions(symbol=symbol)
                logger.info("Burn-in position sync after order: %s", sync_result)
            if not result.get("success") or str(result.get("order_status", "")).upper() in {"FAILED", "REJECTED"}:
                logger.warning("Burn-in order did not succeed cleanly: %s", result)
                break

        if burn_in_service.live_order_count >= burn_in_service.max_live_orders:
            logger.info("Burn-in max live orders reached; stopping order creation.")
            break
        if burn_in_service.loop_count >= burn_in_service.max_loops:
            break
        time.sleep(1)

    if burn_in_service.auto_close:
        report["auto_close_executed"] = True
        close_result = burn_in_service.auto_close_positions(symbols=set(burn_in_service.symbols))
        report["auto_close_success"] = bool(close_result.get("success"))
        if not close_result.get("success"):
            report["manual_check_required"] = True
            _safe_notify(
                notifier,
                "send_error",
                "Burn-in Auto Close Warning",
                "Auto close failed. Manual Binance position inspection is required.",
            )

    open_positions = _has_open_exchange_positions(client, set(burn_in_service.symbols))
    report["open_positions"] = open_positions
    if open_positions:
        report["manual_check_required"] = True

    burn_in_service.finish("burn-in script completed")
    _finalize_report_counts(db, burn_in_service, report)

    logger.info("Burn-in final report: %s", report)
    return report


def main() -> int:
    try:
        report = run_burn_in()
        print(report)
        if report.get("errors") or report.get("manual_check_required"):
            return 1
        return 0
    except KeyboardInterrupt:
        logger.warning("Burn-in interrupted by user.")
        return 130
    except Exception as exc:
        logger.exception("Burn-in failed with unexpected error: %s", exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())

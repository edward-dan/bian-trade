from __future__ import annotations

import logging
import sys
import time
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from exchange.binance_client import BinanceClient
from services.position_service import PositionService
from db.db_path import get_database_path
from utils.config_loader import get_bool_env, get_env, load_project_env


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("close_position_once")


def _to_float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None:
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _extract_order_field(order: dict[str, Any] | None, *keys: str) -> Any:
    if not order:
        return None

    raw = order.get("raw")
    for key in keys:
        if key in order and order.get(key) is not None:
            return order.get(key)

    if isinstance(raw, dict):
        for key in keys:
            if key in raw and raw.get(key) is not None:
                return raw.get(key)

    return None


def _print_result(title: str, payload: dict[str, Any]) -> None:
    logger.info("%s: %s", title, payload)


def get_latest_local_position(position_service: PositionService, symbol: str) -> dict[str, Any] | None:
    row = position_service.db.query_one(
        """
        SELECT *
        FROM position
        WHERE symbol = ?
        ORDER BY id DESC
        LIMIT 1
        """,
        (symbol,),
    )
    return row


def _pick_open_position(positions: list[dict[str, Any]]) -> dict[str, Any] | None:
    non_zero = [p for p in positions if abs(_to_float(p.get("position_amt"), 0.0)) > 0.0]
    if not non_zero:
        return None
    # In one_way mode usually there is only one record; keep the largest absolute as fallback.
    non_zero.sort(key=lambda x: abs(_to_float(x.get("position_amt"), 0.0)), reverse=True)
    return non_zero[0]


def main() -> int:
    load_project_env()

    is_testnet = get_bool_env("BINANCE_TESTNET", False)
    product_type = str(get_env("BINANCE_PRODUCT_TYPE", "usdm_futures")).strip().lower()
    close_symbol = str(get_env("CLOSE_SYMBOL", "SOLUSDT")).strip().upper()
    close_quantity_raw = str(get_env("CLOSE_QUANTITY", "")).strip()
    close_quantity_cap = _to_float(close_quantity_raw, 0.0) if close_quantity_raw else None

    if not is_testnet:
        logger.error("Refused: BINANCE_TESTNET=false. This script only runs on testnet.")
        return 1

    if product_type != "usdm_futures":
        logger.error("Refused: BINANCE_PRODUCT_TYPE must be usdm_futures, got %s", product_type)
        return 1

    if close_quantity_cap is not None and close_quantity_cap <= 0:
        logger.error("Refused: CLOSE_QUANTITY must be > 0, got %s", close_quantity_cap)
        return 1

    client = BinanceClient()
    position_service = PositionService(client=client)

    logger.info(
        "Close position start | symbol=%s quantity_cap=%s testnet=%s product_type=%s db_path=%s",
        close_symbol,
        close_quantity_cap,
        is_testnet,
        product_type,
        get_database_path(),
    )

    try:
        positions = client.get_futures_positions(symbol=close_symbol)
        _print_result("get_futures_positions", {"symbol": close_symbol, "count": len(positions), "positions": positions})
    except Exception as exc:
        logger.exception("Get futures positions failed: %s", exc)
        return 1

    open_pos = _pick_open_position(positions)
    if not open_pos:
        logger.info("No open position for %s, nothing to close.", close_symbol)
        return 0

    position_amt = _to_float(open_pos.get("position_amt"), 0.0)
    if position_amt == 0:
        logger.info("No open position for %s, nothing to close.", close_symbol)
        return 0

    side = "SELL" if position_amt > 0 else "BUY"
    max_close_qty = abs(position_amt)
    close_qty = min(max_close_qty, close_quantity_cap) if close_quantity_cap is not None else max_close_qty

    if close_qty <= 0:
        logger.info("Computed close quantity <= 0, skip. symbol=%s position_amt=%s", close_symbol, position_amt)
        return 0

    logger.info(
        "Resolved close order | symbol=%s position_amt=%s side=%s close_qty=%s cap=%s",
        close_symbol,
        position_amt,
        side,
        close_qty,
        close_quantity_cap,
    )

    try:
        order = client.create_market_order(
            symbol=close_symbol,
            side=side,
            quantity=close_qty,
            position_side="BOTH",
            reduce_only=True,
        )
    except Exception as exc:
        logger.exception("Create close order failed: %s", exc)
        return 1

    _print_result("create_market_order", order)

    order_id = _extract_order_field(order, "order_id", "orderId")
    client_order_id = _extract_order_field(order, "client_order_id", "clientOrderId")
    status = str(_extract_order_field(order, "status") or "").upper()
    executed_qty = _to_float(_extract_order_field(order, "executed_qty", "executedQty"), 0.0)
    avg_price = _to_float(_extract_order_field(order, "avg_fill_price", "avgPrice"), 0.0)

    latest_order = order

    if status != "FILLED" or executed_qty <= 0 or avg_price <= 0:
        logger.info("Order not fully filled yet, polling get_order up to 5 times...")
        for attempt in range(1, 6):
            time.sleep(1)
            try:
                latest_order = client.get_order(
                    symbol=close_symbol,
                    order_id=int(order_id) if order_id is not None else None,
                    client_order_id=str(client_order_id) if client_order_id else None,
                )
            except Exception as exc:
                logger.warning("get_order attempt=%s failed: %s", attempt, exc)
                continue

            status = str(_extract_order_field(latest_order, "status") or "").upper()
            executed_qty = _to_float(_extract_order_field(latest_order, "executed_qty", "executedQty"), 0.0)
            avg_price = _to_float(_extract_order_field(latest_order, "avg_fill_price", "avgPrice"), 0.0)

            _print_result(f"get_order_attempt_{attempt}", latest_order)

            if status == "FILLED" and executed_qty > 0 and avg_price > 0:
                break

    try:
        sync_summary = position_service.sync_positions_from_exchange(symbol=close_symbol)
    except Exception as exc:
        logger.exception("sync_positions_from_exchange failed: %s", exc)
        return 1

    _print_result("sync_positions_from_exchange", sync_summary)

    local_position = get_latest_local_position(position_service, close_symbol)
    _print_result("latest_local_position", local_position or {"symbol": close_symbol, "position": None})

    final_status = str(_extract_order_field(latest_order, "status") or status or "").upper()
    final_executed_qty = _to_float(_extract_order_field(latest_order, "executed_qty", "executedQty"), executed_qty)
    final_avg_price = _to_float(_extract_order_field(latest_order, "avg_fill_price", "avgPrice"), avg_price)

    summary = {
        "symbol": close_symbol,
        "detected_position_amt": position_amt,
        "close_side": side,
        "order_status": final_status,
        "executed_qty": final_executed_qty,
        "avg_price": final_avg_price,
        "local_position_status": (local_position or {}).get("status"),
        "local_position_quantity": (local_position or {}).get("quantity"),
    }
    _print_result("final_summary", summary)

    return 0


if __name__ == "__main__":
    sys.exit(main())

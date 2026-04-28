from __future__ import annotations

import json
import logging
import socket
import sys
from pathlib import Path
from typing import Any

# Ensure project root is importable when running:
# python tools/testnet_smoke.py
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from exchange.binance_client import BinanceClient
from utils.config_loader import (
    get_bool_env,
    get_env,
    get_float_env,
    get_int_env,
    is_placeholder_value,
    load_project_env,
)


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("testnet_smoke")


def _to_bool(value: str | bool | None, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}


def _to_int(value: str | None, default: int) -> int:
    try:
        if value is None:
            return default
        return int(value)
    except (TypeError, ValueError):
        return default


def _to_float(value: str | None, default: float) -> float:
    try:
        if value is None:
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _mask_api_key(key: str) -> str:
    if not key:
        return ""
    if len(key) <= 8:
        return "*" * len(key)
    return f"{key[:4]}***{key[-4:]}"


def _resolve_effective_api_key(testnet: bool) -> str:
    if testnet:
        primary = str(get_env("BINANCE_TESTNET_API_KEY", "")).strip()
    else:
        primary = str(get_env("BINANCE_LIVE_API_KEY", "")).strip()
    legacy = str(get_env("BINANCE_API_KEY", "")).strip()

    if not is_placeholder_value(primary):
        return primary
    if not is_placeholder_value(legacy):
        return legacy
    return ""


def _build_result(step: str, success: bool, message: str, data: Any = None) -> dict[str, Any]:
    return {
        "step": step,
        "success": success,
        "message": message,
        "data": data,
    }


def _resolve_smoke_base_url(product_type: str, testnet: bool) -> str:
    if product_type == "usdm_futures":
        return "https://demo-fapi.binance.com" if testnet else "https://fapi.binance.com"
    return "https://testnet.binance.vision" if testnet else "https://api.binance.com"


def step_network_precheck(product_type: str, testnet: bool, timeout: float = 3.0) -> dict[str, Any]:
    """Check DNS and TCP reachability before calling Binance APIs."""
    base_url = _resolve_smoke_base_url(product_type=product_type, testnet=testnet)
    host = base_url.replace("https://", "").replace("http://", "").split("/")[0]

    try:
        infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        ip = infos[0][4][0] if infos else None
    except Exception as exc:
        return _build_result(
            step="network_precheck",
            success=False,
            message=f"DNS resolve failed for {host}: {exc}",
            data={"host": host, "base_url": base_url, "error": str(exc)},
        )

    try:
        with socket.create_connection((host, 443), timeout=timeout):
            pass
    except Exception as exc:
        return _build_result(
            step="network_precheck",
            success=False,
            message=f"TCP connect failed for {host}:443: {exc}",
            data={"host": host, "base_url": base_url, "resolved_ip": ip, "error": str(exc)},
        )

    return _build_result(
        step="network_precheck",
        success=True,
        message="Network precheck passed",
        data={"host": host, "base_url": base_url, "resolved_ip": ip},
    )


def _log_step_result(result: dict[str, Any]) -> None:
    level = logging.INFO if result.get("success") else logging.ERROR
    logger.log(
        level,
        "[%s] success=%s message=%s data=%s",
        result.get("step"),
        result.get("success"),
        result.get("message"),
        json.dumps(result.get("data"), ensure_ascii=False, default=str),
    )


def step_ping(client: BinanceClient) -> dict[str, Any]:
    """Check API reachability with ping."""
    try:
        data = client.ping()
        return _build_result(
            step="ping",
            success=True,
            message="Ping succeeded",
            data={
                "market_type": data.get("market_type"),
                "message": data.get("message"),
            },
        )
    except Exception as exc:
        return _build_result("ping", False, f"Ping failed: {exc}", {"error": str(exc)})


def step_server_time(client: BinanceClient) -> dict[str, Any]:
    """Fetch server time."""
    try:
        data = client.get_server_time()
        return _build_result(
            step="get_server_time",
            success=True,
            message="Server time fetched",
            data={
                "market_type": data.get("market_type"),
                "server_time": data.get("server_time"),
            },
        )
    except Exception as exc:
        return _build_result("get_server_time", False, f"Server time failed: {exc}", {"error": str(exc)})


def step_exchange_info(client: BinanceClient) -> dict[str, Any]:
    """Fetch exchange info for current market type."""
    try:
        data = client.get_exchange_info()
        raw = data.get("raw") or {}
        symbols = raw.get("symbols") if isinstance(raw, dict) else None
        symbol_count = len(symbols) if isinstance(symbols, list) else 0
        return _build_result(
            step="get_exchange_info",
            success=True,
            message="Exchange info fetched",
            data={
                "market_type": data.get("market_type"),
                "symbols_count": symbol_count,
            },
        )
    except Exception as exc:
        return _build_result("get_exchange_info", False, f"Exchange info failed: {exc}", {"error": str(exc)})


def step_get_klines(client: BinanceClient, symbol: str, interval: str, limit: int) -> dict[str, Any]:
    """Fetch klines for smoke symbol."""
    try:
        klines = client.get_klines(symbol=symbol, interval=interval, limit=limit)
        last_close = klines[-1][4] if klines else None
        return _build_result(
            step="get_klines",
            success=True,
            message="Klines fetched",
            data={
                "symbol": symbol,
                "interval": interval,
                "requested_limit": limit,
                "received": len(klines),
                "last_close": last_close,
            },
        )
    except Exception as exc:
        return _build_result("get_klines", False, f"Klines failed: {exc}", {"error": str(exc)})


def step_get_balances(client: BinanceClient) -> dict[str, Any]:
    """Fetch account balances."""
    try:
        balances = client.get_account_balances()
        return _build_result(
            step="get_account_balances",
            success=True,
            message="Balances fetched",
            data={
                "count": len(balances),
                "assets": [b.get("asset") for b in balances[:10]],
            },
        )
    except Exception as exc:
        return _build_result("get_account_balances", False, f"Balances failed: {exc}", {"error": str(exc)})


def step_get_positions(client: BinanceClient, symbol: str | None = None) -> dict[str, Any]:
    """Fetch futures positions."""
    try:
        positions = client.get_futures_positions(symbol=symbol)
        non_zero = [p for p in positions if abs(float(p.get("position_amt", 0.0))) > 0]
        return _build_result(
            step="get_futures_positions",
            success=True,
            message="Positions fetched",
            data={
                "symbol_filter": symbol,
                "total_positions": len(positions),
                "non_zero_positions": len(non_zero),
            },
        )
    except Exception as exc:
        return _build_result("get_futures_positions", False, f"Positions failed: {exc}", {"error": str(exc)})


def step_create_test_order(client: BinanceClient, symbol: str, quantity: float) -> dict[str, Any]:
    """Create test market order (no real execution)."""
    try:
        order = client.create_test_market_order(symbol=symbol, side="BUY", quantity=quantity)
        return _build_result(
            step="create_test_market_order",
            success=True,
            message="Test market order succeeded",
            data={
                "symbol": order.get("symbol") or symbol,
                "side": order.get("side") or "BUY",
                "order_type": order.get("order_type") or "MARKET",
                "order_id": order.get("order_id"),
                "client_order_id": order.get("client_order_id"),
                "status": order.get("status"),
            },
        )
    except Exception as exc:
        return _build_result(
            "create_test_market_order",
            False,
            f"Test market order failed: {exc}",
            {"error": str(exc)},
        )


def step_place_real_testnet_order(
    client: BinanceClient,
    symbol: str,
    quantity: float,
    enabled: bool = False,
) -> dict[str, Any]:
    """Optionally place a real small BUY MARKET order on futures testnet."""
    if not enabled:
        return _build_result(
            step="place_real_testnet_order",
            success=True,
            message="Skipped: SMOKE_PLACE_REAL_TESTNET_ORDER=false",
            data={"skipped": True},
        )

    if not client.testnet:
        return _build_result(
            step="place_real_testnet_order",
            success=False,
            message="Refused: BINANCE_TESTNET=false while real testnet order is enabled",
            data={"error": "real_testnet_order_requires_BINANCE_TESTNET=true", "skipped": False},
        )

    try:
        kwargs: dict[str, Any] = {
            "symbol": symbol,
            "side": "BUY",
            "quantity": quantity,
            "reduce_only": False,
        }

        if client.product_type == "usdm_futures":
            if client.futures_position_mode == "hedge":
                kwargs["position_side"] = "LONG"
            else:
                kwargs["position_side"] = "BOTH"

        order = client.create_market_order(**kwargs)
        return _build_result(
            step="place_real_testnet_order",
            success=True,
            message="Real testnet order placed",
            data={
                "skipped": False,
                "order": {
                    "market_type": order.get("market_type"),
                    "symbol": order.get("symbol"),
                    "side": order.get("side"),
                    "order_type": order.get("order_type"),
                    "order_id": order.get("order_id"),
                    "client_order_id": order.get("client_order_id"),
                    "status": order.get("status"),
                },
            },
        )
    except Exception as exc:
        return _build_result(
            "place_real_testnet_order",
            False,
            f"Real testnet order failed: {exc}",
            {"error": str(exc), "skipped": False},
        )


def step_get_order(
    client: BinanceClient,
    symbol: str,
    order_id: int | None = None,
    client_order_id: str | None = None,
) -> dict[str, Any]:
    """Query order details by order_id/client_order_id."""
    if order_id is None and not client_order_id:
        return _build_result(
            step="get_order",
            success=True,
            message="Skipped: no order reference provided",
            data={"skipped": True},
        )

    try:
        data = client.get_order(symbol=symbol, order_id=order_id, client_order_id=client_order_id)
        raw = data.get("raw") or {}
        return _build_result(
            step="get_order",
            success=True,
            message="Order fetched",
            data={
                "symbol": symbol,
                "order_id": raw.get("orderId"),
                "client_order_id": raw.get("clientOrderId"),
                "status": raw.get("status"),
                "executed_qty": raw.get("executedQty"),
                "avg_price": raw.get("avgPrice"),
            },
        )
    except Exception as exc:
        return _build_result("get_order", False, f"Get order failed: {exc}", {"error": str(exc)})


def _append_and_log(results: list[dict[str, Any]], result: dict[str, Any]) -> dict[str, Any]:
    results.append(result)
    _log_step_result(result)
    return result


def main() -> int:
    """Run Binance USD-M Futures testnet smoke checks."""
    load_project_env()

    smoke_symbol = str(get_env("SMOKE_SYMBOL", "BTCUSDT")).strip().upper()
    smoke_interval = str(get_env("SMOKE_INTERVAL", "15m")).strip()
    smoke_kline_limit = max(1, get_int_env("SMOKE_KLINE_LIMIT", 20))
    smoke_test_quantity = get_float_env("SMOKE_TEST_QUANTITY", 0.001)
    if smoke_test_quantity <= 0:
        smoke_test_quantity = 0.001
    smoke_place_real_order = get_bool_env("SMOKE_PLACE_REAL_TESTNET_ORDER", False)

    testnet = get_bool_env("BINANCE_TESTNET", False)
    api_key = _resolve_effective_api_key(testnet=testnet)
    product_type = str(get_env("BINANCE_PRODUCT_TYPE", "usdm_futures")).strip().lower()

    logger.info(
        "Smoke config | product_type=%s testnet=%s symbol=%s interval=%s limit=%s quantity=%s place_real_order=%s api_key=%s",
        product_type,
        testnet,
        smoke_symbol,
        smoke_interval,
        smoke_kline_limit,
        smoke_test_quantity,
        smoke_place_real_order,
        _mask_api_key(api_key),
    )

    if product_type != "usdm_futures":
        logger.warning("BINANCE_PRODUCT_TYPE is %s (expected usdm_futures); continuing anyway.", product_type)

    results: list[dict[str, Any]] = []
    precheck_result = _append_and_log(results, step_network_precheck(product_type=product_type, testnet=testnet))
    if not precheck_result.get("success"):
        summary = {
            "total_steps": len(results),
            "success_count": 0,
            "failed_count": 1,
            "failed_steps": [precheck_result.get("step")],
        }
        logger.error("Smoke aborted due to network precheck failure: %s", json.dumps(summary, ensure_ascii=False))
        return 1

    try:
        client = BinanceClient()
    except Exception as exc:
        logger.exception("Failed to initialize BinanceClient: %s", exc)
        return 1

    _append_and_log(results, step_ping(client))
    _append_and_log(results, step_server_time(client))
    _append_and_log(results, step_exchange_info(client))
    _append_and_log(results, step_get_klines(client, smoke_symbol, smoke_interval, smoke_kline_limit))
    _append_and_log(results, step_get_balances(client))
    _append_and_log(results, step_get_positions(client, symbol=None))
    _append_and_log(results, step_create_test_order(client, smoke_symbol, smoke_test_quantity))

    real_order_result = _append_and_log(
        results,
        step_place_real_testnet_order(
            client=client,
            symbol=smoke_symbol,
            quantity=smoke_test_quantity,
            enabled=smoke_place_real_order,
        ),
    )

    order_id: int | None = None
    client_order_id: str | None = None
    if real_order_result.get("success") and not bool((real_order_result.get("data") or {}).get("skipped")):
        order_info = ((real_order_result.get("data") or {}).get("order") or {})
        raw_order_id = order_info.get("order_id")
        try:
            order_id = int(raw_order_id) if raw_order_id is not None else None
        except (TypeError, ValueError):
            order_id = None
        client_order_id = order_info.get("client_order_id")
        _append_and_log(results, step_get_order(client, smoke_symbol, order_id=order_id, client_order_id=client_order_id))
    else:
        _append_and_log(
            results,
            _build_result(
                step="get_order",
                success=True,
                message="Skipped: no real testnet order placed",
                data={"skipped": True},
            ),
        )

    failed_steps = [r.get("step") for r in results if not r.get("success")]
    summary = {
        "total_steps": len(results),
        "success_count": len(results) - len(failed_steps),
        "failed_count": len(failed_steps),
        "failed_steps": failed_steps,
    }

    logger.info("Smoke summary: %s", json.dumps(summary, ensure_ascii=False))

    return 1 if summary["failed_count"] > 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())

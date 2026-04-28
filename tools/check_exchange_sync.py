from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from exchange.binance_client import BinanceClient, BinanceClientError
from services.position_service import PositionService
from db.db_path import get_database_path
from utils.config_loader import get_bool_env, get_env, load_project_env


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("check_exchange_sync")


QTY_TOL = 1e-8
PRICE_TOL = 1e-6


def _to_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _mask_key(value: str | None) -> str:
    if not value:
        return ""
    if len(value) <= 8:
        return "*" * len(value)
    return f"{value[:4]}***{value[-4:]}"


def _is_zero(value: float | None) -> bool:
    if value is None:
        return True
    return abs(value) <= QTY_TOL


def _parse_symbols(raw: str) -> set[str]:
    symbols: set[str] = set()
    for item in raw.split(","):
        symbol = item.strip().upper()
        if symbol:
            symbols.add(symbol)
    return symbols


def load_local_positions(position_service: PositionService) -> tuple[dict[str, dict[str, Any]], set[str]]:
    """Load latest local position row per symbol and return open symbols set."""
    rows = position_service.db.query_all(
        """
        SELECT id, symbol, position_side, quantity, avg_price, status, updated_at
        FROM position
        ORDER BY id DESC
        """
    )

    latest_by_symbol: dict[str, dict[str, Any]] = {}
    open_symbols: set[str] = set()

    for row in rows:
        symbol = str(row.get("symbol") or "").strip().upper()
        if not symbol:
            continue

        if symbol not in latest_by_symbol:
            latest_by_symbol[symbol] = {
                "symbol": symbol,
                "quantity": _to_float(row.get("quantity")),
                "avg_price": _to_float(row.get("avg_price")),
                "status": str(row.get("status") or "").upper(),
                "position_side": str(row.get("position_side") or "").upper(),
                "updated_at": row.get("updated_at"),
            }

        status = str(row.get("status") or "").upper()
        qty = _to_float(row.get("quantity"))
        if status == "OPEN" and not _is_zero(qty):
            open_symbols.add(symbol)

    return latest_by_symbol, open_symbols


def load_exchange_positions(client: BinanceClient) -> tuple[dict[str, dict[str, Any]], set[str]]:
    """Load exchange futures positions and return non-zero symbol set."""
    positions = client.get_futures_positions(symbol=None)

    latest_by_symbol: dict[str, dict[str, Any]] = {}
    non_zero_symbols: set[str] = set()

    for p in positions:
        symbol = str(p.get("symbol") or "").strip().upper()
        if not symbol:
            continue

        qty = _to_float(p.get("position_amt"))
        entry_price = _to_float(p.get("entry_price"))
        position_side = str(p.get("position_side") or "").upper()

        latest_by_symbol[symbol] = {
            "symbol": symbol,
            "quantity": qty,
            "entry_price": entry_price,
            "position_side": position_side,
            "raw": p,
        }

        if not _is_zero(qty):
            non_zero_symbols.add(symbol)

    return latest_by_symbol, non_zero_symbols


def _quantity_match(local_qty: float | None, exchange_qty: float | None) -> bool:
    if _is_zero(local_qty) and _is_zero(exchange_qty):
        return True
    if local_qty is None or exchange_qty is None:
        return False
    return abs(local_qty - exchange_qty) <= QTY_TOL


def _price_match(
    local_qty: float | None,
    exchange_qty: float | None,
    local_price: float | None,
    exchange_price: float | None,
) -> bool:
    if _is_zero(local_qty) and _is_zero(exchange_qty):
        return True

    if (local_price is None) != (exchange_price is None):
        return False

    if local_price is None and exchange_price is None:
        return False

    return abs(float(local_price) - float(exchange_price)) <= PRICE_TOL


def compare_positions(
    local_map: dict[str, dict[str, Any]],
    exchange_map: dict[str, dict[str, Any]],
    local_open_symbols: set[str],
    exchange_non_zero_symbols: set[str],
    check_all_symbols: bool = False,
    include_symbols: set[str] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Compare local and exchange positions by symbol."""
    if include_symbols:
        symbols = sorted(include_symbols)
    elif check_all_symbols:
        symbols = sorted(set(local_map.keys()) | set(exchange_map.keys()))
    else:
        symbols = sorted(local_open_symbols | exchange_non_zero_symbols)

    results: list[dict[str, Any]] = []
    matched = 0
    mismatched = 0
    local_only = 0
    exchange_only = 0

    for symbol in symbols:
        local = local_map.get(symbol, {})
        exch = exchange_map.get(symbol, {})

        local_qty = _to_float(local.get("quantity"))
        exchange_qty = _to_float(exch.get("quantity"))
        local_avg_price = _to_float(local.get("avg_price"))
        exchange_entry_price = _to_float(exch.get("entry_price"))

        quantity_match = _quantity_match(local_qty, exchange_qty)
        price_match = _price_match(local_qty, exchange_qty, local_avg_price, exchange_entry_price)
        overall_match = quantity_match and price_match

        if overall_match:
            matched += 1
        else:
            mismatched += 1

        in_local = symbol in local_open_symbols
        in_exchange = symbol in exchange_non_zero_symbols
        if in_local and not in_exchange:
            local_only += 1
        elif in_exchange and not in_local:
            exchange_only += 1

        row = {
            "symbol": symbol,
            "local_quantity": local_qty if local_qty is not None else 0.0,
            "exchange_quantity": exchange_qty if exchange_qty is not None else 0.0,
            "local_avg_price": local_avg_price,
            "exchange_entry_price": exchange_entry_price,
            "local_status": str(local.get("status") or ""),
            "exchange_position_side": str(exch.get("position_side") or ""),
            "quantity_match": quantity_match,
            "price_match": price_match,
            "overall_match": overall_match,
        }
        results.append(row)

    summary: dict[str, Any] = {
        "total_symbols_checked": len(symbols),
        "checked_symbols": symbols,
        "matched": matched,
        "mismatched": mismatched,
        "local_only": local_only,
        "exchange_only": exchange_only,
    }
    return results, summary


def print_summary(results: list[dict[str, Any]], summary: dict[str, Any]) -> None:
    """Print per-symbol compare rows and final summary."""
    for row in results:
        logger.info("compare | %s", row)
    logger.info("summary | %s", summary)


def main() -> int:
    load_project_env(force_reload=True)

    profile = "testnet" if get_bool_env("BINANCE_TESTNET", False) else "live"
    product_type = str(get_env("BINANCE_PRODUCT_TYPE", "")).strip().lower()
    check_all_symbols = get_bool_env("CHECK_ALL_SYMBOLS", False)
    check_symbols_raw = str(get_env("CHECK_SYMBOLS", "")).strip()
    check_symbols = _parse_symbols(check_symbols_raw)

    if product_type != "usdm_futures":
        logger.error("Unsupported product_type=%s. This script only supports usdm_futures.", product_type)
        return 1

    try:
        client = BinanceClient()
        position_service = PositionService(client=client)
    except BinanceClientError as exc:
        logger.error("Init failed: %s", exc)
        return 1
    except Exception as exc:
        logger.exception("Init failed: %s", exc)
        return 1

    logger.info(
        "check profile=%s product_type=%s db_path=%s check_all_symbols=%s check_symbols=%s api_key=%s",
        profile,
        product_type,
        get_database_path(),
        check_all_symbols,
        sorted(check_symbols) if check_symbols else [],
        _mask_key(getattr(client, "api_key", "")),
    )

    try:
        local_map, local_open_symbols = load_local_positions(position_service)
        exchange_map, exchange_non_zero_symbols = load_exchange_positions(client)
        results, summary = compare_positions(
            local_map=local_map,
            exchange_map=exchange_map,
            local_open_symbols=local_open_symbols,
            exchange_non_zero_symbols=exchange_non_zero_symbols,
            check_all_symbols=check_all_symbols,
            include_symbols=check_symbols if check_symbols else None,
        )
        print_summary(results, summary)
    except BinanceClientError as exc:
        logger.error("Exchange read failed: %s", exc)
        return 1
    except Exception as exc:
        logger.exception("Check failed: %s", exc)
        return 1

    return 1 if summary.get("mismatched", 0) > 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())

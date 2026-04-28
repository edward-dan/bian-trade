from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from utils.config_loader import get_bool_env, get_env, get_float_env, get_int_env, load_project_env


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("pre_live_check")


EXPECTED_CONFIRMATION = "I_UNDERSTAND_THE_RISK"


def _load_env() -> None:
    load_project_env(force_reload=True)


def _record(results: list[dict[str, Any]], status: str, key: str, value: Any, message: str) -> None:
    item = {
        "status": status,
        "key": key,
        "value": value,
        "message": message,
    }
    results.append(item)
    logger.info("%s | %s=%s | %s", status, key, value, message)


def _check_bool_exact(
    results: list[dict[str, Any]],
    key: str,
    expected: bool,
    fail_message: str,
    pass_message: str,
) -> None:
    actual = get_bool_env(key, False)
    if actual == expected:
        _record(results, "PASS", key, actual, pass_message)
    else:
        _record(results, "FAIL", key, actual, fail_message)


def _check_bool_recommended(
    results: list[dict[str, Any]],
    key: str,
    recommended: bool,
    warn_message: str,
    pass_message: str,
) -> None:
    actual = get_bool_env(key, False)
    if actual == recommended:
        _record(results, "PASS", key, actual, pass_message)
    else:
        _record(results, "WARN", key, actual, warn_message)


def run_checks() -> list[dict[str, Any]]:
    """Run pre-live configuration checks."""
    results: list[dict[str, Any]] = []

    binance_testnet = get_bool_env("BINANCE_TESTNET", True)
    if binance_testnet is False:
        _record(results, "PASS", "BINANCE_TESTNET", binance_testnet, "real live endpoint mode")
    else:
        _record(results, "FAIL", "BINANCE_TESTNET", binance_testnet, "must be false for real live")

    order_mode = str(get_env("ORDER_MODE", "")).strip().lower()
    if order_mode == "live":
        _record(results, "PASS", "ORDER_MODE", order_mode, "live order mode enabled")
    else:
        _record(results, "FAIL", "ORDER_MODE", order_mode, "must be live")

    _check_bool_exact(
        results,
        "ENABLE_LIVE_TRADING",
        True,
        "must be true when ORDER_MODE=live",
        "live trading flag enabled",
    )

    app_profile = str(get_env("APP_PROFILE", "")).strip().lower()
    if app_profile == "live":
        _record(results, "PASS", "APP_PROFILE", app_profile, "live profile enabled")
    else:
        _record(results, "FAIL", "APP_PROFILE", app_profile, "must be live")

    confirmation = str(get_env("LIVE_CONFIRMATION_CODE", "")).strip()
    if confirmation == EXPECTED_CONFIRMATION:
        _record(results, "PASS", "LIVE_CONFIRMATION_CODE", "set", "confirmation code accepted")
    else:
        display = "empty" if not confirmation else "invalid"
        _record(results, "FAIL", "LIVE_CONFIRMATION_CODE", display, f"must equal {EXPECTED_CONFIRMATION}")

    _check_bool_recommended(
        results,
        "GLOBAL_TRADING_ENABLED",
        True,
        "recommended true only when you intentionally allow trading",
        "global trading enabled",
    )
    _check_bool_recommended(
        results,
        "ALLOW_NEW_POSITIONS",
        True,
        "new positions are disabled; only closing behavior may remain",
        "new positions allowed",
    )
    _check_bool_recommended(
        results,
        "ALLOW_CLOSE_POSITIONS",
        True,
        "close positions disabled; this can prevent exits",
        "close positions allowed",
    )

    live_order_quote_amount = get_float_env("LIVE_ORDER_QUOTE_AMOUNT", 0.0)
    if 0 < live_order_quote_amount <= 10:
        _record(results, "PASS", "LIVE_ORDER_QUOTE_AMOUNT", live_order_quote_amount, "conservative first-live size")
    elif live_order_quote_amount > 10:
        _record(results, "WARN", "LIVE_ORDER_QUOTE_AMOUNT", live_order_quote_amount, "larger than first-live recommendation")
    else:
        _record(results, "FAIL", "LIVE_ORDER_QUOTE_AMOUNT", live_order_quote_amount, "must be > 0")

    live_max_symbol_position = get_float_env("LIVE_MAX_SYMBOL_POSITION", 0.0)
    if 0 < live_max_symbol_position <= 20:
        _record(results, "PASS", "LIVE_MAX_SYMBOL_POSITION", live_max_symbol_position, "conservative symbol exposure")
    elif live_max_symbol_position > 20:
        _record(results, "WARN", "LIVE_MAX_SYMBOL_POSITION", live_max_symbol_position, "larger than first-live recommendation")
    else:
        _record(results, "FAIL", "LIVE_MAX_SYMBOL_POSITION", live_max_symbol_position, "must be > 0")

    live_max_total_exposure = get_float_env("LIVE_MAX_TOTAL_EXPOSURE", 0.0)
    if 0 < live_max_total_exposure <= 20:
        _record(results, "PASS", "LIVE_MAX_TOTAL_EXPOSURE", live_max_total_exposure, "conservative total exposure")
    elif live_max_total_exposure > 20:
        _record(results, "WARN", "LIVE_MAX_TOTAL_EXPOSURE", live_max_total_exposure, "larger than first-live recommendation")
    else:
        _record(results, "FAIL", "LIVE_MAX_TOTAL_EXPOSURE", live_max_total_exposure, "must be > 0")

    max_orders_per_cycle = get_int_env("MAX_ORDERS_PER_CYCLE", 0)
    if max_orders_per_cycle == 1:
        _record(results, "PASS", "MAX_ORDERS_PER_CYCLE", max_orders_per_cycle, "single order per cycle")
    elif max_orders_per_cycle > 1:
        _record(results, "WARN", "MAX_ORDERS_PER_CYCLE", max_orders_per_cycle, "larger than first-live recommendation")
    else:
        _record(results, "FAIL", "MAX_ORDERS_PER_CYCLE", max_orders_per_cycle, "must be >= 1")

    max_runtime_errors = get_int_env("MAX_CONSECUTIVE_RUNTIME_ERRORS", 0)
    if max_runtime_errors == 1:
        _record(results, "PASS", "MAX_CONSECUTIVE_RUNTIME_ERRORS", max_runtime_errors, "strict first-live circuit breaker")
    elif max_runtime_errors > 1:
        _record(results, "WARN", "MAX_CONSECUTIVE_RUNTIME_ERRORS", max_runtime_errors, "less strict than first-live recommendation")
    else:
        _record(results, "FAIL", "MAX_CONSECUTIVE_RUNTIME_ERRORS", max_runtime_errors, "must be >= 1")

    _check_bool_exact(
        results,
        "STOP_ON_POSITION_SYNC_ERROR",
        True,
        "must be true for first live launch",
        "position sync failure stops runtime",
    )
    _check_bool_exact(
        results,
        "STOP_ON_SYNC_MISMATCH",
        True,
        "must be true for first live launch",
        "position mismatch stops runtime",
    )
    _check_bool_exact(
        results,
        "STOP_ON_RUNTIME_CIRCUIT_BREAK",
        True,
        "must be true for first live launch",
        "runtime circuit breaker stops runtime",
    )

    return results


def print_summary(results: list[dict[str, Any]]) -> dict[str, int]:
    """Print final check summary and return counts."""
    summary = {
        "passed_checks": sum(1 for r in results if r["status"] == "PASS"),
        "warnings": sum(1 for r in results if r["status"] == "WARN"),
        "failed_checks": sum(1 for r in results if r["status"] == "FAIL"),
    }
    logger.info("summary | %s", summary)
    return summary


def main() -> int:
    _load_env()
    results = run_checks()
    summary = print_summary(results)
    return 1 if summary["failed_checks"] > 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())

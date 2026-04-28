#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from db.database import Database
from services.schema_service import ensure_core_schema
from services.strategy_config_service import generate_param_hash
from utils.config_loader import get_bool_env, load_project_env


def _to_bool(value: Any) -> bool:
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}


def _to_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except Exception:
        return default


def _to_int(value: Any, default: int = 0) -> int:
    try:
        return int(float(value))
    except Exception:
        return default


def _safe_avg(values: list[float]) -> float:
    if not values:
        return 0.0
    return sum(values) / len(values)


def _row_to_param_hash(row: dict[str, Any]) -> str:
    params = {
        "strategy_code": str(row.get("strategy_code") or "striker_v1").strip().lower(),
        "symbol": str(row.get("symbol") or "").strip().upper(),
        "interval": str(row.get("interval") or "15m").strip(),
        "short_window": _to_int(row.get("selected_short_window", row.get("short_window")), 10),
        "long_window": _to_int(row.get("selected_long_window", row.get("long_window")), 30),
        "rsi_period": _to_int(row.get("rsi_period"), 14),
        "buy_threshold": _to_float(row.get("selected_buy_threshold", row.get("buy_threshold")), 35.0),
        "sell_threshold": _to_float(row.get("selected_sell_threshold", row.get("sell_threshold")), 70.0),
        "atr_period": _to_int(row.get("atr_period"), 14),
        "tuning_enabled": _to_bool(row.get("tuning_enabled")),
    }
    return generate_param_hash(params)


def _load_walk_forward_rows_for_hash(report_path: str, param_hash: str) -> list[dict[str, Any]]:
    path = Path(report_path)
    if not path.exists():
        return []
    rows = list(csv.DictReader(path.open("r", encoding="utf-8")))
    matched: list[dict[str, Any]] = []
    for row in rows:
        if str(row.get("window_status", "")).strip().upper() != "SUCCESS":
            continue
        if _to_bool(row.get("overfit_warning")):
            continue
        if _row_to_param_hash(row) == param_hash:
            matched.append(row)
    return matched


def _extract_walk_forward_metrics(db: Database, param_hash: str) -> dict[str, Any] | None:
    eval_row = db.query_one(
        """
        SELECT *
        FROM strategy_evaluation
        WHERE param_hash = ?
          AND evaluation_type = 'walk_forward'
        ORDER BY id DESC
        LIMIT 1
        """,
        (param_hash,),
    )
    if not eval_row:
        return None

    report_path = str(eval_row.get("report_path") or "")
    wf_rows = _load_walk_forward_rows_for_hash(report_path, param_hash)

    if wf_rows:
        pf_list = [_to_float(r.get("test_profit_factor"), 0.0) for r in wf_rows]
        ret_list = [_to_float(r.get("test_total_return_pct", r.get("test_return_pct")), 0.0) for r in wf_rows]
        dd_list = [_to_float(r.get("test_max_drawdown_pct"), 0.0) for r in wf_rows]
        neg_count = len([r for r in ret_list if r < 0])
        total_trades = sum(_to_int(r.get("test_total_trades"), 0) for r in wf_rows)
        return {
            "window_count": len(wf_rows),
            "avg_test_profit_factor": _safe_avg(pf_list),
            "avg_test_return_pct": _safe_avg(ret_list),
            "avg_test_max_drawdown_pct": _safe_avg(dd_list),
            "negative_test_window_ratio": (neg_count / len(wf_rows)) if wf_rows else 1.0,
            "total_trades": total_trades,
            "sample_sufficient": bool(eval_row.get("sample_sufficient")),
            "overfit_warning": bool(eval_row.get("overfit_warning")),
            "report_path": report_path,
        }

    # fallback: use persisted aggregated metrics when detail report is unavailable
    expectancy = _to_float(eval_row.get("expectancy"), 1.0)
    negative_ratio = expectancy if 0.0 <= expectancy <= 1.0 else 1.0
    return {
        "window_count": _to_int(eval_row.get("total_bars"), 0),
        "avg_test_profit_factor": _to_float(eval_row.get("profit_factor"), 0.0),
        "avg_test_return_pct": _to_float(eval_row.get("total_return_pct"), 0.0),
        "avg_test_max_drawdown_pct": _to_float(eval_row.get("max_drawdown_pct"), 99.0),
        "negative_test_window_ratio": negative_ratio,
        "total_trades": _to_int(eval_row.get("total_trades"), 0),
        "sample_sufficient": bool(eval_row.get("sample_sufficient")),
        "overfit_warning": bool(eval_row.get("overfit_warning")),
        "report_path": report_path,
    }


def build_paper_enable_message(row: dict[str, Any], metrics: dict[str, Any]) -> str:
    return (
        "【策略参数启用】\n"
        "模式：模拟盘\n"
        f"交易对：{row.get('symbol')}\n"
        f"周期：{row.get('interval')}\n"
        f"策略：{row.get('strategy_code')}\n"
        f"策略版本：{row.get('strategy_version')}\n"
        "参数来源：Walk-forward\n"
        "参数状态：模拟盘启用\n"
        f"平均测试收益：{metrics.get('avg_test_return_pct', 0.0):.2f}%\n"
        f"平均测试PF：{metrics.get('avg_test_profit_factor', 0.0):.2f}\n"
        f"平均测试回撤：{metrics.get('avg_test_max_drawdown_pct', 0.0):.2f}%\n"
        "真实下单：否\n"
        "说明：该参数仅用于 paper 验证，不代表未来收益。"
    )


def _notify_telegram_if_enabled(message: str) -> bool:
    load_project_env()
    if not get_bool_env("TG_ENABLED", False):
        return False
    try:
        from utils.telegram_notifier import TelegramNotifier

        notifier = TelegramNotifier()
        return bool(notifier.send_text(message))
    except Exception:
        return False


def enable_paper(
    param_hash: str,
    strategy_code: str | None = None,
    symbol: str | None = None,
    interval: str | None = None,
) -> dict[str, Any]:
    db = Database()
    ensure_core_schema(db)
    row = db.query_one("SELECT * FROM strategy_config WHERE param_hash = ? LIMIT 1", (param_hash,))
    if not row:
        return {"success": False, "reason": "PARAM_NOT_FOUND"}
    row_strategy_code = str(row.get("strategy_code") or "").strip().lower()
    row_symbol = str(row.get("symbol") or "").strip().upper()
    row_interval = str(row.get("interval") or "").strip()
    if strategy_code and row_strategy_code != strategy_code.strip().lower():
        return {"success": False, "reason": "STRATEGY_CODE_MISMATCH"}
    if symbol and row_symbol != symbol.strip().upper():
        return {"success": False, "reason": "SYMBOL_MISMATCH"}
    if interval and row_interval != interval.strip():
        return {"success": False, "reason": "INTERVAL_MISMATCH"}

    status = str(row.get("status") or "").strip().lower()
    if status == "live_enabled":
        return {"success": False, "reason": "LIVE_ENABLED_FORBIDDEN"}
    if status == "paper_enabled":
        metrics = _extract_walk_forward_metrics(db, param_hash)
        msg = build_paper_enable_message(row, metrics or {})
        return {
            "success": True,
            "idempotent": True,
            "strategy_code": row.get("strategy_code"),
            "strategy_version": row.get("strategy_version"),
            "symbol": row.get("symbol"),
            "interval": row.get("interval"),
            "param_hash": row.get("param_hash"),
            "metrics": metrics or {},
            "telegram_sent": False,
            "telegram_message": msg,
            "downgraded_param_hashes": [],
        }
    if status != "candidate":
        return {"success": False, "reason": "ONLY_CANDIDATE_CAN_BE_PROMOTED"}

    source = str(row.get("source") or "").strip().lower()
    if source not in {"walk_forward", "backtest", "paper_verified"}:
        return {"success": False, "reason": "INVALID_SOURCE"}

    metrics = _extract_walk_forward_metrics(db, param_hash)
    if not metrics:
        return {"success": False, "reason": "WALK_FORWARD_EVALUATION_REQUIRED"}
    if metrics.get("window_count", 0) <= 0:
        return {"success": False, "reason": "NO_VALID_PARAM"}
    if not metrics.get("sample_sufficient", False):
        return {"success": False, "reason": "SAMPLE_INSUFFICIENT"}
    if metrics.get("overfit_warning", False):
        return {"success": False, "reason": "OVERFIT_WARNING"}
    if metrics.get("avg_test_profit_factor", 0.0) < 1.1:
        return {"success": False, "reason": "LOW_TEST_PROFIT_FACTOR", "metrics": metrics}
    if metrics.get("avg_test_return_pct", 0.0) <= 0:
        return {"success": False, "reason": "NON_POSITIVE_TEST_RETURN", "metrics": metrics}
    if metrics.get("avg_test_max_drawdown_pct", 99.0) > 15:
        return {"success": False, "reason": "MAX_DRAWDOWN_TOO_HIGH", "metrics": metrics}
    if metrics.get("negative_test_window_ratio", 1.0) > 0.4:
        return {"success": False, "reason": "NEGATIVE_WINDOW_RATIO_TOO_HIGH", "metrics": metrics}

    other_enabled_rows = db.query_all(
        """
        SELECT param_hash
        FROM strategy_config
        WHERE strategy_code = ?
          AND symbol = ?
          AND interval = ?
          AND status = 'paper_enabled'
          AND param_hash <> ?
        """,
        (row_strategy_code, row_symbol, row_interval, param_hash),
    )
    downgraded_hashes: list[str] = []
    for other in other_enabled_rows:
        other_hash = str(other.get("param_hash") or "")
        if not other_hash:
            continue
        db.execute(
            """
            UPDATE strategy_config
            SET status = 'candidate',
                updated_at = CURRENT_TIMESTAMP
            WHERE param_hash = ?
            """,
            (other_hash,),
        )
        downgraded_hashes.append(other_hash)

    db.execute(
        """
        UPDATE strategy_config
        SET status = 'paper_enabled',
            updated_at = CURRENT_TIMESTAMP
        WHERE param_hash = ?
        """,
        (param_hash,),
    )
    updated = db.query_one("SELECT * FROM strategy_config WHERE param_hash = ?", (param_hash,)) or {}
    msg = build_paper_enable_message(updated, metrics)
    telegram_sent = _notify_telegram_if_enabled(msg)
    return {
        "success": True,
        "strategy_code": updated.get("strategy_code"),
        "strategy_version": updated.get("strategy_version"),
        "symbol": updated.get("symbol"),
        "interval": updated.get("interval"),
        "param_hash": updated.get("param_hash"),
        "metrics": metrics,
        "telegram_sent": telegram_sent,
        "telegram_message": msg,
        "downgraded_param_hashes": downgraded_hashes,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Promote candidate params to paper_enabled")
    parser.add_argument("--strategy_code", default=None)
    parser.add_argument("--symbol", default=None)
    parser.add_argument("--interval", default=None)
    parser.add_argument("--param_hash", required=True)
    args = parser.parse_args()
    result = enable_paper(
        param_hash=args.param_hash,
        strategy_code=args.strategy_code,
        symbol=args.symbol,
        interval=args.interval,
    )
    print(result)
    return 0 if result.get("success") else 1


if __name__ == "__main__":
    raise SystemExit(main())

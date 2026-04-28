#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from db.database import Database
from services.schema_service import ensure_core_schema
from services.strategy_config_service import (
    StrategyConfigService,
    StrategyConfigValidator,
    generate_param_hash,
)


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


def _ensure_symbol_enabled(
    db: Database,
    *,
    symbol: str,
    interval: str,
    strategy_code: str,
    auto_enable_symbol: bool,
) -> tuple[bool, str | None]:
    symbol_u = symbol.strip().upper()
    row = db.query_one("SELECT * FROM symbol_config WHERE symbol = ? LIMIT 1", (symbol_u,))
    cols = {r["name"] for r in db.query_all("PRAGMA table_info(symbol_config)")}

    def _is_enabled(data: dict[str, Any]) -> bool:
        if "is_enabled" in data and data.get("is_enabled") is not None:
            return int(data.get("is_enabled")) == 1
        if "enabled" in data and data.get("enabled") is not None:
            return int(data.get("enabled")) == 1
        if "status" in data and data.get("status") is not None:
            return str(data.get("status")).strip().lower() == "enabled"
        return True

    if row:
        if _is_enabled(row):
            return True, None
        if not auto_enable_symbol:
            return (
                False,
                f"交易对 {symbol_u} 尚未在 symbol_config 中启用，请先启用后再导入。",
            )
        updates: list[str] = []
        params: list[Any] = []
        if "is_enabled" in cols:
            updates.append("is_enabled = 1")
        if "enabled" in cols:
            updates.append("enabled = 1")
        if "status" in cols:
            updates.append("status = 'enabled'")
        if "updated_at" in cols:
            updates.append("updated_at = CURRENT_TIMESTAMP")
        if updates:
            db.execute(f"UPDATE symbol_config SET {', '.join(updates)} WHERE symbol = ?", (symbol_u,))
        return True, None

    if not auto_enable_symbol:
        return (
            False,
            f"交易对 {symbol_u} 尚未在 symbol_config 中启用，请先启用后再导入。",
        )

    fields: list[str] = ["symbol"]
    values: list[Any] = [symbol_u]
    if "market" in cols:
        fields.append("market")
        values.append("futures_um")
    if "interval" in cols:
        fields.append("interval")
        values.append(interval)
    if "strategy_code" in cols:
        fields.append("strategy_code")
        values.append(strategy_code)
    if "is_enabled" in cols:
        fields.append("is_enabled")
        values.append(1)
    if "enabled" in cols:
        fields.append("enabled")
        values.append(1)
    if "status" in cols:
        fields.append("status")
        values.append("enabled")
    if "created_at" in cols:
        fields.append("created_at")
        values.append(datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    if "updated_at" in cols:
        fields.append("updated_at")
        values.append(datetime.now().strftime("%Y-%m-%d %H:%M:%S"))

    placeholders = ", ".join("?" for _ in fields)
    db.execute(
        f"INSERT INTO symbol_config ({', '.join(fields)}) VALUES ({placeholders})",
        tuple(values),
    )
    return True, None


def _row_to_params(row: dict[str, Any], args: argparse.Namespace) -> dict[str, Any]:
    take_profit = _to_float(row.get("selected_take_profit_pct", row.get("take_profit_pct")), 0.0)
    stop_loss = _to_float(row.get("selected_stop_loss_pct", row.get("stop_loss_pct")), 0.0)
    same_bar_policy = str(
        row.get("same_bar_policy") or getattr(args, "same_bar_policy", "conservative") or "conservative"
    ).strip()
    cooldown_scope = str(
        row.get(
            "selected_cooldown_scope",
            row.get("cooldown_scope", getattr(args, "cooldown_scope", "symbol") or "symbol"),
        )
    ).strip()
    cooldown_bars_after_loss = _to_int(
        row.get("cooldown_bars_after_loss"),
        getattr(args, "cooldown_bars_after_loss", 0),
    )
    cooldown_bars_after_stop_loss = _to_int(
        row.get("selected_cooldown_bars_after_stop_loss", row.get("cooldown_bars_after_stop_loss")),
        getattr(args, "cooldown_bars_after_stop_loss", 12),
    )
    max_consecutive_stop_losses = _to_int(
        row.get("selected_max_consecutive_stop_losses", row.get("max_consecutive_stop_losses")),
        getattr(args, "max_consecutive_stop_losses", 2),
    )
    cooldown_bars_after_consecutive_stop_losses = _to_int(
        row.get(
            "selected_cooldown_bars_after_consecutive_stop_losses",
            row.get("cooldown_bars_after_consecutive_stop_losses"),
        ),
        getattr(args, "cooldown_bars_after_consecutive_stop_losses", 24),
    )
    return {
        "strategy_code": str(row.get("strategy_code") or args.strategy_code or "striker_v1").strip().lower(),
        "symbol": str(row.get("symbol") or args.symbol).strip().upper(),
        "interval": str(row.get("interval") or args.interval).strip(),
        "short_window": _to_int(row.get("selected_short_window", row.get("short_window")), 10),
        "long_window": _to_int(row.get("selected_long_window", row.get("long_window")), 30),
        "rsi_period": _to_int(row.get("rsi_period"), args.rsi_period),
        "buy_threshold": _to_float(row.get("selected_buy_threshold", row.get("buy_threshold")), 35.0),
        "sell_threshold": _to_float(row.get("selected_sell_threshold", row.get("sell_threshold")), 70.0),
        "atr_period": _to_int(row.get("atr_period"), args.atr_period),
        "tuning_enabled": _to_bool(row.get("tuning_enabled", args.tuning_enabled)),
        "take_profit_pct": take_profit,
        "stop_loss_pct": stop_loss,
        "same_bar_policy": same_bar_policy,
        "cooldown_scope": cooldown_scope,
        "cooldown_bars_after_loss": cooldown_bars_after_loss,
        "cooldown_bars_after_stop_loss": cooldown_bars_after_stop_loss,
        "max_consecutive_stop_losses": max_consecutive_stop_losses,
        "cooldown_bars_after_consecutive_stop_losses": cooldown_bars_after_consecutive_stop_losses,
    }


def _merge_params_json(params_json: str, wf_meta: dict[str, Any]) -> str:
    try:
        data = json.loads(params_json) if params_json else {}
        if not isinstance(data, dict):
            data = {}
    except Exception:
        data = {}
    data.update(wf_meta)
    return json.dumps(data, ensure_ascii=False, sort_keys=True)


def import_walk_forward_candidates(args: argparse.Namespace) -> dict[str, Any]:
    if args.target_status == "live_enabled":
        return {"success": False, "reason": "LIVE_IMPORT_FORBIDDEN"}

    source_path = Path(args.source_report)
    if not source_path.exists():
        return {"success": False, "reason": "REPORT_NOT_FOUND", "source_report": str(source_path)}

    rows = list(csv.DictReader(source_path.open("r", encoding="utf-8")))
    db = Database()
    ensure_core_schema(db)
    service = StrategyConfigService(db)
    service.ensure_schema()
    validator = StrategyConfigValidator(db)

    ok, reason = _ensure_symbol_enabled(
        db,
        symbol=args.symbol,
        interval=args.interval,
        strategy_code=args.strategy_code,
        auto_enable_symbol=_to_bool(getattr(args, "auto_enable_symbol", "true")),
    )
    if not ok:
        return {"success": False, "reason": "SYMBOL_NOT_ENABLED", "message": reason}

    grouped: dict[str, dict[str, Any]] = {}
    skipped_no_valid = 0
    skipped_overfit = 0

    for row in rows:
        window_status = str(row.get("window_status", "")).strip().upper()
        if window_status != "SUCCESS":
            if window_status == "NO_VALID_PARAM":
                skipped_no_valid += 1
            continue
        if _to_bool(row.get("overfit_warning")):
            skipped_overfit += 1
            continue

        params = _row_to_params(row, args)
        param_hash = generate_param_hash(params)

        bucket = grouped.setdefault(
            param_hash,
            {
                "params": params,
                "window_ids": [],
                "test_profit_factor": [],
                "test_return_pct": [],
                "test_max_drawdown_pct": [],
                "negative_windows": 0,
                "total_trades": 0,
            },
        )
        bucket["window_ids"].append(_to_int(row.get("window_id"), 0))
        pf = _to_float(row.get("test_profit_factor"), 0.0)
        ret = _to_float(row.get("test_total_return_pct", row.get("test_return_pct")), 0.0)
        dd = _to_float(row.get("test_max_drawdown_pct"), 0.0)
        trades = _to_int(row.get("test_total_trades"), 0)

        bucket["test_profit_factor"].append(pf)
        bucket["test_return_pct"].append(ret)
        bucket["test_max_drawdown_pct"].append(dd)
        bucket["total_trades"] += trades
        if ret < 0:
            bucket["negative_windows"] += 1

    imported: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    for param_hash, bucket in grouped.items():
        params = bucket["params"]
        params["source"] = "walk_forward"
        params["status"] = args.target_status
        params["param_hash"] = param_hash

        validation = validator.validate(params, status=args.target_status)
        if not validation.get("valid"):
            rejected.append(
                {
                    "param_hash": param_hash,
                    "reason": validation.get("reason"),
                    "message": validation.get("message"),
                }
            )
            continue

        try:
            saved = service.save_config(params, status=args.target_status, source="walk_forward")
        except Exception as exc:
            rejected.append(
                {
                    "param_hash": param_hash,
                    "reason": "SAVE_CONFIG_FAILED",
                    "message": str(exc),
                }
            )
            continue
        avg_pf = _safe_avg(bucket["test_profit_factor"])
        avg_ret = _safe_avg(bucket["test_return_pct"])
        avg_dd = _safe_avg(bucket["test_max_drawdown_pct"])
        window_count = len(bucket["window_ids"])
        negative_ratio = (bucket["negative_windows"] / window_count) if window_count else 0.0
        window_ids_sorted = sorted(bucket["window_ids"])
        eval_summary = {
            "source_report": str(source_path),
            "window_ids": window_ids_sorted,
            "avg_test_return_pct": avg_ret,
            "avg_test_profit_factor": avg_pf,
            "avg_test_max_drawdown_pct": avg_dd,
            "negative_test_window_ratio": negative_ratio,
            "overfit_warning": False,
            "sample_sufficient": bucket["total_trades"] >= args.min_total_trades,
        }
        params["evaluation_json"] = eval_summary

        row = db.query_one("SELECT id, params_json FROM strategy_config WHERE param_hash = ? LIMIT 1", (param_hash,))
        if row:
            wf_meta = {
                "wf_window_ids": window_ids_sorted,
                "wf_window_count": window_count,
                "avg_test_profit_factor": avg_pf,
                "avg_test_return_pct": avg_ret,
                "avg_test_max_drawdown_pct": avg_dd,
                "negative_test_window_ratio": negative_ratio,
            }
            merged = _merge_params_json(str(row.get("params_json") or "{}"), wf_meta)
            db.execute(
                """
                UPDATE strategy_config
                SET params_json = ?,
                    source = 'walk_forward',
                    status = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (merged, args.target_status, row["id"]),
            )

        eval_existing = db.query_one(
            """
            SELECT id
            FROM strategy_evaluation
            WHERE param_hash = ? AND evaluation_type = 'walk_forward'
            LIMIT 1
            """,
            (param_hash,),
        )
        eval_payload = (
            saved.get("strategy_code", params["strategy_code"]),
            saved.get("strategy_version", f"v_{param_hash[:8]}"),
            saved.get("symbol", params["symbol"]),
            saved.get("interval", params["interval"]),
            param_hash,
            window_count,
            bucket["total_trades"],
            max(0.0, 100.0 * (1.0 - negative_ratio)),
            avg_ret,
            avg_dd,
            avg_pf,
            negative_ratio,
            1 if bucket["total_trades"] >= args.min_total_trades else 0,
            str(source_path),
        )
        if eval_existing:
            db.execute(
                """
                UPDATE strategy_evaluation
                SET strategy_code = ?,
                    strategy_version = ?,
                    symbol = ?,
                    interval = ?,
                    param_hash = ?,
                    source_report = ?,
                    window_ids = ?,
                    avg_test_return_pct = ?,
                    avg_test_profit_factor = ?,
                    avg_test_max_drawdown_pct = ?,
                    negative_test_window_ratio = ?,
                    total_bars = ?,
                    total_trades = ?,
                    win_rate = ?,
                    total_return_pct = ?,
                    max_drawdown_pct = ?,
                    profit_factor = ?,
                    expectancy = ?,
                    sample_sufficient = ?,
                    overfit_warning = 0,
                    report_path = ?
                WHERE id = ?
                """,
                (
                    saved.get("strategy_code", params["strategy_code"]),
                    saved.get("strategy_version", f"v_{param_hash[:8]}"),
                    saved.get("symbol", params["symbol"]),
                    saved.get("interval", params["interval"]),
                    param_hash,
                    str(source_path),
                    json.dumps(window_ids_sorted, ensure_ascii=False),
                    avg_ret,
                    avg_pf,
                    avg_dd,
                    negative_ratio,
                    window_count,
                    bucket["total_trades"],
                    max(0.0, 100.0 * (1.0 - negative_ratio)),
                    avg_ret,
                    avg_dd,
                    avg_pf,
                    negative_ratio,
                    1 if bucket["total_trades"] >= args.min_total_trades else 0,
                    str(source_path),
                    eval_existing["id"],
                ),
            )
        else:
            db.execute(
                """
                INSERT INTO strategy_evaluation (
                    strategy_code, strategy_version, symbol, interval, param_hash,
                    evaluation_type, source_report, window_ids,
                    avg_test_return_pct, avg_test_profit_factor, avg_test_max_drawdown_pct, negative_test_window_ratio,
                    total_bars, total_trades, win_rate, total_return_pct,
                    max_drawdown_pct, profit_factor, expectancy,
                    sample_sufficient, overfit_warning, report_path
                ) VALUES (?, ?, ?, ?, ?, 'walk_forward', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                """,
                (
                    saved.get("strategy_code", params["strategy_code"]),
                    saved.get("strategy_version", f"v_{param_hash[:8]}"),
                    saved.get("symbol", params["symbol"]),
                    saved.get("interval", params["interval"]),
                    param_hash,
                    str(source_path),
                    json.dumps(window_ids_sorted, ensure_ascii=False),
                    avg_ret,
                    avg_pf,
                    avg_dd,
                    negative_ratio,
                    window_count,
                    bucket["total_trades"],
                    max(0.0, 100.0 * (1.0 - negative_ratio)),
                    avg_ret,
                    avg_dd,
                    avg_pf,
                    negative_ratio,
                    1 if bucket["total_trades"] >= args.min_total_trades else 0,
                    str(source_path),
                ),
            )

        imported.append(
            {
                "param_hash": param_hash,
                "strategy_code": saved.get("strategy_code", params["strategy_code"]),
                "strategy_version": saved.get("strategy_version", f"v_{param_hash[:8]}"),
                "symbol": saved.get("symbol", params["symbol"]),
                "interval": saved.get("interval", params["interval"]),
                "status": args.target_status,
                "source": "walk_forward",
                "window_ids": sorted(bucket["window_ids"]),
                "avg_test_profit_factor": avg_pf,
                "avg_test_return_pct": avg_ret,
                "avg_test_max_drawdown_pct": avg_dd,
                "negative_test_window_ratio": negative_ratio,
            }
        )

    return {
        "success": True,
        "source_report": str(source_path),
        "target_status": args.target_status,
        "imported_count": len(imported),
        "rejected_count": len(rejected),
        "skipped_no_valid_param": skipped_no_valid,
        "skipped_overfit": skipped_overfit,
        "items": imported,
        "rejected": rejected,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Import walk-forward success params into strategy_config as candidate")
    parser.add_argument("--source_report", default="reports/walk_forward_ETHUSDT_1h.csv")
    parser.add_argument("--target_status", default="candidate")
    parser.add_argument("--strategy_code", default="striker_v1")
    parser.add_argument("--symbol", default="ETHUSDT")
    parser.add_argument("--interval", default="1h")
    parser.add_argument("--rsi_period", type=int, default=14)
    parser.add_argument("--atr_period", type=int, default=14)
    parser.add_argument("--tuning_enabled", default="false")
    parser.add_argument("--min_total_trades", type=int, default=10)
    parser.add_argument("--auto_enable_symbol", default="true")
    parser.add_argument("--same_bar_policy", default="conservative")
    parser.add_argument("--cooldown_scope", default="symbol")
    parser.add_argument("--cooldown_bars_after_loss", type=int, default=0)
    parser.add_argument("--cooldown_bars_after_stop_loss", type=int, default=12)
    parser.add_argument("--max_consecutive_stop_losses", type=int, default=2)
    parser.add_argument("--cooldown_bars_after_consecutive_stop_losses", type=int, default=24)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    result = import_walk_forward_candidates(args)
    print(result)
    return 0 if result.get("success") else 1


if __name__ == "__main__":
    raise SystemExit(main())

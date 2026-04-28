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
from services.strategy_config_service import StrategyConfigService, StrategyConfigValidator, generate_param_hash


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


def promote_from_report(args: argparse.Namespace) -> list[dict[str, Any]]:
    db = Database()
    service = StrategyConfigService(db)
    validator = StrategyConfigValidator(db)
    source_path = Path(args.source_report)
    rows = list(csv.DictReader(source_path.open("r", encoding="utf-8")))
    rows.sort(key=lambda r: (_to_float(r.get("test_sharpe", r.get("sharpe_ratio"))), _to_float(r.get("test_return_pct", r.get("total_return_pct")))), reverse=True)

    imported: list[dict[str, Any]] = []
    for row in rows:
        if len(imported) >= args.top_n:
            break
        total_trades = _to_int(row.get("test_total_trades", row.get("total_trades")))
        max_dd = _to_float(row.get("test_max_drawdown_pct", row.get("max_drawdown_pct")))
        sharpe = _to_float(row.get("test_sharpe", row.get("sharpe_ratio")))
        overfit = _to_bool(row.get("overfit_warning"))
        if total_trades < args.min_total_trades or max_dd > args.max_drawdown_pct or sharpe < args.min_sharpe:
            continue
        if overfit and not args.allow_overfit:
            continue
        params = {
            "strategy_code": row.get("strategy_code") or "striker_v1",
            "symbol": row.get("symbol") or args.symbol,
            "interval": row.get("interval") or args.interval,
            "short_window": row.get("selected_short_window") or row.get("short_window"),
            "long_window": row.get("selected_long_window") or row.get("long_window"),
            "rsi_period": row.get("rsi_period") or 14,
            "buy_threshold": row.get("selected_buy_threshold") or row.get("buy_threshold"),
            "sell_threshold": row.get("selected_sell_threshold") or row.get("sell_threshold"),
            "atr_period": row.get("atr_period") or 14,
            "tuning_enabled": _to_bool(row.get("tuning_enabled")),
            "source": "param_scan",
            "status": args.target_status,
        }
        params["param_hash"] = generate_param_hash(params)
        validation = validator.validate(params, status=args.target_status)
        if not validation.get("valid"):
            continue
        saved = service.save_config(params, status=args.target_status, source="param_scan")
        db.execute(
            """
            INSERT INTO strategy_evaluation (
                strategy_code, strategy_version, symbol, interval, param_hash,
                evaluation_type, total_bars, total_trades, win_rate, total_return_pct,
                net_pnl, max_drawdown_pct, sharpe_ratio, profit_factor, expectancy,
                fee_rate, slippage_bps, sample_sufficient, overfit_warning, report_path
            ) VALUES (?, ?, ?, ?, ?, 'walk_forward', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                saved.get("strategy_code"),
                saved.get("strategy_version"),
                saved.get("symbol"),
                saved.get("interval"),
                saved.get("param_hash"),
                _to_int(row.get("total_bars"), 0),
                total_trades,
                _to_float(row.get("win_rate")),
                _to_float(row.get("test_return_pct", row.get("total_return_pct"))),
                _to_float(row.get("net_pnl")),
                max_dd,
                sharpe,
                _to_float(row.get("profit_factor")),
                _to_float(row.get("expectancy")),
                _to_float(row.get("fee_rate")),
                _to_float(row.get("slippage_bps")),
                1 if total_trades >= args.min_total_trades else 0,
                1 if overfit else 0,
                str(source_path),
            ),
        )
        imported.append(saved)
    return imported


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Import candidate strategy params from report")
    parser.add_argument("--source_report", default="reports/walk_forward_summary.csv")
    parser.add_argument("--top_n", type=int, default=5)
    parser.add_argument("--min_total_trades", type=int, default=10)
    parser.add_argument("--max_drawdown_pct", type=float, default=15)
    parser.add_argument("--min_sharpe", type=float, default=0.5)
    parser.add_argument("--target_status", default="candidate")
    parser.add_argument("--allow_overfit", default="false")
    parser.add_argument("--symbol", default="")
    parser.add_argument("--interval", default="15m")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    args.allow_overfit = _to_bool(args.allow_overfit)
    if args.target_status == "live_enabled":
        print({"success": False, "error": "direct live_enabled import is forbidden"})
        return 1
    imported = promote_from_report(args)
    print({"imported_count": len(imported), "items": imported})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

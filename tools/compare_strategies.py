#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from db.database import Database


def compare_strategies() -> list[dict]:
    db = Database()
    return db.query_all(
        """
        SELECT
            c.strategy_code,
            c.strategy_version,
            c.symbol,
            c.interval,
            c.param_hash,
            e.evaluation_type,
            e.total_trades,
            e.win_rate,
            e.total_return_pct,
            e.max_drawdown_pct,
            e.sharpe_ratio,
            e.profit_factor,
            e.expectancy,
            e.sample_sufficient,
            e.overfit_warning,
            c.status
        FROM strategy_config c
        LEFT JOIN strategy_evaluation e ON e.param_hash = c.param_hash
        ORDER BY c.strategy_code, c.symbol, c.interval, c.strategy_version, e.create_time DESC
        """
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Export strategy comparison report")
    parser.parse_args()
    rows = compare_strategies()
    reports_dir = BASE_DIR / "reports"
    reports_dir.mkdir(exist_ok=True)
    out_path = reports_dir / "strategy_compare.csv"
    fieldnames = [
        "strategy_code",
        "strategy_version",
        "symbol",
        "interval",
        "param_hash",
        "evaluation_type",
        "total_trades",
        "win_rate",
        "total_return_pct",
        "max_drawdown_pct",
        "sharpe_ratio",
        "profit_factor",
        "expectancy",
        "sample_sufficient",
        "overfit_warning",
        "status",
    ]
    with out_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    print({"rows": len(rows), "report": str(out_path)})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

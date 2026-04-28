from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

from db.database import Database
from tools import report_paper_period as rpt


def _init_db(path: Path) -> None:
    schema = Path("db/schema.sql").read_text(encoding="utf-8")
    with sqlite3.connect(path) as conn:
        conn.executescript(schema)
        conn.commit()


def test_report_paper_period_loads_walk_forward_metrics(tmp_path: Path) -> None:
    db_path = tmp_path / "wf.db"
    _init_db(db_path)

    with sqlite3.connect(db_path) as conn:
        conn.execute("INSERT INTO symbol_config(symbol,is_enabled) VALUES('ETHUSDT',1)")
        conn.execute(
            "INSERT INTO strategy_config(strategy_code,strategy_name,symbol,interval,status,source,strategy_version,param_hash,is_enabled) VALUES(?,?,?,?,?,?,?,?,1)",
            ("striker_v1", "Striker V1", "ETHUSDT", "1h", "paper_enabled", "walk_forward", "v_c2fd2b6b", "c2fd2b6b2e9fcd91"),
        )
        conn.execute(
            """
            INSERT INTO strategy_evaluation(
                strategy_code, strategy_version, symbol, interval, param_hash,
                evaluation_type, total_return_pct, max_drawdown_pct, profit_factor,
                sample_sufficient, overfit_warning, report_path
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                "striker_v1",
                "v_c2fd2b6b",
                "ETHUSDT",
                "1h",
                "c2fd2b6b2e9fcd91",
                "walk_forward",
                5.5283,
                5.2007,
                1.4771,
                1,
                0,
                "reports/wf.csv",
            ),
        )
        conn.commit()

    args = argparse.Namespace(
        start="2026-04-28",
        end="2026-05-05",
        symbol="ETHUSDT",
        interval="1h",
        strategy_code="striker_v1",
        order_mode="paper",
        db=str(db_path),
        source_csv=str(tmp_path / "missing.csv"),
        export_md="false",
        export_csv="false",
        send_tg="false",
    )

    summary = rpt.build_period_report(args)
    assert round(float(summary["walk_forward_avg_pf"]), 4) == 1.4771
    assert round(float(summary["walk_forward_avg_return_pct"]), 4) == 5.5283
    assert round(float(summary["walk_forward_avg_drawdown_pct"]), 4) == 5.2007

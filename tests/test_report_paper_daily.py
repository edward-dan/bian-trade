from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

from tools import report_paper_daily as rpt


def _init_db(path: Path) -> None:
    schema = Path("db/schema.sql").read_text(encoding="utf-8")
    with sqlite3.connect(path) as conn:
        conn.executescript(schema)
        conn.commit()


def test_report_paper_daily_basic_stats_and_exports(tmp_path: Path, monkeypatch) -> None:
    db_path = tmp_path / "paper.db"
    _init_db(db_path)

    with sqlite3.connect(db_path) as conn:
        conn.execute("INSERT INTO symbol_config(symbol, is_enabled) VALUES('ETHUSDT',1)")
        conn.execute(
            """
            INSERT INTO strategy_config(
                strategy_code, strategy_name, symbol, interval, source, status, strategy_version, param_hash, is_enabled
            ) VALUES(?,?,?,?,?,?,?,?,1)
            """,
            (
                "striker_v1",
                "Striker V1",
                "ETHUSDT",
                "1h",
                "walk_forward",
                "paper_enabled",
                "v_c2fd2b6b",
                "c2fd2b6b2e9fcd91",
            ),
        )
        conn.execute(
            """
            INSERT INTO strategy_evaluation(
                strategy_code, strategy_version, symbol, interval, param_hash,
                evaluation_type, total_return_pct, max_drawdown_pct,
                profit_factor, overfit_warning, sample_sufficient, report_path
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                "striker_v1",
                "v_c2fd2b6b",
                "ETHUSDT",
                "1h",
                "c2fd2b6b2e9fcd91",
                "walk_forward",
                5.53,
                5.20,
                1.47,
                0,
                1,
                "reports/walk_forward_ETHUSDT_1h.csv",
            ),
        )
        conn.executemany(
            "INSERT INTO trade_signal(symbol,strategy_code,signal_type,signal_price,signal_time) VALUES(?,?,?,?,?)",
            [
                ("ETHUSDT", "striker_v1", "BUY", 2300, "2026-04-28 01:00:00"),
                ("ETHUSDT", "striker_v1", "SELL", 2320, "2026-04-28 05:00:00"),
                ("ETHUSDT", "striker_v1", "HOLD", 2310, "2026-04-28 09:00:00"),
            ],
        )
        conn.execute(
            """
            INSERT INTO trade_order(
                client_order_id, exchange_order_id, symbol, side, order_type, price, quantity,
                executed_qty, avg_fill_price, status, strategy_code, extra_json, created_at, updated_at
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                "paper-1",
                "",
                "ETHUSDT",
                "BUY",
                "MARKET",
                2300,
                0.002,
                0.002,
                2300,
                "FILLED",
                "striker_v1",
                '{"exit_reason":"take_profit"}',
                "2026-04-28 02:00:00",
                "2026-04-28 02:01:00",
            ),
        )
        conn.execute(
            """
            INSERT INTO position(symbol, position_side, quantity, avg_price, status, updated_at)
            VALUES('ETHUSDT','NET',0.002,2300,'OPEN','2026-04-28 10:00:00')
            """,
        )
        conn.commit()

    args = argparse.Namespace(
        date="2026-04-28",
        start="",
        end="",
        symbol="ETHUSDT",
        interval="1h",
        strategy_code="striker_v1",
        order_mode="paper",
        db=str(db_path),
        export_md="true",
        export_csv="true",
        send_tg="false",
    )

    monkeypatch.chdir(tmp_path)
    report = rpt.build_report(args)

    assert report["signals"]["buy"] == 1
    assert report["signals"]["sell"] == 1
    assert report["signals"]["hold"] == 1
    assert report["orders"]["paper_order_count"] == 1
    assert report["orders"]["real_order_count"] == 0

    md = rpt._write_markdown(report)
    csv_path = rpt._write_csv_summary(report)
    assert md.exists()
    assert csv_path.exists()

    csv_text = csv_path.read_text(encoding="utf-8")
    assert "signal_total" in csv_text
    assert "striker_v1" in csv_text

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


def test_report_paper_daily_real_order_risk_warning(tmp_path: Path) -> None:
    db_path = tmp_path / "risk.db"
    _init_db(db_path)

    with sqlite3.connect(db_path) as conn:
        conn.execute("INSERT INTO symbol_config(symbol,is_enabled) VALUES('ETHUSDT',1)")
        conn.execute(
            "INSERT INTO strategy_config(strategy_code,strategy_name,symbol,interval,is_enabled) VALUES(?,?,?,?,1)",
            ("striker_v1", "Striker V1", "ETHUSDT", "1h"),
        )
        conn.execute(
            """
            INSERT INTO trade_order(
                client_order_id, exchange_order_id, symbol, side, order_type,
                price, quantity, executed_qty, avg_fill_price, status, strategy_code, created_at, updated_at
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                "order-1",
                "12345678",
                "ETHUSDT",
                "BUY",
                "MARKET",
                2300,
                0.01,
                0.01,
                2300,
                "FILLED",
                "striker_v1",
                "2026-04-28 02:00:00",
                "2026-04-28 02:01:00",
            ),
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
        export_md="false",
        export_csv="false",
        send_tg="false",
    )

    report = rpt.build_report(args)
    text = rpt._render_console(report)

    assert report["orders"]["real_order_count"] > 0
    assert report["real_trading_risk"] is True
    assert "【严重警告】" in text

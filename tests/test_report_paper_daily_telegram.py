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


def test_report_paper_daily_telegram_message_zh(tmp_path: Path, monkeypatch) -> None:
    db_path = tmp_path / "tg.db"
    _init_db(db_path)

    with sqlite3.connect(db_path) as conn:
        conn.execute("INSERT INTO symbol_config(symbol,is_enabled) VALUES('ETHUSDT',1)")
        conn.execute(
            "INSERT INTO strategy_config(strategy_code,strategy_name,symbol,interval,status,source,strategy_version,param_hash,is_enabled) VALUES(?,?,?,?,?,?,?,?,1)",
            ("striker_v1", "Striker V1", "ETHUSDT", "1h", "paper_enabled", "walk_forward", "v_c2fd2b6b", "c2fd2b6b2e9fcd91"),
        )
        conn.execute("INSERT INTO trade_signal(symbol,strategy_code,signal_type,signal_price,signal_time) VALUES('ETHUSDT','striker_v1','BUY',2300,'2026-04-28 01:00:00')")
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
        send_tg="true",
    )
    report = rpt.build_report(args)

    sent: dict[str, str] = {}

    class DummyNotifier:
        def send_text(self, msg: str) -> bool:
            sent["msg"] = msg
            return True

    monkeypatch.setenv("TG_ENABLED", "true")
    import utils.telegram_notifier as tg_mod

    monkeypatch.setattr(tg_mod, "TelegramNotifier", DummyNotifier)

    ok = rpt._send_telegram_if_needed(report, True)
    assert ok is True
    assert "【Paper模拟盘日报】" in sent["msg"]
    assert "真实下单：否" in sent["msg"]


def test_report_paper_daily_send_tg_false_no_send(tmp_path: Path, monkeypatch) -> None:
    db_path = tmp_path / "tg2.db"
    _init_db(db_path)

    args = argparse.Namespace(
        date="2026-04-28",
        start="",
        end="",
        symbol="",
        interval="",
        strategy_code="",
        order_mode="paper",
        db=str(db_path),
        export_md="false",
        export_csv="false",
        send_tg="false",
    )
    report = rpt.build_report(args)
    monkeypatch.setenv("TG_ENABLED", "true")
    assert rpt._send_telegram_if_needed(report, False) is False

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


def test_report_paper_daily_empty_data_no_crash(tmp_path: Path) -> None:
    db_path = tmp_path / "empty.db"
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
    text = rpt._render_console(report)

    assert report["signals"]["total"] == 0
    assert report["orders"]["paper_order_count"] == 0
    assert "今日暂无模拟交易，仅完成状态检查" in text


def test_report_paper_daily_missing_db_returns_error(tmp_path: Path, monkeypatch, capsys) -> None:
    missing = tmp_path / "not_exist.db"
    monkeypatch.setattr(
        "sys.argv",
        [
            "report_paper_daily.py",
            "--date",
            "2026-04-28",
            "--db",
            str(missing),
            "--export_md",
            "false",
            "--export_csv",
            "false",
            "--send_tg",
            "false",
        ],
    )

    code = rpt.main()
    out = capsys.readouterr().out
    assert code == 1
    assert "数据库文件不存在" in out

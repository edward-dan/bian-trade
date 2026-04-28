from __future__ import annotations

import argparse
from pathlib import Path

from tools import report_paper_period as rpt


def test_report_paper_period_empty_data_no_crash(tmp_path: Path) -> None:
    db_path = tmp_path / "trading_dev.db"
    db_path.write_text("", encoding="utf-8")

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
    assert summary["paper_order_count"] == 0
    assert "数据不足" in summary["recommendation"] or "继续观察" in summary["recommendation"]


def test_report_paper_period_missing_db_error(tmp_path: Path, monkeypatch, capsys) -> None:
    missing = tmp_path / "missing.db"
    monkeypatch.setattr(
        "sys.argv",
        [
            "report_paper_period.py",
            "--start",
            "2026-04-28",
            "--end",
            "2026-05-05",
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

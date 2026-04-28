from __future__ import annotations

import argparse
import csv
from pathlib import Path

from tools import report_paper_period as rpt


def _write_source_csv(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "date",
                "order_mode",
                "symbol",
                "interval",
                "strategy_code",
                "strategy_version",
                "param_hash",
                "signal_total",
                "signal_buy",
                "signal_sell",
                "signal_hold",
                "paper_order_count",
                "filled_order_count",
                "rejected_order_count",
                "real_order_count",
                "take_profit_count",
                "stop_loss_count",
                "signal_reverse_count",
                "net_pnl",
                "win_rate",
                "profit_factor",
                "current_position_count",
                "risk_rejected_count",
                "cooldown_blocked_count",
                "real_trading_risk",
                "evaluation",
            ],
        )
        writer.writeheader()
        for d in ["2026-04-28", "2026-04-29", "2026-04-30", "2026-05-01", "2026-05-02", "2026-05-03", "2026-05-04", "2026-05-05"]:
            writer.writerow(
                {
                    "date": d,
                    "order_mode": "paper",
                    "symbol": "ETHUSDT",
                    "interval": "1h",
                    "strategy_code": "striker_v1",
                    "strategy_version": "v_c2fd2b6b",
                    "param_hash": "c2fd2b6b2e9fcd91",
                    "signal_total": "24",
                    "signal_buy": "1",
                    "signal_sell": "0",
                    "signal_hold": "23",
                    "paper_order_count": "1",
                    "filled_order_count": "1",
                    "rejected_order_count": "0",
                    "real_order_count": "0",
                    "take_profit_count": "0",
                    "stop_loss_count": "0",
                    "signal_reverse_count": "0",
                    "net_pnl": "",
                    "win_rate": "",
                    "profit_factor": "",
                    "current_position_count": "1",
                    "risk_rejected_count": "0",
                    "cooldown_blocked_count": "0",
                    "real_trading_risk": "0",
                    "evaluation": "继续观察",
                }
            )


def test_report_paper_period_from_csv(tmp_path: Path) -> None:
    db_path = tmp_path / "trading_dev.db"
    db_path.write_text("", encoding="utf-8")
    source = tmp_path / "reports" / "paper_daily_summary.csv"
    _write_source_csv(source)

    args = argparse.Namespace(
        start="2026-04-28",
        end="2026-05-05",
        symbol="ETHUSDT",
        interval="1h",
        strategy_code="striker_v1",
        order_mode="paper",
        db=str(db_path),
        source_csv=str(source),
        export_md="true",
        export_csv="true",
        send_tg="false",
    )

    summary = rpt.build_period_report(args)
    assert summary["days"] == 8
    assert summary["signal_total"] == 24 * 8
    assert summary["paper_order_count"] == 8
    assert summary["real_order_count"] == 0

    text = rpt._render_console(summary)
    assert "Paper 模拟盘周期汇总" in text

    md = rpt._write_md(summary)
    csv_path = rpt._write_csv(summary)
    assert md.exists()
    assert csv_path.exists()

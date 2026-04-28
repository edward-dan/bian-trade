from __future__ import annotations

import argparse
import csv
from pathlib import Path

from tools import report_paper_period as rpt


def test_report_paper_period_real_order_risk_forbidden_burn_in(tmp_path: Path) -> None:
    db_path = tmp_path / "trading_dev.db"
    db_path.write_text("", encoding="utf-8")

    source = tmp_path / "paper_daily_summary.csv"
    with source.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "date",
                "order_mode",
                "symbol",
                "interval",
                "strategy_code",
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
                "risk_rejected_count",
                "cooldown_blocked_count",
                "real_trading_risk",
            ],
        )
        writer.writeheader()
        writer.writerow(
            {
                "date": "2026-04-28",
                "order_mode": "paper",
                "symbol": "ETHUSDT",
                "interval": "1h",
                "strategy_code": "striker_v1",
                "signal_total": "24",
                "signal_buy": "1",
                "signal_sell": "1",
                "signal_hold": "22",
                "paper_order_count": "2",
                "filled_order_count": "2",
                "rejected_order_count": "0",
                "real_order_count": "1",
                "take_profit_count": "0",
                "stop_loss_count": "1",
                "signal_reverse_count": "0",
                "risk_rejected_count": "0",
                "cooldown_blocked_count": "0",
                "real_trading_risk": "1",
            }
        )

    args = argparse.Namespace(
        start="2026-04-28",
        end="2026-05-05",
        symbol="ETHUSDT",
        interval="1h",
        strategy_code="striker_v1",
        order_mode="paper",
        db=str(db_path),
        source_csv=str(source),
        export_md="false",
        export_csv="false",
        send_tg="false",
    )

    summary = rpt.build_period_report(args)
    text = rpt._render_console(summary)
    assert summary["real_trading_risk"] is True
    assert summary["recommendation"] == "禁止 burn-in"
    assert "【严重警告】" in text

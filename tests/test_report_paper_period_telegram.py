from __future__ import annotations

import argparse

from tools import report_paper_period as rpt


def test_report_paper_period_telegram_message_zh(monkeypatch) -> None:
    summary = {
        "window": type("W", (), {"start_str": "2026-04-28", "end_str": "2026-05-05"})(),
        "symbol": "ETHUSDT",
        "interval": "1h",
        "strategy_code": "striker_v1",
        "strategy_version": "v_c2fd2b6b",
        "signal_buy": 3,
        "signal_sell": 2,
        "signal_hold": 163,
        "paper_order_count": 5,
        "take_profit_count": 1,
        "stop_loss_count": 1,
        "risk_rejected_count": 0,
        "cooldown_blocked_count": 2,
        "real_trading_risk": False,
        "recommendation": "数据不足，继续观察",
    }

    msg = rpt._telegram_text(summary)
    assert "【Paper模拟盘周期汇总】" in msg
    assert "真实下单：否" in msg

    sent = {"msg": ""}

    class DummyNotifier:
        def send_text(self, m: str) -> bool:
            sent["msg"] = m
            return True

    monkeypatch.setenv("TG_ENABLED", "true")
    import utils.telegram_notifier as tg_mod

    monkeypatch.setattr(tg_mod, "TelegramNotifier", DummyNotifier)
    ok = rpt._send_tg(summary, True)
    assert ok is True
    assert "周期" in sent["msg"]

    assert rpt._send_tg(summary, False) is False

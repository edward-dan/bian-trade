from __future__ import annotations

import logging

from app import TradingApp


def test_paper_does_not_init_live_client(monkeypatch, caplog) -> None:
    monkeypatch.setenv("ORDER_MODE", "paper")
    monkeypatch.setenv("APP_PROFILE", "paper")
    monkeypatch.setenv("ENABLE_LIVE_TRADING", "false")
    monkeypatch.setenv("GLOBAL_TRADING_ENABLED", "false")
    monkeypatch.setenv("CHECK_BINANCE_ON_STARTUP", "false")

    caplog.set_level(logging.INFO)
    app = TradingApp()
    app.startup_checks()

    assert app.market_service.client.public_only is True
    assert app.order_service.client.public_only is True
    assert "BINANCE_LIVE_API_KEY" not in caplog.text
    assert "交易客户端：未初始化" in caplog.text

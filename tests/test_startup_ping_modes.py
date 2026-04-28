from __future__ import annotations

import logging

from app import TradingApp


def test_paper_startup_ping_disabled_by_default(monkeypatch) -> None:
    monkeypatch.setenv("ORDER_MODE", "paper")
    monkeypatch.setenv("APP_PROFILE", "paper")
    monkeypatch.setenv("CHECK_BINANCE_ON_STARTUP", "true")
    monkeypatch.setenv("STARTUP_PING_ENABLED", "true")
    monkeypatch.setenv("PAPER_STARTUP_PING_ENABLED", "false")

    app = TradingApp()

    called = {"n": 0}

    def _ping() -> dict[str, object]:
        called["n"] += 1
        return {"success": True}

    app.market_service.client.ping = _ping  # type: ignore[assignment]
    app.startup_checks()

    assert called["n"] == 0


def test_startup_ping_failure_no_traceback(monkeypatch, caplog) -> None:
    monkeypatch.setenv("ORDER_MODE", "paper")
    monkeypatch.setenv("APP_PROFILE", "paper")
    monkeypatch.setenv("CHECK_BINANCE_ON_STARTUP", "true")
    monkeypatch.setenv("STARTUP_PING_ENABLED", "true")
    monkeypatch.setenv("PAPER_STARTUP_PING_ENABLED", "true")

    caplog.set_level(logging.WARNING)
    app = TradingApp()

    def _raise_ping() -> dict[str, object]:
        raise RuntimeError("network down")

    app.market_service.client.ping = _raise_ping  # type: ignore[assignment]
    app.startup_checks()

    assert "Binance startup ping failed" in caplog.text
    assert "Traceback" not in caplog.text

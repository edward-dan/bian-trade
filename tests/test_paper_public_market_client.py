from __future__ import annotations

from app import TradingApp


def test_paper_public_market_client_can_fetch_klines(monkeypatch) -> None:
    monkeypatch.setenv("ORDER_MODE", "paper")
    monkeypatch.setenv("APP_PROFILE", "paper")
    monkeypatch.setenv("ENABLE_LIVE_TRADING", "false")
    monkeypatch.setenv("CHECK_BINANCE_ON_STARTUP", "false")

    app = TradingApp()
    app.db.execute(
        """
        INSERT OR IGNORE INTO symbol_config (symbol, market_type, is_enabled)
        VALUES (?, ?, 1)
        """,
        ("ETHUSDT", "usdm_futures"),
    )
    app.db.execute("UPDATE symbol_config SET market_type=?, is_enabled=1 WHERE symbol=?", ("usdm_futures", "ETHUSDT"))
    result = app.market_service.fetch_klines_for_symbol("ETHUSDT", interval="1h", limit=10)

    assert result["success"] is True
    assert len(result["data"]) == 10
    assert app.market_service.client.public_only is True

from __future__ import annotations

from app import TradingApp


def _prepare_buy_signal_data(app: TradingApp) -> None:
    app.db.execute(
        """
        INSERT OR IGNORE INTO symbol_config (symbol, market_type, is_enabled)
        VALUES (?, ?, 1)
        """,
        ("BTCUSDT", "usdm_futures"),
    )
    app.db.execute(
        "UPDATE symbol_config SET market_type=?, is_enabled=1 WHERE symbol=?",
        ("usdm_futures", "BTCUSDT"),
    )
    app.db.execute("DELETE FROM strategy_config WHERE strategy_code = ?", ("striker_v1",))
    app.db.execute(
        """
        INSERT INTO strategy_config (strategy_code, strategy_name, params_json, is_enabled)
        VALUES (?, ?, ?, 1)
        """,
        (
            "striker_v1",
            "Striker V1",
            '{"short_window":10,"long_window":30,"rsi_period":14,"buy_threshold":100,"sell_threshold":70}',
        ),
    )
    app.db.execute("UPDATE strategy_config SET status='candidate' WHERE strategy_code='striker_v1'")


def test_paper_global_trading_disabled_skips_paper_orders(monkeypatch) -> None:
    monkeypatch.setenv("ORDER_MODE", "paper")
    monkeypatch.setenv("APP_PROFILE", "paper")
    monkeypatch.setenv("ENABLE_LIVE_TRADING", "false")
    monkeypatch.setenv("GLOBAL_TRADING_ENABLED", "false")
    monkeypatch.setenv("CHECK_BINANCE_ON_STARTUP", "false")

    app = TradingApp()
    _prepare_buy_signal_data(app)

    summary = app.run_once()
    assert summary["placed_orders"] == 0


def test_paper_global_trading_enabled_creates_local_paper_order_without_live_api(monkeypatch) -> None:
    monkeypatch.setenv("ORDER_MODE", "paper")
    monkeypatch.setenv("APP_PROFILE", "paper")
    monkeypatch.setenv("ENABLE_LIVE_TRADING", "false")
    monkeypatch.setenv("GLOBAL_TRADING_ENABLED", "true")
    monkeypatch.setenv("CHECK_BINANCE_ON_STARTUP", "false")

    app = TradingApp()
    _prepare_buy_signal_data(app)

    called = {"n": 0}

    def _forbidden(*args, **kwargs):
        called["n"] += 1
        raise AssertionError("create_market_order should not be called in paper mode")

    app.order_service.client.create_market_order = _forbidden  # type: ignore[assignment]
    app.order_service.rule_service.prepare_market_order = lambda symbol, quote_amount, reference_price: {  # type: ignore[assignment]
        "symbol": symbol,
        "valid": True,
        "raw_quantity": 0.05,
        "normalized_quantity": 0.05,
        "notional": 5.0,
        "reasons": [],
        "rules": {},
    }

    before = app.db.query_one("SELECT COUNT(*) AS c FROM trade_order")["c"]
    summary = app.run_once()
    after = app.db.query_one("SELECT COUNT(*) AS c FROM trade_order")["c"]

    assert summary["placed_orders"] >= 1
    assert after > before
    assert called["n"] == 0

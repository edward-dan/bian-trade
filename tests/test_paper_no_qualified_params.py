from __future__ import annotations

from app import TradingApp


def test_paper_no_qualified_params_should_not_trade(monkeypatch, db) -> None:
    monkeypatch.setenv("ORDER_MODE", "paper")
    monkeypatch.setenv("TG_ENABLED", "false")
    db.execute("DELETE FROM strategy_config")

    app = TradingApp()
    app.order_mode = "paper"
    app.signal_service.order_mode = "paper"

    called = {"place_orders": 0}

    monkeypatch.setattr(app.market_service, "get_enabled_symbol_names", lambda market_type=None: ["ETHUSDT"])
    monkeypatch.setattr(app.signal_service, "load_strategy_config", lambda strategy_code=None: None)

    def _fake_place_orders(signals, positions_map=None):
        called["place_orders"] += 1
        return []

    monkeypatch.setattr(app.order_service, "place_orders_from_signals", _fake_place_orders)

    summary = app.run_once()

    assert called["place_orders"] == 0
    assert summary["placed_orders"] == 0
    assert summary["generated_signals"] == 0
    assert summary["saved_signals"] == 0

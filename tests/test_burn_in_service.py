from __future__ import annotations

from typing import Any

import pytest

from services.burn_in_service import BurnInService
from services.order_service import OrderService
from services.position_service import PositionService
from tests.fixtures.stub_binance import StubBinanceClient


def _ensure_runtime_schema(db) -> None:
    table_columns: dict[str, list[tuple[str, str]]] = {
        "symbol_config": [
            ("market_type", "TEXT NOT NULL DEFAULT 'spot'"),
            ("contract_type", "TEXT"),
            ("margin_asset", "TEXT"),
            ("default_leverage", "INTEGER"),
            ("default_margin_type", "TEXT"),
            ("default_position_mode", "TEXT"),
        ],
        "trade_order": [
            ("market_type", "TEXT NOT NULL DEFAULT 'spot'"),
            ("position_side", "TEXT"),
            ("reduce_only", "INTEGER NOT NULL DEFAULT 0"),
        ],
        "trade_fill": [
            ("symbol", "TEXT"),
            ("side", "TEXT"),
            ("position_side", "TEXT"),
            ("realized_pnl", "REAL NOT NULL DEFAULT 0"),
        ],
        "position": [
            ("market_type", "TEXT NOT NULL DEFAULT 'spot'"),
            ("leverage", "INTEGER"),
            ("margin_type", "TEXT"),
            ("entry_price", "REAL"),
            ("break_even_price", "REAL"),
            ("liquidation_price", "REAL"),
            ("margin_asset", "TEXT"),
        ],
    }
    for table, cols in table_columns.items():
        existing = {r["name"] for r in db.query_all(f"PRAGMA table_info({table})")}
        for col, ddl in cols:
            if col not in existing:
                db.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")


def _seed_symbol_strategy(db, symbol: str = "SOLUSDT") -> None:
    db.execute(
        """
        INSERT INTO symbol_config (
            symbol, market_type, contract_type, margin_asset,
            default_leverage, default_margin_type, default_position_mode, is_enabled
        ) VALUES (?, 'usdm_futures', 'PERPETUAL', 'USDT', 3, 'ISOLATED', 'one_way', 1)
        ON CONFLICT(symbol) DO UPDATE SET
            market_type='usdm_futures',
            is_enabled=1,
            updated_at=CURRENT_TIMESTAMP
        """,
        (symbol,),
    )
    db.execute(
        """
        INSERT INTO strategy_config (strategy_code, strategy_name, params_json, is_enabled)
        VALUES ('striker_v1', 'Striker V1', '{}', 1)
        ON CONFLICT(strategy_code) DO UPDATE SET is_enabled=1
        """
    )


def _set_live_burn_in_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_PROFILE", "live")
    monkeypatch.setenv("BINANCE_TESTNET", "false")
    monkeypatch.setenv("ORDER_MODE", "live")
    monkeypatch.setenv("ENABLE_LIVE_TRADING", "true")
    monkeypatch.setenv("GLOBAL_TRADING_ENABLED", "true")
    monkeypatch.setenv("REQUIRE_LIVE_CONFIRMATION", "true")
    monkeypatch.setenv("LIVE_CONFIRMATION_CODE", "I_UNDERSTAND_THE_RISK")
    monkeypatch.setenv("BURN_IN_ENABLED", "true")
    monkeypatch.setenv("BURN_IN_SYMBOLS", "SOLUSDT")
    monkeypatch.setenv("BURN_IN_MAX_LOOPS", "3")
    monkeypatch.setenv("BURN_IN_MAX_LIVE_ORDERS", "1")
    monkeypatch.setenv("BURN_IN_MAX_ORDER_NOTIONAL", "6")
    monkeypatch.setenv("BURN_IN_MAX_TOTAL_NOTIONAL", "6")
    monkeypatch.setenv("BURN_IN_AUTO_CLOSE", "true")
    monkeypatch.setenv("BURN_IN_REQUIRE_CONFIRMATION", "true")
    monkeypatch.setenv("ORDER_QUOTE_AMOUNT", "6")
    monkeypatch.setenv("LIVE_ORDER_QUOTE_AMOUNT", "6")
    monkeypatch.setenv("MAX_ORDER_NOTIONAL", "10000")
    monkeypatch.setenv("MAX_TOTAL_EXPOSURE", "10000")
    monkeypatch.setenv("MAX_DAILY_TRADES", "100")
    monkeypatch.setenv("MAX_DAILY_TRADES_PER_SYMBOL", "100")
    monkeypatch.setenv("ENABLE_MARKET_ANOMALY_FILTER", "false")
    monkeypatch.setenv("MIN_AVAILABLE_BALANCE", "0")
    monkeypatch.setenv("BINANCE_LIVE_API_KEY", "live_key_for_test")
    monkeypatch.setenv("BINANCE_LIVE_API_SECRET", "live_secret_for_test")


class CountingClient(StubBinanceClient):
    def __init__(self) -> None:
        super().__init__()
        self.create_order_calls: list[dict[str, Any]] = []
        self.positions: dict[str, float] = {"SOLUSDT": 0.0}

    def get_futures_positions(self, symbol: str | None = None) -> list[dict[str, Any]]:
        symbols = [symbol] if symbol else sorted(self.positions)
        out: list[dict[str, Any]] = []
        for sym in symbols:
            if not sym:
                continue
            qty = self.positions.get(sym, 0.0)
            out.append(
                {
                    "market_type": "usdm_futures",
                    "symbol": sym,
                    "position_side": "BOTH",
                    "position_amt": qty,
                    "entry_price": 150.0,
                    "break_even_price": 150.0,
                    "mark_price": 150.0,
                    "unrealized_pnl": 0.0,
                    "liquidation_price": 0.0,
                    "leverage": 3,
                    "margin_type": "ISOLATED",
                    "margin_asset": "USDT",
                }
            )
        return out

    def create_market_order(self, **kwargs: Any) -> dict[str, Any]:
        self.create_order_calls.append(kwargs)
        order = super().create_market_order(**kwargs)
        symbol = str(kwargs["symbol"]).upper()
        qty = float(kwargs["quantity"])
        side = str(kwargs["side"]).upper()
        if kwargs.get("reduce_only"):
            self.positions[symbol] = 0.0
        else:
            self.positions[symbol] = self.positions.get(symbol, 0.0) + (qty if side == "BUY" else -qty)
        return order


def test_burn_in_disabled_rejects_without_create_order(monkeypatch, db) -> None:
    _set_live_burn_in_env(monkeypatch)
    monkeypatch.setenv("BURN_IN_ENABLED", "false")
    client = CountingClient()
    service = BurnInService(db=db, client=client)

    result = service.start()

    assert result["allowed"] is False
    assert "BURN_IN_ENABLED" in result["message"]
    assert len(client.create_order_calls) == 0


def test_order_mode_not_live_rejects(monkeypatch, db) -> None:
    _set_live_burn_in_env(monkeypatch)
    monkeypatch.setenv("ORDER_MODE", "paper")
    service = BurnInService(db=db, client=CountingClient())

    result = service.start()

    assert result["allowed"] is False
    assert "ORDER_MODE" in result["message"]


def test_symbol_not_allowed_rejects(monkeypatch, db) -> None:
    _set_live_burn_in_env(monkeypatch)
    service = BurnInService(db=db, client=CountingClient())

    result = service.preflight("ETHUSDT", reference_price=150.0, quantity=0.01)

    assert result["allowed"] is False
    assert "BURN_IN_SYMBOL_NOT_ALLOWED" in result["message"]


def test_order_notional_limit_rejects(monkeypatch, db) -> None:
    _set_live_burn_in_env(monkeypatch)
    service = BurnInService(db=db, client=CountingClient())

    result = service.preflight("SOLUSDT", reference_price=150.0, quantity=0.05)

    assert result["allowed"] is False
    assert "BURN_IN_MAX_ORDER_NOTIONAL_EXCEEDED" in result["message"]


def test_risk_service_rejects_are_not_bypassed(monkeypatch, db) -> None:
    _set_live_burn_in_env(monkeypatch)
    monkeypatch.setenv("MAX_ORDER_NOTIONAL", "1")
    service = BurnInService(db=db, client=CountingClient())
    signal = {
        "symbol": "SOLUSDT",
        "strategy_code": "striker_v1",
        "signal_type": "BUY",
        "signal_price": 150.0,
    }

    result = service.validate_order_intent(signal, quantity=0.04, reference_price=150.0)

    assert result["allowed"] is False
    assert "RISK_REJECTED" in result["message"]


def test_max_live_orders_reached_rejects(monkeypatch, db) -> None:
    _set_live_burn_in_env(monkeypatch)
    service = BurnInService(db=db, client=CountingClient())
    service.live_order_count = 1

    result = service.preflight("SOLUSDT", reference_price=150.0, quantity=0.01)

    assert result["allowed"] is False
    assert "BURN_IN_MAX_LIVE_ORDERS_REACHED" in result["message"]


def test_fake_live_order_records_local_order_and_burn_event(monkeypatch, db) -> None:
    _set_live_burn_in_env(monkeypatch)
    _ensure_runtime_schema(db)
    _seed_symbol_strategy(db)
    client = CountingClient()
    order_service = OrderService(db=db, client=client)
    service = BurnInService(db=db, client=client, order_service=order_service)

    signal = {
        "symbol": "SOLUSDT",
        "strategy_code": "striker_v1",
        "signal_type": "BUY",
        "signal_price": 150.0,
        "signal_time": "2026-04-27 10:00:00",
        "extra_json": "{}",
        "client_order_id": service.make_client_order_id("SOLUSDT"),
    }
    quantity_plan = order_service.prepare_order_quantity("SOLUSDT", 150.0)
    qty = float(quantity_plan["normalized_quantity"])
    gate = service.validate_order_intent(signal, qty, 150.0, current_position=None)

    result = order_service.place_order_from_signal(signal, current_position=None)
    service.register_order_result(result)

    assert gate["allowed"] is True
    assert result["local_order_id"] is not None
    assert len(client.create_order_calls) == 1
    assert db.query_one("SELECT COUNT(1) AS cnt FROM trade_order")["cnt"] == 1
    assert db.query_one("SELECT COUNT(1) AS cnt FROM burn_in_event")["cnt"] >= 2


def test_auto_close_uses_reduce_only_and_records_event(monkeypatch, db) -> None:
    _set_live_burn_in_env(monkeypatch)
    _ensure_runtime_schema(db)
    _seed_symbol_strategy(db)
    client = CountingClient()
    client.positions["SOLUSDT"] = 0.04
    db.execute(
        """
        INSERT INTO position (
            symbol, position_side, quantity, avg_price, status,
            market_type, leverage, margin_type, margin_asset
        ) VALUES ('SOLUSDT', 'NET', 0.04, 150.0, 'OPEN', 'usdm_futures', 3, 'ISOLATED', 'USDT')
        """
    )
    order_service = OrderService(db=db, client=client)
    position_service = PositionService(db=db, client=client)
    service = BurnInService(
        db=db,
        client=client,
        order_service=order_service,
        position_service=position_service,
    )

    result = service.auto_close_positions(symbols={"SOLUSDT"})

    assert result["success"] is True
    assert client.create_order_calls[-1]["reduce_only"] is True
    assert client.create_order_calls[-1]["side"] == "SELL"
    assert client.positions["SOLUSDT"] == 0.0
    row = db.query_one(
        "SELECT COUNT(1) AS cnt FROM burn_in_event WHERE event_type = 'BURN_IN_AUTO_CLOSE'"
    )
    assert row["cnt"] >= 1

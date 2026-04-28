from __future__ import annotations

import json

import pytest

from app import TradingApp
from db.database import Database
from tests.fixtures.stub_binance import StubBinanceClient


@pytest.fixture()
def ensure_futures_schema_extensions(db: Database) -> None:
    symbol_cols = {row["name"] for row in db.query_all("PRAGMA table_info(symbol_config)")}
    if "market_type" not in symbol_cols:
        db.execute("ALTER TABLE symbol_config ADD COLUMN market_type TEXT NOT NULL DEFAULT 'spot'")
    if "contract_type" not in symbol_cols:
        db.execute("ALTER TABLE symbol_config ADD COLUMN contract_type TEXT")
    if "margin_asset" not in symbol_cols:
        db.execute("ALTER TABLE symbol_config ADD COLUMN margin_asset TEXT")
    if "default_leverage" not in symbol_cols:
        db.execute("ALTER TABLE symbol_config ADD COLUMN default_leverage INTEGER")
    if "default_margin_type" not in symbol_cols:
        db.execute("ALTER TABLE symbol_config ADD COLUMN default_margin_type TEXT")
    if "default_position_mode" not in symbol_cols:
        db.execute("ALTER TABLE symbol_config ADD COLUMN default_position_mode TEXT")

    order_cols = {row["name"] for row in db.query_all("PRAGMA table_info(trade_order)")}
    if "market_type" not in order_cols:
        db.execute("ALTER TABLE trade_order ADD COLUMN market_type TEXT NOT NULL DEFAULT 'spot'")
    if "position_side" not in order_cols:
        db.execute("ALTER TABLE trade_order ADD COLUMN position_side TEXT")
    if "reduce_only" not in order_cols:
        db.execute("ALTER TABLE trade_order ADD COLUMN reduce_only INTEGER NOT NULL DEFAULT 0")

    position_cols = {row["name"] for row in db.query_all("PRAGMA table_info(position)")}
    if "market_type" not in position_cols:
        db.execute("ALTER TABLE position ADD COLUMN market_type TEXT NOT NULL DEFAULT 'spot'")
    if "leverage" not in position_cols:
        db.execute("ALTER TABLE position ADD COLUMN leverage INTEGER")
    if "margin_type" not in position_cols:
        db.execute("ALTER TABLE position ADD COLUMN margin_type TEXT")
    if "entry_price" not in position_cols:
        db.execute("ALTER TABLE position ADD COLUMN entry_price REAL")
    if "break_even_price" not in position_cols:
        db.execute("ALTER TABLE position ADD COLUMN break_even_price REAL")
    if "liquidation_price" not in position_cols:
        db.execute("ALTER TABLE position ADD COLUMN liquidation_price REAL")
    if "margin_asset" not in position_cols:
        db.execute("ALTER TABLE position ADD COLUMN margin_asset TEXT")


@pytest.fixture()
def seed_runtime_data(db: Database, ensure_futures_schema_extensions: None) -> None:
    for symbol in ("BTCUSDT", "ETHUSDT"):
        db.execute(
            """
            INSERT INTO symbol_config (
                symbol,
                market_type,
                contract_type,
                margin_asset,
                default_leverage,
                default_margin_type,
                default_position_mode,
                is_enabled
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 1)
            """,
            (
                symbol,
                "usdm_futures",
                "PERPETUAL",
                "USDT",
                3,
                "ISOLATED",
                "one_way",
            ),
        )

    db.execute(
        """
        INSERT INTO strategy_config (
            strategy_code,
            strategy_name,
            params_json,
            is_enabled
        ) VALUES (?, ?, ?, 1)
        """,
        (
            "striker_v1",
            "Striker V1",
            json.dumps(
                {
                    "short_window": 10,
                    "long_window": 30,
                    "rsi_period": 14,
                    "buy_threshold": 100,
                    "sell_threshold": 70,
                }
            ),
        ),
    )


def test_run_once_paper_flow(
    monkeypatch: pytest.MonkeyPatch,
    db: Database,
    seed_runtime_data: None,
) -> None:
    monkeypatch.setenv("AUTO_INIT_DB", "false")
    monkeypatch.setenv("AUTO_SEED_DATA", "false")
    monkeypatch.setenv("CHECK_BINANCE_ON_STARTUP", "false")

    monkeypatch.setenv("DEFAULT_INTERVAL", "15m")
    monkeypatch.setenv("DEFAULT_KLINE_LIMIT", "60")
    monkeypatch.setenv("DEFAULT_STRATEGY_CODE", "striker_v1")
    monkeypatch.setenv("LOOP_SLEEP_SECONDS", "0.01")

    monkeypatch.setenv("TG_ENABLED", "false")
    monkeypatch.setenv("TG_NOTIFY_SIGNAL", "false")
    monkeypatch.setenv("TG_NOTIFY_ORDER", "false")
    monkeypatch.setenv("TG_NOTIFY_ERROR", "false")
    monkeypatch.setenv("SEND_STARTUP_NOTIFICATION", "false")

    monkeypatch.setenv("ORDER_MODE", "paper")
    monkeypatch.setenv("ENABLE_LIVE_TRADING", "false")
    monkeypatch.setenv("GLOBAL_TRADING_ENABLED", "true")
    monkeypatch.setenv("STOP_ON_MANUAL_DISABLE", "false")
    monkeypatch.setenv("DEFAULT_ORDER_TYPE", "MARKET")
    monkeypatch.setenv("ORDER_QUOTE_AMOUNT", "100")
    monkeypatch.setenv("BINANCE_PRODUCT_TYPE", "usdm_futures")
    monkeypatch.setenv("BINANCE_FUTURES_POSITION_MODE", "one_way")
    monkeypatch.setenv("ALLOW_SHORT", "true")
    monkeypatch.setenv("DEFAULT_REDUCE_ONLY", "false")

    import services.market_service as market_service_module
    import services.order_service as order_service_module
    import services.position_service as position_service_module

    monkeypatch.setattr(market_service_module, "BinanceClient", StubBinanceClient)
    monkeypatch.setattr(order_service_module, "BinanceClient", StubBinanceClient)
    monkeypatch.setattr(position_service_module, "BinanceClient", StubBinanceClient)

    app = TradingApp()
    summary = app.run_once()

    assert set(summary.keys()) == {
        "total_symbols",
        "fetched_success",
        "generated_signals",
        "saved_signals",
        "placed_orders",
        "applied_positions",
    }

    assert summary["total_symbols"] >= 1
    assert summary["fetched_success"] >= 1
    assert summary["generated_signals"] >= 1
    assert summary["saved_signals"] >= 1
    assert summary["placed_orders"] >= 1
    assert summary["applied_positions"] >= 1

    signal_count_row = db.query_one("SELECT COUNT(1) AS c FROM trade_signal")
    order_count_row = db.query_one("SELECT COUNT(1) AS c FROM trade_order")
    fill_count_row = db.query_one("SELECT COUNT(1) AS c FROM trade_fill")
    position_count_row = db.query_one("SELECT COUNT(1) AS c FROM position")

    assert signal_count_row is not None and signal_count_row["c"] >= 1
    assert order_count_row is not None and order_count_row["c"] >= 1
    assert fill_count_row is not None and fill_count_row["c"] >= 1
    assert position_count_row is not None and position_count_row["c"] >= 1

    latest_order = db.query_one(
        """
        SELECT symbol, side, order_type, status, quantity, executed_qty
        FROM trade_order
        ORDER BY id DESC
        LIMIT 1
        """
    )
    assert latest_order is not None
    assert latest_order["symbol"] in {"BTCUSDT", "ETHUSDT"}
    assert latest_order["order_type"] == "MARKET"
    assert latest_order["status"] in {"PAPER_FILLED", "FILLED"}
    assert float(latest_order["quantity"]) > 0
    assert float(latest_order["executed_qty"]) > 0

    latest_fill = db.query_one(
        """
        SELECT order_id, fill_price, fill_qty
        FROM trade_fill
        ORDER BY id DESC
        LIMIT 1
        """
    )
    assert latest_fill is not None
    assert int(latest_fill["order_id"]) > 0
    assert float(latest_fill["fill_price"]) > 0
    assert float(latest_fill["fill_qty"]) > 0

    latest_position = db.query_one(
        """
        SELECT symbol, position_side, quantity, status
        FROM position
        ORDER BY id DESC
        LIMIT 1
        """
    )
    assert latest_position is not None
    assert latest_position["symbol"] in {"BTCUSDT", "ETHUSDT"}
    assert latest_position["position_side"] in {"BOTH", "NET"}
    assert latest_position["status"] in {"OPEN", "CLOSED"}

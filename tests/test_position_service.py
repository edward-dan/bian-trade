from __future__ import annotations

import pytest

from db.database import Database
from services.position_service import PositionService
from tests.fixtures.stub_binance import StubBinanceClient


@pytest.fixture()
def seeded_symbols(db: Database) -> None:
    for symbol in ("BTCUSDT", "ETHUSDT"):
        db.execute(
            """
            INSERT INTO symbol_config (symbol, is_enabled)
            VALUES (?, 1)
            """,
            (symbol,),
        )


@pytest.fixture()
def ensure_position_schema_extensions(db: Database) -> None:
    cols = {row["name"] for row in db.query_all("PRAGMA table_info(position)")}

    if "market_type" not in cols:
        db.execute("ALTER TABLE position ADD COLUMN market_type TEXT NOT NULL DEFAULT 'spot'")
    if "leverage" not in cols:
        db.execute("ALTER TABLE position ADD COLUMN leverage INTEGER")
    if "margin_type" not in cols:
        db.execute("ALTER TABLE position ADD COLUMN margin_type TEXT")
    if "entry_price" not in cols:
        db.execute("ALTER TABLE position ADD COLUMN entry_price REAL")
    if "break_even_price" not in cols:
        db.execute("ALTER TABLE position ADD COLUMN break_even_price REAL")
    if "liquidation_price" not in cols:
        db.execute("ALTER TABLE position ADD COLUMN liquidation_price REAL")
    if "margin_asset" not in cols:
        db.execute("ALTER TABLE position ADD COLUMN margin_asset TEXT")


@pytest.fixture()
def position_service(
    monkeypatch: pytest.MonkeyPatch,
    db: Database,
    ensure_position_schema_extensions: None,
) -> PositionService:
    monkeypatch.setenv("BINANCE_PRODUCT_TYPE", "usdm_futures")
    monkeypatch.setenv("BINANCE_FUTURES_MARGIN_TYPE", "ISOLATED")
    monkeypatch.setenv("BINANCE_FUTURES_LEVERAGE", "3")
    monkeypatch.setenv("BINANCE_FUTURES_SETTLE_ASSET", "USDT")
    monkeypatch.setenv("BINANCE_FUTURES_POSITION_MODE", "one_way")

    return PositionService(db=db, client=StubBinanceClient())


def test_buy_fill_should_open_position(
    position_service: PositionService,
    seeded_symbols: None,
) -> None:
    result = position_service.upsert_position_from_fill(
        symbol="BTCUSDT",
        side="BUY",
        fill_qty=1.5,
        fill_price=100.0,
    )

    assert result["success"] is True
    assert result["new_qty"] == pytest.approx(1.5)

    position = position_service.get_open_position("BTCUSDT")
    assert position is not None
    assert position["status"] == "OPEN"
    assert position["position_side"] in {"BOTH", "NET"}
    assert position["quantity"] == pytest.approx(1.5)
    assert position["avg_price"] == pytest.approx(100.0)
    assert position["entry_price"] == pytest.approx(100.0)


def test_sell_fill_should_close_position(
    position_service: PositionService,
    seeded_symbols: None,
    db: Database,
) -> None:
    position_service.upsert_position_from_fill(
        symbol="BTCUSDT",
        side="BUY",
        fill_qty=1.0,
        fill_price=100.0,
    )

    result = position_service.upsert_position_from_fill(
        symbol="BTCUSDT",
        side="SELL",
        fill_qty=1.0,
        fill_price=105.0,
    )

    assert result["success"] is True
    assert result["new_qty"] == pytest.approx(0.0)
    assert position_service.get_open_position("BTCUSDT") is None

    closed = db.query_one(
        """
        SELECT *
        FROM position
        WHERE symbol = ? AND status = 'CLOSED'
        ORDER BY id DESC
        LIMIT 1
        """,
        ("BTCUSDT",),
    )
    assert closed is not None
    assert closed["status"] == "CLOSED"
    assert closed["quantity"] == pytest.approx(0.0)


def test_apply_order_result_should_update_position(
    position_service: PositionService,
    seeded_symbols: None,
) -> None:
    order_result = {
        "success": True,
        "mode": "paper",
        "symbol": "BTCUSDT",
        "signal_type": "BUY",
        "side": "BUY",
        "quantity": 0.8,
        "order_status": "FILLED",
        "raw": {
            "executedQty": "0.8",
            "avgPrice": "101.5",
        },
        "local_order": {
            "position_side": "BOTH",
            "market_type": "usdm_futures",
            "executed_qty": 0.8,
            "avg_fill_price": 101.5,
            "price": 101.5,
        },
    }

    result = position_service.apply_order_result(order_result)

    assert result["success"] is True
    assert result["applied"] is True

    position = position_service.get_open_position("BTCUSDT")
    assert position is not None
    assert position["status"] == "OPEN"
    assert position["quantity"] == pytest.approx(0.8)
    assert position["avg_price"] == pytest.approx(101.5)
    assert position["entry_price"] == pytest.approx(101.5)


def test_build_positions_map_structure(
    position_service: PositionService,
    seeded_symbols: None,
) -> None:
    position_service.upsert_position_from_fill(
        symbol="BTCUSDT",
        side="BUY",
        fill_qty=2.0,
        fill_price=100.0,
    )
    position_service.upsert_position_from_fill(
        symbol="BTCUSDT",
        side="SELL",
        fill_qty=0.5,
        fill_price=101.0,
    )
    position_service.upsert_position_from_fill(
        symbol="ETHUSDT",
        side="SELL",
        fill_qty=1.0,
        fill_price=50.0,
    )

    result_map = position_service.build_positions_map()

    assert "BTCUSDT" in result_map
    assert "ETHUSDT" in result_map

    btc = result_map["BTCUSDT"]
    eth = result_map["ETHUSDT"]

    for item in (btc, eth):
        assert set(item.keys()) == {
            "long_qty",
            "short_qty",
            "net_qty",
            "long_position",
            "short_position",
        }

    assert btc["long_qty"] == pytest.approx(1.5)
    assert btc["short_qty"] == pytest.approx(0.0)
    assert btc["net_qty"] == pytest.approx(1.5)
    assert btc["long_position"] is not None
    assert btc["short_position"] is None

    assert eth["long_qty"] == pytest.approx(0.0)
    assert eth["short_qty"] == pytest.approx(1.0)
    assert eth["net_qty"] == pytest.approx(-1.0)
    assert eth["long_position"] is None
    assert eth["short_position"] is not None

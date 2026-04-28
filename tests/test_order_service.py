from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Callable

import pytest

from db.database import Database
from services.order_service import OrderService
from services.position_service import PositionService
from tests.fixtures.stub_binance import StubBinanceClient


class FakeRuleService:
    """Controllable rule service stub for deterministic OrderService tests."""

    def __init__(
        self,
        *,
        prepare_result: dict[str, Any] | None = None,
        validate_market_fn: Callable[[str, Any, Any], dict[str, Any]] | None = None,
    ) -> None:
        self.prepare_result = prepare_result
        self.validate_market_fn = validate_market_fn

    @staticmethod
    def _to_float(value: Any, default: float = 0.0) -> float:
        try:
            if value is None:
                return default
            return float(value)
        except (TypeError, ValueError):
            return default

    def prepare_market_order(self, symbol: str, quote_amount: Any, reference_price: Any) -> dict[str, Any]:
        if self.prepare_result is not None:
            out = dict(self.prepare_result)
            out.setdefault("symbol", symbol)
            out.setdefault("reference_price", str(reference_price))
            out.setdefault("rules", {})
            out.setdefault("reasons", [])
            return out

        quote = self._to_float(quote_amount, 0.0)
        price = self._to_float(reference_price, 0.0)
        raw_qty = quote / price if price > 0 else 0.0
        return {
            "symbol": symbol,
            "valid": price > 0 and raw_qty > 0,
            "quote_amount": str(quote_amount),
            "reference_price": str(reference_price),
            "raw_quantity": f"{raw_qty}",
            "normalized_quantity": f"{raw_qty}",
            "notional": f"{raw_qty * price}",
            "reasons": [] if price > 0 else ["invalid_reference_price"],
            "rules": {},
        }

    def validate_market_order(self, symbol: str, quantity: Any, reference_price: Any) -> dict[str, Any]:
        if self.validate_market_fn is not None:
            return self.validate_market_fn(symbol, quantity, reference_price)

        qty = self._to_float(quantity, 0.0)
        price = self._to_float(reference_price, 0.0)
        return {
            "symbol": symbol,
            "valid": qty > 0 and price > 0,
            "normalized_quantity": f"{qty}",
            "reference_price": f"{price}",
            "notional": f"{qty * price}",
            "reasons": [],
            "rules": {},
        }


def _now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _build_signal(
    *,
    symbol: str = "BTCUSDT",
    strategy_code: str = "striker_v1",
    signal_type: str = "BUY",
    signal_price: float = 100.0,
) -> dict[str, Any]:
    return {
        "symbol": symbol,
        "strategy_code": strategy_code,
        "signal_type": signal_type,
        "signal_price": signal_price,
        "signal_time": _now_str(),
        "extra_json": json.dumps({"source": "test"}),
    }


@pytest.fixture()
def seeded_order_dependencies(db: Database) -> None:
    db.execute(
        """
        INSERT INTO symbol_config (symbol, is_enabled)
        VALUES (?, 1)
        """,
        ("BTCUSDT",),
    )
    db.execute(
        """
        INSERT INTO strategy_config (strategy_code, strategy_name, params_json, is_enabled)
        VALUES (?, ?, ?, 1)
        """,
        ("striker_v1", "Striker V1", "{}"),
    )


@pytest.fixture()
def ensure_order_schema_extensions(db: Database) -> None:
    cols = {row["name"] for row in db.query_all("PRAGMA table_info(trade_order)")}

    if "market_type" not in cols:
        db.execute("ALTER TABLE trade_order ADD COLUMN market_type TEXT NOT NULL DEFAULT 'spot'")
    if "position_side" not in cols:
        db.execute("ALTER TABLE trade_order ADD COLUMN position_side TEXT")
    if "reduce_only" not in cols:
        db.execute("ALTER TABLE trade_order ADD COLUMN reduce_only INTEGER NOT NULL DEFAULT 0")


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
def make_order_service(monkeypatch: pytest.MonkeyPatch, db: Database):
    def _factory(
        *,
        order_mode: str,
        allow_short: bool = True,
        rule_service: FakeRuleService | None = None,
        order_quote_amount: str = "100",
    ) -> OrderService:
        monkeypatch.setenv("ORDER_MODE", order_mode)
        monkeypatch.setenv("ENABLE_LIVE_TRADING", "false")
        monkeypatch.setenv("DEFAULT_ORDER_TYPE", "MARKET")
        monkeypatch.setenv("ORDER_QUOTE_AMOUNT", order_quote_amount)
        monkeypatch.setenv("BINANCE_PRODUCT_TYPE", "usdm_futures")
        monkeypatch.setenv("BINANCE_FUTURES_POSITION_MODE", "one_way")
        monkeypatch.setenv("ALLOW_SHORT", "true" if allow_short else "false")
        monkeypatch.setenv("DEFAULT_REDUCE_ONLY", "false")

        return OrderService(
            db=db,
            client=StubBinanceClient(),
            rule_service=rule_service or FakeRuleService(),
        )

    return _factory


def test_hold_signal_should_not_place_order(
    db: Database,
    seeded_order_dependencies: None,
    ensure_order_schema_extensions: None,
    make_order_service,
) -> None:
    service = make_order_service(order_mode="signal_only", allow_short=True)
    signal = _build_signal(signal_type="HOLD", signal_price=100.0)

    result = service.place_order_from_signal(signal)

    assert result["success"] is True
    assert result["order_status"] == "SKIPPED"
    assert result["local_order_id"] is None

    order_count = db.query_one("SELECT COUNT(1) AS c FROM trade_order")
    fill_count = db.query_one("SELECT COUNT(1) AS c FROM trade_fill")
    assert order_count is not None and order_count["c"] == 0
    assert fill_count is not None and fill_count["c"] == 0


def test_signal_only_mode_should_skip_order_creation(
    db: Database,
    seeded_order_dependencies: None,
    ensure_order_schema_extensions: None,
    make_order_service,
) -> None:
    service = make_order_service(order_mode="signal_only", allow_short=True)
    signal = _build_signal(signal_type="BUY", signal_price=100.0)

    result = service.place_order_from_signal(signal)

    assert result["success"] is True
    assert result["mode"] == "signal_only"
    assert result["side"] == "BUY"
    assert result["quantity"] == pytest.approx(1.0)
    assert result["order_status"] == "SKIPPED"
    assert result["local_order_id"] is None

    order_count = db.query_one("SELECT COUNT(1) AS c FROM trade_order")
    fill_count = db.query_one("SELECT COUNT(1) AS c FROM trade_fill")
    assert order_count is not None and order_count["c"] == 0
    assert fill_count is not None and fill_count["c"] == 0


def test_paper_mode_should_create_trade_order(
    db: Database,
    seeded_order_dependencies: None,
    ensure_order_schema_extensions: None,
    make_order_service,
) -> None:
    service = make_order_service(order_mode="paper", allow_short=True)
    signal = _build_signal(signal_type="BUY", signal_price=100.0)

    result = service.place_order_from_signal(signal)

    assert result["success"] is True
    assert result["mode"] == "paper"
    assert result["order_status"] in {"PAPER_FILLED", "FILLED"}
    assert result["local_order_id"] is not None
    assert result["side"] == "BUY"

    row = db.query_one(
        """
        SELECT *
        FROM trade_order
        WHERE id = ?
        LIMIT 1
        """,
        (result["local_order_id"],),
    )

    assert row is not None
    assert row["symbol"] == "BTCUSDT"
    assert row["strategy_code"] == "striker_v1"
    assert row["side"] == "BUY"
    assert row["order_type"] == "MARKET"
    assert row["status"] in {"PAPER_FILLED", "FILLED"}
    assert row["quantity"] == pytest.approx(1.0)
    assert row["executed_qty"] == pytest.approx(1.0)
    assert row["avg_fill_price"] == pytest.approx(100.0)
    assert row["market_type"] == "usdm_futures"


def test_paper_mode_should_create_trade_fill(
    db: Database,
    seeded_order_dependencies: None,
    ensure_order_schema_extensions: None,
    make_order_service,
) -> None:
    service = make_order_service(order_mode="paper", allow_short=True)
    signal = _build_signal(signal_type="BUY", signal_price=100.0)

    result = service.place_order_from_signal(signal)
    local_order_id = result["local_order_id"]
    assert local_order_id is not None

    fill_count = db.query_one("SELECT COUNT(1) AS c FROM trade_fill")
    assert fill_count is not None and fill_count["c"] == 1

    fill = db.query_one(
        """
        SELECT *
        FROM trade_fill
        WHERE order_id = ?
        LIMIT 1
        """,
        (local_order_id,),
    )

    assert fill is not None
    assert fill["order_id"] == local_order_id
    assert fill["fill_qty"] == pytest.approx(1.0)
    assert fill["fill_price"] == pytest.approx(100.0)
    assert fill["fee_amount"] == pytest.approx(0.0)


def test_sell_should_not_open_short_when_allow_short_false(
    db: Database,
    seeded_order_dependencies: None,
    ensure_order_schema_extensions: None,
    make_order_service,
) -> None:
    service = make_order_service(order_mode="paper", allow_short=False)
    sell_signal = _build_signal(signal_type="SELL", signal_price=100.0)

    result = service.place_order_from_signal(sell_signal, current_position=None)

    assert result["success"] is True
    assert result["order_status"] == "SKIPPED"
    assert result["local_order_id"] is None
    assert "sell_signal_but_no_long" in result["message"]

    order_count = db.query_one("SELECT COUNT(1) AS c FROM trade_order")
    fill_count = db.query_one("SELECT COUNT(1) AS c FROM trade_fill")
    assert order_count is not None and order_count["c"] == 0
    assert fill_count is not None and fill_count["c"] == 0


def test_sell_should_cap_to_long_position_when_short_disabled(
    db: Database,
    seeded_order_dependencies: None,
    ensure_order_schema_extensions: None,
    ensure_position_schema_extensions: None,
    make_order_service,
) -> None:
    def _validate_market(symbol: str, quantity: Any, reference_price: Any) -> dict[str, Any]:
        qty = float(quantity)
        price = float(reference_price)
        return {
            "symbol": symbol,
            "valid": qty > 0,
            "normalized_quantity": f"{qty}",
            "reference_price": f"{price}",
            "notional": f"{qty * price}",
            "reasons": [],
            "rules": {},
        }

    rule_service = FakeRuleService(
        prepare_result={
            "valid": True,
            "raw_quantity": "1.0",
            "normalized_quantity": "1.0",
            "reference_price": "100",
            "notional": "100",
            "reasons": [],
            "rules": {},
        },
        validate_market_fn=_validate_market,
    )
    service = make_order_service(order_mode="paper", allow_short=False, rule_service=rule_service)

    position_service = PositionService(db=db, client=StubBinanceClient())
    position_service.upsert_position_from_fill(
        symbol="BTCUSDT",
        side="BUY",
        fill_qty=0.5,
        fill_price=100.0,
    )
    positions_map = position_service.build_positions_map()
    current_position = positions_map.get("BTCUSDT")
    assert current_position is not None
    assert float(current_position["long_qty"]) == pytest.approx(0.5)

    sell_signal = _build_signal(signal_type="SELL", signal_price=100.0)
    result = service.place_order_from_signal(sell_signal, current_position=current_position)

    assert result["success"] is True
    assert result["order_status"] in {"PAPER_FILLED", "FILLED"}
    assert float(result["quantity"]) <= 0.5 + 1e-12
    assert float(result["normalized_quantity"]) <= 0.5 + 1e-12
    message = str(result.get("message", ""))
    assert ("capped_to_long_position" in message) or ("capped" in message)
    assert isinstance(result.get("rule_validation"), dict)
    assert result["rule_validation"].get("close_long_capped") is True

    apply_result = position_service.apply_order_result(result)
    assert apply_result["success"] is True

    pos_rows = db.query_all("SELECT quantity FROM position WHERE symbol = ?", ("BTCUSDT",))
    assert len(pos_rows) > 0
    assert all(float(row["quantity"]) >= -1e-12 for row in pos_rows)


def test_rule_validation_failure_should_reject_order(
    db: Database,
    seeded_order_dependencies: None,
    ensure_order_schema_extensions: None,
    make_order_service,
) -> None:
    rule_service = FakeRuleService(
        prepare_result={
            "valid": False,
            "raw_quantity": "0.00001",
            "normalized_quantity": "0.00001",
            "reference_price": "100",
            "notional": "0.001",
            "reasons": ["notional_below_min_notional"],
            "rules": {"min_notional": "5"},
        }
    )
    service = make_order_service(order_mode="paper", allow_short=True, rule_service=rule_service, order_quote_amount="1")

    signal = _build_signal(signal_type="BUY", signal_price=100.0)
    result = service.place_order_from_signal(signal)

    assert result["success"] is False
    assert result["order_status"] == "REJECTED"
    assert result["local_order_id"] is None
    assert isinstance(result.get("rule_validation"), dict)
    reasons = result["rule_validation"].get("reasons") or []
    assert len(reasons) > 0

    order_count = db.query_one("SELECT COUNT(1) AS c FROM trade_order")
    fill_count = db.query_one("SELECT COUNT(1) AS c FROM trade_fill")
    assert order_count is not None and order_count["c"] == 0
    assert fill_count is not None and fill_count["c"] == 0


def test_normalized_quantity_should_be_used_for_order_and_fill(
    db: Database,
    seeded_order_dependencies: None,
    ensure_order_schema_extensions: None,
    make_order_service,
) -> None:
    rule_service = FakeRuleService(
        prepare_result={
            "valid": True,
            "raw_quantity": "1.234567",
            "normalized_quantity": "1.23",
            "reference_price": "100",
            "notional": "123",
            "reasons": [],
            "rules": {"market_step_size": "0.01"},
        }
    )
    service = make_order_service(
        order_mode="paper",
        allow_short=True,
        rule_service=rule_service,
        order_quote_amount="130",
    )
    signal = _build_signal(signal_type="BUY", signal_price=100.0)

    result = service.place_order_from_signal(signal)

    assert result["success"] is True
    assert result["local_order_id"] is not None
    assert float(result["raw_quantity"]) != float(result["normalized_quantity"])

    order_row = db.query_one(
        "SELECT quantity FROM trade_order WHERE id = ? LIMIT 1",
        (result["local_order_id"],),
    )
    fill_row = db.query_one(
        "SELECT fill_qty FROM trade_fill WHERE order_id = ? LIMIT 1",
        (result["local_order_id"],),
    )

    assert order_row is not None
    assert fill_row is not None
    assert float(order_row["quantity"]) == pytest.approx(float(result["normalized_quantity"]))
    assert float(fill_row["fill_qty"]) == pytest.approx(float(result["normalized_quantity"]))

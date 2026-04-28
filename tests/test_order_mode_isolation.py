"""ORDER_MODE 三种模式隔离测试。

验证 signal_only / paper / live 模式严格隔离，
确保非 live 模式绝不调用交易所下单 API。
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from db.database import Database
from services.order_service import OrderService
from tests.fixtures.stub_binance import StubBinanceClient


@pytest.fixture()
def _ensure_schema(db: Database) -> None:
    """确保测试数据库包含扩展列。"""
    for tbl, col, defn in [
        ("trade_order", "market_type", "TEXT NOT NULL DEFAULT 'spot'"),
        ("trade_order", "position_side", "TEXT"),
        ("trade_order", "reduce_only", "INTEGER NOT NULL DEFAULT 0"),
        ("position", "market_type", "TEXT NOT NULL DEFAULT 'spot'"),
        ("position", "leverage", "INTEGER"),
        ("position", "margin_type", "TEXT"),
        ("position", "entry_price", "REAL"),
        ("position", "break_even_price", "REAL"),
        ("position", "liquidation_price", "REAL"),
        ("position", "margin_asset", "TEXT"),
    ]:
        cols = {r["name"] for r in db.query_all(f"PRAGMA table_info({tbl})")}
        if col not in cols:
            db.execute(f"ALTER TABLE {tbl} ADD COLUMN {col} {defn}")


class SpyBinanceClient(StubBinanceClient):
    """可追踪 API 调用的 StubBinanceClient。"""

    def __init__(self) -> None:
        super().__init__()
        self.create_market_order_calls: list[dict[str, Any]] = []

    def create_market_order(self, **kwargs: Any) -> dict[str, Any]:
        self.create_market_order_calls.append(kwargs)
        return super().create_market_order(**kwargs)


class FakeRuleService:
    """确定性规则校验桩。"""

    def prepare_market_order(self, symbol: str, quote_amount: Any, reference_price: Any) -> dict[str, Any]:
        price = float(reference_price) if reference_price else 0.0
        qty = float(quote_amount) / price if price > 0 else 0.0
        return {
            "symbol": symbol, "valid": qty > 0, "reference_price": str(reference_price),
            "raw_quantity": str(qty), "normalized_quantity": str(qty),
            "notional": str(qty * price), "reasons": [], "rules": {},
        }

    def validate_market_order(self, symbol: str, quantity: Any, reference_price: Any) -> dict[str, Any]:
        qty = float(quantity) if quantity else 0.0
        price = float(reference_price) if reference_price else 0.0
        return {
            "symbol": symbol, "valid": qty > 0,
            "normalized_quantity": str(qty), "reference_price": str(price),
            "notional": str(qty * price), "reasons": [], "rules": {},
        }


def _signal(signal_type: str = "BUY", price: float = 100.0, symbol: str = "BTCUSDT") -> dict[str, Any]:
    return {
        "symbol": symbol, "strategy_code": "striker_v1",
        "signal_type": signal_type, "signal_price": price,
        "signal_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def _make_service(monkeypatch, db, mode: str, spy: SpyBinanceClient | None = None, **overrides) -> OrderService:
    monkeypatch.setenv("ORDER_MODE", mode)
    monkeypatch.setenv("ENABLE_LIVE_TRADING", overrides.get("live_trading", "false"))
    monkeypatch.setenv("DEFAULT_ORDER_TYPE", "MARKET")
    monkeypatch.setenv("ORDER_QUOTE_AMOUNT", "100")
    monkeypatch.setenv("BINANCE_PRODUCT_TYPE", "usdm_futures")
    monkeypatch.setenv("BINANCE_FUTURES_POSITION_MODE", "one_way")
    monkeypatch.setenv("ALLOW_SHORT", "true")
    monkeypatch.setenv("DEFAULT_REDUCE_ONLY", "false")
    return OrderService(db=db, client=spy or SpyBinanceClient(), rule_service=FakeRuleService())


@pytest.fixture()
def _seed(db: Database, _ensure_schema: None) -> None:
    db.execute("INSERT INTO symbol_config (symbol, is_enabled) VALUES (?, 1)", ("BTCUSDT",))
    db.execute(
        "INSERT INTO strategy_config (strategy_code, strategy_name, params_json, is_enabled) VALUES (?,?,?,1)",
        ("striker_v1", "Striker V1", "{}"),
    )


class TestSignalOnlyIsolation:
    """signal_only 模式隔离验证。"""

    def test_buy_no_order_record(self, monkeypatch, db, _seed) -> None:
        """BUY 信号不创建订单记录。"""
        svc = _make_service(monkeypatch, db, "signal_only")
        r = svc.place_order_from_signal(_signal("BUY"))
        assert r["order_status"] == "SKIPPED"
        assert r["local_order_id"] is None
        assert db.query_one("SELECT COUNT(1) AS c FROM trade_order")["c"] == 0

    def test_sell_no_order_record(self, monkeypatch, db, _seed) -> None:
        """SELL 信号不创建订单记录。"""
        svc = _make_service(monkeypatch, db, "signal_only")
        r = svc.place_order_from_signal(_signal("SELL"))
        assert r["order_status"] == "SKIPPED"
        assert db.query_one("SELECT COUNT(1) AS c FROM trade_order")["c"] == 0

    def test_no_exchange_api_called(self, monkeypatch, db, _seed) -> None:
        """不调用交易所 create_market_order。"""
        spy = SpyBinanceClient()
        svc = _make_service(monkeypatch, db, "signal_only", spy=spy)
        svc.place_order_from_signal(_signal("BUY"))
        assert len(spy.create_market_order_calls) == 0

    def test_no_fill_record(self, monkeypatch, db, _seed) -> None:
        """不创建成交记录。"""
        svc = _make_service(monkeypatch, db, "signal_only")
        svc.place_order_from_signal(_signal("BUY"))
        assert db.query_one("SELECT COUNT(1) AS c FROM trade_fill")["c"] == 0

    def test_batch_no_exchange_calls(self, monkeypatch, db, _seed) -> None:
        """批量信号也不调用交易所。"""
        spy = SpyBinanceClient()
        svc = _make_service(monkeypatch, db, "signal_only", spy=spy)
        svc.place_orders_from_signals([_signal("BUY"), _signal("SELL")])
        assert len(spy.create_market_order_calls) == 0
        assert db.query_one("SELECT COUNT(1) AS c FROM trade_order")["c"] == 0


class TestPaperIsolation:
    """paper 模式隔离验证。"""

    def test_creates_local_order(self, monkeypatch, db, _seed) -> None:
        """创建本地模拟订单。"""
        svc = _make_service(monkeypatch, db, "paper")
        r = svc.place_order_from_signal(_signal("BUY"))
        assert r["order_status"] in {"FILLED", "PAPER_FILLED"}
        assert r["local_order_id"] is not None
        assert db.query_one("SELECT COUNT(1) AS c FROM trade_order")["c"] == 1

    def test_creates_fill_record(self, monkeypatch, db, _seed) -> None:
        """创建成交记录。"""
        svc = _make_service(monkeypatch, db, "paper")
        r = svc.place_order_from_signal(_signal("BUY"))
        assert db.query_one("SELECT COUNT(1) AS c FROM trade_fill")["c"] == 1

    def test_no_exchange_api_called(self, monkeypatch, db, _seed) -> None:
        """绝不调用交易所 create_market_order。"""
        spy = SpyBinanceClient()
        svc = _make_service(monkeypatch, db, "paper", spy=spy)
        svc.place_order_from_signal(_signal("BUY"))
        assert len(spy.create_market_order_calls) == 0

    def test_sell_no_exchange_api(self, monkeypatch, db, _seed) -> None:
        """SELL 信号也不调用交易所。"""
        spy = SpyBinanceClient()
        svc = _make_service(monkeypatch, db, "paper", spy=spy)
        svc.place_order_from_signal(_signal("SELL"))
        assert len(spy.create_market_order_calls) == 0

    def test_batch_no_exchange_calls(self, monkeypatch, db, _seed) -> None:
        """批量下单不调用交易所。"""
        spy = SpyBinanceClient()
        svc = _make_service(monkeypatch, db, "paper", spy=spy)
        svc.place_orders_from_signals([_signal("BUY"), _signal("SELL")])
        assert len(spy.create_market_order_calls) == 0
        assert db.query_one("SELECT COUNT(1) AS c FROM trade_order")["c"] >= 1


class TestLiveIsolation:
    """live 模式下 ENABLE_LIVE_TRADING=false 时不调用交易所。"""

    def test_live_disabled_rejects(self, monkeypatch, db, _seed) -> None:
        """ENABLE_LIVE_TRADING=false 时拒绝下单。"""
        spy = SpyBinanceClient()
        svc = _make_service(monkeypatch, db, "live", spy=spy, live_trading="false")
        r = svc.place_order_from_signal(_signal("BUY"))
        assert r["order_status"] == "REJECTED"
        assert "ENABLE_LIVE_TRADING" in r["message"]
        assert len(spy.create_market_order_calls) == 0

    def test_live_enabled_calls_exchange(self, monkeypatch, db, _seed) -> None:
        """ENABLE_LIVE_TRADING=true 时调用交易所。"""
        spy = SpyBinanceClient()
        svc = _make_service(monkeypatch, db, "live", spy=spy, live_trading="true")
        r = svc.place_order_from_signal(_signal("BUY"))
        assert r["order_status"] in {"FILLED", "NEW"}
        assert len(spy.create_market_order_calls) == 1

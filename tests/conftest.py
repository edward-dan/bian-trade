from __future__ import annotations

import os
import sqlite3
import time
from pathlib import Path
from typing import Any

import pytest

from db.database import Database


def _to_bool(value: str | bool | None, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}


def _seed_default_data(conn: sqlite3.Connection) -> None:
    symbols = ["BTCUSDT", "ETHUSDT", "SOLUSDT"]
    for symbol in symbols:
        conn.execute(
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
            ON CONFLICT(symbol) DO UPDATE SET
                market_type = excluded.market_type,
                contract_type = excluded.contract_type,
                margin_asset = excluded.margin_asset,
                default_leverage = excluded.default_leverage,
                default_margin_type = excluded.default_margin_type,
                default_position_mode = excluded.default_position_mode,
                is_enabled = excluded.is_enabled,
                updated_at = CURRENT_TIMESTAMP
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

    conn.execute(
        """
        INSERT INTO strategy_config (
            strategy_code,
            strategy_name,
            params_json,
            is_enabled
        ) VALUES (?, ?, ?, 1)
        ON CONFLICT(strategy_code) DO UPDATE SET
            strategy_name = excluded.strategy_name,
            params_json = excluded.params_json,
            is_enabled = excluded.is_enabled,
            updated_at = CURRENT_TIMESTAMP
        """,
        (
            "striker_v1",
            "Striker V1",
            '{"short_window":10,"long_window":30,"rsi_period":14,"buy_threshold":35,"sell_threshold":70}',
        ),
    )
    conn.commit()


class DummyBinanceSdkClient:
    SIDE_BUY = "BUY"
    SIDE_SELL = "SELL"
    ORDER_TYPE_MARKET = "MARKET"

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self._now_ms = int(time.time() * 1000)

    def ping(self) -> dict[str, Any]:
        return {"msg": "pong"}

    def get_server_time(self) -> dict[str, Any]:
        return {"serverTime": int(time.time() * 1000)}

    def get_exchange_info(self) -> dict[str, Any]:
        return {"symbols": []}

    def futures_exchange_info(self) -> dict[str, Any]:
        return {"symbols": []}

    def get_klines(self, symbol: str, interval: str = "15m", limit: int = 200) -> list[list[Any]]:
        return self.futures_klines(symbol=symbol, interval=interval, limit=limit)

    def futures_klines(self, symbol: str, interval: str = "15m", limit: int = 200) -> list[list[Any]]:
        rows: list[list[Any]] = []
        n = max(1, min(limit, 300))
        base = 100.0 if symbol.startswith("BTC") else 80.0 if symbol.startswith("ETH") else 50.0
        for i in range(n):
            c = base + i * 0.1
            ot = self._now_ms - (n - i) * 60_000
            ct = ot + 59_000
            rows.append(
                [
                    ot,
                    f"{c - 0.1:.4f}",
                    f"{c + 0.2:.4f}",
                    f"{c - 0.2:.4f}",
                    f"{c:.4f}",
                    f"{10 + i * 0.01:.4f}",
                    ct,
                    "0",
                    100,
                    "0",
                    "0",
                    "0",
                ]
            )
        return rows

    def get_account(self) -> dict[str, Any]:
        return {"balances": [{"asset": "USDT", "free": "1000", "locked": "0"}]}

    def futures_account_balance(self) -> list[dict[str, Any]]:
        return [
            {
                "asset": "USDT",
                "balance": "1000",
                "availableBalance": "900",
                "crossWalletBalance": "1000",
                "maxWithdrawAmount": "900",
                "updateTime": int(time.time() * 1000),
            }
        ]

    def futures_position_information(self, symbol: str | None = None) -> list[dict[str, Any]]:
        data = [
            {
                "symbol": "BTCUSDT",
                "positionSide": "BOTH",
                "positionAmt": "0",
                "entryPrice": "0",
                "breakEvenPrice": "0",
                "markPrice": "0",
                "unRealizedProfit": "0",
                "liquidationPrice": "0",
                "leverage": "3",
                "marginType": "isolated",
                "marginAsset": "USDT",
                "updateTime": int(time.time() * 1000),
            }
        ]
        if symbol:
            return [d for d in data if d["symbol"] == symbol]
        return data

    def futures_get_position_mode(self) -> dict[str, Any]:
        return {"dualSidePosition": False}

    def futures_change_position_mode(self, dualSidePosition: bool) -> dict[str, Any]:
        return {"code": 200, "msg": "success", "dualSidePosition": dualSidePosition}

    def futures_change_margin_type(self, symbol: str, marginType: str) -> dict[str, Any]:
        return {"code": 200, "msg": "success", "symbol": symbol, "marginType": marginType}

    def futures_change_leverage(self, symbol: str, leverage: int) -> dict[str, Any]:
        return {"symbol": symbol, "leverage": leverage, "maxNotionalValue": "1000000"}

    def futures_create_order(self, **kwargs: Any) -> dict[str, Any]:
        return {
            "symbol": kwargs.get("symbol"),
            "orderId": int(time.time() * 1000),
            "clientOrderId": kwargs.get("newClientOrderId", "test-client-id"),
            "status": "FILLED",
            "executedQty": str(kwargs.get("quantity", 0)),
            "avgPrice": "100.0",
        }

    def futures_create_test_order(self, **kwargs: Any) -> dict[str, Any]:
        return {"msg": "success", **kwargs}

    def futures_get_order(self, symbol: str, orderId: int | None = None, origClientOrderId: str | None = None) -> dict[str, Any]:
        return {
            "symbol": symbol,
            "orderId": orderId or int(time.time() * 1000),
            "clientOrderId": origClientOrderId or "test-client-id",
            "status": "FILLED",
            "executedQty": "1",
            "avgPrice": "100.0",
        }

    def create_order(self, **kwargs: Any) -> dict[str, Any]:
        return {
            "symbol": kwargs.get("symbol"),
            "orderId": int(time.time() * 1000),
            "clientOrderId": kwargs.get("newClientOrderId", "test-client-id"),
            "status": "FILLED",
            "executedQty": str(kwargs.get("quantity", 0)),
            "avgPrice": "100.0",
        }

    def create_test_order(self, **kwargs: Any) -> dict[str, Any]:
        return {"msg": "success", **kwargs}

    def get_order(self, symbol: str, orderId: int | None = None, origClientOrderId: str | None = None) -> dict[str, Any]:
        return {
            "symbol": symbol,
            "orderId": orderId or int(time.time() * 1000),
            "clientOrderId": origClientOrderId or "test-client-id",
            "status": "FILLED",
            "executedQty": "1",
            "avgPrice": "100.0",
        }


@pytest.fixture(scope="session")
def project_root() -> Path:
    return Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def schema_sql(project_root: Path) -> str:
    schema_path = project_root / "db" / "schema.sql"
    return schema_path.read_text(encoding="utf-8")


@pytest.fixture()
def test_db_path(tmp_path: Path) -> Path:
    return tmp_path / "trading_test.db"


@pytest.fixture(autouse=True)
def env_vars(monkeypatch: pytest.MonkeyPatch, test_db_path: Path) -> None:
    monkeypatch.setenv("DB_PATH", str(test_db_path))
    monkeypatch.setenv("ORDER_MODE", "signal_only")
    monkeypatch.setenv("ENABLE_LIVE_TRADING", "false")
    monkeypatch.setenv("BINANCE_PRODUCT_TYPE", "usdm_futures")
    monkeypatch.setenv("BINANCE_FUTURES_POSITION_MODE", "one_way")
    monkeypatch.setenv("TG_ENABLED", "false")
    monkeypatch.setenv("CHECK_BINANCE_ON_STARTUP", "false")
    monkeypatch.setenv("MAX_ORDER_NOTIONAL", "10000")
    monkeypatch.setenv("MAX_TOTAL_EXPOSURE", "100000")
    monkeypatch.setenv("MIN_AVAILABLE_BALANCE", "0.0")



@pytest.fixture(autouse=True)
def mock_binance_network(monkeypatch: pytest.MonkeyPatch) -> None:
    # Prevent any real Binance network calls by replacing SDK client class used in wrapper.
    import exchange.binance_client as binance_client_module

    monkeypatch.setattr(binance_client_module, "Client", DummyBinanceSdkClient)


@pytest.fixture(autouse=True)
def init_test_db(test_db_path: Path, schema_sql: str) -> Path:
    test_db_path.parent.mkdir(parents=True, exist_ok=True)
    if test_db_path.exists():
        test_db_path.unlink()

    with sqlite3.connect(test_db_path) as conn:
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.executescript(schema_sql)
        conn.commit()

    return test_db_path


@pytest.fixture(autouse=True)
def maybe_seed_test_data(init_test_db: Path) -> None:
    # Optional seed for tests: set TEST_AUTO_SEED_DATA=true to enable.
    auto_seed = _to_bool(os.getenv("TEST_AUTO_SEED_DATA", "false"), default=False)
    if not auto_seed:
        return

    with sqlite3.connect(init_test_db) as conn:
        conn.execute("PRAGMA foreign_keys = ON;")
        _seed_default_data(conn)


@pytest.fixture()
def db(test_db_path: Path) -> Database:
    return Database(db_path=test_db_path)

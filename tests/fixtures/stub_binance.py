from __future__ import annotations

import time
from typing import Any


class StubBinanceClient:
    """Offline stub Binance client for deterministic tests."""

    def __init__(self) -> None:
        self.product_type = "usdm_futures"
        self.testnet = True
        self.futures_position_mode = "one_way"
        self._base_prices: dict[str, float] = {
            "BTCUSDT": 64000.0,
            "ETHUSDT": 3200.0,
            "SOLUSDT": 150.0,
        }
        self._order_id_seq: int = 100000
        self._orders_by_id: dict[int, dict[str, Any]] = {}
        self._orders_by_client_id: dict[str, dict[str, Any]] = {}

    def ping(self) -> dict[str, Any]:
        return {"success": True, "message": "pong"}

    def get_exchange_info(self) -> dict[str, Any]:
        return {
            "market_type": "usdm_futures",
            "raw": {
                "symbols": [
                    {
                        "symbol": "BTCUSDT",
                        "status": "TRADING",
                        "contractType": "PERPETUAL",
                        "baseAsset": "BTC",
                        "quoteAsset": "USDT",
                        "marginAsset": "USDT",
                        "orderTypes": ["LIMIT", "MARKET"],
                        "timeInForce": ["GTC", "IOC", "FOK"],
                        "filters": [
                            {
                                "filterType": "PRICE_FILTER",
                                "minPrice": "0.10",
                                "maxPrice": "10000000",
                                "tickSize": "0.10",
                            },
                            {
                                "filterType": "LOT_SIZE",
                                "minQty": "0.001",
                                "maxQty": "1000",
                                "stepSize": "0.001",
                            },
                            {
                                "filterType": "MARKET_LOT_SIZE",
                                "minQty": "0.001",
                                "maxQty": "1000",
                                "stepSize": "0.001",
                            },
                            {
                                "filterType": "MIN_NOTIONAL",
                                "notional": "5",
                            },
                        ],
                    },
                    {
                        "symbol": "ETHUSDT",
                        "status": "TRADING",
                        "contractType": "PERPETUAL",
                        "baseAsset": "ETH",
                        "quoteAsset": "USDT",
                        "marginAsset": "USDT",
                        "orderTypes": ["LIMIT", "MARKET"],
                        "timeInForce": ["GTC", "IOC", "FOK"],
                        "filters": [
                            {
                                "filterType": "PRICE_FILTER",
                                "minPrice": "0.01",
                                "maxPrice": "1000000",
                                "tickSize": "0.01",
                            },
                            {
                                "filterType": "LOT_SIZE",
                                "minQty": "0.001",
                                "maxQty": "10000",
                                "stepSize": "0.001",
                            },
                            {
                                "filterType": "MARKET_LOT_SIZE",
                                "minQty": "0.001",
                                "maxQty": "10000",
                                "stepSize": "0.001",
                            },
                            {
                                "filterType": "MIN_NOTIONAL",
                                "notional": "5",
                            },
                        ],
                    },
                    {
                        "symbol": "SOLUSDT",
                        "status": "TRADING",
                        "contractType": "PERPETUAL",
                        "baseAsset": "SOL",
                        "quoteAsset": "USDT",
                        "marginAsset": "USDT",
                        "orderTypes": ["LIMIT", "MARKET"],
                        "timeInForce": ["GTC", "IOC", "FOK"],
                        "filters": [
                            {
                                "filterType": "PRICE_FILTER",
                                "minPrice": "0.001",
                                "maxPrice": "100000",
                                "tickSize": "0.001",
                            },
                            {
                                "filterType": "LOT_SIZE",
                                "minQty": "0.01",
                                "maxQty": "100000",
                                "stepSize": "0.01",
                            },
                            {
                                "filterType": "MARKET_LOT_SIZE",
                                "minQty": "0.01",
                                "maxQty": "100000",
                                "stepSize": "0.01",
                            },
                            {
                                "filterType": "MIN_NOTIONAL",
                                "notional": "5",
                            },
                        ],
                    },
                ]
            },
        }

    def get_klines(self, symbol: str, interval: str = "15m", limit: int = 200) -> list[list[Any]]:
        if not symbol:
            raise ValueError("symbol is required")
        if limit <= 0:
            raise ValueError("limit must be > 0")

        now_ms = int(time.time() * 1000)
        step_ms = self._interval_to_ms(interval)
        base = self._base_prices.get(symbol.upper(), 100.0)

        rows: list[list[Any]] = []
        for i in range(limit):
            close = base + i * 0.5
            open_price = close - 0.2
            high = close + 0.3
            low = close - 0.4
            volume = 100 + i * 0.1

            open_time = now_ms - (limit - i) * step_ms
            close_time = open_time + step_ms - 1

            rows.append(
                [
                    open_time,
                    f"{open_price:.6f}",
                    f"{high:.6f}",
                    f"{low:.6f}",
                    f"{close:.6f}",
                    f"{volume:.6f}",
                    close_time,
                    "0",
                    100,
                    "0",
                    "0",
                    "0",
                ]
            )
        return rows

    def get_account_balances(self) -> list[dict[str, Any]]:
        return [
            {
                "market_type": "usdm_futures",
                "asset": "USDT",
                "wallet_balance": 10000.0,
                "available_balance": 10000.0,
                "cross_wallet_balance": 10000.0,
                "max_withdraw_amount": 10000.0,
            }
        ]

    def get_futures_positions(self, symbol: str | None = None) -> list[dict[str, Any]]:
        all_positions = [
            {
                "market_type": "usdm_futures",
                "symbol": "BTCUSDT",
                "position_side": "BOTH",
                "position_amt": 0.0,
                "entry_price": 0.0,
                "break_even_price": 0.0,
                "mark_price": 0.0,
                "unrealized_pnl": 0.0,
                "liquidation_price": 0.0,
                "leverage": 3,
                "margin_type": "ISOLATED",
                "margin_asset": "USDT",
            },
            {
                "market_type": "usdm_futures",
                "symbol": "ETHUSDT",
                "position_side": "BOTH",
                "position_amt": 0.0,
                "entry_price": 0.0,
                "break_even_price": 0.0,
                "mark_price": 0.0,
                "unrealized_pnl": 0.0,
                "liquidation_price": 0.0,
                "leverage": 3,
                "margin_type": "ISOLATED",
                "margin_asset": "USDT",
            },
        ]
        if symbol is None:
            return all_positions
        return [p for p in all_positions if p["symbol"] == symbol]

    def create_market_order(
        self,
        symbol: str,
        side: str,
        quantity: float,
        position_side: str | None = None,
        reduce_only: bool = False,
        client_order_id: str | None = None,
    ) -> dict[str, Any]:
        if not symbol:
            raise ValueError("symbol is required")
        side_u = str(side).upper()
        if side_u not in {"BUY", "SELL"}:
            raise ValueError("side must be BUY or SELL")
        if quantity <= 0:
            raise ValueError("quantity must be > 0")

        self._order_id_seq += 1
        order_id = self._order_id_seq
        cid = client_order_id or f"stub-{order_id}"
        avg_price = self._latest_price(symbol)

        order = {
            "symbol": symbol,
            "orderId": order_id,
            "clientOrderId": cid,
            "status": "FILLED",
            "side": side_u,
            "type": "MARKET",
            "positionSide": position_side or "BOTH",
            "reduceOnly": bool(reduce_only),
            "origQty": f"{float(quantity):.8f}",
            "executedQty": f"{float(quantity):.8f}",
            "avgPrice": f"{avg_price:.8f}",
            "transactTime": int(time.time() * 1000),
        }

        self._orders_by_id[order_id] = order
        self._orders_by_client_id[cid] = order
        return order

    def get_order(
        self,
        symbol: str,
        order_id: int | None = None,
        client_order_id: str | None = None,
    ) -> dict[str, Any]:
        if order_id is None and not client_order_id:
            raise ValueError("either order_id or client_order_id is required")

        order: dict[str, Any] | None = None
        if order_id is not None:
            order = self._orders_by_id.get(int(order_id))
        if order is None and client_order_id:
            order = self._orders_by_client_id.get(client_order_id)

        if order and order.get("symbol") == symbol:
            return order

        return {
            "symbol": symbol,
            "orderId": order_id,
            "clientOrderId": client_order_id,
            "status": "NOT_FOUND",
            "executedQty": "0",
            "avgPrice": "0",
        }

    @staticmethod
    def _interval_to_ms(interval: str) -> int:
        mapping = {
            "1m": 60_000,
            "3m": 180_000,
            "5m": 300_000,
            "15m": 900_000,
            "30m": 1_800_000,
            "1h": 3_600_000,
            "2h": 7_200_000,
            "4h": 14_400_000,
            "1d": 86_400_000,
        }
        return mapping.get(interval, 900_000)

    def _latest_price(self, symbol: str) -> float:
        base = self._base_prices.get(symbol.upper(), 100.0)
        return base + 0.5

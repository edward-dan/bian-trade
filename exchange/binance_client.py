from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from binance.client import Client
from binance.exceptions import BinanceAPIException, BinanceRequestException

from utils.config_loader import (
    get_bool_env,
    get_env,
    is_placeholder_value,
    load_project_env,
)


class BinanceClientError(Exception):
    """Custom exception for Binance client wrapper."""

    def __init__(self, action: str, message: str, symbol: str | None = None) -> None:
        self.action = action
        self.symbol = symbol
        self.message = message
        detail = f"action={action}"
        if symbol:
            detail += f", symbol={symbol}"
        detail += f", error={message}"
        super().__init__(detail)


class BinanceClient:
    """Binance API client wrapper (futures-first, spot-compatible)."""

    PRODUCT_SPOT = "spot"
    PRODUCT_USDM_FUTURES = "usdm_futures"

    POSITION_MODE_ONE_WAY = "one_way"
    POSITION_MODE_HEDGE = "hedge"

    MARGIN_TYPE_ISOLATED = "ISOLATED"
    MARGIN_TYPE_CROSSED = "CROSSED"
    FUTURES_TESTNET_REST_BASE_URL = "https://demo-fapi.binance.com"
    FUTURES_LIVE_REST_BASE_URL = "https://fapi.binance.com"

    def __init__(
        self,
        env_path: str | Path | None = None,
        api_key: str | None = None,
        api_secret: str | None = None,
        public_only: bool = False,
        client_role: str | None = None,
    ) -> None:
        load_project_env(env_path=env_path)

        self.logger = logging.getLogger(self.__class__.__name__)
        if not self.logger.handlers:
            logging.basicConfig(
                level=logging.INFO,
                format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
            )

        self.testnet = get_bool_env("BINANCE_TESTNET", False)
        self.env_mode = "testnet" if self.testnet else "live"
        self.public_only = bool(public_only)
        self.client_role = (client_role or "general").strip().lower()
        self.order_mode = str(get_env("ORDER_MODE", "signal_only")).strip().lower()

        if self.public_only:
            self.api_key = ""
            self.api_secret = ""
            self.api_key_source = "none"
            self.api_secret_source = "none"
        else:
            resolved_key, resolved_secret, key_source, secret_source = self._resolve_env_credentials()
            self.api_key = (api_key or "").strip() or resolved_key
            self.api_secret = (api_secret or "").strip() or resolved_secret
            self.api_key_source = "constructor" if (api_key or "").strip() else key_source
            self.api_secret_source = "constructor" if (api_secret or "").strip() else secret_source

        self.product_type = str(get_env("BINANCE_PRODUCT_TYPE", self.PRODUCT_USDM_FUTURES)).strip().lower()
        self.http_timeout = float(get_env("BINANCE_HTTP_TIMEOUT", "10"))
        self.enable_live_trading = get_bool_env("ENABLE_LIVE_TRADING", False)
        self.default_order_type = str(get_env("DEFAULT_ORDER_TYPE", "MARKET")).strip().upper()

        self.futures_position_mode = str(
            get_env("BINANCE_FUTURES_POSITION_MODE", self.POSITION_MODE_ONE_WAY)
        ).strip().lower()
        self.futures_margin_type = str(
            get_env("BINANCE_FUTURES_MARGIN_TYPE", self.MARGIN_TYPE_ISOLATED)
        ).strip().upper()
        self.futures_leverage = str(get_env("BINANCE_FUTURES_LEVERAGE", "3")).strip()

        self._validate_env()

        # python-binance Client.__init__ performs a spot ping immediately.
        # For USD-M futures testnet, we avoid spot testnet bootstrap and then
        # explicitly route futures endpoints via _configure_client_base_urls().
        client_testnet = self.testnet and not self._is_futures()

        self.client = self._create_client_without_init_ping(testnet=client_testnet)
        self.futures_rest_base_url = self._configure_client_base_urls()

        if self.public_only:
            self.logger.info(
                "Binance market data client initialized | mode=%s | auth=false | key_source=none | public_only=true | product_type=%s | testnet=%s | rest_base_url=%s",
                self.order_mode,
                self.product_type,
                self.testnet,
                self.futures_rest_base_url or "",
            )
        else:
            self.logger.info(
                (
                    "BinanceClient initialized | mode=%s product_type=%s testnet=%s "
                    "live_trading=%s api_key=%s key_source=%s rest_base_url=%s"
                ),
                self.env_mode,
                self.product_type,
                self.testnet,
                self.enable_live_trading,
                self._mask_credential(self.api_key),
                self.api_key_source,
                self.futures_rest_base_url or "",
            )

    def _create_client_without_init_ping(self, testnet: bool) -> Client:
        """
        Create python-binance Client while bypassing constructor auto-ping.
        Some versions perform immediate network ping in __init__, which can
        fail before we switch futures base URLs.
        """
        original_ping = Client.ping
        try:
            Client.ping = lambda _self: {}  # type: ignore[assignment]
            return Client(
                api_key=self.api_key,
                api_secret=self.api_secret,
                testnet=testnet,
                requests_params={"timeout": self.http_timeout},
            )
        finally:
            Client.ping = original_ping

    @staticmethod
    def _to_bool(value: str | bool | None) -> bool:
        if isinstance(value, bool):
            return value
        if value is None:
            return False
        return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}

    @staticmethod
    def _to_float(value: Any, default: float = 0.0) -> float:
        try:
            return float(value)
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _to_int(value: Any, default: int = 0) -> int:
        try:
            return int(value)
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _mask_credential(value: str) -> str:
        if not value:
            return ""
        if len(value) <= 8:
            return "*" * len(value)
        return f"{value[:4]}***{value[-4:]}"

    def _resolve_env_credentials(self) -> tuple[str, str, str, str]:
        """
        Resolve API credentials by current BINANCE_TESTNET mode.

        Priority:
        - testnet mode: BINANCE_TESTNET_API_KEY/SECRET, then BINANCE_API_KEY/SECRET fallback
        - live mode:    BINANCE_LIVE_API_KEY/SECRET, then BINANCE_API_KEY/SECRET fallback
        """
        legacy_key = str(get_env("BINANCE_API_KEY", "")).strip()
        legacy_secret = str(get_env("BINANCE_API_SECRET", "")).strip()

        if self.testnet:
            key = str(get_env("BINANCE_TESTNET_API_KEY", "")).strip()
            secret = str(get_env("BINANCE_TESTNET_API_SECRET", "")).strip()
            key_source = "BINANCE_TESTNET_API_KEY"
            secret_source = "BINANCE_TESTNET_API_SECRET"

            if is_placeholder_value(key) and not is_placeholder_value(legacy_key):
                key = legacy_key
                key_source = "BINANCE_API_KEY(fallback)"
            if is_placeholder_value(secret) and not is_placeholder_value(legacy_secret):
                secret = legacy_secret
                secret_source = "BINANCE_API_SECRET(fallback)"
            return key, secret, key_source, secret_source

        key = str(get_env("BINANCE_LIVE_API_KEY", "")).strip()
        secret = str(get_env("BINANCE_LIVE_API_SECRET", "")).strip()
        key_source = "BINANCE_LIVE_API_KEY"
        secret_source = "BINANCE_LIVE_API_SECRET"

        if is_placeholder_value(key) and not is_placeholder_value(legacy_key):
            key = legacy_key
            key_source = "BINANCE_API_KEY(fallback)"
        if is_placeholder_value(secret) and not is_placeholder_value(legacy_secret):
            secret = legacy_secret
            secret_source = "BINANCE_API_SECRET(fallback)"
        return key, secret, key_source, secret_source

    def _validate_env(self) -> None:
        if not self.public_only and is_placeholder_value(self.api_key):
            if self.testnet:
                raise BinanceClientError(
                    "validate_env",
                    "Missing testnet API key. Expected BINANCE_TESTNET_API_KEY (fallback BINANCE_API_KEY).",
                )
            raise BinanceClientError(
                "validate_env",
                "Missing live API key. Expected BINANCE_LIVE_API_KEY (fallback BINANCE_API_KEY).",
            )
        if not self.public_only and is_placeholder_value(self.api_secret):
            if self.testnet:
                raise BinanceClientError(
                    "validate_env",
                    "Missing testnet API secret. Expected BINANCE_TESTNET_API_SECRET (fallback BINANCE_API_SECRET).",
                )
            raise BinanceClientError(
                "validate_env",
                "Missing live API secret. Expected BINANCE_LIVE_API_SECRET (fallback BINANCE_API_SECRET).",
            )

        if self.product_type not in {self.PRODUCT_SPOT, self.PRODUCT_USDM_FUTURES}:
            raise BinanceClientError(
                "validate_env",
                "BINANCE_PRODUCT_TYPE must be 'spot' or 'usdm_futures'",
            )

        if self.futures_position_mode not in {self.POSITION_MODE_ONE_WAY, self.POSITION_MODE_HEDGE}:
            raise BinanceClientError(
                "validate_env",
                "BINANCE_FUTURES_POSITION_MODE must be 'one_way' or 'hedge'",
            )

        if self.futures_margin_type not in {self.MARGIN_TYPE_ISOLATED, self.MARGIN_TYPE_CROSSED}:
            raise BinanceClientError(
                "validate_env",
                "BINANCE_FUTURES_MARGIN_TYPE must be 'ISOLATED' or 'CROSSED'",
            )

        lev = self._to_int(self.futures_leverage, default=-1)
        if lev <= 0 or lev > 125:
            raise BinanceClientError(
                "validate_env",
                "BINANCE_FUTURES_LEVERAGE must be integer in range [1, 125]",
            )

    def _is_futures(self) -> bool:
        return self.product_type == self.PRODUCT_USDM_FUTURES

    def _resolve_futures_rest_base_url(self) -> str:
        if self.testnet:
            return self.FUTURES_TESTNET_REST_BASE_URL
        return self.FUTURES_LIVE_REST_BASE_URL

    def _configure_client_base_urls(self) -> str | None:
        """
        Configure explicit REST base URLs for futures mode.
        This avoids routing USD-M futures through spot testnet endpoints.
        """
        if not self._is_futures():
            return None

        rest_base = self._resolve_futures_rest_base_url().rstrip("/")
        futures_url = f"{rest_base}/fapi"
        self.client.FUTURES_URL = futures_url
        self.client.FUTURES_DATA_URL = futures_url
        return rest_base

    def _ensure_futures_mode(self, action: str) -> None:
        if not self._is_futures():
            raise BinanceClientError(action, "Current product_type is not usdm_futures")

    def _ensure_auth_enabled(self, action: str) -> None:
        if self.public_only:
            raise BinanceClientError(action, "This client is public-only and cannot access private endpoints")

    def _raise_api_error(self, action: str, exc: Exception, symbol: str | None = None) -> None:
        if self.public_only:
            self.logger.warning("Binance API error | action=%s symbol=%s err=%s", action, symbol, exc)
        else:
            self.logger.exception("Binance API error | action=%s symbol=%s err=%s", action, symbol, exc)
        raise BinanceClientError(action, str(exc), symbol=symbol) from exc

    def _normalize_balance_item(self, item: dict[str, Any], market_type: str) -> dict[str, Any]:
        if market_type == self.PRODUCT_USDM_FUTURES:
            wallet_balance = self._to_float(item.get("balance"))
            available_balance = self._to_float(item.get("availableBalance"))
            cross_wallet_balance = self._to_float(item.get("crossWalletBalance"))
            max_withdraw_amount = self._to_float(item.get("maxWithdrawAmount"))
            return {
                "market_type": market_type,
                "asset": item.get("asset"),
                "wallet_balance": wallet_balance,
                "available_balance": available_balance,
                "cross_wallet_balance": cross_wallet_balance,
                "max_withdraw_amount": max_withdraw_amount,
                "update_time": item.get("updateTime"),
                "raw": item,
            }

        free = self._to_float(item.get("free"))
        locked = self._to_float(item.get("locked"))
        return {
            "market_type": market_type,
            "asset": item.get("asset"),
            "free": free,
            "locked": locked,
            "total": free + locked,
            "raw": item,
        }

    def _normalize_position_item(self, item: dict[str, Any]) -> dict[str, Any]:
        return {
            "market_type": self.PRODUCT_USDM_FUTURES,
            "symbol": item.get("symbol"),
            "position_side": item.get("positionSide"),
            "position_amt": self._to_float(item.get("positionAmt")),
            "entry_price": self._to_float(item.get("entryPrice")),
            "break_even_price": self._to_float(item.get("breakEvenPrice")),
            "mark_price": self._to_float(item.get("markPrice")),
            "unrealized_pnl": self._to_float(item.get("unRealizedProfit")),
            "liquidation_price": self._to_float(item.get("liquidationPrice")),
            "leverage": self._to_int(item.get("leverage")),
            "margin_type": item.get("marginType"),
            "margin_asset": item.get("marginAsset"),
            "update_time": item.get("updateTime"),
            "raw": item,
        }

    def _normalize_order_response(
        self,
        raw: dict[str, Any] | None,
        *,
        symbol: str,
        side: str,
        order_type: str = "MARKET",
        success: bool = True,
    ) -> dict[str, Any]:
        raw = raw or {}
        return {
            "success": success,
            "market_type": self.product_type,
            "symbol": symbol,
            "side": side,
            "order_type": order_type,
            "order_id": raw.get("orderId"),
            "client_order_id": raw.get("clientOrderId"),
            "status": raw.get("status", "UNKNOWN"),
            "raw": raw,
        }

    def ping(self) -> dict[str, Any]:
        """Ping Binance server."""
        action = "ping"
        try:
            if self._is_futures():
                self.client.futures_ping()
            else:
                self.client.ping()
            return {"success": True, "market_type": self.product_type, "message": "pong"}
        except (BinanceAPIException, BinanceRequestException, Exception) as exc:
            # network precheck should be concise; avoid traceback spam at startup
            raise BinanceClientError(action, str(exc)) from exc

    def get_server_time(self) -> dict[str, Any]:
        """Get Binance server time."""
        action = "get_server_time"
        try:
            if self._is_futures():
                data = self.client.futures_time()
            else:
                data = self.client.get_server_time()
            return {
                "success": True,
                "market_type": self.product_type,
                "server_time": data.get("serverTime"),
                "raw": data,
            }
        except (BinanceAPIException, BinanceRequestException, Exception) as exc:
            self._raise_api_error(action, exc)

    def get_exchange_info(self) -> dict[str, Any]:
        """Get exchange info for current product type."""
        action = "get_exchange_info"
        try:
            if self._is_futures():
                data = self.client.futures_exchange_info()
            else:
                data = self.client.get_exchange_info()
            return {"success": True, "market_type": self.product_type, "raw": data}
        except (BinanceAPIException, BinanceRequestException, Exception) as exc:
            self._raise_api_error(action, exc)

    def get_klines(self, symbol: str, interval: str = "15m", limit: int = 200) -> list[list[Any]]:
        """Get raw kline/candlestick data."""
        action = "get_klines"
        if not symbol:
            raise BinanceClientError(action, "symbol is required")
        if limit <= 0 or limit > 1500:
            raise BinanceClientError(action, "limit must be in range [1, 1500]", symbol=symbol)

        try:
            if self._is_futures():
                data = self.client.futures_klines(symbol=symbol, interval=interval, limit=limit)
            else:
                data = self.client.get_klines(symbol=symbol, interval=interval, limit=limit)
            return data
        except (BinanceAPIException, BinanceRequestException, Exception) as exc:
            self._raise_api_error(action, exc, symbol=symbol)

    def get_account_balances(self) -> list[dict[str, Any]]:
        """Get account balances with unified structure."""
        action = "get_account_balances"
        self._ensure_auth_enabled(action)
        try:
            if self._is_futures():
                balances = self.client.futures_account_balance()
                normalized = [
                    self._normalize_balance_item(item, self.PRODUCT_USDM_FUTURES)
                    for item in balances
                    if self._to_float(item.get("balance")) != 0.0
                    or self._to_float(item.get("availableBalance")) != 0.0
                ]
                return normalized

            account = self.client.get_account()
            balances = account.get("balances", [])
            normalized = [
                self._normalize_balance_item(item, self.PRODUCT_SPOT)
                for item in balances
                if self._to_float(item.get("free")) != 0.0 or self._to_float(item.get("locked")) != 0.0
            ]
            return normalized
        except (BinanceAPIException, BinanceRequestException, Exception) as exc:
            self._raise_api_error(action, exc)

    def get_futures_positions(self, symbol: str | None = None) -> list[dict[str, Any]]:
        """Get futures positions. Only available in futures mode."""
        action = "get_futures_positions"
        self._ensure_futures_mode(action)
        self._ensure_auth_enabled(action)

        try:
            if symbol:
                positions = self.client.futures_position_information(symbol=symbol)
            else:
                positions = self.client.futures_position_information()

            normalized = [self._normalize_position_item(item) for item in positions]
            if symbol:
                normalized = [p for p in normalized if p.get("symbol") == symbol]
            return normalized
        except (BinanceAPIException, BinanceRequestException, Exception) as exc:
            self._raise_api_error(action, exc, symbol=symbol)

    def get_order(
        self,
        symbol: str,
        order_id: int | None = None,
        client_order_id: str | None = None,
    ) -> dict[str, Any]:
        """Query order by order_id or client_order_id."""
        action = "get_order"
        self._ensure_auth_enabled(action)
        if not symbol:
            raise BinanceClientError(action, "symbol is required")
        if order_id is None and not client_order_id:
            raise BinanceClientError(action, "order_id or client_order_id is required", symbol=symbol)

        params: dict[str, Any] = {"symbol": symbol}
        if order_id is not None:
            params["orderId"] = int(order_id)
        if client_order_id:
            params["origClientOrderId"] = client_order_id

        try:
            if self._is_futures():
                data = self.client.futures_get_order(**params)
            else:
                data = self.client.get_order(**params)
            return {"success": True, "market_type": self.product_type, "raw": data}
        except (BinanceAPIException, BinanceRequestException, Exception) as exc:
            self._raise_api_error(action, exc, symbol=symbol)

    def set_futures_position_mode(self, position_mode: str | None = None) -> dict[str, Any]:
        """Set futures position mode: one_way or hedge."""
        action = "set_futures_position_mode"
        self._ensure_futures_mode(action)
        self._ensure_auth_enabled(action)

        mode = (position_mode or self.futures_position_mode).strip().lower()
        if mode not in {self.POSITION_MODE_ONE_WAY, self.POSITION_MODE_HEDGE}:
            raise BinanceClientError(action, "position_mode must be one_way or hedge")

        target_dual_side = mode == self.POSITION_MODE_HEDGE

        try:
            current = self.client.futures_get_position_mode()
            current_dual_side = bool(current.get("dualSidePosition", False))
            if current_dual_side == target_dual_side:
                return {
                    "success": True,
                    "changed": False,
                    "position_mode": mode,
                    "raw": current,
                }

            resp = self.client.futures_change_position_mode(dualSidePosition=target_dual_side)
            return {
                "success": True,
                "changed": True,
                "position_mode": mode,
                "raw": resp,
            }
        except BinanceAPIException as exc:
            self._raise_api_error(action, exc)
        except (BinanceRequestException, Exception) as exc:
            self._raise_api_error(action, exc)

    def set_futures_margin_type(self, symbol: str, margin_type: str | None = None) -> dict[str, Any]:
        """Set futures margin type: ISOLATED or CROSSED."""
        action = "set_futures_margin_type"
        self._ensure_futures_mode(action)
        self._ensure_auth_enabled(action)
        if not symbol:
            raise BinanceClientError(action, "symbol is required")

        target_margin_type = (margin_type or self.futures_margin_type).strip().upper()
        if target_margin_type not in {self.MARGIN_TYPE_ISOLATED, self.MARGIN_TYPE_CROSSED}:
            raise BinanceClientError(action, "margin_type must be ISOLATED or CROSSED", symbol=symbol)

        try:
            resp = self.client.futures_change_margin_type(symbol=symbol, marginType=target_margin_type)
            return {
                "success": True,
                "changed": True,
                "symbol": symbol,
                "margin_type": target_margin_type,
                "raw": resp,
            }
        except BinanceAPIException as exc:
            msg = str(exc)
            if "No need to change margin type" in msg or "already" in msg.lower():
                return {
                    "success": True,
                    "changed": False,
                    "symbol": symbol,
                    "margin_type": target_margin_type,
                    "raw": {"message": msg},
                }
            self._raise_api_error(action, exc, symbol=symbol)
        except (BinanceRequestException, Exception) as exc:
            self._raise_api_error(action, exc, symbol=symbol)

    def set_futures_leverage(self, symbol: str, leverage: int | None = None) -> dict[str, Any]:
        """Set futures leverage."""
        action = "set_futures_leverage"
        self._ensure_futures_mode(action)
        self._ensure_auth_enabled(action)
        if not symbol:
            raise BinanceClientError(action, "symbol is required")

        lev = leverage if leverage is not None else self._to_int(self.futures_leverage, default=-1)
        if not isinstance(lev, int):
            raise BinanceClientError(action, "leverage must be int", symbol=symbol)
        if lev < 1 or lev > 125:
            raise BinanceClientError(action, "leverage must be in range [1, 125]", symbol=symbol)

        try:
            resp = self.client.futures_change_leverage(symbol=symbol, leverage=lev)
            return {
                "success": True,
                "symbol": symbol,
                "leverage": lev,
                "raw": resp,
            }
        except (BinanceAPIException, BinanceRequestException, Exception) as exc:
            self._raise_api_error(action, exc, symbol=symbol)

    def prepare_futures_symbol(
        self,
        symbol: str,
        margin_type: str | None = None,
        leverage: int | None = None,
    ) -> dict[str, Any]:
        """Prepare futures symbol with margin type and leverage."""
        action = "prepare_futures_symbol"
        self._ensure_futures_mode(action)
        if not symbol:
            raise BinanceClientError(action, "symbol is required")

        result: dict[str, Any] = {
            "success": True,
            "symbol": symbol,
            "market_type": self.PRODUCT_USDM_FUTURES,
            "steps": {},
            "errors": [],
        }

        try:
            mt_result = self.set_futures_margin_type(symbol=symbol, margin_type=margin_type)
            result["steps"]["margin_type"] = mt_result
        except Exception as exc:
            result["success"] = False
            result["errors"].append(f"margin_type: {exc}")

        try:
            lev_result = self.set_futures_leverage(symbol=symbol, leverage=leverage)
            result["steps"]["leverage"] = lev_result
        except Exception as exc:
            result["success"] = False
            result["errors"].append(f"leverage: {exc}")

        return result

    def create_market_order(
        self,
        symbol: str,
        side: str,
        quantity: float,
        position_side: str | None = None,
        reduce_only: bool = False,
        client_order_id: str | None = None,
    ) -> dict[str, Any]:
        """Create market order (futures-first, spot-compatible)."""
        action = "create_market_order"
        self._ensure_auth_enabled(action)
        if not symbol:
            raise BinanceClientError(action, "symbol is required")
        if side is None or side.strip().upper() not in {"BUY", "SELL"}:
            raise BinanceClientError(action, "side must be BUY or SELL", symbol=symbol)
        if quantity is None or float(quantity) <= 0:
            raise BinanceClientError(action, "quantity must be > 0", symbol=symbol)

        side_upper = side.strip().upper()
        qty = float(quantity)

        try:
            if self._is_futures():
                pos_mode = self.futures_position_mode
                pos_side = "BOTH"

                if pos_mode == self.POSITION_MODE_HEDGE:
                    if not position_side:
                        raise BinanceClientError(
                            action,
                            "position_side is required in hedge mode (LONG/SHORT)",
                            symbol=symbol,
                        )
                    pos_side = position_side.strip().upper()
                    if pos_side not in {"LONG", "SHORT"}:
                        raise BinanceClientError(
                            action,
                            "position_side must be LONG or SHORT in hedge mode",
                            symbol=symbol,
                        )
                    if reduce_only:
                        raise BinanceClientError(
                            action,
                            "reduce_only is not supported in hedge mode for this version",
                            symbol=symbol,
                        )
                else:
                    pos_side = "BOTH"

                params: dict[str, Any] = {
                    "symbol": symbol,
                    "side": side_upper,
                    "type": "MARKET",
                    "quantity": qty,
                    "positionSide": pos_side,
                    "newOrderRespType": "RESULT",
                }
                if reduce_only:
                    params["reduceOnly"] = True
                if client_order_id:
                    params["newClientOrderId"] = client_order_id

                raw = self.client.futures_create_order(**params)
                self.logger.info(
                    "futures market order created | symbol=%s side=%s quantity=%s order_id=%s",
                    symbol,
                    side_upper,
                    qty,
                    raw.get("orderId"),
                )
                return self._normalize_order_response(
                    raw,
                    symbol=symbol,
                    side=side_upper,
                    order_type="MARKET",
                    success=True,
                )

            params_spot: dict[str, Any] = {
                "symbol": symbol,
                "side": side_upper,
                "type": "MARKET",
                "quantity": qty,
            }
            if client_order_id:
                params_spot["newClientOrderId"] = client_order_id

            raw_spot = self.client.create_order(**params_spot)
            self.logger.info(
                "spot market order created | symbol=%s side=%s quantity=%s order_id=%s",
                symbol,
                side_upper,
                qty,
                raw_spot.get("orderId"),
            )
            return self._normalize_order_response(
                raw_spot,
                symbol=symbol,
                side=side_upper,
                order_type="MARKET",
                success=True,
            )

        except (BinanceAPIException, BinanceRequestException, BinanceClientError, Exception) as exc:
            self._raise_api_error(action, exc, symbol=symbol)

    def create_test_market_order(
        self,
        symbol: str,
        side: str,
        quantity: float,
        position_side: str | None = None,
        reduce_only: bool = False,
    ) -> dict[str, Any]:
        """Create test market order for smoke testing."""
        action = "create_test_market_order"
        self._ensure_auth_enabled(action)
        if not symbol:
            raise BinanceClientError(action, "symbol is required")
        if side is None or side.strip().upper() not in {"BUY", "SELL"}:
            raise BinanceClientError(action, "side must be BUY or SELL", symbol=symbol)
        if quantity is None or float(quantity) <= 0:
            raise BinanceClientError(action, "quantity must be > 0", symbol=symbol)

        side_upper = side.strip().upper()
        qty = float(quantity)

        try:
            if self._is_futures():
                pos_mode = self.futures_position_mode
                pos_side = "BOTH"

                if pos_mode == self.POSITION_MODE_HEDGE:
                    if not position_side:
                        raise BinanceClientError(
                            action,
                            "position_side is required in hedge mode (LONG/SHORT)",
                            symbol=symbol,
                        )
                    pos_side = position_side.strip().upper()
                    if pos_side not in {"LONG", "SHORT"}:
                        raise BinanceClientError(
                            action,
                            "position_side must be LONG or SHORT in hedge mode",
                            symbol=symbol,
                        )
                    if reduce_only:
                        raise BinanceClientError(
                            action,
                            "reduce_only is not supported in hedge mode for this version",
                            symbol=symbol,
                        )

                params: dict[str, Any] = {
                    "symbol": symbol,
                    "side": side_upper,
                    "type": "MARKET",
                    "quantity": qty,
                    "positionSide": pos_side,
                }
                if reduce_only:
                    params["reduceOnly"] = True

                if hasattr(self.client, "futures_create_test_order"):
                    raw = self.client.futures_create_test_order(**params)
                else:
                    # Compatibility for older python-binance versions without
                    # futures_create_test_order helper.
                    raw = self.client._request_futures_api(  # type: ignore[attr-defined]
                        "post",
                        "order/test",
                        True,
                        data=params,
                    )
                return self._normalize_order_response(
                    raw if isinstance(raw, dict) else {},
                    symbol=symbol,
                    side=side_upper,
                    order_type="MARKET",
                    success=True,
                )

            spot_params: dict[str, Any] = {
                "symbol": symbol,
                "side": side_upper,
                "type": "MARKET",
                "quantity": qty,
            }
            raw_spot = self.client.create_test_order(**spot_params)
            return self._normalize_order_response(
                raw_spot if isinstance(raw_spot, dict) else {},
                symbol=symbol,
                side=side_upper,
                order_type="MARKET",
                success=True,
            )

        except (BinanceAPIException, BinanceRequestException, BinanceClientError, Exception) as exc:
            self._raise_api_error(action, exc, symbol=symbol)

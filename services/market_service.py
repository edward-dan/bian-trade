from __future__ import annotations

import logging
from typing import Any

from db.database import Database
from exchange.binance_client import BinanceClient, BinanceClientError
from utils.config_loader import get_env, get_int_env, load_project_env


class MarketService:
    """Service layer for reading enabled symbols and fetching kline market data."""

    def __init__(
        self,
        db: Database | None = None,
        client: BinanceClient | None = None,
        default_interval: str | None = None,
        default_kline_limit: int | None = None,
        product_type: str | None = None,
    ) -> None:
        load_project_env()

        self.logger = logging.getLogger(self.__class__.__name__)
        if not self.logger.handlers:
            logging.basicConfig(
                level=logging.INFO,
                format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
            )

        self.db = db or Database()
        if client is not None:
            self.client = client
        else:
            try:
                self.client = BinanceClient(public_only=True, client_role="market_data")
            except TypeError:
                # Backward compatibility for test stubs that don't accept new kwargs.
                self.client = BinanceClient()

        self.default_interval = (default_interval or str(get_env("DEFAULT_INTERVAL", "15m"))).strip()
        self.default_kline_limit = (
            int(default_kline_limit)
            if default_kline_limit is not None
            else get_int_env("DEFAULT_KLINE_LIMIT", 200)
        )
        self.product_type = (
            (product_type or str(get_env("BINANCE_PRODUCT_TYPE", ""))).strip().lower()
            or getattr(self.client, "product_type", "usdm_futures")
        )

    def _resolve_interval(self, interval: str | None) -> str:
        return (interval or self.default_interval).strip()

    def _resolve_limit(self, limit: int | None) -> int:
        resolved = self.default_kline_limit if limit is None else int(limit)
        if resolved <= 0:
            raise ValueError("limit must be > 0")
        return resolved

    def get_enabled_symbols(self, market_type: str | None = None) -> list[dict[str, Any]]:
        """
        Read enabled symbols from symbol_config.
        If market_type is not provided, default to current BINANCE_PRODUCT_TYPE.
        """
        target_market_type = (market_type or self.product_type).strip().lower()

        sql = """
        SELECT
            symbol,
            market_type,
            contract_type,
            margin_asset,
            default_leverage,
            default_margin_type,
            default_position_mode,
            is_enabled
        FROM symbol_config
        WHERE is_enabled = 1
          AND lower(market_type) = ?
        ORDER BY symbol
        """

        try:
            rows = self.db.query_all(sql, (target_market_type,))
            self.logger.info(
                "Loaded enabled symbols: count=%d market_type=%s",
                len(rows),
                target_market_type,
            )
            return rows
        except Exception as exc:
            self.logger.exception(
                "Failed to read enabled symbols: market_type=%s error=%s",
                target_market_type,
                exc,
            )
            return []

    def get_enabled_symbol_names(self, market_type: str | None = None) -> list[str]:
        """Return enabled symbol names only."""
        symbols = self.get_enabled_symbols(market_type=market_type)
        return [item["symbol"] for item in symbols if item.get("symbol")]

    def fetch_klines_for_symbol(
        self,
        symbol: str,
        interval: str | None = None,
        limit: int | None = None,
    ) -> dict[str, Any]:
        """Fetch kline data for a single symbol."""
        resolved_interval = self._resolve_interval(interval)
        try:
            resolved_limit = self._resolve_limit(limit)
        except Exception as exc:
            return {
                "success": False,
                "symbol": symbol,
                "interval": resolved_interval,
                "limit": limit if limit is not None else self.default_kline_limit,
                "data": [],
                "error": str(exc),
            }

        self.logger.info(
            "Fetching klines: symbol=%s interval=%s limit=%d",
            symbol,
            resolved_interval,
            resolved_limit,
        )

        try:
            data = self.client.get_klines(
                symbol=symbol,
                interval=resolved_interval,
                limit=resolved_limit,
            )
            return {
                "success": True,
                "symbol": symbol,
                "interval": resolved_interval,
                "limit": resolved_limit,
                "data": data,
                "error": None,
            }
        except (BinanceClientError, Exception) as exc:
            self.logger.warning(
                "Fetch klines failed: symbol=%s interval=%s limit=%d error=%s",
                symbol,
                resolved_interval,
                resolved_limit,
                exc,
            )
            return {
                "success": False,
                "symbol": symbol,
                "interval": resolved_interval,
                "limit": resolved_limit,
                "data": [],
                "error": str(exc),
            }

    def fetch_klines_for_symbols(
        self,
        symbols: list[str],
        interval: str | None = None,
        limit: int | None = None,
    ) -> dict[str, dict[str, Any]]:
        """Fetch klines for multiple symbols. Failures are isolated per symbol."""
        result_map: dict[str, dict[str, Any]] = {}
        for symbol in symbols:
            result_map[symbol] = self.fetch_klines_for_symbol(
                symbol=symbol,
                interval=interval,
                limit=limit,
            )

        summary = self.summarize_fetch_result(result_map)
        self.logger.info("Batch kline fetch completed: %s", summary)
        return result_map

    def fetch_klines_for_all_enabled_symbols(
        self,
        interval: str | None = None,
        limit: int | None = None,
        market_type: str | None = None,
    ) -> dict[str, dict[str, Any]]:
        """Fetch klines for all enabled symbols of target market_type."""
        symbols = self.get_enabled_symbol_names(market_type=market_type)
        if not symbols:
            self.logger.info("No enabled symbols found for market_type=%s", market_type or self.product_type)
            return {}

        return self.fetch_klines_for_symbols(
            symbols=symbols,
            interval=interval,
            limit=limit,
        )

    def summarize_fetch_result(self, result_map: dict[str, dict[str, Any]]) -> dict[str, Any]:
        """Build summary stats for batch fetch result."""
        total = len(result_map)
        failed_symbols = [
            symbol
            for symbol, result in result_map.items()
            if not bool(result.get("success"))
        ]
        failed_count = len(failed_symbols)
        success_count = total - failed_count

        return {
            "total": total,
            "success_count": success_count,
            "failed_count": failed_count,
            "failed_symbols": failed_symbols,
        }


if __name__ == "__main__":
    service = MarketService()
    batch_result = service.fetch_klines_for_all_enabled_symbols()
    summary = service.summarize_fetch_result(batch_result)
    service.logger.info("MarketService self-test summary: %s", summary)

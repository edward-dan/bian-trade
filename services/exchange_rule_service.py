from __future__ import annotations

import logging
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_DOWN
from typing import Any

from exchange.binance_client import BinanceClient


class ExchangeRuleService:
    """Load and validate exchange trading rules (futures-first)."""

    def __init__(self, client: BinanceClient | None = None) -> None:
        self.client = client or BinanceClient()

        self.logger = logging.getLogger(self.__class__.__name__)
        if not self.logger.handlers:
            logging.basicConfig(
                level=logging.INFO,
                format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
            )

        self.exchange_info_cache: dict[str, Any] | None = None
        self.symbol_rule_cache: dict[str, dict[str, Any]] = {}

    @staticmethod
    def _to_decimal(value: Any) -> Decimal | None:
        if value is None:
            return None
        if isinstance(value, Decimal):
            return value
        text = str(value).strip()
        if text == "":
            return None
        try:
            return Decimal(text)
        except (InvalidOperation, ValueError, TypeError):
            return None

    @staticmethod
    def _decimal_to_str(value: Decimal | None) -> str | None:
        if value is None:
            return None
        normalized = value.normalize()
        text = format(normalized, "f")
        if "." in text:
            text = text.rstrip("0").rstrip(".")
        return text if text else "0"

    @staticmethod
    def _get_filter_map(symbol_info: dict[str, Any]) -> dict[str, dict[str, Any]]:
        filters = symbol_info.get("filters") or []
        out: dict[str, dict[str, Any]] = {}
        for f in filters:
            ftype = str(f.get("filterType", "")).strip().upper()
            if ftype:
                out[ftype] = f
        return out

    @staticmethod
    def round_down_to_step(value: Decimal, step_size: Decimal) -> Decimal:
        """Round down value to the nearest step size."""
        if step_size <= 0:
            return value
        steps = (value / step_size).to_integral_value(rounding=ROUND_DOWN)
        return steps * step_size

    @staticmethod
    def round_price_to_tick(price: Decimal, tick_size: Decimal) -> Decimal:
        """Round down price by tick size."""
        if tick_size <= 0:
            return price
        ticks = (price / tick_size).to_integral_value(rounding=ROUND_DOWN)
        return ticks * tick_size

    def refresh_exchange_info(self, force: bool = False) -> dict[str, Any]:
        """Fetch and cache exchange info for current market type."""
        if self.exchange_info_cache is not None and not force:
            return self.exchange_info_cache

        payload = self.client.get_exchange_info()
        raw = payload.get("raw") if isinstance(payload, dict) else None
        if not isinstance(raw, dict):
            if isinstance(payload, dict):
                raw = payload
            else:
                raw = {}

        symbols = raw.get("symbols") if isinstance(raw.get("symbols"), list) else []
        symbols_map: dict[str, dict[str, Any]] = {}
        for item in symbols:
            symbol = str(item.get("symbol", "")).strip().upper()
            if symbol:
                symbols_map[symbol] = item

        self.exchange_info_cache = {
            "market_type": self.client.product_type,
            "fetched_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "raw": raw,
            "symbols": symbols_map,
        }
        self.symbol_rule_cache.clear()

        self.logger.info(
            "Exchange info refreshed | market_type=%s symbols=%d",
            self.client.product_type,
            len(symbols_map),
        )
        return self.exchange_info_cache

    def get_symbol_info(self, symbol: str, force_refresh: bool = False) -> dict[str, Any]:
        """Get raw symbol info from cache."""
        target = symbol.strip().upper()
        cache = self.refresh_exchange_info(force=force_refresh)
        symbols_map = cache.get("symbols") or {}

        symbol_info = symbols_map.get(target)
        if not isinstance(symbol_info, dict):
            raise ValueError(f"Symbol not found in exchange info: {target}")
        return symbol_info

    def parse_symbol_rules(self, symbol: str, force_refresh: bool = False) -> dict[str, Any]:
        """Parse exchange filters into normalized symbol rule structure."""
        target = symbol.strip().upper()
        if target in self.symbol_rule_cache and not force_refresh:
            return self.symbol_rule_cache[target]

        info = self.get_symbol_info(target, force_refresh=force_refresh)
        filters = self._get_filter_map(info)

        price_filter = filters.get("PRICE_FILTER", {})
        lot_size = filters.get("LOT_SIZE", {})
        market_lot_size = filters.get("MARKET_LOT_SIZE", {})
        min_notional_filter = filters.get("MIN_NOTIONAL", {})

        rules: dict[str, Any] = {
            "symbol": target,
            "status": info.get("status"),
            "contract_type": info.get("contractType"),
            "base_asset": info.get("baseAsset"),
            "quote_asset": info.get("quoteAsset"),
            "margin_asset": info.get("marginAsset"),
            "price_tick_size": self._to_decimal(price_filter.get("tickSize")),
            "price_min": self._to_decimal(price_filter.get("minPrice")),
            "price_max": self._to_decimal(price_filter.get("maxPrice")),
            "lot_min_qty": self._to_decimal(lot_size.get("minQty")),
            "lot_max_qty": self._to_decimal(lot_size.get("maxQty")),
            "lot_step_size": self._to_decimal(lot_size.get("stepSize")),
            "market_min_qty": self._to_decimal(market_lot_size.get("minQty")),
            "market_max_qty": self._to_decimal(market_lot_size.get("maxQty")),
            "market_step_size": self._to_decimal(market_lot_size.get("stepSize")),
            "min_notional": self._to_decimal(min_notional_filter.get("notional")),
            "order_types": list(info.get("orderTypes") or []),
            "time_in_force": list(info.get("timeInForce") or []),
        }

        self.symbol_rule_cache[target] = rules
        self.logger.debug("Parsed symbol rules: symbol=%s", target)
        return rules

    def normalize_market_quantity(self, symbol: str, quantity: Any) -> dict[str, Any]:
        """Normalize market quantity by MARKET_LOT_SIZE first, fallback LOT_SIZE."""
        rules = self.parse_symbol_rules(symbol)
        input_qty = self._to_decimal(quantity)

        min_qty = rules.get("market_min_qty") or rules.get("lot_min_qty")
        max_qty = rules.get("market_max_qty") or rules.get("lot_max_qty")
        step_size = rules.get("market_step_size") or rules.get("lot_step_size")

        reasons: list[str] = []
        valid = True

        if input_qty is None:
            return {
                "symbol": symbol,
                "input_quantity": str(quantity),
                "normalized_quantity": None,
                "changed": False,
                "valid": False,
                "reason": "invalid_quantity",
            }

        normalized = input_qty
        if normalized <= 0:
            valid = False
            reasons.append("quantity_must_be_positive")

        if min_qty is not None and normalized < min_qty:
            normalized = min_qty
            reasons.append("quantity_below_min_adjusted_to_min")

        if max_qty is not None and normalized > max_qty:
            normalized = max_qty
            reasons.append("quantity_above_max_adjusted_to_max")

        if step_size is not None and step_size > 0:
            rounded = self.round_down_to_step(normalized, step_size)
            if rounded <= 0:
                valid = False
                reasons.append("quantity_rounded_to_zero_by_step")
            normalized = rounded

        if min_qty is not None and normalized < min_qty:
            valid = False
            reasons.append("normalized_quantity_below_min_qty")

        if max_qty is not None and normalized > max_qty:
            valid = False
            reasons.append("normalized_quantity_above_max_qty")

        changed = normalized != input_qty
        reason = "ok" if valid else " | ".join(reasons) if reasons else "invalid_quantity"

        if not valid:
            self.logger.warning(
                "normalize_market_quantity invalid | symbol=%s input=%s normalized=%s reason=%s",
                symbol,
                self._decimal_to_str(input_qty),
                self._decimal_to_str(normalized),
                reason,
            )

        return {
            "symbol": symbol,
            "input_quantity": self._decimal_to_str(input_qty),
            "normalized_quantity": self._decimal_to_str(normalized),
            "changed": changed,
            "valid": valid,
            "reason": reason,
        }

    def validate_min_notional(self, symbol: str, quantity: Any, price: Any) -> dict[str, Any]:
        """Validate MIN_NOTIONAL.notional using quantity * price."""
        rules = self.parse_symbol_rules(symbol)
        min_notional = rules.get("min_notional")

        qty = self._to_decimal(quantity)
        ref_price = self._to_decimal(price)

        if qty is None or ref_price is None or qty <= 0 or ref_price <= 0:
            return {
                "symbol": symbol,
                "valid": False,
                "quantity": str(quantity),
                "price": str(price),
                "notional": None,
                "min_notional": self._decimal_to_str(min_notional),
                "reason": "invalid_quantity_or_price",
            }

        notional = qty * ref_price
        if min_notional is None:
            return {
                "symbol": symbol,
                "valid": True,
                "quantity": self._decimal_to_str(qty),
                "price": self._decimal_to_str(ref_price),
                "notional": self._decimal_to_str(notional),
                "min_notional": None,
                "reason": "min_notional_not_configured",
            }

        is_valid = notional >= min_notional
        reason = "ok" if is_valid else "notional_below_min_notional"
        if not is_valid:
            self.logger.warning(
                "validate_min_notional failed | symbol=%s notional=%s min_notional=%s",
                symbol,
                self._decimal_to_str(notional),
                self._decimal_to_str(min_notional),
            )

        return {
            "symbol": symbol,
            "valid": is_valid,
            "quantity": self._decimal_to_str(qty),
            "price": self._decimal_to_str(ref_price),
            "notional": self._decimal_to_str(notional),
            "min_notional": self._decimal_to_str(min_notional),
            "reason": reason,
        }

    @staticmethod
    def round_up_to_step(value: Decimal, step_size: Decimal) -> Decimal:
        """Round up value to the nearest step size.

        Args:
            value: The quantity to round up.
            step_size: The step size from exchange rules.

        Returns:
            The smallest multiple of step_size that is >= value.
        """
        if step_size <= 0:
            return value
        from decimal import ROUND_CEILING
        steps = (value / step_size).to_integral_value(rounding=ROUND_CEILING)
        return steps * step_size

    def adjust_quantity_for_min_notional(
        self, symbol: str, quantity: Any, price: Any
    ) -> dict[str, Any]:
        """Adjust quantity upward to satisfy MIN_NOTIONAL when notional is below threshold.

        When quantity * price < min_notional, this method calculates the minimum
        quantity needed (min_notional / price), rounds it up to the nearest step_size,
        and validates the adjusted quantity against LOT_SIZE / MARKET_LOT_SIZE limits.

        Args:
            symbol: The trading pair symbol (e.g. 'SOLUSDT').
            quantity: The original order quantity.
            price: The reference price for notional calculation.

        Returns:
            A dict containing the adjusted quantity and validation details.
        """
        rules = self.parse_symbol_rules(symbol)
        min_notional = rules.get("min_notional")
        qty = self._to_decimal(quantity)
        ref_price = self._to_decimal(price)

        if qty is None or ref_price is None or qty <= 0 or ref_price <= 0:
            return {
                "symbol": symbol,
                "adjusted": False,
                "valid": False,
                "original_quantity": str(quantity),
                "adjusted_quantity": None,
                "reason": "invalid_quantity_or_price",
            }

        notional = qty * ref_price

        # If no min_notional rule or already satisfied, no adjustment needed
        if min_notional is None or notional >= min_notional:
            return {
                "symbol": symbol,
                "adjusted": False,
                "valid": True,
                "original_quantity": self._decimal_to_str(qty),
                "adjusted_quantity": self._decimal_to_str(qty),
                "notional": self._decimal_to_str(notional),
                "min_notional": self._decimal_to_str(min_notional),
                "reason": "no_adjustment_needed",
            }

        # Calculate minimum quantity to satisfy min_notional
        required_qty = min_notional / ref_price

        # Round up to step_size to ensure notional >= min_notional
        step_size = rules.get("market_step_size") or rules.get("lot_step_size")
        if step_size is not None and step_size > 0:
            required_qty = self.round_up_to_step(required_qty, step_size)

        # Validate against max_qty
        max_qty = rules.get("market_max_qty") or rules.get("lot_max_qty")
        if max_qty is not None and required_qty > max_qty:
            self.logger.warning(
                "adjust_quantity_for_min_notional exceeds max_qty | symbol=%s required=%s max=%s",
                symbol,
                self._decimal_to_str(required_qty),
                self._decimal_to_str(max_qty),
            )
            return {
                "symbol": symbol,
                "adjusted": False,
                "valid": False,
                "original_quantity": self._decimal_to_str(qty),
                "adjusted_quantity": self._decimal_to_str(required_qty),
                "notional": self._decimal_to_str(required_qty * ref_price),
                "min_notional": self._decimal_to_str(min_notional),
                "reason": "adjusted_quantity_exceeds_max_qty",
            }

        adjusted_notional = required_qty * ref_price
        self.logger.info(
            "adjust_quantity_for_min_notional | symbol=%s original_qty=%s adjusted_qty=%s "
            "original_notional=%s adjusted_notional=%s min_notional=%s",
            symbol,
            self._decimal_to_str(qty),
            self._decimal_to_str(required_qty),
            self._decimal_to_str(notional),
            self._decimal_to_str(adjusted_notional),
            self._decimal_to_str(min_notional),
        )

        return {
            "symbol": symbol,
            "adjusted": True,
            "valid": True,
            "original_quantity": self._decimal_to_str(qty),
            "adjusted_quantity": self._decimal_to_str(required_qty),
            "notional": self._decimal_to_str(adjusted_notional),
            "min_notional": self._decimal_to_str(min_notional),
            "reason": "quantity_adjusted_for_min_notional",
        }

    def _serialize_rules(self, rules: dict[str, Any]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for k, v in rules.items():
            if isinstance(v, Decimal):
                out[k] = self._decimal_to_str(v)
            else:
                out[k] = v
        return out

    def validate_market_order(self, symbol: str, quantity: Any, reference_price: Any) -> dict[str, Any]:
        """Validate market order by symbol status, order type, qty and min notional."""
        rules = self.parse_symbol_rules(symbol)
        reasons: list[str] = []

        status = str(rules.get("status") or "")
        if status != "TRADING":
            reasons.append(f"symbol_status_not_trading:{status}")

        order_types = [str(x).upper() for x in (rules.get("order_types") or [])]
        if "MARKET" not in order_types:
            reasons.append("market_order_type_not_supported")

        qty_result = self.normalize_market_quantity(symbol, quantity)
        normalized_qty_str = qty_result.get("normalized_quantity")
        normalized_qty = self._to_decimal(normalized_qty_str)

        if not qty_result.get("valid"):
            reasons.append(f"quantity_invalid:{qty_result.get('reason')}")

        notional_result = self.validate_min_notional(symbol, normalized_qty, reference_price)
        if not notional_result.get("valid"):
            reasons.append(f"notional_invalid:{notional_result.get('reason')}")

        ref_price = self._to_decimal(reference_price)
        notional = None
        if normalized_qty is not None and ref_price is not None:
            notional = normalized_qty * ref_price

        valid = len(reasons) == 0
        if not valid:
            self.logger.warning(
                "validate_market_order failed | symbol=%s qty=%s price=%s reasons=%s",
                symbol,
                normalized_qty_str,
                reference_price,
                reasons,
            )

        return {
            "symbol": symbol,
            "valid": valid,
            "normalized_quantity": normalized_qty_str,
            "reference_price": self._decimal_to_str(ref_price),
            "notional": self._decimal_to_str(notional),
            "reasons": reasons,
            "rules": self._serialize_rules(rules),
        }

    def prepare_market_order(self, symbol: str, quote_amount: Any, reference_price: Any) -> dict[str, Any]:
        """Build quantity from quote_amount/reference_price, auto-adjust for min_notional, and validate.

        When the calculated quantity results in a notional below the exchange's MIN_NOTIONAL,
        this method automatically adjusts the quantity upward to satisfy the minimum threshold
        before final validation.

        Args:
            symbol: The trading pair symbol (e.g. 'SOLUSDT').
            quote_amount: The quote currency amount to spend (e.g. 50 USDT).
            reference_price: The current market price for quantity calculation.

        Returns:
            A dict containing validation results, raw/normalized quantities, and notional.
        """
        quote = self._to_decimal(quote_amount)
        price = self._to_decimal(reference_price)

        if quote is None or quote <= 0:
            return {
                "symbol": symbol,
                "valid": False,
                "quote_amount": str(quote_amount),
                "reference_price": str(reference_price),
                "raw_quantity": None,
                "normalized_quantity": None,
                "reasons": ["invalid_quote_amount"],
                "rules": self._serialize_rules(self.parse_symbol_rules(symbol)),
            }

        if price is None or price <= 0:
            return {
                "symbol": symbol,
                "valid": False,
                "quote_amount": self._decimal_to_str(quote),
                "reference_price": str(reference_price),
                "raw_quantity": None,
                "normalized_quantity": None,
                "reasons": ["invalid_reference_price"],
                "rules": self._serialize_rules(self.parse_symbol_rules(symbol)),
            }

        raw_quantity = quote / price
        validation = self.validate_market_order(symbol, raw_quantity, price)

        # Auto-adjust quantity upward when notional is below MIN_NOTIONAL
        reasons = list(validation.get("reasons") or [])
        has_notional_issue = any("notional_below_min_notional" in r for r in reasons)

        if has_notional_issue:
            adjustment = self.adjust_quantity_for_min_notional(
                symbol=symbol,
                quantity=validation.get("normalized_quantity") or raw_quantity,
                price=price,
            )
            if adjustment.get("valid") and adjustment.get("adjusted"):
                adjusted_qty = self._to_decimal(adjustment.get("adjusted_quantity"))
                if adjusted_qty is not None and adjusted_qty > 0:
                    validation = self.validate_market_order(symbol, adjusted_qty, price)
                    reasons = list(validation.get("reasons") or [])
                    reasons.append("quantity_auto_adjusted_for_min_notional")

        return {
            "symbol": symbol,
            "valid": validation.get("valid", False),
            "quote_amount": self._decimal_to_str(quote),
            "reference_price": self._decimal_to_str(price),
            "raw_quantity": self._decimal_to_str(raw_quantity),
            "normalized_quantity": validation.get("normalized_quantity"),
            "notional": validation.get("notional"),
            "reasons": reasons,
            "rules": validation.get("rules", {}),
        }


if __name__ == "__main__":
    svc = ExchangeRuleService()
    try:
        print(svc.prepare_market_order("BTCUSDT", quote_amount="10", reference_price="70000"))
    except Exception as exc:
        print({"success": False, "error": str(exc)})

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from db.database import Database
from exchange.binance_client import BinanceClient, BinanceClientError
from utils.config_loader import get_env, get_int_env, load_project_env


class PositionService:
    """Manage local position ledger and optional exchange reconciliation."""

    def __init__(
        self,
        db: Database | None = None,
        client: BinanceClient | None = None,
    ) -> None:
        load_project_env()

        self.db = db or Database()
        order_mode = str(get_env("ORDER_MODE", "signal_only")).strip().lower()
        if client is not None:
            self.client = client
        else:
            try:
                self.client = BinanceClient(
                    public_only=order_mode != "live",
                    client_role="position_sync" if order_mode == "live" else "position_local",
                )
            except TypeError:
                # Backward compatibility for test stubs that don't accept new kwargs.
                self.client = BinanceClient()

        self.logger = logging.getLogger(self.__class__.__name__)
        if not self.logger.handlers:
            logging.basicConfig(
                level=logging.INFO,
                format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
            )

        self.product_type = str(get_env("BINANCE_PRODUCT_TYPE", "usdm_futures")).strip().lower()
        self.default_margin_type = str(get_env("BINANCE_FUTURES_MARGIN_TYPE", "ISOLATED")).strip().upper()
        self.default_leverage = get_int_env("BINANCE_FUTURES_LEVERAGE", 3)
        self.default_margin_asset = str(get_env("BINANCE_FUTURES_SETTLE_ASSET", "USDT")).strip().upper()
        self.position_mode = str(get_env("BINANCE_FUTURES_POSITION_MODE", "one_way")).strip().lower()

    @staticmethod
    def _now_str() -> str:
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    @staticmethod
    def _to_float(value: Any, default: float = 0.0) -> float:
        try:
            if value is None:
                return default
            return float(value)
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _safe_upper(value: Any, default: str = "") -> str:
        if value is None:
            return default
        return str(value).strip().upper()

    def _normalize_position_side(self, position_side: str | None) -> str:
        """
        Normalize position side:
        - one_way: NET
        - hedge: LONG/SHORT (fallback LONG)
        """
        if self.position_mode == "one_way":
            return "NET"

        side = self._safe_upper(position_side, "LONG")
        if side not in {"LONG", "SHORT"}:
            side = "LONG"
        return side

    def _one_way_side_candidates(self, position_side: str | None = None) -> list[str]:
        requested = self._safe_upper(position_side)
        if requested in {"NET", "BOTH"}:
            return [requested, "BOTH" if requested == "NET" else "NET"]
        return ["NET", "BOTH"]

    def get_position_row(self, symbol: str, position_side: str | None = None) -> dict[str, Any] | None:
        """Get latest position row by (symbol, position_side) regardless of status."""
        symbol_u = str(symbol).strip().upper()

        if self.position_mode == "one_way":
            candidates = self._one_way_side_candidates(position_side)
            placeholders = ", ".join(["?"] * len(candidates))
            sql = f"""
            SELECT *
            FROM position
            WHERE symbol = ? AND position_side IN ({placeholders})
            ORDER BY updated_at DESC, id DESC
            LIMIT 1
            """
            params: tuple[Any, ...] = (symbol_u, *candidates)
            return self.db.query_one(sql, params)

        normalized_side = self._normalize_position_side(position_side)
        sql = """
        SELECT *
        FROM position
        WHERE symbol = ? AND position_side = ?
        ORDER BY updated_at DESC, id DESC
        LIMIT 1
        """
        return self.db.query_one(sql, (symbol_u, normalized_side))

    def get_open_position(self, symbol: str, position_side: str | None = None) -> dict[str, Any] | None:
        """Get one OPEN position by symbol (and position_side when provided/needed)."""
        symbol_u = str(symbol).strip().upper()

        if self.position_mode == "one_way":
            candidates = self._one_way_side_candidates(position_side)
            placeholders = ", ".join(["?"] * len(candidates))
            sql = f"""
            SELECT *
            FROM position
            WHERE symbol = ?
              AND position_side IN ({placeholders})
              AND status = 'OPEN'
            ORDER BY updated_at DESC, id DESC
            LIMIT 1
            """
            params: tuple[Any, ...] = (symbol_u, *candidates)
            row = self.db.query_one(sql, params)
            self.logger.debug("get_open_position symbol=%s one_way found=%s", symbol_u, bool(row))
            return row

        normalized_side = self._normalize_position_side(position_side)
        if self.position_mode == "hedge" or position_side is not None:
            sql = """
            SELECT *
            FROM position
            WHERE symbol = ? AND position_side = ? AND status = 'OPEN'
            ORDER BY updated_at DESC, id DESC
            LIMIT 1
            """
            row = self.db.query_one(sql, (symbol_u, normalized_side))
        else:
            sql = """
            SELECT *
            FROM position
            WHERE symbol = ? AND status = 'OPEN'
            ORDER BY updated_at DESC, id DESC
            LIMIT 1
            """
            row = self.db.query_one(sql, (symbol_u,))

        self.logger.debug(
            "get_open_position symbol=%s position_side=%s found=%s",
            symbol_u,
            normalized_side,
            bool(row),
        )
        return row

    def get_open_positions(self) -> list[dict[str, Any]]:
        """Get all OPEN local positions."""
        sql = """
        SELECT *
        FROM position
        WHERE status = 'OPEN'
        ORDER BY symbol, position_side
        """
        rows = self.db.query_all(sql)
        self.logger.debug("get_open_positions count=%d", len(rows))
        return rows

    def build_positions_map(self) -> dict[str, dict[str, Any]]:
        """
        Build unified positions map consumable by OrderService._extract_position_state().

        Format:
        {
          "BTCUSDT": {
            "long_qty": ...,
            "short_qty": ...,
            "net_qty": ...,
            "long_position": {...} | None,
            "short_position": {...} | None
          }
        }
        """
        rows = self.get_open_positions()
        result: dict[str, dict[str, Any]] = {}

        for row in rows:
            symbol = str(row.get("symbol") or "").upper()
            qty = self._to_float(row.get("quantity"), 0.0)
            side = self._safe_upper(row.get("position_side"), "BOTH")

            bucket = result.setdefault(
                symbol,
                {
                    "long_qty": 0.0,
                    "short_qty": 0.0,
                    "net_qty": 0.0,
                    "long_position": None,
                    "short_position": None,
                },
            )

            if self.position_mode == "hedge":
                if side == "LONG":
                    bucket["long_qty"] = abs(qty)
                    bucket["long_position"] = row
                elif side == "SHORT":
                    bucket["short_qty"] = abs(qty)
                    bucket["short_position"] = row
            else:
                # one-way: quantity can be positive(long) or negative(short)
                if qty > 0:
                    bucket["long_qty"] = abs(qty)
                    bucket["long_position"] = row
                elif qty < 0:
                    bucket["short_qty"] = abs(qty)
                    bucket["short_position"] = row

            bucket["net_qty"] = bucket["long_qty"] - bucket["short_qty"]

        return result

    def close_position(self, position_id: int) -> int:
        """Mark local position CLOSED."""
        sql = """
        UPDATE position
        SET status = 'CLOSED',
            quantity = 0,
            avg_price = 0,
            entry_price = 0,
            updated_at = ?
        WHERE id = ?
        """
        affected = self.db.execute(sql, (self._now_str(), position_id))
        if affected > 0:
            self.logger.info("Position closed id=%s", position_id)
        return affected

    def _insert_position(
        self,
        symbol: str,
        position_side: str,
        quantity: float,
        avg_price: float,
        leverage: int,
        margin_type: str,
        margin_asset: str,
        market_type: str,
        break_even_price: float | None = None,
        liquidation_price: float | None = None,
    ) -> dict[str, Any]:
        qty = self._to_float(quantity, 0.0)
        avg = self._to_float(avg_price, 0.0)
        status = "OPEN" if abs(qty) > 1e-12 else "CLOSED"
        now = self._now_str()

        sql = """
        INSERT INTO position (
            symbol,
            position_side,
            quantity,
            avg_price,
            market_price,
            unrealized_pnl,
            realized_pnl,
            status,
            opened_at,
            updated_at,
            market_type,
            leverage,
            margin_type,
            entry_price,
            break_even_price,
            liquidation_price,
            margin_asset
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """
        self.db.execute(
            sql,
            (
                str(symbol).strip().upper(),
                position_side,
                qty,
                avg,
                avg,
                0.0,
                0.0,
                status,
                now,
                now,
                market_type,
                leverage,
                margin_type,
                avg,
                break_even_price,
                liquidation_price,
                margin_asset,
            ),
        )
        row = self.get_position_row(symbol, position_side=position_side)
        return row or {}

    def _update_position_row(
        self,
        position_id: int,
        quantity: float,
        avg_price: float,
        leverage: int,
        margin_type: str,
        margin_asset: str,
        market_type: str,
        break_even_price: float | None = None,
        liquidation_price: float | None = None,
    ) -> int:
        qty = self._to_float(quantity, 0.0)
        avg = self._to_float(avg_price, 0.0)
        status = "OPEN" if abs(qty) > 1e-12 else "CLOSED"
        sql = """
        UPDATE position
        SET quantity = ?,
            avg_price = ?,
            entry_price = ?,
            status = ?,
            updated_at = ?,
            market_type = ?,
            leverage = ?,
            margin_type = ?,
            margin_asset = ?,
            break_even_price = COALESCE(?, break_even_price),
            liquidation_price = COALESCE(?, liquidation_price)
        WHERE id = ?
        """
        return self.db.execute(
            sql,
            (
                qty,
                avg,
                avg,
                status,
                self._now_str(),
                market_type,
                leverage,
                margin_type,
                margin_asset,
                break_even_price,
                liquidation_price,
                position_id,
            ),
        )

    def _upsert_position_row(
        self,
        symbol: str,
        position_side: str,
        quantity: float,
        avg_price: float,
        leverage: int,
        margin_type: str,
        margin_asset: str,
        market_type: str,
        break_even_price: float | None = None,
        liquidation_price: float | None = None,
    ) -> dict[str, Any]:
        """Upsert by unique key (symbol, position_side), regardless of status."""
        existing = self.get_position_row(symbol, position_side=position_side)
        if existing:
            self._update_position_row(
                position_id=int(existing["id"]),
                quantity=quantity,
                avg_price=avg_price,
                leverage=leverage,
                margin_type=margin_type,
                margin_asset=margin_asset,
                market_type=market_type,
                break_even_price=break_even_price,
                liquidation_price=liquidation_price,
            )
        else:
            self._insert_position(
                symbol=symbol,
                position_side=position_side,
                quantity=quantity,
                avg_price=avg_price,
                leverage=leverage,
                margin_type=margin_type,
                margin_asset=margin_asset,
                market_type=market_type,
                break_even_price=break_even_price,
                liquidation_price=liquidation_price,
            )
        return self.get_position_row(symbol, position_side=position_side) or {}

    def upsert_position_from_fill(
        self,
        symbol: str,
        side: str,
        fill_qty: float,
        fill_price: float,
        position_side: str | None = None,
        market_type: str = "usdm_futures",
        leverage: int | None = None,
        margin_type: str | None = None,
        margin_asset: str | None = None,
    ) -> dict[str, Any]:
        """
        Update local position by one fill.
        one_way priority:
        - BUY increases net quantity
        - SELL decreases net quantity
        """
        try:
            symbol_u = str(symbol).strip().upper()
            side_u = self._safe_upper(side)
            if side_u not in {"BUY", "SELL"}:
                raise ValueError(f"Invalid side: {side}")

            qty = abs(self._to_float(fill_qty, 0.0))
            price = self._to_float(fill_price, 0.0)
            if qty <= 0:
                raise ValueError("fill_qty must be > 0")
            if price <= 0:
                raise ValueError("fill_price must be > 0")

            lev = int(leverage if leverage is not None else self.default_leverage)
            mtype = self._safe_upper(margin_type, self.default_margin_type)
            masset = self._safe_upper(margin_asset, self.default_margin_asset)
            pside = self._normalize_position_side(position_side)

            row = self.get_position_row(symbol_u, position_side=pside)
            old_qty = self._to_float(row.get("quantity"), 0.0) if row else 0.0
            old_avg = self._to_float(row.get("avg_price"), 0.0) if row else 0.0

            if self.position_mode == "one_way":
                trade_signed = qty if side_u == "BUY" else -qty
                new_qty = old_qty + trade_signed

                if old_qty == 0:
                    new_avg = price
                elif old_qty > 0 and trade_signed > 0:
                    new_avg = (old_qty * old_avg + qty * price) / (old_qty + qty)
                elif old_qty < 0 and trade_signed < 0:
                    new_avg = (abs(old_qty) * old_avg + qty * price) / (abs(old_qty) + qty)
                elif old_qty > 0 and trade_signed < 0:
                    if new_qty > 0:
                        new_avg = old_avg
                    elif abs(new_qty) <= 1e-12:
                        new_avg = 0.0
                    else:
                        new_avg = price
                else:  # old_qty < 0 and trade_signed > 0
                    if new_qty < 0:
                        new_avg = old_avg
                    elif abs(new_qty) <= 1e-12:
                        new_avg = 0.0
                    else:
                        new_avg = price

                persisted = self._upsert_position_row(
                    symbol=symbol_u,
                    position_side=pside,
                    quantity=new_qty,
                    avg_price=new_avg if abs(new_qty) > 1e-12 else 0.0,
                    leverage=lev,
                    margin_type=mtype,
                    margin_asset=masset,
                    market_type=market_type,
                )

                self.logger.info(
                    "upsert_position_from_fill(one_way) symbol=%s side=%s old_qty=%s new_qty=%s avg=%s",
                    symbol_u,
                    side_u,
                    old_qty,
                    new_qty,
                    new_avg,
                )
                return {
                    "success": True,
                    "symbol": symbol_u,
                    "position_side": pside,
                    "old_qty": old_qty,
                    "new_qty": new_qty,
                    "position": persisted,
                }

            # hedge mode (basic long/short bucket logic)
            if pside not in {"LONG", "SHORT"}:
                pside = "LONG"

            if pside == "LONG":
                trade_delta = qty if side_u == "BUY" else -qty
            else:  # SHORT
                trade_delta = qty if side_u == "SELL" else -qty

            new_qty = old_qty + trade_delta

            if old_qty == 0:
                new_avg = price
            elif trade_delta > 0:
                new_avg = (old_qty * old_avg + abs(trade_delta) * price) / (old_qty + abs(trade_delta))
            else:
                new_avg = old_avg if new_qty > 0 else 0.0

            persisted = self._upsert_position_row(
                symbol=symbol_u,
                position_side=pside,
                quantity=new_qty,
                avg_price=new_avg,
                leverage=lev,
                margin_type=mtype,
                margin_asset=masset,
                market_type=market_type,
            )

            self.logger.info(
                "upsert_position_from_fill(hedge) symbol=%s side=%s position_side=%s old_qty=%s new_qty=%s",
                symbol_u,
                side_u,
                pside,
                old_qty,
                new_qty,
            )
            return {
                "success": True,
                "symbol": symbol_u,
                "position_side": pside,
                "old_qty": old_qty,
                "new_qty": new_qty,
                "position": persisted,
            }

        except Exception as exc:
            self.logger.exception("upsert_position_from_fill failed symbol=%s error=%s", symbol, exc)
            return {"success": False, "symbol": symbol, "error": str(exc)}

    def apply_order_result(self, order_result: dict[str, Any]) -> dict[str, Any]:
        """
        Apply one OrderService result to local position.
        signal_only -> skip
        paper/live  -> update if quantity and price are available
        """
        try:
            mode = str(order_result.get("mode", "")).lower()
            if mode == "signal_only":
                return {"success": True, "applied": False, "reason": "signal_only_mode"}

            if not order_result.get("success"):
                return {"success": True, "applied": False, "reason": "order_not_success"}

            symbol = str(order_result.get("symbol", "")).strip()
            side = self._safe_upper(order_result.get("side"))
            qty = self._to_float(order_result.get("quantity"), 0.0)
            raw = order_result.get("raw") or {}
            local_order = order_result.get("local_order") or {}

            fill_qty = self._to_float(
                raw.get("executedQty", local_order.get("executed_qty", qty)),
                qty,
            )
            fill_price = self._to_float(
                raw.get(
                    "avgPrice",
                    local_order.get("avg_fill_price", local_order.get("price")),
                ),
                0.0,
            )

            if fill_qty <= 0:
                return {"success": True, "applied": False, "reason": "no_fill_qty"}

            if fill_price <= 0:
                # paper mode fallback
                fill_price = self._to_float(local_order.get("price"), 0.0)

            if fill_price <= 0:
                return {"success": True, "applied": False, "reason": "no_fill_price"}

            result = self.upsert_position_from_fill(
                symbol=symbol,
                side=side,
                fill_qty=fill_qty,
                fill_price=fill_price,
                position_side=local_order.get("position_side"),
                market_type=local_order.get("market_type", self.product_type),
                leverage=local_order.get("leverage", self.default_leverage),
                margin_type=local_order.get("margin_type", self.default_margin_type),
                margin_asset=local_order.get("margin_asset", self.default_margin_asset),
            )
            applied = bool(result.get("success"))
            return {"success": applied, "applied": applied, "result": result}
        except Exception as exc:
            self.logger.exception("apply_order_result failed error=%s", exc)
            return {"success": False, "applied": False, "error": str(exc)}

    def sync_positions_from_exchange(self, symbol: str | None = None) -> dict[str, Any]:
        """
        Sync local positions from Binance futures positionRisk.
        Uses BinanceClient.get_futures_positions().
        """
        summary = {
            "success": True,
            "fetched": 0,
            "upserted": 0,
            "closed": 0,
            "errors": 0,
        }

        try:
            positions = self.client.get_futures_positions(symbol=symbol)
            summary["fetched"] = len(positions)

            for p in positions:
                try:
                    sym = str(p.get("symbol") or "").strip().upper()
                    if not sym:
                        continue
                    if symbol and sym != str(symbol).strip().upper():
                        continue

                    qty = self._to_float(p.get("position_amt", p.get("positionAmt")), 0.0)
                    pside = self._safe_upper(p.get("position_side", p.get("positionSide")))
                    if self.position_mode == "one_way":
                        pside = "NET"
                    elif pside not in {"LONG", "SHORT"}:
                        pside = "LONG"

                    entry_price = self._to_float(p.get("entry_price", p.get("entryPrice")), 0.0)
                    break_even = self._to_float(
                        p.get("break_even_price", p.get("breakEvenPrice")),
                        0.0,
                    )
                    liq_price = self._to_float(
                        p.get("liquidation_price", p.get("liquidationPrice")),
                        0.0,
                    )
                    lev = int(self._to_float(p.get("leverage"), self.default_leverage))
                    mtype = self._safe_upper(p.get("margin_type", p.get("marginType")), self.default_margin_type)
                    masset = self._safe_upper(p.get("margin_asset", p.get("marginAsset")), self.default_margin_asset)

                    if self.position_mode == "one_way":
                        qty_for_store = qty
                    else:
                        qty_for_store = abs(qty)

                    avg_for_store = entry_price

                    self._upsert_position_row(
                        symbol=sym,
                        position_side=pside,
                        quantity=qty_for_store,
                        avg_price=avg_for_store,
                        leverage=lev,
                        margin_type=mtype,
                        margin_asset=masset,
                        market_type=self.product_type,
                        break_even_price=break_even,
                        liquidation_price=liq_price,
                    )

                    if abs(qty_for_store) <= 1e-12:
                        summary["closed"] += 1
                    else:
                        summary["upserted"] += 1

                except Exception as item_exc:
                    summary["errors"] += 1
                    self.logger.exception("sync position item failed symbol=%s error=%s", p.get("symbol"), item_exc)

            self.logger.info(
                "sync_positions_from_exchange done fetched=%d upserted=%d closed=%d errors=%d",
                summary["fetched"],
                summary["upserted"],
                summary["closed"],
                summary["errors"],
            )
            return summary

        except BinanceClientError as exc:
            self.logger.exception("sync_positions_from_exchange exchange error=%s", exc)
            summary["success"] = False
            summary["errors"] += 1
            summary["error"] = str(exc)
            return summary
        except Exception as exc:
            self.logger.exception("sync_positions_from_exchange failed error=%s", exc)
            summary["success"] = False
            summary["errors"] += 1
            summary["error"] = str(exc)
            return summary

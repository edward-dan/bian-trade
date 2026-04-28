from __future__ import annotations

import json
import logging
from typing import Any

import pandas as pd

from db.database import Database
from utils.config_loader import get_float_env, get_int_env, get_bool_env


class RiskService:
    """交易风控系统。

    拦截超过风险限额的订单意图。
    支持：
    - 日最大亏损 (绝对金额 & 比例)
    - 连续亏损熔断冷却
    - 每日交易次数限制 (全局 & 单币)
    - 总敞口限制
    - 单笔名义价值限制
    - 余额限制
    - 异常行情过滤
    """

    def __init__(self, db: Database) -> None:
        self.db = db
        self.logger = logging.getLogger("RiskService")

        # 读取配置，并强制使用保守默认值
        self.max_daily_loss = get_float_env("MAX_DAILY_LOSS", 20.0)
        self.max_daily_loss_pct = get_float_env("MAX_DAILY_LOSS_PCT", 0.05)
        
        self.max_consecutive_losses = get_int_env("MAX_CONSECUTIVE_LOSSES", 3)
        self.cooldown_minutes = get_int_env("RISK_COOLDOWN_MINUTES", 60)
        
        self.max_daily_trades = get_int_env("MAX_DAILY_TRADES", 10)
        self.max_daily_trades_per_symbol = get_int_env("MAX_DAILY_TRADES_PER_SYMBOL", 3)
        
        self.max_total_exposure = get_float_env("MAX_TOTAL_EXPOSURE", 100.0)
        self.max_order_notional = get_float_env("MAX_ORDER_NOTIONAL", 20.0)
        
        self.enable_market_anomaly_filter = get_bool_env("ENABLE_MARKET_ANOMALY_FILTER", True)
        self.max_kline_change_pct = get_float_env("MAX_KLINE_CHANGE_PCT", 0.03)
        
        self.min_available_balance = get_float_env("MIN_AVAILABLE_BALANCE", 20.0)

    def evaluate_order_risk(
        self,
        order_mode: str,
        symbol: str,
        intent: str,
        qty: float,
        price: float,
        strategy_code: str,
        kline_row: pd.Series | None = None,
        available_balance: float | None = None,
        initial_balance: float | None = None,
    ) -> dict[str, Any]:
        """评估订单是否被允许执行。
        
        Args:
            order_mode: 运行模式 ('live', 'paper', 'signal_only')
            symbol: 交易对
            intent: 意图 ('OPEN_LONG', 'OPEN_SHORT', 'ADD_LONG', 'ADD_SHORT', 'CLOSE_LONG', 'CLOSE_SHORT', 'REDUCE_LONG', 'REDUCE_SHORT')
            qty: 下单数量
            price: 价格
            strategy_code: 策略代码
            kline_row: 当前 K 线数据
            available_balance: 当前可用余额 (live) 或模拟余额 (paper)
            initial_balance: 账户初始余额，用于计算日亏损比例
        """
        if order_mode == "signal_only":
            return {"allowed": True, "reason": "PASS", "message": "signal_only mode skips order risk checks"}

        is_opening = intent in {"OPEN_LONG", "OPEN_SHORT", "ADD_LONG", "ADD_SHORT"}
        notional = qty * price
        
        try:
            # 1. 单笔名义价值校验 (针对所有订单)
            if notional > self.max_order_notional:
                return self._reject("ORDER_NOTIONAL_EXCEEDED", f"notional {notional:.2f} exceeds {self.max_order_notional}")

            # 2. 开仓类严格校验
            if is_opening:
                # 行情异常
                if self.enable_market_anomaly_filter and kline_row is not None:
                    anomaly_res = self._check_market_anomaly(kline_row)
                    if not anomaly_res["allowed"]:
                        return anomaly_res
                
                # 可用余额
                if available_balance is not None and available_balance < self.min_available_balance:
                    return self._reject("INSUFFICIENT_BALANCE", f"avail {available_balance:.2f} < {self.min_available_balance}")
                
                # 冷却期
                cooldown_res = self._check_cooldown()
                if not cooldown_res["allowed"]:
                    return cooldown_res
                
                # 单日最大亏损
                loss_res = self._check_daily_loss(initial_balance)
                if not loss_res["allowed"]:
                    return loss_res
                
                # 交易次数
                trade_res = self._check_trade_limits(symbol)
                if not trade_res["allowed"]:
                    return trade_res

                # 总敞口
                exposure_res = self._check_total_exposure(notional)
                if not exposure_res["allowed"]:
                    return exposure_res

            return {"allowed": True, "reason": "PASS", "message": "All risk checks passed"}

        except Exception as e:
            self.logger.exception("Risk evaluation error: %s", e)
            return self._reject("RISK_SYSTEM_ERROR", str(e))

    def record_risk_event(
        self,
        symbol: str,
        order_mode: str,
        strategy_code: str,
        risk_type: str,
        allowed: bool,
        reason: str,
        message: str,
        context: dict[str, Any] | None = None
    ) -> None:
        """持久化记录风控拦截事件。"""
        sql = """
            INSERT INTO risk_event (symbol, order_mode, strategy_code, risk_type, allowed, reason, message, context_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """
        ctx_str = json.dumps(context) if context else "{}"
        try:
            self.db.execute(sql, (
                symbol, order_mode, strategy_code, risk_type,
                1 if allowed else 0, reason, message, ctx_str
            ))
        except Exception as e:
            self.logger.error("Failed to record risk event: %s", e)

    def _reject(self, reason: str, message: str) -> dict[str, Any]:
        return {"allowed": False, "reason": reason, "message": message}

    def _check_market_anomaly(self, row: pd.Series) -> dict[str, Any]:
        open_p = row.get("open")
        close_p = row.get("close")
        high_p = row.get("high")
        low_p = row.get("low")
        
        if pd.isna(open_p) or pd.isna(close_p) or pd.isna(high_p) or pd.isna(low_p):
            return self._reject("MARKET_DATA_NAN", "kline contains NaN values")
            
        open_f, close_f = float(open_p), float(close_p)
        if open_f <= 0 or close_f <= 0:
            return self._reject("MARKET_DATA_ZERO", "kline prices must be > 0")
            
        change_pct = abs((close_f - open_f) / open_f)
        if change_pct > self.max_kline_change_pct:
            return self._reject("KLINE_CHANGE_TOO_LARGE", f"change {change_pct:.4f} > {self.max_kline_change_pct}")
            
        return {"allowed": True}

    def _check_daily_loss(self, initial_balance: float | None = None) -> dict[str, Any]:
        # 统计 UTC 当天的 realized_pnl 累计
        sql = """
            SELECT SUM(realized_pnl) as daily_pnl
            FROM trade_order
            WHERE status = 'FILLED' 
              AND DATE(updated_at) = DATE('now')
        """
        row = self.db.query_one(sql)
        daily_pnl = float(row["daily_pnl"] or 0.0) if row else 0.0
        
        if daily_pnl >= 0:
            return {"allowed": True}
            
        loss = abs(daily_pnl)
        if loss > self.max_daily_loss:
            return self._reject("MAX_DAILY_LOSS_EXCEEDED", f"loss {loss:.2f} > {self.max_daily_loss}")
            
        if initial_balance is not None and initial_balance > 0:
            loss_pct = loss / initial_balance
            if loss_pct > self.max_daily_loss_pct:
                return self._reject("MAX_DAILY_LOSS_PCT_EXCEEDED", f"loss pct {loss_pct:.4f} > {self.max_daily_loss_pct}")
                
        return {"allowed": True}

    def _check_cooldown(self) -> dict[str, Any]:
        # 获取最近 N 笔平仓订单的盈亏
        sql = """
            SELECT realized_pnl, updated_at
            FROM trade_order
            WHERE status = 'FILLED' AND realized_pnl IS NOT NULL AND realized_pnl != 0
            ORDER BY updated_at DESC
            LIMIT ?
        """
        rows = self.db.query_all(sql, (self.max_consecutive_losses,))
        if len(rows) < self.max_consecutive_losses:
            return {"allowed": True}
            
        # 如果全部亏损
        all_loss = all(float(r["realized_pnl"]) < 0 for r in rows)
        if not all_loss:
            return {"allowed": True}
            
        last_loss_time_str = rows[0]["updated_at"]
        
        # 检查是否在冷却期内
        check_sql = """
            SELECT (julianday('now') - julianday(?)) * 1440 AS minutes_passed
        """
        check_row = self.db.query_one(check_sql, (last_loss_time_str,))
        if not check_row or check_row["minutes_passed"] is None:
            return {"allowed": True}
            
        minutes_passed = float(check_row["minutes_passed"])
        if minutes_passed < self.cooldown_minutes:
            return self._reject(
                "CONSECUTIVE_LOSS_COOLDOWN", 
                f"cooldown active, {minutes_passed:.1f}m passed < {self.cooldown_minutes}m"
            )
            
        return {"allowed": True}

    def _check_trade_limits(self, symbol: str) -> dict[str, Any]:
        sql = """
            SELECT symbol, COUNT(1) as cnt
            FROM trade_order
            WHERE DATE(created_at) = DATE('now')
            GROUP BY symbol
        """
        rows = self.db.query_all(sql)
        
        total_trades = sum(r["cnt"] for r in rows)
        if total_trades >= self.max_daily_trades:
            return self._reject("MAX_DAILY_TRADES_EXCEEDED", f"total trades {total_trades} >= {self.max_daily_trades}")
            
        sym_trades = sum(r["cnt"] for r in rows if r["symbol"] == symbol)
        if sym_trades >= self.max_daily_trades_per_symbol:
            return self._reject(
                "MAX_DAILY_TRADES_PER_SYMBOL_EXCEEDED", 
                f"{symbol} trades {sym_trades} >= {self.max_daily_trades_per_symbol}"
            )
            
        return {"allowed": True}

    def _check_total_exposure(self, new_notional: float) -> dict[str, Any]:
        sql = """
            SELECT SUM(quantity * avg_price) as total_exposure
            FROM position
            WHERE status = 'OPEN'
        """
        row = self.db.query_one(sql)
        current_exposure = float(row["total_exposure"] or 0.0) if row else 0.0
        
        if (current_exposure + new_notional) > self.max_total_exposure:
            return self._reject(
                "TOTAL_EXPOSURE_EXCEEDED", 
                f"exposure {current_exposure:.2f} + {new_notional:.2f} > {self.max_total_exposure}"
            )
            
        return {"allowed": True}

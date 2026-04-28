#!/usr/bin/env python3
"""增强型离线回测引擎。

支持手续费、滑点、资金曲线推演、详细绩效指标、多币种批量测试和参数扫描扫描。
生成 CSV 报告用于深度评估。

用法示例::
    python tools/backtester.py --symbol SOLUSDT --interval 15m --limit 1000 \
        --fee_rate 0.0004 --slippage_bps 2 --export_trades true
"""

from __future__ import annotations

import argparse
import csv
import itertools
import logging
import math
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd

# 确保项目根目录在 sys.path 中
_BASE_DIR = Path(__file__).resolve().parent.parent
if str(_BASE_DIR) not in sys.path:
    sys.path.insert(0, str(_BASE_DIR))

from indicators.indicator_engine import IndicatorEngine
from repositories.market_data_repository import MarketDataRepository
from strategy.striker_v1 import StrikerV1Strategy

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("backtester")


@dataclass
class Trade:
    """单笔完整交易记录。"""

    trade_id: int
    symbol: str
    side: str  # LONG / SHORT
    entry_time: str
    exit_time: str
    entry_price: float
    exit_price: float
    quantity: float
    gross_pnl: float
    fee: float
    net_pnl: float
    return_pct: float
    holding_bars: int
    exit_reason: str
    take_profit_price: float = 0.0
    stop_loss_price: float = 0.0
    risk_reward_ratio: float = 0.0
    cooldown_active: bool = False
    cooldown_reason: str = ""
    cooldown_until_bar: int = -1
    consecutive_stop_losses: int = 0

    @property
    def qty(self) -> float:
        """统一导出字段名，兼容内部已有 quantity 字段。"""
        return self.quantity


@dataclass
class EquityPoint:
    """资金曲线数据点。"""

    timestamp: str
    symbol: str
    close: float
    signal: str
    position_side: str | None
    position_qty: float
    entry_price: float
    exit_price: float | None
    gross_pnl: float
    fee: float
    net_pnl: float
    equity: float
    drawdown: float


@dataclass
class BacktestResult:
    """单次完整回测绩效指标。"""

    symbol: str
    interval: str
    params: dict[str, Any]
    initial_balance: float = 1000.0
    final_balance: float = 1000.0
    total_bars: int = 0
    trade_count: int = 0
    win_count: int = 0
    loss_count: int = 0
    win_rate: float = 0.0
    total_return_pct: float = 0.0

    gross_pnl: float = 0.0
    total_fee: float = 0.0
    net_pnl: float = 0.0

    max_drawdown: float = 0.0
    max_drawdown_pct: float = 0.0
    sharpe_ratio: float = 0.0
    profit_factor: float = 0.0

    avg_win: float = 0.0
    avg_loss: float = 0.0
    payoff_ratio: float = 0.0
    expectancy: float = 0.0

    max_consecutive_wins: int = 0
    max_consecutive_losses: int = 0
    avg_holding_bars: float = 0.0
    largest_win: float = 0.0
    largest_loss: float = 0.0

    # 止盈止损统计
    tp_count: int = 0
    sl_count: int = 0
    signal_exit_count: int = 0
    end_of_data_count: int = 0
    enable_tp_sl: bool = False
    take_profit_pct: float = 0.0
    stop_loss_pct: float = 0.0

    # 趋势过滤统计
    enable_trend_filter: bool = False
    trend_ma_type: str = "ema"
    trend_window: int = 200
    trend_filter_blocked: int = 0

    # ADX 过滤统计
    enable_adx_filter: bool = False
    adx_period: int = 14
    min_adx: float = 20.0
    adx_filter_blocked: int = 0
    valid_signal_count: int = 0

    # 冷却机制统计
    enable_cooldown: bool = False
    cooldown_bars_after_loss: int = 6
    cooldown_bars_after_stop_loss: int = 12
    max_consecutive_stop_losses: int = 3
    cooldown_bars_after_consecutive_stop_losses: int = 24
    cooldown_scope: str = "symbol"
    cooldown_blocked_count: int = 0
    max_consecutive_stop_losses_observed: int = 0

    trades: list[Trade] = field(default_factory=list)
    equity_curve: list[EquityPoint] = field(default_factory=list)


class Backtester:
    """核心回测执行器。"""

    def __init__(
        self,
        symbol: str,
        interval: str,
        limit: int,
        params: dict[str, Any],
        initial_balance: float = 1000.0,
        fee_rate: float = 0.0004,
        slippage_bps: float = 2.0,
        allow_short: bool = True,
        export_trades: bool = False,
        **kwargs: Any,
    ) -> None:
        self.symbol = symbol.strip().upper()
        self.interval = interval
        self.limit = min(limit, 1500)
        self.params = params
        self.initial_balance = initial_balance
        self.fee_rate = fee_rate
        self.slippage_bps = slippage_bps
        self.allow_short = allow_short
        self.export_trades = export_trades
        self.data_source = kwargs.get("data_source", "local")
        self.start_date = kwargs.get("start", "2023-01-01")
        self.end_date = kwargs.get("end", "2026-12-31")

        # 止盈止损参数
        self.enable_tp_sl: bool = kwargs.get("enable_tp_sl", False)
        self.take_profit_pct: float = kwargs.get("take_profit_pct", 0.02)
        self.stop_loss_pct: float = kwargs.get("stop_loss_pct", 0.01)
        self.same_bar_policy: str = kwargs.get("same_bar_policy", "conservative")

        # 趋势过滤参数
        self.enable_trend_filter: bool = kwargs.get("enable_trend_filter", False)
        self.trend_ma_type: str = kwargs.get("trend_ma_type", "ema")
        self.trend_window: int = int(kwargs.get("trend_window", 200))
        self.trend_slope_bars: int = int(kwargs.get("trend_slope_bars", 5))

        # ADX 过滤参数
        self.enable_adx_filter: bool = kwargs.get("enable_adx_filter", False)
        self.adx_period: int = int(kwargs.get("adx_period", 14))
        self.min_adx: float = float(kwargs.get("min_adx", 20.0))

        # 冷却机制参数
        self.enable_cooldown: bool = kwargs.get("enable_cooldown", False)
        self.cooldown_bars_after_loss: int = int(kwargs.get("cooldown_bars_after_loss", 6))
        self.cooldown_bars_after_stop_loss: int = int(kwargs.get("cooldown_bars_after_stop_loss", 12))
        self.max_consecutive_stop_losses: int = int(kwargs.get("max_consecutive_stop_losses", 3))
        self.cooldown_bars_after_consecutive_stop_losses: int = int(kwargs.get("cooldown_bars_after_consecutive_stop_losses", 24))
        self.cooldown_scope: str = kwargs.get("cooldown_scope", "symbol")

        self.indicator_engine = IndicatorEngine()
        self.strategy = StrikerV1Strategy(params=self.params)
        self.repo = MarketDataRepository()

        self.reports_dir = _BASE_DIR / "reports"
        self.reports_dir.mkdir(exist_ok=True)

    def fetch_historical_data(self) -> pd.DataFrame:
        try:
            start_ts = int(pd.to_datetime(self.start_date, utc=True).timestamp() * 1000)
            end_ts = int(pd.to_datetime(self.end_date, utc=True).timestamp() * 1000)
            
            if self.data_source in ["local", "auto"]:
                logger.info(f"Checking local data for {self.symbol} from {self.start_date} to {self.end_date}...")
                
                if self.data_source == "auto":
                    missing = self.repo.get_missing_ranges(self.symbol, self.interval, start_ts, end_ts)
                    if missing:
                        logger.info(f"Auto mode: Found {len(missing)} missing ranges, downloading...")
                        from tools.download_klines import download_api_range
                        for st, et in missing:
                            download_api_range(self.symbol, self.interval, st, et, self.repo, "futures_um")
                
                try:
                    df = self.repo.load_klines(self.symbol, self.interval, start_ts, end_ts)
                    if df.empty:
                        if self.data_source == "local":
                            raise FileNotFoundError(f"Local data missing for {self.symbol}. Please run download_klines.py first.")
                    else:
                        logger.info(f"Loaded {len(df)} rows from local repository.")
                        df = self.indicator_engine.enrich_indicators(df, params=self.params)
                        return df
                except FileNotFoundError:
                    if self.data_source == "local":
                        raise FileNotFoundError(f"Local data directory missing for {self.symbol}. Please run download_klines.py first.")
            
            if self.data_source in ["binance", "auto"]:
                from exchange.binance_client import BinanceClient
                logger.info("Fetching data for %s (%s) from Binance API...", self.symbol, self.interval)
                client = BinanceClient()
                klines = client.get_klines(symbol=self.symbol, interval=self.interval, limit=self.limit)
                if not klines or len(klines) < 50:
                    raise RuntimeError(f"Insufficient klines for {self.symbol}: {len(klines) if klines else 0}")
                df = self.indicator_engine.klines_to_dataframe(klines)
                df = self.indicator_engine.enrich_indicators(df, params=self.params)
                return df
                
        except Exception as e:
            logger.error("Failed to fetch data for %s: %s", self.symbol, e)
            return pd.DataFrame()

    def _apply_slippage(self, signal_price: float, signal_type: str) -> float:
        """根据信号方向计算滑点后的实际成交价。"""
        if self.slippage_bps <= 0:
            return signal_price
        # BUY 导致实际成交价比信号价高，SELL 导致实际成交价比信号价低
        ratio = self.slippage_bps / 10000.0
        if signal_type == "BUY":
            return signal_price * (1.0 + ratio)
        elif signal_type == "SELL":
            return signal_price * (1.0 - ratio)
        return signal_price

    def _calc_tp_sl_prices(self, side: str, ep: float) -> tuple[float, float, float]:
        """计算止盈价、止损价和盈亏比。"""
        if side == "LONG":
            tp = ep * (1.0 + self.take_profit_pct)
            sl = ep * (1.0 - self.stop_loss_pct)
        else:
            tp = ep * (1.0 - self.take_profit_pct)
            sl = ep * (1.0 + self.stop_loss_pct)
        risk = abs(ep - sl)
        reward = abs(tp - ep)
        rr = reward / risk if risk > 1e-9 else 0.0
        return tp, sl, rr

    def _close_position(
        self, side: str, entry_price: float, exit_price: float, quantity: float,
        entry_time: str, exit_time: str, entry_bar_idx: int, bar_idx: int,
        trade_id: int, exit_reason: str, tp_price: float, sl_price: float, rr: float,
    ) -> tuple[Trade, float, float, float]:
        """平仓并返回 (Trade, gross_pnl, fee, net_pnl)。"""
        if side == "LONG":
            gross = (exit_price - entry_price) * quantity
        else:
            gross = (entry_price - exit_price) * quantity
        fee = (entry_price * quantity + exit_price * quantity) * self.fee_rate
        net = gross - fee
        ret_pct = (net / (entry_price * quantity)) * 100 if entry_price > 0 else 0.0
        t = Trade(
            trade_id=trade_id, symbol=self.symbol, side=side,
            entry_time=entry_time, exit_time=exit_time,
            entry_price=entry_price, exit_price=exit_price, quantity=quantity,
            gross_pnl=gross, fee=fee, net_pnl=net,
            return_pct=ret_pct, holding_bars=bar_idx - entry_bar_idx,
            exit_reason=exit_reason,
            take_profit_price=tp_price, stop_loss_price=sl_price,
            risk_reward_ratio=rr,
        )
        return t, gross, fee, net

    def _simulate_trades(self, df: pd.DataFrame) -> BacktestResult:
        res = BacktestResult(
            symbol=self.symbol,
            interval=self.interval,
            params=self.params,
            initial_balance=self.initial_balance,
            final_balance=self.initial_balance,
            total_bars=len(df),
            enable_tp_sl=self.enable_tp_sl,
            take_profit_pct=self.take_profit_pct,
            stop_loss_pct=self.stop_loss_pct,
            enable_trend_filter=self.enable_trend_filter,
            trend_ma_type=self.trend_ma_type,
            trend_window=self.trend_window,
            enable_adx_filter=self.enable_adx_filter,
            adx_period=self.adx_period,
            min_adx=self.min_adx,
            enable_cooldown=self.enable_cooldown,
            cooldown_bars_after_loss=self.cooldown_bars_after_loss,
            cooldown_bars_after_stop_loss=self.cooldown_bars_after_stop_loss,
            max_consecutive_stop_losses=self.max_consecutive_stop_losses,
            cooldown_bars_after_consecutive_stop_losses=self.cooldown_bars_after_consecutive_stop_losses,
            cooldown_scope=self.cooldown_scope,
        )

        if df.empty:
            return res

        # 过滤统计
        trend_col = f"{self.trend_ma_type}_{self.trend_window}"
        adx_col = "adx"
        trend_filter_blocked = 0
        adx_filter_blocked = 0
        valid_signal_count = 0
        
        # 冷却状态
        cooldown_until_long = -1
        cooldown_until_short = -1
        consecutive_stop_losses = 0
        max_consecutive_sl_observed = 0
        cooldown_blocked_count = 0

        trades: list[Trade] = []
        equity_curve: list[EquityPoint] = []

        position_side: str | None = None
        entry_price: float = 0.0
        entry_time: str = ""
        quantity: float = 0.0
        entry_bar_idx: int = 0
        tp_price: float = 0.0
        sl_price: float = 0.0
        rr_ratio: float = 0.0
        current_equity = self.initial_balance
        peak_equity = self.initial_balance
        trade_id_seq = 1

        short_sma_col = f"sma_{self.strategy.short_window}"
        long_sma_col = f"sma_{self.strategy.long_window}"

        for i in range(len(df)):
            row = df.iloc[i]
            close = float(row["close"])
            high = float(row.get("high", close))
            low = float(row.get("low", close))
            time_str = str(row.get("close_time", row.get("open_time", f"bar_{i}")))

            step_gross_pnl = 0.0
            step_fee = 0.0
            step_net_pnl = 0.0
            exit_p = None

            # ── 阶段 1：止盈止损检查（仅在持仓中且启用时） ──
            if self.enable_tp_sl and position_side is not None:
                hit_tp = False
                hit_sl = False

                if position_side == "LONG":
                    hit_tp = high >= tp_price
                    hit_sl = low <= sl_price
                else:  # SHORT
                    hit_tp = low <= tp_price
                    hit_sl = high >= sl_price

                if hit_tp or hit_sl:
                    if hit_tp and hit_sl:
                        trigger = "stop_loss" if self.same_bar_policy == "conservative" else "take_profit"
                    elif hit_tp:
                        trigger = "take_profit"
                    else:
                        trigger = "stop_loss"

                    exit_p = tp_price if trigger == "take_profit" else sl_price
                    t, step_gross_pnl, step_fee, step_net_pnl = self._close_position(
                        position_side, entry_price, exit_p, quantity,
                        entry_time, time_str, entry_bar_idx, i,
                        trade_id_seq, trigger, tp_price, sl_price, rr_ratio,
                    )
                    trades.append(t)
                    trade_id_seq += 1
                    current_equity += step_net_pnl
                        
                    if self.enable_cooldown:
                        cd_bars = 0
                        # 止损逻辑
                        if trigger == "stop_loss":
                            consecutive_stop_losses += 1
                            max_consecutive_sl_observed = max(max_consecutive_sl_observed, consecutive_stop_losses)
                            if consecutive_stop_losses >= self.max_consecutive_stop_losses:
                                cd_bars = self.cooldown_bars_after_consecutive_stop_losses
                                consecutive_stop_losses = 0
                            else:
                                cd_bars = self.cooldown_bars_after_stop_loss
                        elif trigger == "take_profit":
                            consecutive_stop_losses = 0
                        
                        # 亏损逻辑 (止盈平仓如果是负收益也触发，但通常 trigger=take_profit 是正的)
                        if step_net_pnl < 0:
                            cd_bars = max(cd_bars, self.cooldown_bars_after_loss)
                        
                        if cd_bars > 0:
                            until = i + cd_bars
                            if self.cooldown_scope == "symbol":
                                cooldown_until_long = max(cooldown_until_long, until)
                                cooldown_until_short = max(cooldown_until_short, until)
                            else: # direction
                                if position_side == "LONG":
                                    cooldown_until_long = max(cooldown_until_long, until)
                                else:
                                    cooldown_until_short = max(cooldown_until_short, until)

                    position_side = None
                    quantity = 0.0

                    # 记录 equity curve 并跳到下一根 K 线
                    eq = current_equity
                    peak_equity = max(peak_equity, eq)
                    dd = peak_equity - eq
                    equity_curve.append(EquityPoint(
                        timestamp=time_str, symbol=self.symbol, close=close, signal="TP/SL",
                        position_side=None, position_qty=0.0, entry_price=0.0,
                        exit_price=exit_p, gross_pnl=step_gross_pnl, fee=step_fee,
                        net_pnl=step_net_pnl, equity=eq, drawdown=dd,
                    ))
                    continue

            # ── 阶段 2：策略信号处理 ──
            short_sma = row.get(short_sma_col)
            long_sma = row.get(long_sma_col)
            rsi = row.get("rsi")

            signal_type = "HOLD"
            if pd.notna(short_sma) and pd.notna(long_sma) and pd.notna(rsi):
                s_f, l_f, r_f = float(short_sma), float(long_sma), float(rsi)
                if s_f > l_f and r_f <= self.strategy.buy_threshold:
                    signal_type = "BUY"
                elif s_f < l_f and r_f >= self.strategy.sell_threshold:
                    signal_type = "SELL"

            # ── 阶段 2.5：趋势过滤 ──
            if self.enable_trend_filter and signal_type in ("BUY", "SELL"):
                trend_val = row.get(trend_col)
                # 取 slope_bars 之前的趋势 MA
                prev_idx = i - self.trend_slope_bars
                trend_prev = None
                if prev_idx >= 0:
                    trend_prev = df.iloc[prev_idx].get(trend_col)

                blocked = False
                if trend_val is None or pd.isna(trend_val) or trend_prev is None or pd.isna(trend_prev):
                    blocked = True
                else:
                    t_f = float(trend_val)
                    t_prev_f = float(trend_prev)
                    if signal_type == "BUY":
                        # 做多条件：close > trend MA 且 MA 向上
                        if close <= t_f or t_f <= t_prev_f:
                            blocked = True
                    else:  # SELL
                        # 做空条件：close < trend MA 且 MA 向下
                        if close >= t_f or t_f >= t_prev_f:
                            blocked = True

                if blocked:
                    signal_type = "HOLD"
                    trend_filter_blocked += 1

            # ── 阶段 2.6：ADX 过滤 ──
            if self.enable_adx_filter and signal_type in ("BUY", "SELL"):
                adx_val = row.get(adx_col)
                blocked = False
                if adx_val is None or pd.isna(adx_val):
                    blocked = True
                    # 这里如果是 None 通常是因为数据不足
                elif float(adx_val) < self.min_adx:
                    blocked = True

                if blocked:
                    signal_type = "HOLD"
                    adx_filter_blocked += 1

            # ── 阶段 2.7：信号冷却检查 ──
            if self.enable_cooldown and signal_type in ("BUY", "SELL"):
                blocked = False
                if signal_type == "BUY" and i <= cooldown_until_long:
                    blocked = True
                elif signal_type == "SELL" and i <= cooldown_until_short:
                    blocked = True
                
                if blocked:
                    signal_type = "HOLD"
                    cooldown_blocked_count += 1

            if signal_type in ("BUY", "SELL"):
                valid_signal_count += 1

            if signal_type == "BUY":
                if position_side == "SHORT":
                    exit_p = self._apply_slippage(close, signal_type)
                    t, step_gross_pnl, step_fee, step_net_pnl = self._close_position(
                        "SHORT", entry_price, exit_p, quantity,
                        entry_time, time_str, entry_bar_idx, i,
                        trade_id_seq, "signal_reverse", tp_price, sl_price, rr_ratio,
                    )
                    trades.append(t)
                    trade_id_seq += 1
                    current_equity += step_net_pnl
                    position_side = None
                    quantity = 0.0

                if position_side is None:
                    position_side = "LONG"
                    entry_price = self._apply_slippage(close, signal_type)
                    entry_time = time_str
                    entry_bar_idx = i
                    quantity = current_equity / entry_price if entry_price > 0 else 0.0
                    if self.enable_tp_sl:
                        tp_price, sl_price, rr_ratio = self._calc_tp_sl_prices("LONG", entry_price)
                    else:
                        tp_price, sl_price, rr_ratio = 0.0, 0.0, 0.0

            elif signal_type == "SELL":
                if position_side == "LONG":
                    exit_p = self._apply_slippage(close, signal_type)
                    t, step_gross_pnl, step_fee, step_net_pnl = self._close_position(
                        "LONG", entry_price, exit_p, quantity,
                        entry_time, time_str, entry_bar_idx, i,
                        trade_id_seq, "signal_reverse", tp_price, sl_price, rr_ratio,
                    )
                    trades.append(t)
                    trade_id_seq += 1
                    current_equity += step_net_pnl
                    position_side = None
                    quantity = 0.0

                if position_side is None and self.allow_short:
                    position_side = "SHORT"
                    entry_price = self._apply_slippage(close, signal_type)
                    entry_time = time_str
                    entry_bar_idx = i
                    quantity = current_equity / entry_price if entry_price > 0 else 0.0
                    if self.enable_tp_sl:
                        tp_price, sl_price, rr_ratio = self._calc_tp_sl_prices("SHORT", entry_price)
                    else:
                        tp_price, sl_price, rr_ratio = 0.0, 0.0, 0.0

            # 更新 equity curve
            floating_pnl = 0.0
            if position_side == "LONG":
                floating_pnl = (close - entry_price) * quantity
            elif position_side == "SHORT":
                floating_pnl = (entry_price - close) * quantity

            eq = current_equity + floating_pnl
            peak_equity = max(peak_equity, eq)
            dd = peak_equity - eq

            equity_curve.append(EquityPoint(
                timestamp=time_str, symbol=self.symbol, close=close, signal=signal_type,
                position_side=position_side, position_qty=quantity, entry_price=entry_price,
                exit_price=exit_p, gross_pnl=step_gross_pnl, fee=step_fee, net_pnl=step_net_pnl,
                equity=eq, drawdown=dd,
            ))

        # ── 末尾未平仓处理 ──
        if position_side is not None and quantity > 0:
            last_close = float(df.iloc[-1]["close"])
            last_time = str(df.iloc[-1].get("close_time", df.iloc[-1].get("open_time", "end")))
            t, g, f, n = self._close_position(
                position_side, entry_price, last_close, quantity,
                entry_time, last_time, entry_bar_idx, len(df) - 1,
                trade_id_seq, "end_of_data", tp_price, sl_price, rr_ratio,
            )
            trades.append(t)
            current_equity += n

        res.final_balance = current_equity
        res.trades = trades
        res.equity_curve = equity_curve
        res.trend_filter_blocked = trend_filter_blocked
        res.adx_filter_blocked = adx_filter_blocked
        res.valid_signal_count = valid_signal_count
        res.cooldown_blocked_count = cooldown_blocked_count
        res.max_consecutive_stop_losses_observed = max_consecutive_sl_observed
        return res

    def _calculate_advanced_metrics(self, res: BacktestResult) -> BacktestResult:
        res.trade_count = len(res.trades)
        if res.trade_count == 0:
            return res

        wins = [t for t in res.trades if t.net_pnl > 0]
        losses = [t for t in res.trades if t.net_pnl <= 0]
        
        res.win_count = len(wins)
        res.loss_count = len(losses)
        res.win_rate = (res.win_count / res.trade_count) * 100.0

        res.gross_pnl = sum(t.gross_pnl for t in res.trades)
        res.total_fee = sum(t.fee for t in res.trades)
        res.net_pnl = sum(t.net_pnl for t in res.trades)
        res.total_return_pct = ((res.final_balance - res.initial_balance) / res.initial_balance) * 100.0

        max_dd = 0.0
        for eq in res.equity_curve:
            max_dd = max(max_dd, eq.drawdown)
        res.max_drawdown = max_dd
        res.max_drawdown_pct = (max_dd / res.initial_balance) * 100.0  # 简化为基于初始本金的最大回撤率

        total_win_amount = sum(t.net_pnl for t in wins)
        total_loss_amount = abs(sum(t.net_pnl for t in losses))
        if total_loss_amount > 0:
            res.profit_factor = total_win_amount / total_loss_amount
        else:
            res.profit_factor = float('inf') if total_win_amount > 0 else 0.0

        res.avg_win = total_win_amount / res.win_count if res.win_count > 0 else 0.0
        res.avg_loss = total_loss_amount / res.loss_count if res.loss_count > 0 else 0.0
        if res.avg_loss > 0:
            res.payoff_ratio = res.avg_win / res.avg_loss

        win_rate_dec = res.win_rate / 100.0
        res.expectancy = (win_rate_dec * res.avg_win) - ((1 - win_rate_dec) * res.avg_loss)

        ret_list = [t.return_pct for t in res.trades]
        if len(ret_list) > 1:
            mean_ret = sum(ret_list) / len(ret_list)
            std_ret = math.sqrt(sum((r - mean_ret)**2 for r in ret_list) / (len(ret_list) - 1))
            res.sharpe_ratio = (mean_ret / std_ret) * math.sqrt(len(ret_list)) if std_ret > 0 else 0.0

        cur_wins, max_wins = 0, 0
        cur_losses, max_losses = 0, 0
        for t in res.trades:
            if t.net_pnl > 0:
                cur_wins += 1
                max_wins = max(max_wins, cur_wins)
                cur_losses = 0
                res.largest_win = max(res.largest_win, t.net_pnl)
            else:
                cur_losses += 1
                max_losses = max(max_losses, cur_losses)
                cur_wins = 0
                res.largest_loss = max(res.largest_loss, abs(t.net_pnl))

        res.max_consecutive_wins = max_wins
        res.max_consecutive_losses = max_losses
        res.avg_holding_bars = sum(t.holding_bars for t in res.trades) / res.trade_count

        # 止盈止损统计
        res.tp_count = sum(1 for t in res.trades if t.exit_reason == "take_profit")
        res.sl_count = sum(1 for t in res.trades if t.exit_reason == "stop_loss")
        res.signal_exit_count = sum(1 for t in res.trades if t.exit_reason == "signal_reverse")
        res.end_of_data_count = sum(1 for t in res.trades if t.exit_reason == "end_of_data")

        return res

    def run_on_dataframe(self, df: pd.DataFrame) -> BacktestResult:
        if self.enable_trend_filter:
            trend_col = f"{self.trend_ma_type}_{self.trend_window}"
            if trend_col not in df.columns:
                if self.trend_ma_type == "ema":
                    df = self.indicator_engine.add_ema(df, self.trend_window, trend_col)
                else:
                    df = self.indicator_engine.add_sma(df, self.trend_window, trend_col)
        
        if self.enable_adx_filter:
            if "adx" not in df.columns:
                df = self.indicator_engine.add_adx(df, self.adx_period, "adx")
        
        res = self._simulate_trades(df)
        res = self._calculate_advanced_metrics(res)
        
        if self.export_trades:
            self._export_csv(res)
            
        return res

    def run(self) -> BacktestResult:
        df = self.fetch_historical_data()
        return self.run_on_dataframe(df)

    def _export_csv(self, res: BacktestResult) -> None:
        start_s = self.start_date.replace("-", "").replace(" ", "").replace(":", "")[:8]
        end_s = self.end_date.replace("-", "").replace(" ", "").replace(":", "")[:8]
        date_suffix = f"_{start_s}_{end_s}"
        
        eq_file = self.reports_dir / f"backtest_equity_{self.symbol}_{self.interval}{date_suffix}.csv"
        with open(eq_file, "w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["timestamp", "symbol", "close", "signal", "position_side", "position_qty",
                             "entry_price", "exit_price", "gross_pnl", "fee", "net_pnl", "equity", "drawdown"])
            for eq in res.equity_curve:
                writer.writerow([eq.timestamp, eq.symbol, eq.close, eq.signal, eq.position_side, eq.position_qty,
                                 eq.entry_price, eq.exit_price, eq.gross_pnl, eq.fee, eq.net_pnl, eq.equity, eq.drawdown])
        logger.info("资金曲线 CSV 已导出: %s", eq_file)

        tr_file = self.reports_dir / f"backtest_trades_{self.symbol}_{self.interval}{date_suffix}.csv"
        with open(tr_file, "w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["trade_id", "symbol", "side", "entry_time", "exit_time", "entry_price",
                             "exit_price", "qty", "gross_pnl", "fee", "net_pnl", "return_pct",
                             "holding_bars", "exit_reason",
                             "take_profit_price", "stop_loss_price", "risk_reward_ratio",
                             "cooldown_active", "cooldown_reason", "cooldown_until_bar", "consecutive_stop_losses"])
            for t in res.trades:
                writer.writerow([t.trade_id, t.symbol, t.side, t.entry_time, t.exit_time, t.entry_price,
                                 t.exit_price, t.qty, t.gross_pnl, t.fee, t.net_pnl, t.return_pct,
                                 t.holding_bars, t.exit_reason,
                                 t.take_profit_price, t.stop_loss_price, t.risk_reward_ratio,
                                 t.cooldown_active, t.cooldown_reason, t.cooldown_until_bar, t.consecutive_stop_losses])
        logger.info("交易明细 CSV 已导出: %s", tr_file)


class ParameterScanner:
    """批量与参数扫描管理器。"""

    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.reports_dir = _BASE_DIR / "reports"
        self.reports_dir.mkdir(exist_ok=True)

    def _parse_list(self, arg_val: str, cast_type: type) -> list[Any]:
        return [cast_type(x.strip()) for x in arg_val.split(",")]

    def run_multi_symbols(self) -> None:
        symbols = [s.strip().upper() for s in self.args.symbols.split(",")]
        logger.info("Starting multi-symbol batch backtest for %s", symbols)
        
        kwargs = {
            "data_source": self.args.data_source,
            "start": self.args.start,
            "end": self.args.end
        }
        
        results = []
        for sym in symbols:
            bt = Backtester(
                symbol=sym, interval=self.args.interval, limit=self.args.limit,
                params={"short_window": self.args.short_window, "long_window": self.args.long_window,
                        "rsi_period": self.args.rsi_period, "buy_threshold": self.args.buy_threshold,
                        "sell_threshold": self.args.sell_threshold},
                initial_balance=self.args.initial_balance, fee_rate=self.args.fee_rate,
                slippage_bps=self.args.slippage_bps, allow_short=not self.args.no_short,
                export_trades=self.args.export_trades, **kwargs
            )
            res = bt.run()
            results.append(res)
            print_single_report(res)

        # Aggregate Summary
        if not results:
            return

        total_trades = sum(r.trade_count for r in results)
        total_net = sum(r.net_pnl for r in results)
        avg_win_rate = sum(r.win_rate for r in results) / len(results)
        max_dd_sym = max(results, key=lambda r: r.max_drawdown_pct)
        max_ret_sym = max(results, key=lambda r: r.total_return_pct)
        min_ret_sym = min(results, key=lambda r: r.total_return_pct)

        print("\n" + "="*60)
        print("  AGGREGATE BATCH SUMMARY")
        print("="*60)
        print(f"  Symbols Processed:    {len(results)}")
        print(f"  Total Trades:         {total_trades}")
        print(f"  Total Net PnL:        {total_net:.2f} USDT")
        print(f"  Average Win Rate:     {avg_win_rate:.2f}%")
        print(f"  Highest Return:       {max_ret_sym.symbol} ({max_ret_sym.total_return_pct:.2f}%)")
        print(f"  Lowest Return:        {min_ret_sym.symbol} ({min_ret_sym.total_return_pct:.2f}%)")
        print(f"  Highest Max DD:       {max_dd_sym.symbol} ({max_dd_sym.max_drawdown_pct:.2f}%)")
        print("="*60)
        print("\n* DISCLAIMER: Backtest results do not guarantee future performance.\n")

    def run_scan(self) -> None:
        shorts = self._parse_list(self.args.short_windows, int)
        longs = self._parse_list(self.args.long_windows, int)
        buys = self._parse_list(self.args.buy_thresholds, float)
        sells = self._parse_list(self.args.sell_thresholds, float)

        symbol = self.args.symbol.upper()
        logger.info("Starting parameter scan for %s", symbol)
        
        kwargs = {
            "data_source": self.args.data_source,
            "start": self.args.start,
            "end": self.args.end
        }
        
        # 预先拉取一次数据，复用到所有组合中
        bt_base = Backtester(symbol=symbol, interval=self.args.interval, limit=self.args.limit, params={}, **kwargs)
        df_base = bt_base.fetch_historical_data()
        if df_base.empty:
            return

        results = []
        combos = list(itertools.product(shorts, longs, buys, sells))
        
        for s, l, b, sell in combos:
            if s >= l:
                continue
            
            p = {"short_window": s, "long_window": l, "rsi_period": self.args.rsi_period,
                 "buy_threshold": b, "sell_threshold": sell}
            
            bt = Backtester(
                symbol=symbol, interval=self.args.interval, limit=self.args.limit, params=p,
                initial_balance=self.args.initial_balance, fee_rate=self.args.fee_rate,
                slippage_bps=self.args.slippage_bps, allow_short=not self.args.no_short,
                export_trades=False, **kwargs
            )
            # 根据新的参数重新计算指标
            df_enriched = bt.indicator_engine.enrich_indicators(df_base.copy(), params=p)
            res = bt.run_on_dataframe(df_enriched)
            results.append(res)

        # 导出结果
        start_s = self.args.start.replace("-", "").replace(" ", "").replace(":", "")[:8]
        end_s = self.args.end.replace("-", "").replace(" ", "").replace(":", "")[:8]
        date_suffix = f"_{start_s}_{end_s}"
        
        scan_file = self.reports_dir / f"backtest_param_scan_{symbol}{date_suffix}.csv"
        with open(scan_file, "w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["symbol", "interval", "short_window", "long_window", "buy_threshold", "sell_threshold",
                             "total_return_pct", "max_drawdown_pct", "sharpe_ratio", "win_rate", "total_trades", "profit_factor"])
            for r in results:
                writer.writerow([r.symbol, r.interval, r.params["short_window"], r.params["long_window"],
                                 r.params["buy_threshold"], r.params["sell_threshold"], r.total_return_pct,
                                 r.max_drawdown_pct, r.sharpe_ratio, r.win_rate, r.trade_count, r.profit_factor])
        
        # 排名
        valid = [r for r in results if r.trade_count >= 5]
        invalid = [r for r in results if r.trade_count < 5]
        
        # 先排有效的，按 sharpe 降序, 然后 drawdown 升序
        valid.sort(key=lambda r: (r.sharpe_ratio, -r.max_drawdown_pct), reverse=True)
        
        print("\n" + "="*80)
        print("  PARAMETER SCAN TOP 10 RANKING")
        print("="*80)
        print(f"  {'Rank':<5} {'S/L/B/S':<18} {'Sharpe':<8} {'Max DD%':<10} {'Ret%':<10} {'WinRate':<8} {'Trades':<6}")
        print("-" * 80)
        
        for i, r in enumerate(valid[:10], 1):
            p_str = f"{r.params['short_window']}/{r.params['long_window']}/{int(r.params['buy_threshold'])}/{int(r.params['sell_threshold'])}"
            print(f"  {i:<5} {p_str:<18} {r.sharpe_ratio:<8.2f} {r.max_drawdown_pct:<10.2f} {r.total_return_pct:<10.2f} {r.win_rate:<8.1f}% {r.trade_count:<6}")
        
        if invalid:
            print(f"\n  * Ignored {len(invalid)} parameter sets due to insufficient trades (< 5).")
        
        print("="*80)
        print("\n* DISCLAIMER: Backtest results do not guarantee future performance.\n")

    def run_tp_sl_scan(self) -> None:
        """批量扫描止盈止损参数组合。"""
        tp_list = self._parse_list(self.args.take_profit_pcts, float)
        sl_list = self._parse_list(self.args.stop_loss_pcts, float)
        allow_tp_le_sl = getattr(self.args, "allow_tp_le_sl", False)

        symbol = self.args.symbol.upper()
        logger.info("Starting TP/SL scan for %s — TP: %s, SL: %s", symbol, tp_list, sl_list)

        kwargs = {
            "data_source": self.args.data_source,
            "start": self.args.start,
            "end": self.args.end,
            "same_bar_policy": getattr(self.args, "same_bar_policy", "conservative"),
        }

        params = {
            "short_window": self.args.short_window,
            "long_window": self.args.long_window,
            "rsi_period": self.args.rsi_period,
            "buy_threshold": self.args.buy_threshold,
            "sell_threshold": self.args.sell_threshold,
        }

        # 预拉取数据
        bt_base = Backtester(
            symbol=symbol, interval=self.args.interval, limit=self.args.limit,
            params=params, **kwargs,
        )
        df_base = bt_base.fetch_historical_data()
        if df_base.empty:
            print("数据加载失败，无法执行扫描。")
            return

        combos = list(itertools.product(tp_list, sl_list))
        skipped = 0
        results: list[tuple[float, float, BacktestResult]] = []

        for tp, sl in combos:
            if not allow_tp_le_sl and tp <= sl:
                skipped += 1
                continue

            bt = Backtester(
                symbol=symbol, interval=self.args.interval, limit=self.args.limit,
                params=params, initial_balance=self.args.initial_balance,
                fee_rate=self.args.fee_rate, slippage_bps=self.args.slippage_bps,
                allow_short=not self.args.no_short, export_trades=False,
                enable_tp_sl=True, take_profit_pct=tp, stop_loss_pct=sl,
                **kwargs,
            )
            df_enriched = bt.indicator_engine.enrich_indicators(df_base.copy(), params=params)
            res = bt.run_on_dataframe(df_enriched)
            results.append((tp, sl, res))

        if not results:
            print("\n当前策略参数在该区间下未找到合格止盈止损组合。")
            return

        # ── 导出 CSV ──
        start_s = self.args.start.replace("-", "").replace(" ", "").replace(":", "")[:8]
        end_s = self.args.end.replace("-", "").replace(" ", "").replace(":", "")[:8]
        date_suffix = f"_{start_s}_{end_s}"
        
        scan_file = self.reports_dir / f"backtest_tp_sl_scan_{symbol}_{self.args.interval}{date_suffix}.csv"
        with open(scan_file, "w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow([
                "take_profit_pct", "stop_loss_pct", "risk_reward_ratio",
                "total_return_pct", "net_pnl", "total_trades", "win_rate",
                "profit_factor", "payoff_ratio", "max_drawdown_pct", "sharpe_ratio",
                "take_profit_count", "stop_loss_count", "signal_reverse_count", "total_fee",
            ])
            for tp, sl, r in results:
                rr = tp / sl if sl > 0 else 0.0
                writer.writerow([
                    tp, sl, f"{rr:.2f}", f"{r.total_return_pct:.2f}",
                    f"{r.net_pnl:.2f}", r.trade_count, f"{r.win_rate:.2f}",
                    f"{r.profit_factor:.2f}", f"{r.payoff_ratio:.2f}",
                    f"{r.max_drawdown_pct:.2f}", f"{r.sharpe_ratio:.2f}",
                    r.tp_count, r.sl_count, r.signal_exit_count, f"{r.total_fee:.2f}",
                ])
        logger.info("止盈止损扫描 CSV 已导出: %s", scan_file)

        # ── 排名 ──
        # 合格：trade_count >= 30 且 profit_factor > 1
        qualified = [(tp, sl, r) for tp, sl, r in results
                     if r.trade_count >= 30 and r.profit_factor > 1.0]

        if not qualified:
            # 降级：只要 trade_count >= 5
            qualified = [(tp, sl, r) for tp, sl, r in results if r.trade_count >= 5]
            if qualified:
                qualified.sort(key=lambda x: (
                    -x[2].max_drawdown_pct,  # DD 越小越好（取负排升序）
                    x[2].sharpe_ratio,
                    x[2].net_pnl,
                ), reverse=True)
                print("\n⚠️  当前策略参数在该区间下未找到 profit_factor>1 的止盈止损组合，以下为最佳候选：")
            else:
                print("\n当前策略参数在该区间下未找到合格止盈止损组合。")
                return
        else:
            # 合格排名：profit_factor 降序 → DD 升序 → sharpe 降序 → net_pnl 降序
            qualified.sort(key=lambda x: (
                x[2].profit_factor,
                -x[2].max_drawdown_pct,
                x[2].sharpe_ratio,
                x[2].net_pnl,
            ), reverse=True)

        sep = "=" * 100
        print(f"\n{sep}")
        print(f"  止盈止损参数扫描 Top 10 | {symbol} | {self.args.interval}")
        print(sep)
        header = (
            f"  {'排名':<5} {'TP%':<7} {'SL%':<7} {'盈亏比':<7} "
            f"{'收益率%':<9} {'净PnL':<10} {'交易数':<7} {'胜率%':<7} "
            f"{'PF':<7} {'回撤%':<8} {'夏普':<7} {'止盈':<5} {'止损':<5}"
        )
        print(header)
        print("-" * 100)

        for i, (tp, sl, r) in enumerate(qualified[:10], 1):
            rr = tp / sl if sl > 0 else 0.0
            tp_pct = f"{tp * 100:.1f}"
            sl_pct = f"{sl * 100:.1f}"
            print(
                f"  {i:<5} {tp_pct:<7} {sl_pct:<7} {rr:<7.2f} "
                f"{r.total_return_pct:<9.2f} {r.net_pnl:<10.2f} {r.trade_count:<7} {r.win_rate:<7.1f} "
                f"{r.profit_factor:<7.2f} {r.max_drawdown_pct:<8.2f} {r.sharpe_ratio:<7.2f} "
                f"{r.tp_count:<5} {r.sl_count:<5}"
            )

        if skipped > 0:
            print(f"\n  * 已跳过 {skipped} 组 take_profit_pct <= stop_loss_pct 的组合。")
        print(sep)
        print("\n* 提示：回测结果不代表未来收益，参数可能存在过拟合风险。\n")

    def run_cooldown_scan(self) -> None:
        """批量扫描冷却机制参数组合。"""
        cd_loss_list = self._parse_list(self.args.cooldown_bars_after_loss_list, int)
        cd_sl_list = self._parse_list(self.args.cooldown_bars_after_stop_loss_list, int)
        max_sl_list = self._parse_list(self.args.max_consecutive_stop_losses_list, int)
        cd_long_list = self._parse_list(self.args.cooldown_bars_after_consecutive_stop_losses_list, int)
        scopes = self._parse_list(self.args.cooldown_scopes, str)

        symbol = self.args.symbol.upper()
        logger.info("Starting cooldown scan for %s", symbol)

        params = {
            "short_window": self.args.short_window,
            "long_window": self.args.long_window,
            "rsi_period": self.args.rsi_period,
            "buy_threshold": self.args.buy_threshold,
            "sell_threshold": self.args.sell_threshold,
        }

        bt_base = Backtester(
            symbol=symbol, interval=self.args.interval, limit=self.args.limit,
            params=params, data_source=self.args.data_source,
            start=self.args.start, end=self.args.end,
        )
        df_base = bt_base.fetch_historical_data()
        if df_base.empty:
            print("数据加载失败，无法执行扫描。")
            return

        # 默认表现（不开启冷却）
        bt_default = Backtester(
            symbol=symbol, interval=self.args.interval, limit=self.args.limit,
            params=params, initial_balance=self.args.initial_balance,
            fee_rate=self.args.fee_rate, slippage_bps=self.args.slippage_bps,
            allow_short=not self.args.no_short, export_trades=False,
            enable_tp_sl=True, take_profit_pct=self.args.take_profit_pct,
            stop_loss_pct=self.args.stop_loss_pct,
            enable_cooldown=False,
            **{k: v for k, v in vars(self.args).items() if k in ["data_source", "start", "end", "same_bar_policy"]}
        )
        res_default = bt_default.run_on_dataframe(df_base.copy())
        
        combos = list(itertools.product(scopes, cd_loss_list, cd_sl_list, max_sl_list, cd_long_list))
        results: list[BacktestResult] = []

        logger.info(f"Scanning {len(combos)} cooldown combinations...")
        for scope, cd_loss, cd_sl, max_sl, cd_long in combos:
            bt = Backtester(
                symbol=symbol, interval=self.args.interval, limit=self.args.limit,
                params=params, initial_balance=self.args.initial_balance,
                fee_rate=self.args.fee_rate, slippage_bps=self.args.slippage_bps,
                allow_short=not self.args.no_short, export_trades=False,
                enable_tp_sl=True, take_profit_pct=self.args.take_profit_pct,
                stop_loss_pct=self.args.stop_loss_pct,
                enable_cooldown=True,
                cooldown_scope=scope,
                cooldown_bars_after_loss=cd_loss,
                cooldown_bars_after_stop_loss=cd_sl,
                max_consecutive_stop_losses=max_sl,
                cooldown_bars_after_consecutive_stop_losses=cd_long,
                **{k: v for k, v in vars(self.args).items() if k in ["data_source", "start", "end", "same_bar_policy"]}
            )
            res = bt.run_on_dataframe(df_base.copy())
            results.append(res)

        # 导出 CSV
        start_s = self.args.start.replace("-", "").replace(" ", "").replace(":", "")[:8]
        end_s = self.args.end.replace("-", "").replace(" ", "").replace(":", "")[:8]
        date_suffix = f"_{start_s}_{end_s}"
        
        scan_file = self.reports_dir / f"backtest_cooldown_scan_{symbol}_{self.args.interval}{date_suffix}.csv"
        with open(scan_file, "w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow([
                "cooldown_scope", "cooldown_bars_after_loss", "cooldown_bars_after_stop_loss",
                "max_consecutive_stop_losses", "cooldown_bars_after_consecutive_stop_losses",
                "total_return_pct", "net_pnl", "total_trades", "win_rate",
                "profit_factor", "max_drawdown_pct", "sharpe_ratio", "max_consecutive_losses",
                "max_consecutive_stop_losses_observed", "take_profit_count", "stop_loss_count",
                "cooldown_blocked_count"
            ])
            for r in results:
                writer.writerow([
                    r.cooldown_scope, r.cooldown_bars_after_loss, r.cooldown_bars_after_stop_loss,
                    r.max_consecutive_stop_losses, r.cooldown_bars_after_consecutive_stop_losses,
                    r.total_return_pct, r.net_pnl, r.trade_count, r.win_rate,
                    r.profit_factor, r.max_drawdown_pct, r.sharpe_ratio, r.max_consecutive_losses,
                    r.max_consecutive_stop_losses_observed, r.tp_count, r.sl_count,
                    r.cooldown_blocked_count
                ])
        
        # 排名逻辑
        valid = [r for r in results if r.trade_count >= 30]
        if not valid:
             valid = [r for r in results if r.trade_count >= 5]

        # 排序：PF 高, Net Pnl 正, DD 低, Max Consecutive Loss 低
        valid.sort(key=lambda r: (r.profit_factor, r.net_pnl > 0, -r.max_drawdown_pct, -r.max_consecutive_losses), reverse=True)

        print("\n" + "="*110)
        print(f"  冷却参数扫描 Top 10 | {symbol} | {self.args.interval}")
        print("="*110)
        print(f"  {'排名':<5} {'范围':<8} {'L/SL/MSL/LCD':<18} {'PF':<8} {'收益率%':<10} {'回撤%':<10} {'交易数':<8} {'最长连亏':<6}")
        print("-" * 110)

        for i, r in enumerate(valid[:10], 1):
            cd_str = f"{r.cooldown_bars_after_loss}/{r.cooldown_bars_after_stop_loss}/{r.max_consecutive_stop_losses}/{r.cooldown_bars_after_consecutive_stop_losses}"
            print(f"  {i:<5} {r.cooldown_scope:<8} {cd_str:<18} {r.profit_factor:<8.2f} {r.total_return_pct:<10.2f} {r.max_drawdown_pct:<10.2f} {r.trade_count:<8} {r.max_consecutive_losses:<6}")
        
        best_pf = valid[0].profit_factor if valid else 0
        if best_pf <= res_default.profit_factor:
            print("\n  [!] 当前所有冷却组合均未优于基准表现 (PF=%.2f)，建议暂不启用。" % res_default.profit_factor)
        
        print("="*110)
        logger.info("冷却扫描结果已导出: %s", scan_file)


def print_single_report(result: BacktestResult) -> None:
    """输出中文回测汇总。"""
    sep = "=" * 60
    print(f"\n{sep}")
    print(f"  回测汇总 | {result.symbol} | {result.interval}")
    print(sep)
    print(f"  K线数量:              {result.total_bars}")
    print(f"  策略参数:             {result.params}")
    print(f"  初始资金:             {result.initial_balance:.2f} USDT")
    print(f"  期末资金:             {result.final_balance:.2f} USDT")
    print(f"  总收益率:             {result.total_return_pct:.2f}%")
    print("-" * 60)
    print(f"  交易次数:             {result.trade_count}")
    print(f"  盈利 / 亏损:          {result.win_count} / {result.loss_count}")
    print(f"  胜率:                 {result.win_rate:.2f}%")
    print(f"  毛收益:               {result.gross_pnl:.2f}")
    print(f"  手续费:               {result.total_fee:.2f}")
    print(f"  净收益:               {result.net_pnl:.2f}")
    print("-" * 60)
    print(f"  最大回撤:             {result.max_drawdown:.2f} USDT ({result.max_drawdown_pct:.2f}%)")
    print(f"  夏普比率:             {result.sharpe_ratio:.2f}")
    print(f"  盈利因子:             {result.profit_factor:.2f}")
    print(f"  盈亏比:               {result.payoff_ratio:.2f}")
    print(f"  期望值:               {result.expectancy:.2f} USDT/笔")
    print("-" * 60)
    print(f"  平均盈利/亏损:        {result.avg_win:.2f} / {result.avg_loss:.2f}")
    print(f"  最大单笔盈利/亏损:    {result.largest_win:.2f} / {result.largest_loss:.2f}")
    print(f"  最大连续盈利/亏损:    {result.max_consecutive_wins} / {result.max_consecutive_losses}")
    print(f"  平均持仓K线数:        {result.avg_holding_bars:.1f}")
    if result.enable_tp_sl:
        print("-" * 60)
        tp_pct = f"{result.take_profit_pct * 100:.1f}%"
        sl_pct = f"{result.stop_loss_pct * 100:.1f}%"
        rr_set = f"{result.take_profit_pct / result.stop_loss_pct:.2f}" if result.stop_loss_pct > 0 else "N/A"
        print(f"  止盈止损:             已启用")
        print(f"  止盈比例:             {tp_pct}")
        print(f"  止损比例:             {sl_pct}")
        print(f"  盈亏比设置:           {rr_set}")
        print(f"  止盈次数:             {result.tp_count}")
        print(f"  止损次数:             {result.sl_count}")
        print(f"  信号反转平仓次数:     {result.signal_exit_count}")
        print(f"  数据末尾平仓次数:     {result.end_of_data_count}")
    
    if result.enable_trend_filter or result.enable_adx_filter:
        print("-" * 60)
        if result.enable_trend_filter:
            print(f"  趋势过滤:             已启用")
            print(f"  趋势均线类型:         {result.trend_ma_type.upper()}{result.trend_window}")
            print(f"  趋势过滤拦截次数:     {result.trend_filter_blocked}")
        if result.enable_adx_filter:
            print(f"  ADX 过滤:             已启用")
            print(f"  ADX 周期:             {result.adx_period}")
            print(f"  ADX 阈值:             {result.min_adx}")
            print(f"  ADX 过滤拦截次数:     {result.adx_filter_blocked}")
        print(f"  最终有效信号数量:     {result.valid_signal_count}")
    
    if result.enable_cooldown:
        print("-" * 60)
        print(f"  冷却机制:             已启用")
        print(f"  亏损后冷却K线数:      {result.cooldown_bars_after_loss}")
        print(f"  止损后冷却K线数:      {result.cooldown_bars_after_stop_loss}")
        print(f"  连续止损阈值:         {result.max_consecutive_stop_losses}")
        print(f"  连续止损冷却K线数:    {result.cooldown_bars_after_consecutive_stop_losses}")
        scope_zh = "交易对" if result.cooldown_scope == "symbol" else "方向"
        print(f"  冷却范围:             {scope_zh}")
        print(f"  冷却拦截信号次数:     {result.cooldown_blocked_count}")
        print(f"  最大连续止损次数:     {result.max_consecutive_stop_losses_observed}")
    
    print(sep)
    print("\n* 提示：回测结果不代表未来收益，参数可能存在过拟合风险。\n")


def main() -> None:
    """命令行入口。"""
    parser = argparse.ArgumentParser(description="增强型 StrikerV1 回测工具")
    
    # 基础与多币种参数
    parser.add_argument("--symbol", type=str, default="SOLUSDT")
    parser.add_argument("--symbols", type=str, default="", help="逗号分隔的多币种")
    
    # K 线与资金参数
    parser.add_argument("--interval", type=str, default="15m")
    parser.add_argument("--limit", type=int, default=1000)
    parser.add_argument("--initial_balance", type=float, default=1000.0)
    parser.add_argument("--fee_rate", type=float, default=0.0004)
    parser.add_argument("--slippage_bps", type=float, default=2.0)
    
    parser.add_argument("--data_source", type=str, default="local", choices=["local", "binance", "auto"])
    parser.add_argument("--start", type=str, default="2024-01-01")
    parser.add_argument("--end", type=str, default="2026-12-31")
    
    # 策略参数
    parser.add_argument("--short_window", type=int, default=9)
    parser.add_argument("--long_window", type=int, default=21)
    parser.add_argument("--rsi_period", type=int, default=14)
    parser.add_argument("--buy_threshold", type=float, default=35)
    parser.add_argument("--sell_threshold", type=float, default=70)
    
    # 扫描
    parser.add_argument("--short_windows", type=str, default="")
    parser.add_argument("--long_windows", type=str, default="")
    parser.add_argument("--buy_thresholds", type=str, default="")
    parser.add_argument("--sell_thresholds", type=str, default="")
    
    parser.add_argument("--no_short", action="store_true")
    parser.add_argument("--export_trades", type=str, default="false")

    # 止盈止损参数
    parser.add_argument("--enable_tp_sl", type=str, default="false", help="是否启用止盈止损")
    parser.add_argument("--take_profit_pct", type=float, default=0.02, help="止盈比例 (默认 2%%)")
    parser.add_argument("--stop_loss_pct", type=float, default=0.01, help="止损比例 (默认 1%%)")
    parser.add_argument("--same_bar_policy", type=str, default="conservative",
                        choices=["conservative", "optimistic"],
                        help="同一根K线同时触发TP/SL时的处理策略")

    # 止盈止损扫描参数
    parser.add_argument("--take_profit_pcts", type=str, default="",
                        help="逗号分隔的止盈比例列表，如 0.015,0.02,0.03")
    parser.add_argument("--stop_loss_pcts", type=str, default="",
                        help="逗号分隔的止损比例列表，如 0.008,0.01,0.015")
    parser.add_argument("--allow_tp_le_sl", action="store_true",
                        help="允许 take_profit_pct <= stop_loss_pct 的组合")

    # 趋势过滤参数
    parser.add_argument("--enable_trend_filter", type=str, default="false", help="是否启用趋势过滤")
    parser.add_argument("--trend_ma_type", type=str, default="ema", choices=["ema", "sma"], help="趋势均线类型")
    parser.add_argument("--trend_window", type=int, default=200, help="趋势窗口大小")
    parser.add_argument("--trend_slope_bars", type=int, default=5, help="趋势斜率参考 K 线数")

    # ADX 过滤参数
    parser.add_argument("--enable_adx_filter", type=str, default="false", help="是否启用 ADX 震荡过滤")
    parser.add_argument("--adx_period", type=int, default=14, help="ADX 周期")
    parser.add_argument("--min_adx", type=float, default=20.0, help="ADX 最小阈值")

    # 冷却机制参数
    parser.add_argument("--enable_cooldown", type=str, default="false", help="是否启用冷却机制")
    parser.add_argument("--cooldown_bars_after_loss", type=int, default=6, help="亏损平仓后冷却K线数")
    parser.add_argument("--cooldown_bars_after_stop_loss", type=int, default=12, help="止损平仓后冷却K线数")
    parser.add_argument("--max_consecutive_stop_losses", type=int, default=3, help="连续止损阈值")
    parser.add_argument("--cooldown_bars_after_consecutive_stop_losses", type=int, default=24, help="连续止损后的长冷却K线数")
    parser.add_argument("--cooldown_scope", type=str, default="symbol", help="冷却范围: symbol 或 direction")

    # 冷却扫描参数
    parser.add_argument("--scan_cooldowns", type=str, default="false", help="是否开启冷却参数扫描")
    parser.add_argument("--cooldown_bars_after_loss_list", type=str, default="0,3,6,12", help="亏损后冷却列表")
    parser.add_argument("--cooldown_bars_after_stop_loss_list", type=str, default="0,6,12,24", help="止损后冷却列表")
    parser.add_argument("--max_consecutive_stop_losses_list", type=str, default="2,3,4", help="连续止损阈值列表")
    parser.add_argument("--cooldown_bars_after_consecutive_stop_losses_list", type=str, default="12,24,48", help="长冷却列表")
    parser.add_argument("--cooldown_scopes", type=str, default="symbol,direction", help="冷却范围列表")

    args = parser.parse_args()
    args.export_trades = str(args.export_trades).lower() == "true"
    args.enable_tp_sl = str(args.enable_tp_sl).lower() == "true"
    args.enable_trend_filter = str(args.enable_trend_filter).lower() == "true"
    args.enable_adx_filter = str(args.enable_adx_filter).lower() == "true"
    args.enable_cooldown = str(args.enable_cooldown).lower() == "true"
    args.scan_cooldowns = str(args.scan_cooldowns).lower() == "true"

    kwargs = {
        "data_source": args.data_source,
        "start": args.start,
        "end": args.end,
        "enable_tp_sl": args.enable_tp_sl,
        "take_profit_pct": args.take_profit_pct,
        "stop_loss_pct": args.stop_loss_pct,
        "same_bar_policy": args.same_bar_policy,
        "enable_trend_filter": args.enable_trend_filter,
        "trend_ma_type": args.trend_ma_type,
        "trend_window": args.trend_window,
        "trend_slope_bars": args.trend_slope_bars,
        "enable_adx_filter": args.enable_adx_filter,
        "adx_period": args.adx_period,
        "min_adx": args.min_adx,
        "enable_cooldown": args.enable_cooldown,
        "cooldown_bars_after_loss": args.cooldown_bars_after_loss,
        "cooldown_bars_after_stop_loss": args.cooldown_bars_after_stop_loss,
        "max_consecutive_stop_losses": args.max_consecutive_stop_losses,
        "cooldown_bars_after_consecutive_stop_losses": args.cooldown_bars_after_consecutive_stop_losses,
        "cooldown_scope": args.cooldown_scope,
    }

    if args.scan_cooldowns:
        scanner = ParameterScanner(args)
        scanner.run_cooldown_scan()
        return

    if args.take_profit_pcts and args.stop_loss_pcts:
        scanner = ParameterScanner(args)
        scanner.run_tp_sl_scan()
    elif args.short_windows and args.long_windows:
        scanner = ParameterScanner(args)
        scanner.run_scan()
    elif args.symbols:
        scanner = ParameterScanner(args)
        scanner.run_multi_symbols()
    else:
        bt = Backtester(
            symbol=args.symbol, interval=args.interval, limit=args.limit,
            params={"short_window": args.short_window, "long_window": args.long_window,
                    "rsi_period": args.rsi_period, "buy_threshold": args.buy_threshold,
                    "sell_threshold": args.sell_threshold},
            initial_balance=args.initial_balance, fee_rate=args.fee_rate,
            slippage_bps=args.slippage_bps, allow_short=not args.no_short,
            export_trades=args.export_trades, **kwargs
        )
        res = bt.run()
        print_single_report(res)


if __name__ == "__main__":
    main()

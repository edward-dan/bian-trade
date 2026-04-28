#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import itertools
import logging
import numbers
import sys
from pathlib import Path
from typing import Any

import pandas as pd

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from indicators.indicator_engine import IndicatorEngine
from services.strategy_config_service import detect_overfit_warning
from tools.backtester import Backtester, BacktestResult


logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(name)s | %(message)s")
logger = logging.getLogger("walk_forward")


def _parse_list(value: str, cast: type) -> list[Any]:
    if value is None:
        return []
    return [cast(item.strip()) for item in value.split(",") if item.strip()]


def _format_datetime(row: pd.Series) -> str:
    # 优先尝试 open_time, 然后 close_time, 最后 open_time_dt
    val = row.get("open_time")
    if val is None:
        val = row.get("close_time")
    if val is None:
        val = row.get("open_time_dt")
    
    if val is None:
        # 如果都没有，则尝试 index
        val = row.name if hasattr(row, "name") else None

    if val is None:
        return "N/A"

    if isinstance(val, pd.Timestamp):
        ts = val
    elif isinstance(val, (int, float, numbers.Number)) or hasattr(val, "item"):
        # 自动识别单位 (考虑到 numpy.int64 等)
        v = float(val)
        if v > 10**12: # 毫秒
            ts = pd.to_datetime(v, unit='ms')
        elif v > 10**9: # 秒
            ts = pd.to_datetime(v, unit='s')
        else:
            # 可能是很小的 index，作为时间戳没意义
            ts = pd.to_datetime(v, unit='ms')
    else:
        # 尝试直接转换
        try:
            ts = pd.to_datetime(val)
        except:
            return str(val)

    # 转换为北京时间
    if ts.tzinfo is None:
        ts = ts.tz_localize('UTC')
    return ts.tz_convert('Asia/Shanghai').strftime('%Y-%m-%d %H:%M:%S')


def _to_timestamp_ms(value: Any) -> int:
    """Convert mixed datetime/raw timestamp input to epoch milliseconds."""
    if value is None:
        return 0

    if isinstance(value, pd.Timestamp):
        ts = value
        if ts.tzinfo is None:
            ts = ts.tz_localize("UTC")
        return int(ts.tz_convert("UTC").timestamp() * 1000)

    if isinstance(value, (int, float, numbers.Number)) or hasattr(value, "item"):
        try:
            v = float(value)
        except Exception:
            return 0
        if v > 10**12:
            return int(v)
        if v > 10**9:
            return int(v * 1000)
        return int(v)

    try:
        ts = pd.to_datetime(value)
    except Exception:
        return 0
    if isinstance(ts, pd.Timestamp):
        if ts.tzinfo is None:
            ts = ts.tz_localize("UTC")
        return int(ts.tz_convert("UTC").timestamp() * 1000)
    return 0


def _get_raw_ts(row: pd.Series) -> int:
    val = row.get("open_time")
    if val is None:
        val = row.get("close_time")
    if val is None:
        val = row.name if hasattr(row, "name") else None
    return _to_timestamp_ms(val)


def _result_to_metrics(res: BacktestResult) -> dict[str, Any]:
    return {
        "total_return_pct": res.total_return_pct,
        "sharpe_ratio": res.sharpe_ratio,
        "max_drawdown_pct": res.max_drawdown_pct,
        "total_trades": res.trade_count,
        "win_rate": res.win_rate,
        "net_pnl": res.net_pnl,
        "profit_factor": res.profit_factor,
        "expectancy": res.expectancy,
    }


def run_backtest_slice(
    df: pd.DataFrame,
    *,
    symbol: str,
    interval: str,
    params: dict[str, Any],
    args: argparse.Namespace,
) -> BacktestResult:
    # 提取所有参数，params 中的优先级最高
    tp = params.get("take_profit_pct", getattr(args, "take_profit_pct", 0.02))
    sl = params.get("stop_loss_pct", getattr(args, "stop_loss_pct", 0.01))
    
    # 冷却参数
    cd_loss = params.get("cooldown_bars_after_loss", args.cooldown_bars_after_loss)
    cd_sl = params.get("cooldown_bars_after_stop_loss", args.cooldown_bars_after_stop_loss)
    max_sl = params.get("max_consecutive_stop_losses", args.max_consecutive_stop_losses)
    cd_consec = params.get("cooldown_bars_after_consecutive_stop_losses", args.cooldown_bars_after_consecutive_stop_losses)
    cd_scope = params.get("cooldown_scope", args.cooldown_scope)

    bt = Backtester(
        symbol=symbol,
        interval=interval,
        limit=len(df),
        params=params,
        initial_balance=getattr(args, "initial_balance", 1000.0),
        fee_rate=args.fee_rate,
        slippage_bps=args.slippage_bps,
        allow_short=not getattr(args, "no_short", False),
        export_trades=False,
        enable_tp_sl=args.enable_tp_sl,
        take_profit_pct=tp,
        stop_loss_pct=sl,
        same_bar_policy=args.same_bar_policy,
        enable_cooldown=args.enable_cooldown,
        cooldown_bars_after_loss=cd_loss,
        cooldown_bars_after_stop_loss=cd_sl,
        max_consecutive_stop_losses=max_sl,
        cooldown_bars_after_consecutive_stop_losses=cd_consec,
        cooldown_scope=cd_scope,
    )
    return bt.run_on_dataframe(df.copy())


def select_best_params(
    train_df: pd.DataFrame,
    *,
    symbol: str,
    interval: str,
    args: argparse.Namespace,
    short_windows: list[int],
    long_windows: list[int],
    buy_thresholds: list[float],
    sell_thresholds: list[float],
    tp_pcts: list[float],
    sl_pcts: list[float],
) -> tuple[dict[str, Any], BacktestResult]:
    candidates: list[tuple[dict[str, Any], BacktestResult]] = []
    
    # 冷却参数扫描列表
    cd_sl_list = _parse_list(args.cooldown_bars_after_stop_loss_list, int) if args.cooldown_bars_after_stop_loss_list else [args.cooldown_bars_after_stop_loss]
    max_sl_list = _parse_list(args.max_consecutive_stop_losses_list, int) if args.max_consecutive_stop_losses_list else [args.max_consecutive_stop_losses]
    cd_consec_list = _parse_list(args.cooldown_bars_after_consecutive_stop_losses_list, int) if args.cooldown_bars_after_consecutive_stop_losses_list else [args.cooldown_bars_after_consecutive_stop_losses]
    cd_scopes_list = _parse_list(args.cooldown_scopes, str) if args.cooldown_scopes else [args.cooldown_scope]

    engine = IndicatorEngine()
    
    combos = list(itertools.product(
        short_windows, long_windows, buy_thresholds, sell_thresholds, 
        tp_pcts, sl_pcts, 
        cd_sl_list, max_sl_list, cd_consec_list, cd_scopes_list
    ))
    
    logger.info(f"Scanning {len(combos)} combinations for Window...")
    
    for s, l, b, sell, tp, sl, c_sl, m_sl, c_con, c_scope in combos:
        if s >= l or b >= sell: continue
        if tp > 0 and sl > 0 and tp <= sl: continue
            
        params = {
            "short_window": s, "long_window": l, "rsi_period": args.rsi_period,
            "buy_threshold": b, "sell_threshold": sell,
            "take_profit_pct": tp, "stop_loss_pct": sl,
            "cooldown_bars_after_stop_loss": c_sl,
            "max_consecutive_stop_losses": m_sl,
            "cooldown_bars_after_consecutive_stop_losses": c_con,
            "cooldown_scope": c_scope
        }
        
        enriched = engine.enrich_indicators(train_df.copy(), params=params)
        res = run_backtest_slice(enriched, symbol=symbol, interval=interval, params=params, args=args)
        candidates.append((params, res))
        
    if not candidates:
        raise RuntimeError("no valid parameter combinations")
    
    # 评分规则：
    # 1. PF >= 1.1 
    # 2. Trades >= 30
    # 3. Net PnL > 0
    # 4. Max DD% 越低越好
    # 5. Sharpe 越高越好
    # 6. Max Consecutive Losses 越低越好
    
    def score_key(item):
        p, r = item
        # 布尔权重
        pf_ok = 1 if r.profit_factor >= 1.1 else 0
        trades_ok = 1 if r.trade_count >= 30 else 0
        pnl_ok = 1 if r.net_pnl > 0 else 0
        
        return (
            pf_ok, 
            trades_ok, 
            pnl_ok, 
            -r.max_drawdown_pct, 
            r.sharpe_ratio, 
            -r.max_consecutive_losses
        )

    candidates.sort(key=score_key, reverse=True)
    best_p, best_r = candidates[0]
    
    # 标记状态
    if best_r.profit_factor < 1.1 or best_r.trade_count < 30 or best_r.net_pnl <= 0:
        if getattr(args, "allow_fallback", False):
            best_p["window_status"] = "FALLBACK_PARAM"
        else:
            best_p["window_status"] = "NO_VALID_PARAM"
    else:
        best_p["window_status"] = "SUCCESS"
        
    return best_p, best_r


def run_walk_forward(args: argparse.Namespace) -> list[dict[str, Any]]:
    reports_dir = BASE_DIR / "reports"
    reports_dir.mkdir(exist_ok=True)

    # 初始化 Backtester 用于拉取数据
    base = Backtester(
        symbol=args.symbol, interval=args.interval, limit=args.limit, params={},
        data_source=args.data_source, start=args.start, end=args.end
    )
    df = base.fetch_historical_data()
    if df.empty:
        print(f"❌ 无法获取 {args.symbol} 的历史数据，请检查数据源 {args.data_source} 或本地存储。")
        raise RuntimeError("failed to fetch historical data")

    short_windows = _parse_list(args.short_windows, int)
    long_windows = _parse_list(args.long_windows, int)
    buy_thresholds = _parse_list(args.buy_thresholds, float)
    sell_thresholds = _parse_list(args.sell_thresholds, float)
    tp_pcts = _parse_list(args.take_profit_pcts, float)
    sl_pcts = _parse_list(args.stop_loss_pcts, float)

    rows: list[dict[str, Any]] = []
    window_id = 1
    start_idx = 0
    engine = IndicatorEngine()

    while start_idx + args.train_bars + args.test_bars <= len(df):
        train = df.iloc[start_idx : start_idx + args.train_bars].copy()
        test = df.iloc[start_idx + args.train_bars : start_idx + args.train_bars + args.test_bars].copy()
        
        # 获取可读日期 (北京时间 UTC+8)
        t_start_readable = _format_datetime(train.iloc[0])
        t_end_readable = _format_datetime(train.iloc[-1])
        s_start_readable = _format_datetime(test.iloc[0])
        s_end_readable = _format_datetime(test.iloc[-1])

        logger.info(f"Processing Window {window_id} | Train: {t_start_readable} ~ {t_end_readable} | Test: {s_start_readable} ~ {s_end_readable}")
        
        # 1. 训练阶段：寻找最优参数
        params, train_res = select_best_params(
            train, symbol=args.symbol, interval=args.interval, args=args,
            short_windows=short_windows, long_windows=long_windows,
            buy_thresholds=buy_thresholds, sell_thresholds=sell_thresholds,
            tp_pcts=tp_pcts, sl_pcts=sl_pcts,
        )
        
        status = params.get("window_status", "SUCCESS")
        test_res = None
        overfit_warning = False

        if status == "NO_VALID_PARAM":
            logger.warning(f"Window {window_id} | No valid parameters found in Train. Skipping Test.")
        else:
            # 2. 测试阶段：验证参数表现
            test_enriched = engine.enrich_indicators(test.copy(), params=params)
            test_res = run_backtest_slice(test_enriched, symbol=args.symbol, interval=args.interval, params=params, args=args)
            
            # 3. 过拟合判断
            if train_res.profit_factor > 1.2 and test_res.profit_factor < 1.0: overfit_warning = True
            if train_res.total_return_pct > 0 and test_res.total_return_pct < 0: overfit_warning = True
            if test_res.trade_count < 10: overfit_warning = True
            if test_res.max_drawdown_pct > 25.0: overfit_warning = True
            
        rows.append({
            "window_id": window_id,
            "window_status": params.get("window_status", "SUCCESS"),
            "train_start_time": t_start_readable,
            "train_end_time": t_end_readable,
            "test_start_time": s_start_readable,
            "test_end_time": s_end_readable,
            "train_start_ts": _get_raw_ts(train.iloc[0]),
            "train_end_ts": _get_raw_ts(train.iloc[-1]),
            "test_start_ts": _get_raw_ts(test.iloc[0]),
            "test_end_ts": _get_raw_ts(test.iloc[-1]),
            "symbol": args.symbol,
            "interval": args.interval,
            "selected_short_window": params["short_window"],
            "selected_long_window": params["long_window"],
            "selected_buy_threshold": params["buy_threshold"],
            "selected_sell_threshold": params["sell_threshold"],
            "selected_take_profit_pct": params.get("take_profit_pct", 0.0),
            "selected_stop_loss_pct": params.get("stop_loss_pct", 0.0),
            "selected_cooldown_scope": params.get("cooldown_scope", args.cooldown_scope),
            "selected_cooldown_bars_after_stop_loss": params.get("cooldown_bars_after_stop_loss", args.cooldown_bars_after_stop_loss),
            "selected_max_consecutive_stop_losses": params.get("max_consecutive_stop_losses", args.max_consecutive_stop_losses),
            "selected_cooldown_bars_after_consecutive_stop_losses": params.get("cooldown_bars_after_consecutive_stop_losses", args.cooldown_bars_after_consecutive_stop_losses),
            "train_total_return_pct": train_res.total_return_pct,
            "train_profit_factor": train_res.profit_factor,
            "train_max_drawdown_pct": train_res.max_drawdown_pct,
            "train_sharpe_ratio": train_res.sharpe_ratio,
            "train_total_trades": train_res.trade_count,
            "train_net_pnl": train_res.net_pnl,
            "test_total_return_pct": test_res.total_return_pct if test_res else None,
            "test_profit_factor": test_res.profit_factor if test_res else None,
            "test_max_drawdown_pct": test_res.max_drawdown_pct if test_res else None,
            "test_sharpe_ratio": test_res.sharpe_ratio if test_res else None,
            "test_total_trades": test_res.trade_count if test_res else None,
            "test_net_pnl": test_res.net_pnl if test_res else None,
            "overfit_warning": overfit_warning,
        })
        window_id += 1
        start_idx += args.step_bars

    # 保存结果
    if rows:
        detail_path = reports_dir / f"walk_forward_{args.symbol}_{args.interval}.csv"
        df_rows = pd.DataFrame(rows)
        df_rows.to_csv(detail_path, index=False)
        
        # 中文汇总输出
        print("\n" + "="*110)
        print(f"  Walk-Forward 滚动优化验证汇总 | {args.symbol} | {args.interval} | 北京时间")
        print("="*110)
        
        valid_rows = [r for r in rows if r["window_status"] == "SUCCESS"]
        fallback_rows = [r for r in rows if r["window_status"] == "FALLBACK_PARAM"]
        no_valid_rows = [r for r in rows if r["window_status"] == "NO_VALID_PARAM"]
        
        # 统计指标 (仅包含 SUCCESS 窗口)
        success_ret = sum(r["test_total_return_pct"] for r in valid_rows if r["test_total_return_pct"] is not None)
        success_pf = sum(r["test_profit_factor"] for r in valid_rows if r["test_profit_factor"] is not None) / len(valid_rows) if valid_rows else 0
        success_dd = sum(r["test_max_drawdown_pct"] for r in valid_rows if r["test_max_drawdown_pct"] is not None) / len(valid_rows) if valid_rows else 0
        
        # 统计指标 (包含 FALLBACK 窗口)
        total_rows_with_data = [r for r in rows if r["test_total_return_pct"] is not None]
        total_test_ret = sum(r["test_total_return_pct"] for r in total_rows_with_data)
        avg_test_pf = sum(r["test_profit_factor"] for r in total_rows_with_data) / len(total_rows_with_data) if total_rows_with_data else 0
        avg_test_dd = sum(r["test_max_drawdown_pct"] for r in total_rows_with_data) / len(total_rows_with_data) if total_rows_with_data else 0
        
        negative_test_rows = [r for r in total_rows_with_data if r["test_total_return_pct"] < 0]
        overfit_rows = [r for r in total_rows_with_data if r["overfit_warning"]]
        
        print(f"  {'窗口':<4} {'测试区间':<35} {'测试收益%':<10} {'测试PF':<8} {'状态':<15} {'过拟合':<6}")
        print("-" * 110)
        for r in rows:
            of_str = "⚠️" if r["overfit_warning"] else "✅"
            t_range = f"{r['test_start_time']} ~ {r['test_end_time']}"
            ret_str = f"{r['test_total_return_pct']:<10.2f}" if r["test_total_return_pct"] is not None else f"{'N/A':<10}"
            pf_str = f"{r['test_profit_factor']:<8.2f}" if r["test_profit_factor"] is not None else f"{'N/A':<8}"
            print(f"  {r['window_id']:<4} {t_range:<35} {ret_str} {pf_str} {r['window_status']:<15} {of_str:<6}")
        
        print("-" * 110)
        print(f"  窗口总数: {len(rows)} | 优化成功: {len(valid_rows)} | 回退窗口: {len(fallback_rows)} | 无效窗口: {len(no_valid_rows)}")
        print(f"  [仅优化成功] 累计收益: {success_ret:.2f}% | 平均 PF: {success_pf:.2f} | 平均回撤: {success_dd:.2f}%")
        print(f"  [包含回退项] 累计收益: {total_test_ret:.2f}% | 平均 PF: {avg_test_pf:.2f} | 负收益窗口: {len(negative_test_rows)}")
        
        if total_rows_with_data:
            best_win = max(total_rows_with_data, key=lambda x: x["test_total_return_pct"])
            worst_win = min(total_rows_with_data, key=lambda x: x["test_total_return_pct"])
            print(f"  最佳测试窗口: Window {best_win['window_id']} ({best_win['test_total_return_pct']:.2f}%)")
            print(f"  最差测试窗口: Window {worst_win['window_id']} ({worst_win['test_total_return_pct']:.2f}%)")
        
        # 总体结论逻辑 (基于包含回退的数据)
        conclusion = "A. 失败 ❌"
        if total_rows_with_data:
            neg_pct = len(negative_test_rows) / len(total_rows_with_data)
            if total_test_ret > 0 and avg_test_pf >= 1.05 and neg_pct <= 0.4: conclusion = "B. 弱候选 ⚠️"
            if total_test_ret > 0 and avg_test_pf >= 1.1 and avg_test_dd <= 25 and neg_pct <= 0.3: conclusion = "C. 候选 🆗"
            if total_test_ret > 0 and avg_test_pf >= 1.2 and avg_test_dd <= 20 and neg_pct <= 0.25: conclusion = "D. 较优候选 ✅"
            
        print(f"  总体结论:       {conclusion}")
        print("="*110 + "\n")


    return rows


def _parse_bool(value: str) -> bool:
    if isinstance(value, bool):
        return value
    return value.lower() in ("true", "1", "t", "y", "yes")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Walk-forward strategy validation")
    parser.add_argument("--symbol", default="ETHUSDT")
    parser.add_argument("--interval", default="15m")
    parser.add_argument("--limit", type=int, default=3000)
    parser.add_argument("--start", type=str, default="2024-01-01", help="开始日期")
    parser.add_argument("--end", type=str, default="2026-12-31", help="结束日期")
    parser.add_argument("--data_source", default="local", help="数据源: local, binance, auto")
    parser.add_argument("--initial_balance", type=float, default=1000.0)
    
    parser.add_argument("--train_bars", type=int, default=1000)
    parser.add_argument("--test_bars", type=int, default=500)
    parser.add_argument("--step_bars", type=int, default=500)
    
    # 滚动优化设置
    parser.add_argument("--allow_fallback", type=_parse_bool, default=False, help="当训练集无达标参数时，是否使用最佳回退参数继续测试")

    # 策略扫描参数
    parser.add_argument("--short_windows", default="5,9,12")
    parser.add_argument("--long_windows", default="21,30,50")
    parser.add_argument("--buy_thresholds", default="35,40,45")
    parser.add_argument("--sell_thresholds", default="55,60,65")
    parser.add_argument("--rsi_period", type=int, default=14)
    
    # 止盈止损参数
    parser.add_argument("--enable_tp_sl", type=str, default="false", help="是否启用止盈止损")
    parser.add_argument("--take_profit_pcts", default="0.0,0.02,0.035")
    parser.add_argument("--stop_loss_pcts", default="0.0,0.01,0.015")
    parser.add_argument("--same_bar_policy", default="conservative", help="同K线撮合策略: conservative/optimistic")

    # 冷却机制参数 (单值)
    parser.add_argument("--enable_cooldown", type=str, default="false")
    parser.add_argument("--cooldown_bars_after_loss", type=int, default=0)
    parser.add_argument("--cooldown_bars_after_stop_loss", type=int, default=12)
    parser.add_argument("--max_consecutive_stop_losses", type=int, default=3)
    parser.add_argument("--cooldown_bars_after_consecutive_stop_losses", type=int, default=24)
    parser.add_argument("--cooldown_scope", default="symbol")

    # 冷却扫描参数 (列表)
    parser.add_argument("--cooldown_bars_after_stop_loss_list", default=None)
    parser.add_argument("--max_consecutive_stop_losses_list", default=None)
    parser.add_argument("--cooldown_bars_after_consecutive_stop_losses_list", default=None)
    parser.add_argument("--cooldown_scopes", default=None)

    parser.add_argument("--fee_rate", type=float, default=0.0004)
    parser.add_argument("--slippage_bps", type=float, default=2.0)
    parser.add_argument("--no_short", action="store_true", help="禁用做空")
    
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    
    # 转换布尔值
    args.enable_tp_sl = str(args.enable_tp_sl).lower() == "true"
    args.enable_cooldown = str(args.enable_cooldown).lower() == "true"
    
    rows = run_walk_forward(args)
    if rows:
        print({"windows": len(rows), "report": f"reports/walk_forward_{args.symbol}_{args.interval}.csv"})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

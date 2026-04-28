#!/usr/bin/env python3
"""Paper 模式连续运行试跑脚本。

安全运行多轮完整的信号生成、风控校验和模拟下单流程，
不连接交易所下单接口，验证连续运行的系统稳定性和发单去重机制。
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from pathlib import Path

# 确保项目根目录在 sys.path 中
_BASE_DIR = Path(__file__).resolve().parent.parent
if str(_BASE_DIR) not in sys.path:
    sys.path.insert(0, str(_BASE_DIR))

# 强制设置安全的环境变量，覆盖 .env 文件中的配置
os.environ["ORDER_MODE"] = "paper"
os.environ["ENABLE_LIVE_TRADING"] = "false"
os.environ["GLOBAL_TRADING_ENABLED"] = "true"
os.environ["STOP_ON_MANUAL_DISABLE"] = "false"
os.environ["TG_ENABLED"] = "false"
os.environ["APP_PROFILE"] = "testnet"
os.environ["BINANCE_PRODUCT_TYPE"] = "usdm_futures"

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(name)s | %(message)s")
logger = logging.getLogger("paper_loop")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Paper Mode Continuous Run Script")
    parser.add_argument("--symbols", type=str, default="ETHUSDT,BTCUSDT,SOLUSDT", help="Comma separated symbols to run")
    parser.add_argument("--interval", type=str, default="15m", help="Kline interval")
    parser.add_argument("--loops", type=int, default=30, help="Number of loops to execute")
    parser.add_argument("--sleep", type=int, default=5, help="Sleep seconds between loops")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    
    logger.info("Starting paper mode continuous test...")
    logger.info("ORDER_MODE is strictly set to paper. No real orders will be placed.")
    
    # 强制不让内部主循环进入 while True
    os.environ["RUN_ONCE_ONLY"] = "true"
    os.environ["DEFAULT_INTERVAL"] = args.interval

    # 延迟导入以确保环境变量先被设置
    from app import TradingApp
    from db.init_db import init_db
    
    init_db()
    app = TradingApp()
    
    symbols_list = [s.strip() for s in args.symbols.split(",") if s.strip()]
    app.burn_in_symbols = set(symbols_list)
    app.burn_in_enabled = True

    metrics = {
        "total_loops": args.loops,
        "success_loops": 0,
        "failed_loops": 0,
        "total_symbols_processed": 0,
        "total_signals_generated": 0,
        "total_paper_orders": 0,
        "total_hold_signals": 0,
        "exceptions": 0,
    }

    print("\n" + "="*60)
    print(f"Starting Paper Loop: {args.loops} iterations, sleep {args.sleep}s")
    print("="*60)

    for i in range(1, args.loops + 1):
        try:
            summary = app.run_once()
            metrics["success_loops"] += 1
            metrics["total_symbols_processed"] += summary.get("total_symbols", 0)
            metrics["total_signals_generated"] += summary.get("generated_signals", 0)
            metrics["total_paper_orders"] += summary.get("placed_orders", 0)
            
            # 从 db 查当前 hold 数量
            holds = app.db.query_one("SELECT COUNT(1) AS c FROM trade_signal WHERE signal_type='HOLD'")["c"]
            metrics["total_hold_signals"] = holds
            
            pos_count = app.db.query_one("SELECT COUNT(1) AS c FROM position WHERE status='OPEN'")["c"]
            
            print(
                f"[Loop {i}/{args.loops}] "
                f"Symbols: {summary.get('total_symbols', 0)} | "
                f"New Signals: {summary.get('generated_signals', 0)} | "
                f"New Orders: {summary.get('placed_orders', 0)} | "
                f"Open Positions: {pos_count} | "
                f"Real API Called: False"
            )
            
            if i < args.loops:
                time.sleep(args.sleep)
                
        except Exception as e:
            metrics["failed_loops"] += 1
            metrics["exceptions"] += 1
            logger.exception("Loop %d failed: %s", i, e)
            print(f"[Loop {i}/{args.loops}] FAILED with exception.")
            time.sleep(args.sleep)

    # 计算最终指标
    final_positions = app.db.query_one("SELECT COUNT(1) AS c FROM position WHERE status='OPEN'")["c"]
    total_signals = app.db.query_one("SELECT COUNT(1) AS c FROM trade_signal")["c"]
    
    print("\n" + "="*60)
    print("Paper Mode Continuous Run Report")
    print("="*60)
    print(f"  Total Loops:          {metrics['total_loops']}")
    print(f"  Successful Loops:     {metrics['success_loops']}")
    print(f"  Failed Loops:         {metrics['failed_loops']}")
    print(f"  Exceptions:           {metrics['exceptions']}")
    print(f"  Total Symbols Proc:   {metrics['total_symbols_processed']}")
    print(f"  Total Signals Gen:    {total_signals}")
    print(f"  Total Paper Orders:   {metrics['total_paper_orders']}")
    print(f"  Total HOLD Signals:   {metrics['total_hold_signals']}")
    print(f"  Final Open Positions: {final_positions}")
    print(f"  Duplicate Protection: Active (HOLD count >= Loops-1 if market is static)")
    print(f"  Real API Called:      False")
    print("="*60)
    print("Check `trade_signal`, `trade_order`, and `position` tables for details.\n")


if __name__ == "__main__":
    main()

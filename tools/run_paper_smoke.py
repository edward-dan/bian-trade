#!/usr/bin/env python3
"""Paper 模式端到端试跑脚本。

安全运行一轮完整的信号生成、风控校验和模拟下单流程，
不连接交易所下单接口，仅在本地数据库生成模拟订单和持仓记录。
"""
from __future__ import annotations

import logging
import os
import sys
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
os.environ["RUN_ONCE_ONLY"] = "true"
os.environ["TG_ENABLED"] = "false"
os.environ["APP_PROFILE"] = "testnet"
os.environ["BINANCE_PRODUCT_TYPE"] = "usdm_futures"

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(name)s | %(message)s")
logger = logging.getLogger("paper_smoke")


def main() -> None:
    logger.info("Starting paper mode smoke test...")
    logger.info("ORDER_MODE is strictly set to paper. No real orders will be placed.")

    # 延迟导入以确保环境变量先被设置
    from app import TradingApp
    from db.init_db import init_db
    
    # 确保数据库初始化
    init_db()

    app = TradingApp()
    
    # 为了保证执行速度和安全，仅启用少量交易对
    if not app.burn_in_symbols:
        app.burn_in_symbols = {"ETHUSDT", "BTCUSDT"}
    app.burn_in_enabled = True

    try:
        summary = app.run_once()
        
        print("\n" + "="*50)
        print("Paper Mode Smoke Test Report")
        print("="*50)
        print(f"  Processed Symbols:  {summary.get('total_symbols', 0)}")
        print(f"  Generated Signals:  {summary.get('generated_signals', 0)}")
        print(f"  Saved Signals:      {summary.get('saved_signals', 0)}")
        print(f"  Paper Orders:       {summary.get('placed_orders', 0)}")
        print(f"  Applied Positions:  {summary.get('applied_positions', 0)}")
        print(f"  Real API Called:    False")
        print("="*50)
        print("Check `trade_signal`, `trade_order`, and `position` tables in the database for details.\n")
        
    except Exception as e:
        logger.exception("Paper smoke test failed: %s", e)
        sys.exit(1)


if __name__ == "__main__":
    main()

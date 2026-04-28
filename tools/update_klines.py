#!/usr/bin/env python3
import argparse
import logging
import sys
import time
from datetime import timezone
from pathlib import Path

import pandas as pd

# 确保项目根目录在 sys.path 中
_BASE_DIR = Path(__file__).resolve().parent.parent
if str(_BASE_DIR) not in sys.path:
    sys.path.insert(0, str(_BASE_DIR))

from repositories.market_data_repository import MarketDataRepository
from tools.download_klines import download_api_range

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(name)s | %(message)s")
logger = logging.getLogger("update_klines")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--market", default="futures_um")
    parser.add_argument("--symbols", required=True)
    parser.add_argument("--intervals", required=True)
    parser.add_argument("--lookback_days", type=int, default=7)
    parser.add_argument("--mode", choices=["api"], default="api")
    
    args = parser.parse_args()
    symbols = [s.strip().upper() for s in args.symbols.split(",")]
    intervals = [i.strip() for i in args.intervals.split(",")]
    
    repo = MarketDataRepository()
    
    end_dt = pd.Timestamp.now(tz="UTC")
    end_ts = int(end_dt.timestamp() * 1000)
    
    for symbol in symbols:
        for interval in intervals:
            # 确定起点
            start_dt = end_dt - pd.Timedelta(days=args.lookback_days)
            start_ts = int(start_dt.timestamp() * 1000)
            
            # 尝试加载这段时间的数据，找到最大时间
            try:
                df = repo.load_klines(symbol, interval, start_ts, end_ts, args.market)
                if not df.empty:
                    last_ts = int(df["open_time"].max())
                    # 从最后一条之后开始拉取
                    start_ts = last_ts + 1
            except FileNotFoundError:
                pass
                
            if start_ts >= end_ts:
                logger.info(f"[{symbol} - {interval}] Local data is up to date.")
                continue
                
            logger.info(f"[{symbol} - {interval}] Updating from {pd.to_datetime(start_ts, unit='ms', utc=True)}")
            
            fetched = download_api_range(symbol, interval, start_ts, end_ts, repo, args.market)
            logger.info(f"[{symbol} - {interval}] Updated {fetched} rows.")

if __name__ == "__main__":
    main()

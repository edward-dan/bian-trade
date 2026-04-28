#!/usr/bin/env python3
import argparse
import logging
import sys
from pathlib import Path

import pandas as pd

# 确保项目根目录在 sys.path 中
_BASE_DIR = Path(__file__).resolve().parent.parent
if str(_BASE_DIR) not in sys.path:
    sys.path.insert(0, str(_BASE_DIR))

from repositories.market_data_repository import MarketDataRepository

logging.basicConfig(level=logging.INFO, format="%(message)s")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--market", default="futures_um")
    parser.add_argument("--symbol", required=True)
    parser.add_argument("--interval", required=True)
    
    args = parser.parse_args()
    symbol = args.symbol.upper()
    
    repo = MarketDataRepository()
    
    # 查找可用文件
    available = repo.list_available_data(symbol=symbol, interval=args.interval, market=args.market)
    
    if not available:
        print(f"No local data found for {symbol} {args.interval} in market {args.market}.")
        return
        
    info = available[0]
    print(f"Directory: {info['dir']}")
    print(f"Total Months (Files): {info['file_count']}")
    print(f"Months: {', '.join(info['months'])}")
    
    # 获取最早和最晚的月份进行加载以便查看
    start_ym = info['months'][0]
    end_ym = info['months'][-1]
    
    start_ts = int(pd.to_datetime(start_ym, format="%Y-%m", utc=True).timestamp() * 1000)
    # The end of the end month
    end_ts = int((pd.to_datetime(end_ym, format="%Y-%m", utc=True) + pd.DateOffset(months=1)).timestamp() * 1000) - 1
    
    try:
        df = repo.load_klines(symbol, args.interval, start_ts, end_ts, args.market)
        
        print("\n--- Data Summary ---")
        print(f"Total Rows: {len(df)}")
        if not df.empty:
            print(f"Earliest Time: {pd.to_datetime(df['open_time'].iloc[0], unit='ms', utc=True)}")
            print(f"Latest Time: {pd.to_datetime(df['open_time'].iloc[-1], unit='ms', utc=True)}")
            
            v_res = repo.verify_klines(df, args.interval)
            print(f"Verification Status: {v_res.get('status')}")
            if v_res.get("status") == "failed":
                print(f"Reason: {v_res.get('reason')}")
            
            missing = repo.get_missing_ranges(symbol, args.interval, df["open_time"].iloc[0], df["open_time"].iloc[-1], args.market)
            if missing:
                print("\nMissing Ranges:")
                for st, et in missing:
                    print(f"  {pd.to_datetime(st, unit='ms', utc=True)} to {pd.to_datetime(et, unit='ms', utc=True)}")
            else:
                print("\nNo Missing Ranges within the data bounds.")
                
    except Exception as e:
        print(f"Error reading data: {e}")

if __name__ == "__main__":
    main()

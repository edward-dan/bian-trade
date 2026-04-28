#!/usr/bin/env python3
import argparse
import io
import logging
import sys
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
import requests

# 确保项目根目录在 sys.path 中
_BASE_DIR = Path(__file__).resolve().parent.parent
if str(_BASE_DIR) not in sys.path:
    sys.path.insert(0, str(_BASE_DIR))

from repositories.market_data_repository import MarketDataRepository
from exchange.binance_client import BinanceClient

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(name)s | %(message)s")
logger = logging.getLogger("download_klines")

KLINE_COLUMNS = [
    "open_time", "open", "high", "low", "close", "volume",
    "close_time", "quote_volume", "trade_count",
    "taker_buy_base_volume", "taker_buy_quote_volume", "ignore"
]

STATUS_ADDED = "added"
STATUS_SKIPPED_EXISTING = "skipped_existing"
STATUS_SKIPPED_NOT_AVAILABLE = "skipped_not_available"
STATUS_FAILED_PARSE = "failed_parse"
STATUS_FAILED_NETWORK = "failed_network"


def parse_binance_kline_csv(
    csv_bytes_or_file: bytes | bytearray | io.BytesIO | Any,
    symbol: str = "",
    interval: str = "",
    source: str = "bulk",
) -> pd.DataFrame:
    """Parse Binance bulk kline CSV with or without header row."""
    raw_df = pd.read_csv(csv_bytes_or_file, header=None, dtype=str)
    if raw_df.empty:
        return pd.DataFrame(
            columns=[
                "symbol", "interval", "open_time", "open_time_dt", "open", "high",
                "low", "close", "volume", "close_time", "quote_volume", "trade_count",
                "taker_buy_base_volume", "taker_buy_quote_volume", "source", "downloaded_at",
            ]
        )

    first_cell = str(raw_df.iloc[0, 0]).strip().lower()
    if first_cell == "open_time":
        raw_df = raw_df.iloc[1:].reset_index(drop=True)

    if raw_df.shape[1] < len(KLINE_COLUMNS):
        raise ValueError(f"Unexpected Binance kline CSV column count: {raw_df.shape[1]}")

    raw_df = raw_df.iloc[:, : len(KLINE_COLUMNS)].copy()
    raw_df.columns = KLINE_COLUMNS
    raw_df = raw_df.drop(columns=["ignore"], errors="ignore")

    numeric_int_cols = ["open_time", "close_time", "trade_count"]
    numeric_float_cols = [
        "open", "high", "low", "close", "volume", "quote_volume",
        "taker_buy_base_volume", "taker_buy_quote_volume",
    ]

    for col in numeric_int_cols:
        raw_df[col] = pd.to_numeric(raw_df[col], errors="raise").astype("int64")
    for col in numeric_float_cols:
        raw_df[col] = pd.to_numeric(raw_df[col], errors="raise").astype(float)

    raw_df.insert(0, "interval", interval)
    raw_df.insert(0, "symbol", symbol.upper() if symbol else "")
    raw_df["open_time_dt"] = pd.to_datetime(raw_df["open_time"], unit="ms", utc=True)
    raw_df["source"] = source
    raw_df["downloaded_at"] = datetime.now(timezone.utc).isoformat()

    ordered_cols = [
        "symbol", "interval", "open_time", "open_time_dt", "open", "high",
        "low", "close", "volume", "close_time", "quote_volume", "trade_count",
        "taker_buy_base_volume", "taker_buy_quote_volume", "source", "downloaded_at",
    ]
    return raw_df[ordered_cols].sort_values("open_time").reset_index(drop=True)


def download_bulk_monthly(symbol: str, interval: str, ym: str, overwrite: bool, repo: MarketDataRepository, market: str) -> str:
    """从 Binance Vision 下载单个月份的数据并保存到本地"""
    base_url = f"https://data.binance.vision/data/futures/um/monthly/klines/{symbol}/{interval}/{symbol}-{interval}-{ym}.zip"
    
    # 检查是否已存在
    fpath = repo._get_file_path(symbol, interval, market, ym)
    if fpath.exists() and not overwrite:
        logger.debug(f"File {fpath} exists. Skipping.")
        return STATUS_SKIPPED_EXISTING

    logger.info(f"Downloading bulk data from {base_url}")
    try:
        resp = requests.get(base_url, timeout=30)
        if resp.status_code == 404:
            logger.warning(f"Monthly data not available for {symbol} {interval} {ym}; skipped.")
            return STATUS_SKIPPED_NOT_AVAILABLE
        resp.raise_for_status()
    except requests.RequestException as e:
        logger.error(f"Network failed for {ym}: {e}")
        return STATUS_FAILED_NETWORK

    try:
        with zipfile.ZipFile(io.BytesIO(resp.content)) as z:
            csv_filename = z.namelist()[0]
            with z.open(csv_filename) as f:
                df = parse_binance_kline_csv(
                    f,
                    symbol=symbol,
                    interval=interval,
                    source="bulk",
                )
                
        repo.save_klines(df, symbol, interval, market)
        return STATUS_ADDED
    except Exception as e:
        logger.error(f"Failed to parse or save {ym}: {e}")
        return STATUS_FAILED_PARSE

def download_api_range(symbol: str, interval: str, start_ts: int, end_ts: int, repo: MarketDataRepository, market: str) -> int:
    """使用 API 补齐缺失数据"""
    client = BinanceClient()
    current_ts = start_ts
    total_fetched = 0
    limit = 1000

    while current_ts < end_ts:
        logger.info(f"API fetching {symbol} from {pd.to_datetime(current_ts, unit='ms')}")
        try:
            # get_klines might not accept start/end directly via the wrapper unless modified,
            # Let's use the raw requests if the wrapper doesn't support start/end time.
            # wait, BinanceClient get_klines usually does. Let's see.
            # Usually we pass startTime and endTime
            klines = client.futures_klines(
                symbol=symbol, interval=interval, limit=limit, startTime=current_ts, endTime=end_ts
            )
            
            if not klines:
                break
                
            df = pd.DataFrame(klines, columns=KLINE_COLUMNS)
            df = parse_binance_kline_csv(
                io.StringIO(df.to_csv(index=False, header=True)),
                symbol=symbol,
                interval=interval,
                source="api",
            )
            repo.save_klines(df, symbol, interval, market)
            total_fetched += len(df)
            
            # Update current_ts to the last close_time + 1
            last_close = int(klines[-1][6])
            if last_close >= end_ts or len(klines) < limit:
                break
                
            current_ts = last_close + 1
            time.sleep(0.5) # rate limit friendly
            
        except Exception as e:
            logger.error(f"API download failed at {current_ts}: {e}")
            time.sleep(5)
            # Try again
    return total_fetched

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--market", default="futures_um")
    parser.add_argument("--symbols", required=True)
    parser.add_argument("--interval", required=True)
    parser.add_argument("--start", required=True, help="YYYY-MM-DD")
    parser.add_argument("--end", required=True, help="YYYY-MM-DD")
    parser.add_argument("--storage", default="parquet")
    parser.add_argument("--mode", choices=["bulk", "api"], default="bulk")
    parser.add_argument("--overwrite", type=str, default="false")
    parser.add_argument("--verify", type=str, default="true")
    
    args = parser.parse_args()
    
    symbols = [s.strip().upper() for s in args.symbols.split(",")]
    overwrite = args.overwrite.lower() == "true"
    verify = args.verify.lower() == "true"
    
    start_dt = pd.to_datetime(args.start, utc=True)
    end_dt = pd.to_datetime(args.end, utc=True)
    
    repo = MarketDataRepository()
    
    total_symbols = len(symbols)
    total_months = 0
    summary = {
        STATUS_ADDED: 0,
        STATUS_SKIPPED_EXISTING: 0,
        STATUS_SKIPPED_NOT_AVAILABLE: 0,
        STATUS_FAILED_PARSE: 0,
        STATUS_FAILED_NETWORK: 0,
    }
    
    if args.mode == "bulk":
        # Generate list of YYYY-MM
        months = pd.date_range(start=start_dt.replace(day=1), end=end_dt, freq="MS")
        total_months = len(months) * total_symbols
        current_month_start = pd.Timestamp(datetime.now(timezone.utc)).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        if end_dt >= current_month_start:
            logger.warning(
                "当前月份的 monthly 文件可能尚未发布，如需补齐最近数据，请运行：\n"
                "python3 tools/update_klines.py --market futures_um --symbols %s --intervals %s --lookback_days 30 --mode api",
                args.symbols,
                args.interval,
            )
        
        for symbol in symbols:
            for dt in months:
                ym = dt.strftime("%Y-%m")
                status = download_bulk_monthly(symbol, args.interval, ym, overwrite, repo, args.market)
                summary[status] = summary.get(status, 0) + 1
                    
    elif args.mode == "api":
        start_ts = int(start_dt.timestamp() * 1000)
        end_ts = int(end_dt.timestamp() * 1000)
        for symbol in symbols:
            try:
                # Use missing ranges
                ranges = [(start_ts, end_ts)]
                if not overwrite:
                    ranges = repo.get_missing_ranges(symbol, args.interval, start_ts, end_ts, args.market)
                    
                for st, et in ranges:
                    download_api_range(symbol, args.interval, st, et, repo, args.market)
                summary[STATUS_ADDED] += 1 # just count as 1 symbol processed
            except Exception:
                summary[STATUS_FAILED_NETWORK] += 1
                
    if verify:
        for symbol in symbols:
            try:
                df = repo.load_klines(symbol, args.interval, args.start, args.end, args.market)
                v_res = repo.verify_klines(df, args.interval)
                logger.info(f"Verification for {symbol}: {v_res}")
            except Exception as e:
                logger.error(f"Verification failed for {symbol}: {e}")

    logger.info("Download Summary:")
    logger.info(f"  Mode: {args.mode}")
    logger.info(f"  Symbols: {total_symbols}")
    logger.info(f"  Interval: {args.interval}")
    if args.mode == "bulk":
        logger.info(f"  Months targeted: {total_months}")
        logger.info(f"  added: {summary[STATUS_ADDED]}")
        logger.info(f"  skipped_existing: {summary[STATUS_SKIPPED_EXISTING]}")
        logger.info(f"  skipped_not_available: {summary[STATUS_SKIPPED_NOT_AVAILABLE]}")
        logger.info(f"  failed_parse: {summary[STATUS_FAILED_PARSE]}")
        logger.info(f"  failed_network: {summary[STATUS_FAILED_NETWORK]}")
    else:
        logger.info(f"  added: {summary[STATUS_ADDED]}")
        logger.info(f"  failed_network: {summary[STATUS_FAILED_NETWORK]}")

if __name__ == "__main__":
    main()

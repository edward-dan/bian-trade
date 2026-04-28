from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

import pandas as pd

logger = logging.getLogger("MarketDataRepository")


def _to_ms_timestamp(value: str | int | float) -> int:
    """将字符串日期或数字时间戳统一转换为毫秒时间戳。

    Args:
        value: 日期字符串（如 '2024-01-01'）或毫秒级整数时间戳。

    Returns:
        毫秒级 UTC 时间戳。
    """
    if isinstance(value, (int, float)):
        v = int(value)
        # 如果数值太小，说明是秒级时间戳
        if v < 1e12:
            return v * 1000
        return v
    return int(pd.to_datetime(value, utc=True).timestamp() * 1000)


class MarketDataRepository:
    """本地行情数据仓库。

    管理 Parquet 格式的 K 线数据，按 symbol/interval/月份 切分存储。
    """

    def __init__(self, base_dir: str | Path | None = None) -> None:
        if base_dir is None:
            root_dir = Path(__file__).resolve().parent.parent
            self.base_dir = root_dir / "data" / "market"
        else:
            self.base_dir = Path(base_dir)

    def _get_kline_dir(self, symbol: str, interval: str, market: str) -> Path:
        return self.base_dir / "binance" / market / "klines" / symbol.upper() / interval

    def _get_file_path(self, symbol: str, interval: str, market: str, year_month: str) -> Path:
        d = self._get_kline_dir(symbol, interval, market)
        d.mkdir(parents=True, exist_ok=True)
        return d / f"{year_month}.parquet"

    def save_klines(self, df: pd.DataFrame, symbol: str, interval: str, market: str = "futures_um") -> None:
        """将 K 线数据保存到本地仓库（自动按月份切分）。

        Args:
            df: 包含 open_time, open, high, low, close, volume, close_time 列的 DataFrame。
            symbol: 交易对（如 BTCUSDT）。
            interval: K 线周期（如 15m）。
            market: 市场类型（默认 futures_um）。
        """
        if df.empty:
            return

        df = df.copy()
        required_cols = ["open_time", "open", "high", "low", "close", "volume", "close_time"]
        for col in required_cols:
            if col not in df.columns:
                raise ValueError(f"DataFrame 缺少必要列 {col}")

        # 确保时间戳是毫秒数字
        if pd.api.types.is_datetime64_any_dtype(df["open_time"]):
            df["open_time"] = df["open_time"].view("int64") // 10**6
        else:
            df["open_time"] = pd.to_numeric(df["open_time"], downcast="integer")

        if pd.api.types.is_datetime64_any_dtype(df["close_time"]):
            df["close_time"] = df["close_time"].view("int64") // 10**6
        else:
            df["close_time"] = pd.to_numeric(df["close_time"], downcast="integer")

        for col in ["open", "high", "low", "close", "volume"]:
            df[col] = df[col].astype(float)

        df["_ym"] = pd.to_datetime(df["open_time"], unit="ms", utc=True).dt.strftime("%Y-%m")

        groups = df.groupby("_ym")
        for ym, group in groups:
            group = group.drop(columns=["_ym"])
            fpath = self._get_file_path(symbol, interval, market, ym)

            if fpath.exists():
                try:
                    existing_df = pd.read_parquet(fpath)
                    merged = pd.concat([existing_df, group], ignore_index=True)
                except Exception as e:
                    logger.warning(f"无法读取现有文件 {fpath}，将直接覆盖。原因: {e}")
                    merged = group
            else:
                merged = group

            merged = merged.sort_values("open_time").drop_duplicates(subset=["open_time"], keep="last")
            merged = merged.reset_index(drop=True)
            merged.to_parquet(fpath, index=False)
            logger.debug(f"Saved {len(merged)} rows to {fpath}")

    def load_klines(
        self, symbol: str, interval: str, start: str | int, end: str | int, market: str = "futures_um"
    ) -> pd.DataFrame:
        """加载本地数据。

        Args:
            symbol: 交易对。
            interval: K 线周期。
            start: 起始日期字符串或毫秒时间戳。
            end: 结束日期字符串或毫秒时间戳。
            market: 市场类型。

        Returns:
            按 open_time 排序、去重后的 DataFrame。

        Raises:
            FileNotFoundError: 本地数据目录不存在。
        """
        start_ts = _to_ms_timestamp(start)
        end_ts = _to_ms_timestamp(end)

        d = self._get_kline_dir(symbol, interval, market)
        if not d.exists():
            raise FileNotFoundError(f"未找到本地数据目录 {d}")

        start_ym = pd.to_datetime(start_ts, unit="ms", utc=True).strftime("%Y-%m")
        end_ym = pd.to_datetime(end_ts, unit="ms", utc=True).strftime("%Y-%m")

        all_files = sorted(d.glob("*.parquet"))

        dfs = []
        for f in all_files:
            ym = f.stem
            if start_ym <= ym <= end_ym:
                df = pd.read_parquet(f)
                dfs.append(df)

        if not dfs:
            return pd.DataFrame()

        merged = pd.concat(dfs, ignore_index=True)
        merged = merged.sort_values("open_time").drop_duplicates(subset=["open_time"], keep="last")

        mask = (merged["open_time"] >= start_ts) & (merged["open_time"] <= end_ts)
        merged = merged[mask].reset_index(drop=True)

        return merged

    def has_local_data(self, symbol: str, interval: str, start: str | int, end: str | int, market: str = "futures_um") -> bool:
        """检查指定范围是否有完整的本地数据。"""
        ranges = self.get_missing_ranges(symbol, interval, start, end, market)
        return len(ranges) == 0

    def get_missing_ranges(self, symbol: str, interval: str, start: str | int, end: str | int, market: str = "futures_um") -> list[tuple[int, int]]:
        """获取缺失的时间区间（毫秒级时间戳对）。

        Args:
            symbol: 交易对。
            interval: K 线周期。
            start: 起始日期字符串或毫秒时间戳。
            end: 结束日期字符串或毫秒时间戳。
            market: 市场类型。

        Returns:
            缺失区间列表，每个元素为 (start_ms, end_ms) 元组。
        """
        start_ts = _to_ms_timestamp(start)
        end_ts = _to_ms_timestamp(end)

        try:
            df = self.load_klines(symbol, interval, start_ts, end_ts, market)
        except FileNotFoundError:
            return [(start_ts, end_ts)]

        if df.empty:
            return [(start_ts, end_ts)]

        int_map = {
            "1m": 60_000, "3m": 180_000, "5m": 300_000, "15m": 900_000,
            "30m": 1800_000, "1h": 3600_000, "2h": 7200_000, "4h": 14400_000,
            "6h": 21600_000, "8h": 28800_000, "12h": 43200_000,
            "1d": 86400_000, "3d": 259200_000, "1w": 604800_000,
            "1M": 2592000_000,
        }
        step_ms = int_map.get(interval, 900_000)

        missing = []
        open_times = df["open_time"].values

        if open_times[0] > start_ts + step_ms:
            missing.append((start_ts, int(open_times[0]) - 1))

        for i in range(1, len(open_times)):
            diff = int(open_times[i]) - int(open_times[i - 1])
            if diff > step_ms * 1.5:
                missing.append((int(open_times[i - 1]) + step_ms, int(open_times[i]) - 1))

        if open_times[-1] < end_ts - step_ms:
            missing.append((int(open_times[-1]) + step_ms, end_ts))

        return missing

    def list_available_data(self, symbol: str | None = None, interval: str | None = None, market: str | None = None) -> list[dict[str, Any]]:
        """列出所有可用的本地行情数据。"""
        results = []
        base_dir = self.base_dir / "binance"
        if not base_dir.exists():
            return results

        markets = [market] if market else [m.name for m in base_dir.iterdir() if m.is_dir()]
        for m in markets:
            klines_dir = base_dir / m / "klines"
            if not klines_dir.exists():
                continue

            symbols_list = [symbol] if symbol else [s.name for s in klines_dir.iterdir() if s.is_dir()]
            for s in symbols_list:
                sym_dir = klines_dir / s
                if not sym_dir.exists():
                    continue

                intervals_list = [interval] if interval else [i.name for i in sym_dir.iterdir() if i.is_dir()]
                for iv in intervals_list:
                    int_dir = sym_dir / iv
                    if not int_dir.exists():
                        continue

                    files = list(int_dir.glob("*.parquet"))
                    if not files:
                        continue

                    results.append({
                        "market": m, "symbol": s, "interval": iv,
                        "file_count": len(files),
                        "months": [f.stem for f in sorted(files)],
                        "dir": str(int_dir)
                    })

        return results

    def verify_klines(self, df: pd.DataFrame, interval: str) -> dict[str, Any]:
        """校验 K 线数据质量。

        检查包括：open_time 非空、不重复、单调递增，OHLC > 0，
        high >= max(open,close)，low <= min(open,close)，volume >= 0，
        close_time > open_time 等。

        Args:
            df: 待校验的 DataFrame。
            interval: K 线周期。

        Returns:
            诊断结果字典，status 为 'passed' 或 'failed'。
        """
        if df.empty:
            return {"status": "failed", "reason": "empty dataframe"}

        total = len(df)

        if df["open_time"].isnull().any():
            return {"status": "failed", "reason": "null open_time"}

        # 先检查重复（即使数据是排序的，重复也不合规）
        if df["open_time"].duplicated().any():
            duplicates = int(df["open_time"].duplicated().sum())
            return {"status": "failed", "reason": f"has {duplicates} duplicate open_time"}

        if not df["open_time"].is_monotonic_increasing:
            return {"status": "failed", "reason": "open_time not monotonic increasing"}

        if (df["open"] <= 0).any() or (df["close"] <= 0).any() or (df["high"] <= 0).any() or (df["low"] <= 0).any():
            return {"status": "failed", "reason": "ohlc contains <= 0 values"}

        if (df["high"] < df[["open", "close"]].max(axis=1)).any():
            return {"status": "failed", "reason": "high < max(open, close)"}

        if (df["low"] > df[["open", "close"]].min(axis=1)).any():
            return {"status": "failed", "reason": "low > min(open, close)"}

        if (df["volume"] < 0).any():
            return {"status": "failed", "reason": "volume < 0"}

        if (df["close_time"] <= df["open_time"]).any():
            return {"status": "failed", "reason": "close_time <= open_time"}

        return {
            "status": "passed",
            "total_rows": total,
            "start_time": pd.to_datetime(df["open_time"].iloc[0], unit="ms", utc=True).isoformat(),
            "end_time": pd.to_datetime(df["open_time"].iloc[-1], unit="ms", utc=True).isoformat()
        }

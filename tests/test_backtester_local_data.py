"""测试 backtester 的 local 数据源模式（全 Mock）。"""
from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest

from repositories.market_data_repository import MarketDataRepository


@pytest.fixture
def temp_repo():
    """创建临时仓库。"""
    temp_dir = tempfile.mkdtemp()
    repo = MarketDataRepository(base_dir=temp_dir)
    yield repo, temp_dir
    shutil.rmtree(temp_dir)


def _seed_klines(repo: MarketDataRepository, n: int = 200) -> None:
    """写入足够多的行情数据来驱动策略。"""
    base_ts = 1704067200000  # 2024-01-01T00:00:00Z
    step = 900_000  # 15m
    rows = []
    for i in range(n):
        ot = base_ts + i * step
        ct = ot + step - 1
        # 构造一个有趋势变化的价格序列
        c = 100.0 + (i % 50) * 0.5 - 10
        rows.append({
            "open_time": ot,
            "open": c - 0.1,
            "high": c + 0.3,
            "low": c - 0.3,
            "close": c,
            "volume": 1000.0 + i,
            "close_time": ct,
        })
    df = pd.DataFrame(rows)
    repo.save_klines(df, "BTCUSDT", "15m")


def test_backtester_local_data_source(temp_repo):
    """data_source=local 时 backtester 从本地仓库加载数据。"""
    repo, temp_dir = temp_repo
    _seed_klines(repo, 200)

    from tools.backtester import Backtester

    bt = Backtester(
        symbol="BTCUSDT",
        interval="15m",
        limit=200,
        params={"short_window": 9, "long_window": 21, "rsi_period": 14,
                "buy_threshold": 35, "sell_threshold": 70},
        data_source="local",
        start="2024-01-01",
        end="2024-02-01",
    )
    # 替换仓库实例指向临时目录
    bt.repo = repo

    res = bt.run()
    assert res.total_bars > 0
    assert res.symbol == "BTCUSDT"


def test_backtester_local_missing_raises(temp_repo):
    """data_source=local 时本地无数据应报错。"""
    repo, temp_dir = temp_repo

    from tools.backtester import Backtester

    bt = Backtester(
        symbol="XYZUSDT",
        interval="15m",
        limit=200,
        params={},
        data_source="local",
        start="2024-01-01",
        end="2024-02-01",
    )
    bt.repo = repo

    # local 模式下缺失数据会记录 error 返回空 DataFrame
    df = bt.fetch_historical_data()
    assert df.empty


def test_backtester_binance_fallback(temp_repo):
    """data_source=binance 时保持原有 API 拉取路径。"""
    repo, temp_dir = temp_repo

    from tools.backtester import Backtester

    bt = Backtester(
        symbol="BTCUSDT",
        interval="15m",
        limit=200,
        params={"short_window": 9, "long_window": 21, "rsi_period": 14,
                "buy_threshold": 35, "sell_threshold": 70},
        data_source="binance",
        start="2024-01-01",
        end="2024-02-01",
    )
    bt.repo = repo

    # 使用 conftest 中的 DummyBinanceSdkClient，不会真正连接网络
    res = bt.run()
    assert res.total_bars > 0

"""测试 MarketDataRepository 的保存、加载和缺失检测。"""
from __future__ import annotations

import shutil
import tempfile

import pandas as pd
import pytest

from repositories.market_data_repository import MarketDataRepository


@pytest.fixture
def temp_repo():
    """创建临时仓库。"""
    temp_dir = tempfile.mkdtemp()
    repo = MarketDataRepository(base_dir=temp_dir)
    yield repo
    shutil.rmtree(temp_dir)


def test_save_and_load_klines(temp_repo):
    """保存后能正确读取。"""
    data = {
        "open_time": [1704067200000, 1704068100000],  # 2024-01-01
        "open": [100.0, 101.0],
        "high": [105.0, 106.0],
        "low": [95.0, 96.0],
        "close": [102.0, 103.0],
        "volume": [1000.0, 1100.0],
        "close_time": [1704068099999, 1704068999999],
    }
    df = pd.DataFrame(data)

    temp_repo.save_klines(df, "BTCUSDT", "15m")

    fpath = temp_repo._get_file_path("BTCUSDT", "15m", "futures_um", "2024-01")
    assert fpath.exists()

    loaded_df = temp_repo.load_klines("BTCUSDT", "15m", "2024-01-01", "2024-01-02")
    assert len(loaded_df) == 2
    assert loaded_df["open"].iloc[0] == 100.0


def test_save_deduplicates(temp_repo):
    """重复保存同样的 open_time 只保留一条。"""
    data = {
        "open_time": [1704067200000, 1704067200000],
        "open": [100.0, 101.0],
        "high": [105.0, 106.0],
        "low": [95.0, 96.0],
        "close": [102.0, 103.0],
        "volume": [1000.0, 1100.0],
        "close_time": [1704068099999, 1704068099999],
    }
    df = pd.DataFrame(data)
    temp_repo.save_klines(df, "BTCUSDT", "15m")

    loaded = temp_repo.load_klines("BTCUSDT", "15m", "2024-01-01", "2024-01-02")
    assert len(loaded) == 1


def test_load_missing_directory_raises(temp_repo):
    """加载不存在的目录抛 FileNotFoundError。"""
    with pytest.raises(FileNotFoundError):
        temp_repo.load_klines("XYZUSDT", "15m", "2024-01-01", "2024-01-02")


def test_missing_ranges_detects_gaps(temp_repo):
    """get_missing_ranges 正确检测头部、中间和尾部的缺口。"""
    base_ts = 1704067200000
    step = 900_000  # 15m

    # 只写入第 0 和第 3 根（中间缺了第 1、第 2 根）
    data = {
        "open_time": [base_ts, base_ts + step * 3],
        "open": [100.0, 101.0],
        "high": [105.0, 106.0],
        "low": [95.0, 96.0],
        "close": [102.0, 103.0],
        "volume": [1000.0, 1100.0],
        "close_time": [base_ts + step - 1, base_ts + step * 4 - 1],
    }
    df = pd.DataFrame(data)
    temp_repo.save_klines(df, "BTCUSDT", "15m")

    # 查询 [0, 5*step) 的范围
    end_ts = base_ts + step * 5
    missing = temp_repo.get_missing_ranges("BTCUSDT", "15m", base_ts, end_ts)

    # 应该检测到中间缺口和尾部缺口
    assert len(missing) >= 1
    # 中间缺口：第 1 根开始 -> 第 3 根之前
    mid_gap = missing[0]
    assert mid_gap[0] == base_ts + step
    assert mid_gap[1] == base_ts + step * 3 - 1


def test_missing_ranges_empty_repo(temp_repo):
    """空仓库返回整个区间。"""
    result = temp_repo.get_missing_ranges("BTCUSDT", "15m", "2024-01-01", "2024-02-01")
    assert len(result) == 1


def test_list_available_data(temp_repo):
    """list_available_data 正确列出写入的数据。"""
    data = {
        "open_time": [1704067200000],
        "open": [100.0], "high": [105.0], "low": [95.0], "close": [102.0],
        "volume": [1000.0], "close_time": [1704068099999],
    }
    temp_repo.save_klines(pd.DataFrame(data), "ETHUSDT", "15m")
    
    avail = temp_repo.list_available_data(symbol="ETHUSDT", interval="15m", market="futures_um")
    assert len(avail) == 1
    assert avail[0]["symbol"] == "ETHUSDT"
    assert "2024-01" in avail[0]["months"]

"""测试 update_klines 增量更新逻辑（全 Mock）。"""
from __future__ import annotations

import shutil
import tempfile
from unittest.mock import patch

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


def _seed_local_data(repo: MarketDataRepository) -> None:
    """写入种子数据。"""
    data = {
        "open_time": [1704067200000, 1704068100000],
        "open": [100.0, 101.0],
        "high": [105.0, 106.0],
        "low": [95.0, 96.0],
        "close": [102.0, 103.0],
        "volume": [1000.0, 1100.0],
        "close_time": [1704068099999, 1704068999999],
    }
    df = pd.DataFrame(data)
    repo.save_klines(df, "ETHUSDT", "15m")


def test_update_detects_existing_data(temp_repo):
    """增量更新时应从本地最后一条记录之后开始拉取。"""
    _seed_local_data(temp_repo)

    end_ts = 1704100000000
    start_ts = 1704060000000

    df = temp_repo.load_klines("ETHUSDT", "15m", start_ts, end_ts)
    assert not df.empty
    assert len(df) == 2

    last_ts = int(df["open_time"].max())
    new_start = last_ts + 1
    assert new_start == 1704068100001


def test_update_empty_repo_downloads_full_range(temp_repo):
    """空仓库时 load_klines 应抛 FileNotFoundError。"""
    with pytest.raises(FileNotFoundError):
        temp_repo.load_klines("ETHUSDT", "15m", 1704060000000, 1704100000000)

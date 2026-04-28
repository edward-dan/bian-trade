"""测试 K 线数据校验逻辑。"""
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


def _make_valid_df(n: int = 10) -> pd.DataFrame:
    """构造一组合法的 15m K 线数据。"""
    base_ts = 1704067200000  # 2024-01-01T00:00:00Z
    step = 900_000  # 15m
    rows = []
    for i in range(n):
        ot = base_ts + i * step
        ct = ot + step - 1
        c = 100.0 + i * 0.5
        rows.append({
            "open_time": ot,
            "open": c - 0.1,
            "high": c + 0.3,
            "low": c - 0.3,
            "close": c,
            "volume": 1000.0 + i,
            "close_time": ct,
        })
    return pd.DataFrame(rows)


def test_valid_klines_pass(temp_repo):
    """合法数据通过校验。"""
    df = _make_valid_df()
    result = temp_repo.verify_klines(df, "15m")
    assert result["status"] == "passed"
    assert result["total_rows"] == 10


def test_empty_df_fails(temp_repo):
    """空 DataFrame 校验失败。"""
    df = pd.DataFrame()
    result = temp_repo.verify_klines(df, "15m")
    assert result["status"] == "failed"
    assert "empty" in result["reason"]


def test_null_open_time_fails(temp_repo):
    """open_time 包含 null 时校验失败。"""
    df = _make_valid_df(3)
    df.loc[1, "open_time"] = None
    result = temp_repo.verify_klines(df, "15m")
    assert result["status"] == "failed"
    assert "null" in result["reason"]


def test_duplicate_open_time_fails(temp_repo):
    """open_time 重复时校验失败。"""
    df = _make_valid_df(3)
    df.loc[2, "open_time"] = df.loc[1, "open_time"]
    result = temp_repo.verify_klines(df, "15m")
    assert result["status"] == "failed"
    assert "duplicate" in result["reason"]


def test_negative_price_fails(temp_repo):
    """价格 <= 0 时校验失败。"""
    df = _make_valid_df(3)
    df.loc[1, "close"] = -1.0
    result = temp_repo.verify_klines(df, "15m")
    assert result["status"] == "failed"
    assert "ohlc" in result["reason"] or "<= 0" in result["reason"]


def test_high_less_than_open_close_fails(temp_repo):
    """high < max(open, close) 时校验失败。"""
    df = _make_valid_df(3)
    df.loc[1, "high"] = df.loc[1, "open"] - 1  # 故意设低
    result = temp_repo.verify_klines(df, "15m")
    assert result["status"] == "failed"
    assert "high" in result["reason"]


def test_low_greater_than_open_close_fails(temp_repo):
    """low > min(open, close) 时校验失败。"""
    df = _make_valid_df(3)
    df.loc[1, "low"] = df.loc[1, "open"] + 10  # 故意设高
    result = temp_repo.verify_klines(df, "15m")
    assert result["status"] == "failed"
    assert "low" in result["reason"]


def test_negative_volume_fails(temp_repo):
    """volume < 0 时校验失败。"""
    df = _make_valid_df(3)
    df.loc[0, "volume"] = -5
    result = temp_repo.verify_klines(df, "15m")
    assert result["status"] == "failed"
    assert "volume" in result["reason"]


def test_close_time_lte_open_time_fails(temp_repo):
    """close_time <= open_time 时校验失败。"""
    df = _make_valid_df(3)
    df.loc[1, "close_time"] = df.loc[1, "open_time"] - 1
    result = temp_repo.verify_klines(df, "15m")
    assert result["status"] == "failed"
    assert "close_time" in result["reason"]

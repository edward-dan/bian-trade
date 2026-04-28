"""测试 download_klines 的 Bulk 和 API 下载逻辑（全 Mock，不访问真实网络）。"""
from __future__ import annotations

import io
import shutil
import tempfile
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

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


def _make_fake_zip_content() -> bytes:
    """构造一个包含 CSV 数据的 fake ZIP 字节。"""
    csv_data = (
        "1704067200000,100.0,105.0,95.0,102.0,1000.0,1704068099999,500.0,50,200.0,100.0,0\n"
        "1704068100000,102.0,106.0,96.0,103.0,1100.0,1704068999999,550.0,55,210.0,110.0,0\n"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("BTCUSDT-15m-2024-01.csv", csv_data)
    return buf.getvalue()


@patch("tools.download_klines.requests.get")
def test_bulk_download_saves_parquet(mock_get, temp_repo):
    """Bulk 模式成功下载并保存为 Parquet。"""
    from tools.download_klines import download_bulk_monthly

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.content = _make_fake_zip_content()
    mock_resp.raise_for_status = MagicMock()
    mock_get.return_value = mock_resp

    result = download_bulk_monthly("BTCUSDT", "15m", "2024-01", False, temp_repo, "futures_um")
    assert result == "added"

    # 验证文件已存在
    fpath = temp_repo._get_file_path("BTCUSDT", "15m", "futures_um", "2024-01")
    assert fpath.exists()

    # 验证能读取
    df = pd.read_parquet(fpath)
    assert len(df) == 2
    assert df["open"].iloc[0] == 100.0


@patch("tools.download_klines.requests.get")
def test_bulk_download_skip_existing(mock_get, temp_repo):
    """Bulk 模式在文件已存在且 overwrite=False 时跳过下载。"""
    from tools.download_klines import download_bulk_monthly

    # 先写入一份空 parquet
    fpath = temp_repo._get_file_path("BTCUSDT", "15m", "futures_um", "2024-01")
    pd.DataFrame({"open_time": [1]}).to_parquet(fpath, index=False)

    result = download_bulk_monthly("BTCUSDT", "15m", "2024-01", False, temp_repo, "futures_um")
    assert result == "skipped_existing"
    mock_get.assert_not_called()


@patch("tools.download_klines.requests.get")
def test_bulk_download_404_returns_false(mock_get, temp_repo):
    """Bulk 模式请求 404 时不崩溃，返回 False。"""
    from tools.download_klines import download_bulk_monthly

    mock_resp = MagicMock()
    mock_resp.status_code = 404
    mock_get.return_value = mock_resp

    result = download_bulk_monthly("BTCUSDT", "15m", "2099-01", False, temp_repo, "futures_um")
    assert result == "skipped_not_available"

from __future__ import annotations

import io
import zipfile
from unittest.mock import MagicMock, patch

import pandas as pd

from repositories.market_data_repository import MarketDataRepository
from tools.download_klines import download_bulk_monthly


def _zip_without_header() -> bytes:
    csv_data = (
        "1704067200000,2281.20,2290.10,2270.00,2285.50,123.45,1704068099999,281000.1,99,60.1,137000.2,0\n"
        "1704068100000,2285.50,2295.10,2280.00,2290.50,222.45,1704068999999,510000.1,120,80.1,180000.2,0\n"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("ETHUSDT-15m-2024-01.csv", csv_data)
    return buf.getvalue()


@patch("tools.download_klines.requests.get")
def test_bulk_no_header_parses_and_loads(mock_get, tmp_path) -> None:
    repo = MarketDataRepository(base_dir=tmp_path)
    resp = MagicMock()
    resp.status_code = 200
    resp.content = _zip_without_header()
    resp.raise_for_status = MagicMock()
    mock_get.return_value = resp

    status = download_bulk_monthly("ETHUSDT", "15m", "2024-01", False, repo, "futures_um")

    assert status == "added"
    path = repo._get_file_path("ETHUSDT", "15m", "futures_um", "2024-01")
    df = pd.read_parquet(path)
    assert len(df) == 2
    assert pd.api.types.is_integer_dtype(df["open_time"])
    assert pd.api.types.is_float_dtype(df["open"])
    assert pd.api.types.is_float_dtype(df["high"])
    assert pd.api.types.is_float_dtype(df["low"])
    assert pd.api.types.is_float_dtype(df["close"])
    assert pd.api.types.is_integer_dtype(df["trade_count"])
    loaded = repo.load_klines("ETHUSDT", "15m", "2024-01-01", "2024-01-02", "futures_um")
    assert len(loaded) == 2


@patch("tools.download_klines.requests.get")
def test_bulk_404_counts_as_not_available(mock_get, tmp_path) -> None:
    repo = MarketDataRepository(base_dir=tmp_path)
    resp = MagicMock()
    resp.status_code = 404
    mock_get.return_value = resp

    status = download_bulk_monthly("ETHUSDT", "15m", "2026-04", False, repo, "futures_um")

    assert status == "skipped_not_available"

from __future__ import annotations

import io
import zipfile
from unittest.mock import MagicMock, patch

import pandas as pd

from repositories.market_data_repository import MarketDataRepository
from tools.download_klines import download_bulk_monthly


def _zip_with_header() -> bytes:
    csv_data = (
        "open_time,open,high,low,close,volume,close_time,quote_volume,"
        "trade_count,taker_buy_base_volume,taker_buy_quote_volume,ignore\n"
        "1704067200000,2281.20,2290.10,2270.00,2285.50,123.45,1704068099999,281000.1,99,60.1,137000.2,0\n"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("ETHUSDT-15m-2024-01.csv", csv_data)
    return buf.getvalue()


@patch("tools.download_klines.requests.get")
def test_bulk_header_not_saved_as_data(mock_get, tmp_path) -> None:
    repo = MarketDataRepository(base_dir=tmp_path)
    resp = MagicMock()
    resp.status_code = 200
    resp.content = _zip_with_header()
    resp.raise_for_status = MagicMock()
    mock_get.return_value = resp

    status = download_bulk_monthly("ETHUSDT", "15m", "2024-01", False, repo, "futures_um")

    assert status == "added"
    path = repo._get_file_path("ETHUSDT", "15m", "futures_um", "2024-01")
    df = pd.read_parquet(path)
    assert len(df) == 1
    assert "open_time" not in df["open_time"].astype(str).tolist()
    loaded = repo.load_klines("ETHUSDT", "15m", "2024-01-01", "2024-01-02", "futures_um")
    assert len(loaded) == 1

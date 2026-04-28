from __future__ import annotations

import io

from tools.download_klines import parse_binance_kline_csv


HEADER = (
    "open_time,open,high,low,close,volume,close_time,quote_volume,"
    "trade_count,taker_buy_base_volume,taker_buy_quote_volume,ignore\n"
)
ROW = "1704067200000,2281.20,2290.10,2270.00,2285.50,123.45,1704068099999,281000.1,99,60.1,137000.2,0\n"


def test_parse_csv_with_header_types() -> None:
    df = parse_binance_kline_csv(io.StringIO(HEADER + ROW), symbol="ETHUSDT", interval="15m")

    assert len(df) == 1
    assert df["symbol"].iloc[0] == "ETHUSDT"
    assert df["interval"].iloc[0] == "15m"
    assert int(df["open_time"].iloc[0]) == 1704067200000
    assert df["open"].iloc[0] == 2281.20
    assert "ignore" not in df.columns


def test_parse_csv_without_header_types() -> None:
    df = parse_binance_kline_csv(io.StringIO(ROW), symbol="ETHUSDT", interval="15m")

    assert len(df) == 1
    assert int(df["open_time"].iloc[0]) == 1704067200000
    assert isinstance(df["open"].iloc[0], float)
    assert isinstance(df["high"].iloc[0], float)
    assert isinstance(df["low"].iloc[0], float)
    assert isinstance(df["close"].iloc[0], float)
    assert int(df["trade_count"].iloc[0]) == 99

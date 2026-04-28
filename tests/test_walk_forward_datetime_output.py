"""测试 walk-forward 可读日期输出与自动单位识别。"""
import pandas as pd
import pytest
from tools.walk_forward import _format_datetime

def test_readable_datetime_ms():
    """验证毫秒级时间戳可以正确转换为北京时间。"""
    # 2024-01-01 00:00:00 UTC -> 1704067200000
    row = pd.Series({"open_time": 1704067200000})
    readable = _format_datetime(row)
    assert readable == "2024-01-01 08:00:00"

def test_readable_datetime_s():
    """验证秒级时间戳可以正确转换为北京时间。"""
    # 2024-01-01 00:00:00 UTC -> 1704067200
    row = pd.Series({"open_time": 1704067200})
    readable = _format_datetime(row)
    assert readable == "2024-01-01 08:00:00"

def test_readable_datetime_from_dt():
    """验证直接传入 Timestamp 时也能正确转换。"""
    ts = pd.to_datetime("2024-01-01 00:00:00").tz_localize("UTC")
    row = pd.Series({"open_time": ts})
    readable = _format_datetime(row)
    assert readable == "2024-01-01 08:00:00"

def test_readable_datetime_fallback():
    """验证字段缺失时尝试其他字段或 index。"""
    row = pd.Series({"close_time": 1704067200})
    assert _format_datetime(row) == "2024-01-01 08:00:00"
    
    # 模拟 DataFrame 行
    df = pd.DataFrame([{"val": 1}], index=[1704067200])
    assert _format_datetime(df.iloc[0]) == "2024-01-01 08:00:00"

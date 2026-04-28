"""测试 walk-forward 数据源参数解析。"""
import argparse
import pytest
from tools.walk_forward import build_parser

def test_data_source_args_parsing():
    """验证数据源参数可以正常解析。"""
    parser = build_parser()
    
    # 测试默认值
    args_default = parser.parse_args([])
    assert args_default.data_source == "local"
    
    # 测试手动设置
    args_binance = parser.parse_args(["--data_source", "binance"])
    assert args_binance.data_source == "binance"
    
    args_auto = parser.parse_args(["--data_source", "auto"])
    assert args_auto.data_source == "auto"

def test_date_range_args():
    """验证日期范围参数。"""
    parser = build_parser()
    args = parser.parse_args([
        "--start", "2024-01-01",
        "--end", "2025-01-01"
    ])
    assert args.start == "2024-01-01"
    assert args.end == "2025-01-01"

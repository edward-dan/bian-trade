"""测试 walk-forward 止盈止损参数解析与逻辑。"""
import argparse
import pytest
from tools.walk_forward import build_parser

def test_tp_sl_args_parsing():
    """验证 TP/SL 参数可以正常解析。"""
    parser = build_parser()
    args = parser.parse_args([
        "--enable_tp_sl", "true",
        "--take_profit_pcts", "0.035,0.04",
        "--stop_loss_pcts", "0.009,0.01",
        "--same_bar_policy", "optimistic"
    ])
    
    # 转换布尔值
    args.enable_tp_sl = str(args.enable_tp_sl).lower() == "true"
    
    assert args.enable_tp_sl is True
    assert args.take_profit_pcts == "0.035,0.04"
    assert args.stop_loss_pcts == "0.009,0.01"
    assert args.same_bar_policy == "optimistic"

def test_tp_sl_defaults():
    """验证默认参数下 TP/SL 关闭。"""
    parser = build_parser()
    args = parser.parse_args([])
    
    args.enable_tp_sl = str(args.enable_tp_sl).lower() == "true"
    assert args.enable_tp_sl is False
    assert args.same_bar_policy == "conservative"

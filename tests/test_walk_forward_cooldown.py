"""测试 walk-forward 冷却机制参数解析。"""
import argparse
import pytest
from tools.walk_forward import build_parser

def test_cooldown_args_parsing():
    """验证冷却机制参数可以正常解析。"""
    parser = build_parser()
    args = parser.parse_args([
        "--enable_cooldown", "true",
        "--cooldown_bars_after_loss", "5",
        "--cooldown_bars_after_stop_loss", "10",
        "--max_consecutive_stop_losses", "2",
        "--cooldown_scope", "direction"
    ])
    
    args.enable_cooldown = str(args.enable_cooldown).lower() == "true"
    
    assert args.enable_cooldown is True
    assert args.cooldown_bars_after_loss == 5
    assert args.cooldown_bars_after_stop_loss == 10
    assert args.max_consecutive_stop_losses == 2
    assert args.cooldown_scope == "direction"

def test_cooldown_defaults():
    """验证默认参数下冷却机制关闭。"""
    parser = build_parser()
    args = parser.parse_args([])
    
    args.enable_cooldown = str(args.enable_cooldown).lower() == "true"
    assert args.enable_cooldown is False

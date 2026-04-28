"""测试 walk-forward 的拦截与 Fallback 机制。"""
import argparse
import pandas as pd
import pytest
from unittest.mock import patch, MagicMock
from tools.walk_forward import run_walk_forward, build_parser

def _make_dummy_df(n=100):
    df = pd.DataFrame({
        "open": [100.0]*n, "high": [101.0]*n, "low": [99.0]*n, "close": [100.0]*n, "volume": [100]*n,
        "open_time": [1704067200000 + i*3600000 for i in range(n)]
    })
    return df

@patch("tools.walk_forward.select_best_params")
@patch("tools.backtester.Backtester.fetch_historical_data")
def test_no_valid_param_blocks_test(mock_fetch, mock_select, tmp_path, monkeypatch):
    """验证当没有有效参数时，默认跳过测试阶段。"""
    monkeypatch.setattr("tools.walk_forward.BASE_DIR", tmp_path)
    mock_fetch.return_value = _make_dummy_df(100)
    
    # 模拟 select_best_params 返回 NO_VALID_PARAM
    mock_res = MagicMock()
    mock_res.profit_factor = 0.5 # 低于 1.1
    mock_res.trade_count = 10
    mock_res.net_pnl = -10
    mock_res.total_return_pct = -1.0
    mock_select.return_value = ({"window_status": "NO_VALID_PARAM", "short_window": 10, "long_window": 20, "buy_threshold": 30, "sell_threshold": 70}, mock_res)
    
    args = build_parser().parse_args([
        "--train_bars", "50", "--test_bars", "20", "--step_bars", "20",
        "--allow_fallback", "false"
    ])
    
    with patch("tools.walk_forward.run_backtest_slice") as mock_run:
        rows = run_walk_forward(args)
        # 应该没有调用 run_backtest_slice
        assert mock_run.call_count == 0
        assert rows[0]["window_status"] == "NO_VALID_PARAM"
        assert rows[0]["test_total_return_pct"] is None

@patch("tools.walk_forward.select_best_params")
@patch("tools.backtester.Backtester.fetch_historical_data")
def test_allow_fallback_executes_test(mock_fetch, mock_select, tmp_path, monkeypatch):
    """验证启用 allow_fallback 时，即使参数不达标也会执行测试。"""
    monkeypatch.setattr("tools.walk_forward.BASE_DIR", tmp_path)
    mock_fetch.return_value = _make_dummy_df(100)
    
    # 模拟 select_best_params 返回 FALLBACK_PARAM
    mock_res = MagicMock()
    mock_res.profit_factor = 0.5
    mock_res.trade_count = 10
    mock_res.net_pnl = -10
    mock_res.total_return_pct = -1.0
    mock_select.return_value = ({"window_status": "FALLBACK_PARAM", "short_window": 10, "long_window": 20, "buy_threshold": 30, "sell_threshold": 70}, mock_res)
    
    args = build_parser().parse_args([
        "--train_bars", "50", "--test_bars", "20", "--step_bars", "20",
        "--allow_fallback", "true"
    ])
    
    with patch("tools.walk_forward.run_backtest_slice") as mock_run:
        mock_run.return_value = MagicMock(total_return_pct=5.0, profit_factor=1.2, trade_count=10, max_drawdown_pct=5.0, sharpe_ratio=1.0, net_pnl=50.0)
        rows = run_walk_forward(args)
        # 应该调用了 run_backtest_slice
        assert mock_run.call_count > 0
        assert rows[0]["window_status"] == "FALLBACK_PARAM"
        assert rows[0]["test_total_return_pct"] == 5.0

"""测试止盈止损计算逻辑。"""
import pytest
from unittest.mock import patch
from utils.telegram_notifier import TelegramNotifier

@pytest.fixture
def notifier():
    return TelegramNotifier(enabled=False)

def test_calculate_tp_sl_rr_buy(notifier):
    # 买入方向，入场价 100
    # 默认 TP 2%, SL 1%
    with patch("utils.config_loader.get_float_env") as mock_get_float:
        mock_get_float.side_effect = lambda key, default: {
            "TAKE_PROFIT_PCT": 0.02,
            "STOP_LOSS_PCT": 0.01
        }.get(key, default)
        
        res = notifier._calculate_tp_sl_rr("BUY", 100.0)
        assert res["tp"] == "102.00"
        assert res["sl"] == "99.00"
        assert res["rr"] == "2.00"

def test_calculate_tp_sl_rr_sell(notifier):
    # 卖出方向，入场价 100
    # 默认 TP 2%, SL 1%
    with patch("utils.config_loader.get_float_env") as mock_get_float:
        mock_get_float.side_effect = lambda key, default: {
            "TAKE_PROFIT_PCT": 0.02,
            "STOP_LOSS_PCT": 0.01
        }.get(key, default)
        
        res = notifier._calculate_tp_sl_rr("SELL", 100.0)
        assert res["tp"] == "98.00"
        assert res["sl"] == "101.00"
        assert res["rr"] == "2.00"

def test_calculate_tp_sl_rr_existing_prices(notifier):
    # 手动指定价格
    res = notifier._calculate_tp_sl_rr("BUY", 100.0, tp=110.0, sl=90.0)
    assert res["tp"] == "110.00"
    assert res["sl"] == "90.00"
    assert res["rr"] == "1.00"

def test_calculate_tp_sl_rr_missing_entry(notifier):
    # 入场价为 0
    res = notifier._calculate_tp_sl_rr("BUY", 0.0)
    assert res["tp"] == "无法计算"
    assert res["sl"] == "无法计算"
    assert res["rr"] == "无法计算"

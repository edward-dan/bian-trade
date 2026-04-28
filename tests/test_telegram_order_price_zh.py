"""测试 Telegram 订单通知中的中文价格显示。"""
import pytest
from unittest.mock import patch, MagicMock
from utils.telegram_notifier import TelegramNotifier

@pytest.fixture
def notifier():
    return TelegramNotifier(enabled=True, bot_token="token", chat_id="chat")

def test_send_order_buy_label(notifier):
    order = {
        "symbol": "BTCUSDT",
        "side": "BUY",
        "price": 50000.0,
        "quantity": 0.01,
        "order_mode": "paper",
        "is_real_order": False,
        "status": "NEW"
    }
    with patch.object(notifier, "send_text", return_value=True) as mock_send:
        notifier.send_order(order)
        text = mock_send.call_args[0][0]
        assert "买入价格" in text
        assert "50000.00 USDT" in text
        assert "止盈价格" in text
        assert "止损价格" in text
        assert "盈亏比" in text
        assert "真实下单" in text
        assert "否" in text
        assert "模拟盘" in text

def test_send_order_sell_label(notifier):
    order = {
        "symbol": "BTCUSDT",
        "side": "SELL",
        "price": 50000.0,
        "quantity": 0.01,
        "order_mode": "live",
        "is_real_order": True,
        "status": "NEW"
    }
    with patch.object(notifier, "send_text", return_value=True) as mock_send:
        notifier.send_order(order)
        text = mock_send.call_args[0][0]
        assert "卖出价格" in text
        assert "50000.00 USDT" in text
        assert "真实下单" in text
        assert "是" in text
        assert "实盘" in text

def test_send_fill_recalculation(notifier):
    fill = {
        "symbol": "BTCUSDT",
        "side": "BUY",
        "fill_price": 50000.0,
        "fill_qty": 0.01,
        "fee_asset": "USDT",
        "fee_amount": 0.5,
        "order_mode": "live",
        "status": "FILLED",
        "notional": 500.0
    }
    with patch.object(notifier, "send_text", return_value=True) as mock_send:
        notifier.send_fill(fill)
        text = mock_send.call_args[0][0]
        assert "成交价格" in text
        assert "50000.00 USDT" in text
        # 默认 2% TP, 1% SL
        assert "51000.00 USDT" in text
        assert "49500.00 USDT" in text
        assert "2.00" in text

def test_send_order_missing_price(notifier):
    order = {
        "symbol": "BTCUSDT",
        "side": "BUY",
        "price": 0,
        "quantity": 0.01,
        "order_mode": "live",
        "status": "NEW"
    }
    with patch.object(notifier, "send_text", return_value=True) as mock_send:
        notifier.send_order(order)
        text = mock_send.call_args[0][0]
        assert "买入价格" in text
        assert "暂未成交" in text
        assert "无法计算" in text

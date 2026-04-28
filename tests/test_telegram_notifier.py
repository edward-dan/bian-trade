from __future__ import annotations

from unittest.mock import patch

import pytest

from utils.telegram_notifier import TelegramNotifier


@pytest.fixture()
def notifier() -> TelegramNotifier:
    """创建禁用状态的 TelegramNotifier 测试实例。"""
    return TelegramNotifier(enabled=False, bot_token="test_token", chat_id="test_chat")


class TestSendFill:
    """测试成交明细通知。"""

    def test_fill_message_format(self, notifier: TelegramNotifier) -> None:
        """验证 send_fill 消息格式包含所有必要字段。"""
        notifier.enabled = True
        fill = {
            "order_id": 123,
            "symbol": "SOLUSDT",
            "side": "BUY",
            "fill_price": 85.36,
            "fill_qty": 0.5,
            "fee_asset": "USDT",
            "fee_amount": 0.01,
            "position_side": "BOTH",
        }
        with patch.object(notifier, "send_text", return_value=True) as mock_send:
            result = notifier.send_fill(fill)
            assert result is True
            text = mock_send.call_args[0][0]
            assert "订单成交" in text
            assert "SOLUSDT" in text
            assert "买入" in text
            assert "85.36" in text
            assert "0.5" in text
            assert "USDT" in text
            assert "0.01" in text
            assert "123" in text

    def test_fill_disabled(self, notifier: TelegramNotifier) -> None:
        """禁用时不发送。"""
        result = notifier.send_fill({"symbol": "BTCUSDT"})
        assert result is False


class TestSendRisk:
    """测试风控预警通知。"""

    def test_risk_message_format(self, notifier: TelegramNotifier) -> None:
        """验证 send_risk 消息格式。"""
        notifier.enabled = True
        with patch.object(notifier, "send_text", return_value=True) as mock_send:
            result = notifier.send_risk("Position Limit", "max_symbol_position_exceeded: projected=250>cap=200")
            assert result is True
            text = mock_send.call_args[0][0]
            assert "风控拦截" in text
            assert "Position Limit" in text
            assert "max_symbol_position_exceeded" in text

    def test_risk_html_escaping(self, notifier: TelegramNotifier) -> None:
        """验证 HTML 特殊字符转义。"""
        notifier.enabled = True
        with patch.object(notifier, "send_text", return_value=True) as mock_send:
            notifier.send_risk("<script>", "value>100 & qty<1")
            text = mock_send.call_args[0][0]
            assert "<script>" not in text
            assert "&lt;script&gt;" in text


class TestSendHeartbeat:
    """测试心跳通知。"""

    def test_heartbeat_message_format(self, notifier: TelegramNotifier) -> None:
        """验证 send_heartbeat 消息格式。"""
        notifier.enabled = True
        summary = {
            "cycle_count": 42,
            "total_symbols": 5,
            "generated_signals": 5,
            "placed_orders": 2,
            "applied_positions": 1,
            "uptime_minutes": 63.5,
        }
        with patch.object(notifier, "send_text", return_value=True) as mock_send:
            result = notifier.send_heartbeat(summary)
            assert result is True
            text = mock_send.call_args[0][0]
            assert "系统心跳" in text
            assert "42" in text
            assert "63.5" in text
            assert "5" in text


class TestSendOrder:
    """测试订单通知（已有方法的回归测试）。"""

    def test_order_message_format(self, notifier: TelegramNotifier) -> None:
        """验证 send_order 消息格式。"""
        notifier.enabled = True
        order = {
            "id": 1,
            "symbol": "ETHUSDT",
            "side": "SELL",
            "order_type": "MARKET",
            "quantity": 0.1,
            "price": 3000.0,
            "status": "FILLED",
        }
        with patch.object(notifier, "send_text", return_value=True) as mock_send:
            result = notifier.send_order(order)
            assert result is True
            text = mock_send.call_args[0][0]
            assert "订单创建" in text
            assert "ETHUSDT" in text
            assert "卖出" in text

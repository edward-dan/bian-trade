"""未知 ORDER_MODE 测试。

验证 ORDER_MODE 为非法值时：
- OrderService 初始化时抛出 ValueError
- 不创建订单、不调用交易所 API
"""
from __future__ import annotations

import pytest

from services.order_service import OrderService
from tests.fixtures.stub_binance import StubBinanceClient


class TestUnknownOrderMode:
    """未知 ORDER_MODE 测试。"""

    def test_invalid_mode_raises_on_init(self, monkeypatch, db) -> None:
        """ORDER_MODE=abc 初始化时抛出 ValueError。"""
        monkeypatch.setenv("ORDER_MODE", "abc")
        monkeypatch.setenv("ENABLE_LIVE_TRADING", "false")
        monkeypatch.setenv("DEFAULT_ORDER_TYPE", "MARKET")
        monkeypatch.setenv("BINANCE_PRODUCT_TYPE", "usdm_futures")
        with pytest.raises(ValueError, match="ORDER_MODE must be one of"):
            OrderService(db=db, client=StubBinanceClient())

    def test_empty_mode_raises_on_init(self, monkeypatch, db) -> None:
        """ORDER_MODE 为空时抛出 ValueError。"""
        monkeypatch.setenv("ORDER_MODE", "")
        monkeypatch.setenv("ENABLE_LIVE_TRADING", "false")
        monkeypatch.setenv("DEFAULT_ORDER_TYPE", "MARKET")
        monkeypatch.setenv("BINANCE_PRODUCT_TYPE", "usdm_futures")
        with pytest.raises(ValueError, match="ORDER_MODE must be one of"):
            OrderService(db=db, client=StubBinanceClient())

    def test_random_mode_raises_on_init(self, monkeypatch, db) -> None:
        """ORDER_MODE=random_value 初始化时抛出 ValueError。"""
        monkeypatch.setenv("ORDER_MODE", "random_value")
        monkeypatch.setenv("ENABLE_LIVE_TRADING", "false")
        monkeypatch.setenv("DEFAULT_ORDER_TYPE", "MARKET")
        monkeypatch.setenv("BINANCE_PRODUCT_TYPE", "usdm_futures")
        with pytest.raises(ValueError, match="ORDER_MODE must be one of"):
            OrderService(db=db, client=StubBinanceClient())

    def test_case_insensitive_valid_modes(self, monkeypatch, db) -> None:
        """ORDER_MODE 大小写不敏感（SIGNAL_ONLY 等效 signal_only）。"""
        monkeypatch.setenv("ORDER_MODE", "SIGNAL_ONLY")
        monkeypatch.setenv("ENABLE_LIVE_TRADING", "false")
        monkeypatch.setenv("DEFAULT_ORDER_TYPE", "MARKET")
        monkeypatch.setenv("BINANCE_PRODUCT_TYPE", "usdm_futures")
        monkeypatch.setenv("BINANCE_FUTURES_POSITION_MODE", "one_way")
        svc = OrderService(db=db, client=StubBinanceClient())
        assert svc.order_mode == "signal_only"

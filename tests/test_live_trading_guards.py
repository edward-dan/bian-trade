"""Live 模式启动守卫测试。

验证 live 模式需要所有守卫条件同时满足才允许启动，
任何一个条件不满足都必须抛出 RuntimeError。
"""
from __future__ import annotations

from typing import Any

import pytest

from app import TradingApp
from tests.fixtures.stub_binance import StubBinanceClient


def _set_base_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """设置基础测试环境变量。"""
    monkeypatch.setenv("AUTO_INIT_DB", "false")
    monkeypatch.setenv("AUTO_SEED_DATA", "false")
    monkeypatch.setenv("CHECK_BINANCE_ON_STARTUP", "false")
    monkeypatch.setenv("TG_ENABLED", "false")
    monkeypatch.setenv("SEND_STARTUP_NOTIFICATION", "false")
    monkeypatch.setenv("DEFAULT_ORDER_TYPE", "MARKET")
    monkeypatch.setenv("BINANCE_PRODUCT_TYPE", "usdm_futures")
    monkeypatch.setenv("BINANCE_FUTURES_POSITION_MODE", "one_way")
    monkeypatch.setenv("ALLOW_SHORT", "true")
    monkeypatch.setenv("ORDER_QUOTE_AMOUNT", "100")
    monkeypatch.setenv("GLOBAL_TRADING_ENABLED", "true")
    monkeypatch.setenv("STOP_ON_MANUAL_DISABLE", "false")
    # 用 monkeypatch 替换 BinanceClient
    import services.market_service as ms
    import services.order_service as os_mod
    import services.position_service as ps
    monkeypatch.setattr(ms, "BinanceClient", StubBinanceClient)
    monkeypatch.setattr(os_mod, "BinanceClient", StubBinanceClient)
    monkeypatch.setattr(ps, "BinanceClient", StubBinanceClient)


def _set_all_live_guards(monkeypatch: pytest.MonkeyPatch) -> None:
    """设置所有 live 守卫为通过状态。"""
    monkeypatch.setenv("ORDER_MODE", "live")
    monkeypatch.setenv("ENABLE_LIVE_TRADING", "true")
    monkeypatch.setenv("APP_PROFILE", "live")
    monkeypatch.setenv("REQUIRE_LIVE_CONFIRMATION", "true")
    monkeypatch.setenv("LIVE_CONFIRMATION_CODE", "I_UNDERSTAND_THE_RISK")
    monkeypatch.setenv("REQUIRE_APP_PROFILE_LIVE_FOR_REAL_TRADING", "true")


class TestLiveStartupGuards:
    """验证 live 模式启动守卫。"""

    def test_all_guards_pass(self, monkeypatch) -> None:
        """所有条件满足时正常启动。"""
        _set_base_env(monkeypatch)
        _set_all_live_guards(monkeypatch)
        app = TradingApp()
        assert app.order_mode == "live"

    def test_enable_live_trading_false_rejects(self, monkeypatch) -> None:
        """ENABLE_LIVE_TRADING=false 时启动失败。"""
        _set_base_env(monkeypatch)
        _set_all_live_guards(monkeypatch)
        monkeypatch.setenv("ENABLE_LIVE_TRADING", "false")
        with pytest.raises(RuntimeError, match="ENABLE_LIVE_TRADING"):
            TradingApp()

    def test_app_profile_not_live_rejects(self, monkeypatch) -> None:
        """APP_PROFILE != live 时启动失败。"""
        _set_base_env(monkeypatch)
        _set_all_live_guards(monkeypatch)
        monkeypatch.setenv("APP_PROFILE", "testnet")
        with pytest.raises(RuntimeError, match="APP_PROFILE"):
            TradingApp()

    def test_confirmation_code_wrong_rejects(self, monkeypatch) -> None:
        """LIVE_CONFIRMATION_CODE 不匹配时启动失败。"""
        _set_base_env(monkeypatch)
        _set_all_live_guards(monkeypatch)
        monkeypatch.setenv("LIVE_CONFIRMATION_CODE", "wrong_code")
        with pytest.raises(RuntimeError, match="LIVE_CONFIRMATION_CODE"):
            TradingApp()

    def test_confirmation_code_empty_rejects(self, monkeypatch) -> None:
        """LIVE_CONFIRMATION_CODE 为空时启动失败。"""
        _set_base_env(monkeypatch)
        _set_all_live_guards(monkeypatch)
        monkeypatch.setenv("LIVE_CONFIRMATION_CODE", "")
        with pytest.raises(RuntimeError, match="LIVE_CONFIRMATION_CODE"):
            TradingApp()

    def test_require_confirmation_default_true(self, monkeypatch) -> None:
        """REQUIRE_LIVE_CONFIRMATION 未设置时默认 true，需要正确的确认码。"""
        _set_base_env(monkeypatch)
        _set_all_live_guards(monkeypatch)
        monkeypatch.delenv("REQUIRE_LIVE_CONFIRMATION", raising=False)
        monkeypatch.setenv("LIVE_CONFIRMATION_CODE", "wrong")
        with pytest.raises(RuntimeError, match="LIVE_CONFIRMATION_CODE"):
            TradingApp()

    def test_non_live_mode_skips_guards(self, monkeypatch) -> None:
        """非 live 模式不触发守卫检查。"""
        _set_base_env(monkeypatch)
        monkeypatch.setenv("ORDER_MODE", "signal_only")
        monkeypatch.setenv("ENABLE_LIVE_TRADING", "false")
        app = TradingApp()
        assert app.order_mode == "signal_only"

    def test_paper_mode_skips_guards(self, monkeypatch) -> None:
        """paper 模式不触发守卫检查。"""
        _set_base_env(monkeypatch)
        monkeypatch.setenv("ORDER_MODE", "paper")
        monkeypatch.setenv("ENABLE_LIVE_TRADING", "false")
        app = TradingApp()
        assert app.order_mode == "paper"


class TestGlobalTradingSwitch:
    """验证 GLOBAL_TRADING_ENABLED 全局开关。"""

    def test_global_disabled_stops_with_stop_flag(self, monkeypatch, db) -> None:
        """paper 模式下 GLOBAL_TRADING_ENABLED=false 仅跳过下单，不应抛异常。"""
        _set_base_env(monkeypatch)
        monkeypatch.setenv("ORDER_MODE", "paper")
        monkeypatch.setenv("GLOBAL_TRADING_ENABLED", "false")
        monkeypatch.setenv("STOP_ON_MANUAL_DISABLE", "true")

        # 确保 schema 扩展和 seed 数据
        for tbl, col, defn in [
            ("symbol_config", "market_type", "TEXT NOT NULL DEFAULT 'spot'"),
            ("symbol_config", "contract_type", "TEXT"),
            ("symbol_config", "margin_asset", "TEXT"),
            ("symbol_config", "default_leverage", "INTEGER"),
            ("symbol_config", "default_margin_type", "TEXT"),
            ("symbol_config", "default_position_mode", "TEXT"),
        ]:
            cols = {r["name"] for r in db.query_all(f"PRAGMA table_info({tbl})")}
            if col not in cols:
                db.execute(f"ALTER TABLE {tbl} ADD COLUMN {col} {defn}")

        db.execute(
            "INSERT INTO symbol_config (symbol, market_type, is_enabled) VALUES (?, ?, 1)",
            ("BTCUSDT", "usdm_futures"),
        )
        db.execute(
            "INSERT INTO strategy_config (strategy_code, strategy_name, params_json, is_enabled) "
            "VALUES (?, ?, ?, 1)",
            ("striker_v1", "Striker V1", '{"short_window":10,"long_window":30,"rsi_period":14,"buy_threshold":100,"sell_threshold":70}'),
        )

        app = TradingApp()
        summary = app.run_once()
        assert summary["placed_orders"] == 0

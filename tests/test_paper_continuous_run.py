"""Paper 模式连续运行测试。

验证系统在连续多个 tick 运行下的稳定性，特别是：
1. 不会因为处理同一根 K 线而重复发单。
2. 遇到个别 symbol 数据异常时不会导致主循环崩溃。
"""
from __future__ import annotations

import json
from typing import Any

import pytest

from app import TradingApp
from db.database import Database
from tests.fixtures.stub_binance import StubBinanceClient


class ContinuousSpyBinanceClient(StubBinanceClient):
    """能够模拟正常 K 线和异常 K 线的客户端。"""

    def __init__(self) -> None:
        super().__init__()
        self.create_market_order_calls: list[dict[str, Any]] = []
        self.kline_requests: int = 0
        self.error_on_next_kline: bool = False

    def create_market_order(self, **kwargs: Any) -> dict[str, Any]:
        self.create_market_order_calls.append(kwargs)
        return super().create_market_order(**kwargs)

    def get_klines(self, symbol: str, interval: str = "15m", limit: int = 200) -> list[list[Any]]:
        self.kline_requests += 1

        if self.error_on_next_kline and symbol == "ETHUSDT":
            self.error_on_next_kline = False
            raise RuntimeError("Simulated network error for ETHUSDT")

        # 为了触发去重保护，返回完全静态的 K 线，所有的 close_time 都不变
        # Striker_v1 策略: close > short_sma > long_sma 且 rsi_14 > buy_threshold
        rows = []
        now_ms = 1700000000000
        step_ms = 900000
        base = 100.0 if symbol == "BTCUSDT" else 50.0
        for i in range(limit):
            c = base + i * 2.0  # 单边上涨，触发 BUY
            ot = now_ms - (limit - i) * step_ms
            ct = ot + step_ms - 1
            rows.append([ot, f"{c - 1:.2f}", f"{c + 1:.2f}", f"{c - 2:.2f}", f"{c:.2f}", "100", ct, "0", 100, "0", "0", "0"])
        
        # 异常数据测试：如果 symbol 为 SOLUSDT，返回空数据
        if symbol == "SOLUSDT":
            return []

        return rows


@pytest.fixture()
def _ensure_schema(db: Database) -> None:
    """确保测试数据库包含扩展列。"""
    for tbl, col, defn in [
        ("symbol_config", "market_type", "TEXT NOT NULL DEFAULT 'spot'"),
        ("symbol_config", "contract_type", "TEXT"),
        ("symbol_config", "margin_asset", "TEXT"),
        ("symbol_config", "default_leverage", "INTEGER"),
        ("symbol_config", "default_margin_type", "TEXT"),
        ("symbol_config", "default_position_mode", "TEXT"),
        ("trade_order", "market_type", "TEXT NOT NULL DEFAULT 'spot'"),
        ("trade_order", "position_side", "TEXT"),
        ("trade_order", "reduce_only", "INTEGER NOT NULL DEFAULT 0"),
        ("position", "market_type", "TEXT NOT NULL DEFAULT 'spot'"),
        ("position", "leverage", "INTEGER"),
        ("position", "margin_type", "TEXT"),
        ("position", "entry_price", "REAL"),
        ("position", "break_even_price", "REAL"),
        ("position", "liquidation_price", "REAL"),
        ("position", "margin_asset", "TEXT"),
    ]:
        cols = {r["name"] for r in db.query_all(f"PRAGMA table_info({tbl})")}
        if col not in cols:
            db.execute(f"ALTER TABLE {tbl} ADD COLUMN {col} {defn}")


@pytest.fixture()
def setup_continuous_env(monkeypatch: pytest.MonkeyPatch, db: Database, _ensure_schema: None) -> ContinuousSpyBinanceClient:
    monkeypatch.setenv("AUTO_INIT_DB", "false")
    monkeypatch.setenv("AUTO_SEED_DATA", "false")
    monkeypatch.setenv("CHECK_BINANCE_ON_STARTUP", "false")
    monkeypatch.setenv("TG_ENABLED", "false")
    
    monkeypatch.setenv("ORDER_MODE", "paper")
    monkeypatch.setenv("ENABLE_LIVE_TRADING", "false")
    monkeypatch.setenv("GLOBAL_TRADING_ENABLED", "true")
    monkeypatch.setenv("STOP_ON_MANUAL_DISABLE", "false")
    
    monkeypatch.setenv("DEFAULT_ORDER_TYPE", "MARKET")
    monkeypatch.setenv("ORDER_QUOTE_AMOUNT", "100")
    monkeypatch.setenv("BINANCE_PRODUCT_TYPE", "usdm_futures")
    monkeypatch.setenv("BINANCE_FUTURES_POSITION_MODE", "one_way")
    monkeypatch.setenv("ALLOW_SHORT", "true")
    
    spy = ContinuousSpyBinanceClient()
    
    import services.market_service as ms
    import services.order_service as os_mod
    import services.position_service as ps
    monkeypatch.setattr(ms, "BinanceClient", lambda: spy)
    monkeypatch.setattr(os_mod, "BinanceClient", lambda: spy)
    monkeypatch.setattr(ps, "BinanceClient", lambda: spy)

    for sym in ["BTCUSDT", "ETHUSDT", "SOLUSDT"]:
        db.execute(
            "INSERT INTO symbol_config (symbol, market_type, is_enabled) VALUES (?, ?, 1)",
            (sym, "usdm_futures"),
        )

    db.execute(
        "INSERT INTO strategy_config (strategy_code, strategy_name, params_json, is_enabled) "
        "VALUES (?, ?, ?, 1)",
        ("striker_v1", "Striker V1", '{"short_window":10,"long_window":30,"rsi_period":14,"buy_threshold":100,"sell_threshold":70}'),
    )
    
    return spy


class TestPaperContinuousRun:
    """Paper 模式连续运行测试集。"""

    def test_continuous_run_deduplication(self, setup_continuous_env: ContinuousSpyBinanceClient, db: Database) -> None:
        """测试连续多次循环时不发生重复下单。"""
        spy = setup_continuous_env
        app = TradingApp()
        
        loops = 5
        for i in range(loops):
            summary = app.run_once()
            # BTCUSDT 和 ETHUSDT 正常，SOLUSDT 异常为空
            assert summary["total_symbols"] == 3
            # 虽然处理了 3 个，只有 2 个生成了有效的非空信号。因为去重，后续也会生成信号(但被拦截为 HOLD)
            assert summary["generated_signals"] >= 2
        
        # 1. 验证 signal 记录。第一轮是 BUY，后 4 轮被去重逻辑转为 HOLD。
        btc_signals = db.query_all("SELECT * FROM trade_signal WHERE symbol='BTCUSDT' ORDER BY id ASC")
        assert len(btc_signals) == 5
        assert btc_signals[0]["signal_type"] == "BUY"
        for i in range(1, 5):
            assert btc_signals[i]["signal_type"] == "HOLD"
            extra = json.loads(btc_signals[i]["extra_json"])
            assert extra.get("reason") == "duplicate_signal"
            
        # 2. 验证 order 记录，只有 1 笔
        btc_orders = db.query_all("SELECT * FROM trade_order WHERE symbol='BTCUSDT'")
        assert len(btc_orders) == 1
        
        # 3. 验证 API 调用
        assert len(spy.create_market_order_calls) == 0

    def test_continuous_run_fault_tolerance(self, setup_continuous_env: ContinuousSpyBinanceClient, db: Database) -> None:
        """测试连续循环时个别异常的容错性。"""
        spy = setup_continuous_env
        app = TradingApp()
        
        # 在第 2 轮对 ETHUSDT 注入网络异常
        app.run_once()
        spy.error_on_next_kline = True
        
        # 这一轮 ETHUSDT 拉取 K 线失败，但不应影响 BTCUSDT
        summary2 = app.run_once()
        assert summary2["total_symbols"] == 3
        
        # 第 3 轮恢复正常
        summary3 = app.run_once()
        assert summary3["total_symbols"] == 3
        
        # 检查是否崩溃（如果崩溃不会走到这里）
        assert db.query_one("SELECT COUNT(1) AS c FROM trade_order")["c"] > 0
        assert len(spy.create_market_order_calls) == 0

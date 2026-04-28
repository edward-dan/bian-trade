"""Paper 模式端到端 E2E 验证。

通过注入 SpyBinanceClient，验证一条完整链路：
行情获取 -> 计算指标 -> 产生信号 -> 落库 -> paper 模式下单 -> position 更新。
严禁出现真实的 create_market_order API 调用。
"""
from __future__ import annotations

import pytest

from app import TradingApp
from db.database import Database
from tests.fixtures.stub_binance import StubBinanceClient


class SpyBinanceClient(StubBinanceClient):
    """用于拦截和监控 API 调用的间谍客户端。"""

    def __init__(self) -> None:
        super().__init__()
        self.create_market_order_calls: list[dict[str, Any]] = []

    def create_market_order(self, **kwargs) -> dict[str, Any]:
        self.create_market_order_calls.append(kwargs)
        return super().create_market_order(**kwargs)

    def get_klines(self, symbol: str, interval: str = "15m", limit: int = 200) -> list[list[Any]]:
        # 构造一波强势上涨的 K 线，确保 RSI 和均线能触发 BUY 信号
        # Striker_v1 策略: close > short_sma > long_sma 且 rsi_14 > buy_threshold
        # 在这里我们构造足够长的单边上涨趋势
        rows = []
        now_ms = 1700000000000
        step_ms = 900000
        base = 100.0
        for i in range(limit):
            # 价格稳步上涨
            c = base + i * 2.0
            ot = now_ms - (limit - i) * step_ms
            ct = ot + step_ms - 1
            rows.append([ot, f"{c - 1:.2f}", f"{c + 1:.2f}", f"{c - 2:.2f}", f"{c:.2f}", "100", ct, "0", 100, "0", "0", "0"])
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
def setup_paper_env(monkeypatch: pytest.MonkeyPatch, db: Database, _ensure_schema: None) -> SpyBinanceClient:
    monkeypatch.setenv("AUTO_INIT_DB", "false")
    monkeypatch.setenv("AUTO_SEED_DATA", "false")
    monkeypatch.setenv("CHECK_BINANCE_ON_STARTUP", "false")
    
    monkeypatch.setenv("ORDER_MODE", "paper")
    monkeypatch.setenv("ENABLE_LIVE_TRADING", "false")
    monkeypatch.setenv("GLOBAL_TRADING_ENABLED", "true")
    monkeypatch.setenv("STOP_ON_MANUAL_DISABLE", "false")
    
    monkeypatch.setenv("DEFAULT_ORDER_TYPE", "MARKET")
    monkeypatch.setenv("ORDER_QUOTE_AMOUNT", "100")
    monkeypatch.setenv("BINANCE_PRODUCT_TYPE", "usdm_futures")
    monkeypatch.setenv("BINANCE_FUTURES_POSITION_MODE", "one_way")
    monkeypatch.setenv("ALLOW_SHORT", "true")
    
    spy = SpyBinanceClient()
    
    import services.market_service as ms
    import services.order_service as os_mod
    import services.position_service as ps
    monkeypatch.setattr(ms, "BinanceClient", lambda: spy)
    monkeypatch.setattr(os_mod, "BinanceClient", lambda: spy)
    monkeypatch.setattr(ps, "BinanceClient", lambda: spy)

    db.execute(
        "INSERT INTO symbol_config (symbol, market_type, is_enabled) VALUES (?, ?, 1)",
        ("BTCUSDT", "usdm_futures"),
    )
    db.execute(
        "INSERT INTO strategy_config (strategy_code, strategy_name, params_json, is_enabled) "
        "VALUES (?, ?, ?, 1)",
        ("striker_v1", "Striker V1", '{"short_window":10,"long_window":30,"rsi_period":14,"buy_threshold":100,"sell_threshold":70}'),
    )
    
    return spy


def test_paper_e2e_flow_complete(setup_paper_env: SpyBinanceClient, db: Database) -> None:
    """验证 Paper 模式端到端执行链路。"""
    spy = setup_paper_env
    app = TradingApp()
    
    # 执行一个轮回
    summary = app.run_once()
    
    # 验证是否成功处理并生成了至少 1 个信号
    assert summary["total_symbols"] > 0
    assert summary["generated_signals"] > 0
    assert summary["placed_orders"] > 0
    assert summary["applied_positions"] > 0
    
    # 1. 验证 signal 记录
    signal_count = db.query_one("SELECT COUNT(1) AS c FROM trade_signal")["c"]
    assert signal_count > 0
    
    # 2. 验证 local_order 有记录，且 status 为 PAPER_FILLED / FILLED
    latest_order = db.query_one("SELECT * FROM trade_order ORDER BY id DESC LIMIT 1")
    assert latest_order is not None
    assert latest_order["symbol"] == "BTCUSDT"
    assert latest_order["status"] in {"PAPER_FILLED", "FILLED"}
    
    # 3. 验证 position 被更新
    latest_pos = db.query_one("SELECT * FROM position WHERE symbol='BTCUSDT'")
    assert latest_pos is not None
    assert float(latest_pos["quantity"]) > 0
    assert latest_pos["status"] == "OPEN"
    
    # 4. 最重要：验证 create_market_order 没有被调用
    assert len(spy.create_market_order_calls) == 0

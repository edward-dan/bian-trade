import pytest
import os
import pandas as pd
import numpy as np
from db.database import Database
from services.risk_service import RiskService
from utils.config_loader import load_project_env

DB_FILE = "test_risk.db"

@pytest.fixture(autouse=True)
def setup_teardown():
    if os.path.exists(DB_FILE):
        os.remove(DB_FILE)
    yield
    if os.path.exists(DB_FILE):
        os.remove(DB_FILE)

@pytest.fixture
def db():
    database = Database(DB_FILE)
    with open("db/schema.sql", "r", encoding="utf-8") as f:
        database.execute_script(f.read())
    return database

@pytest.fixture
def risk_service(db):
    os.environ["MAX_DAILY_LOSS"] = "20"
    os.environ["MAX_DAILY_LOSS_PCT"] = "0.05"
    os.environ["MAX_CONSECUTIVE_LOSSES"] = "3"
    os.environ["RISK_COOLDOWN_MINUTES"] = "60"
    os.environ["MAX_DAILY_TRADES"] = "5"
    os.environ["MAX_DAILY_TRADES_PER_SYMBOL"] = "3"
    os.environ["MAX_TOTAL_EXPOSURE"] = "100"
    os.environ["MAX_ORDER_NOTIONAL"] = "20"
    os.environ["ENABLE_MARKET_ANOMALY_FILTER"] = "true"
    os.environ["MAX_KLINE_CHANGE_PCT"] = "0.03"
    os.environ["MIN_AVAILABLE_BALANCE"] = "20"
    load_project_env(force_reload=True)
    return RiskService(db)

def _insert_order(db, symbol="BTCUSDT", realized_pnl=0.0, time_offset="now"):
    sql = """
        INSERT INTO trade_order 
        (client_order_id, symbol, side, order_type, strategy_code, status, realized_pnl, updated_at, created_at)
        VALUES (hex(randomblob(4)), ?, 'BUY', 'MARKET', 'test', 'FILLED', ?, datetime(?), datetime(?))
    """
    db.execute(sql, (symbol, realized_pnl, time_offset, time_offset))

def _insert_position(db, symbol="BTCUSDT", qty=1, price=50):
    sql = """
        INSERT INTO position 
        (symbol, position_side, quantity, avg_price, status)
        VALUES (?, 'LONG', ?, ?, 'OPEN')
    """
    db.execute(sql, (symbol, qty, price))

# ----------------------------------------
# Daily Loss Tests
# ----------------------------------------
def test_daily_loss_limit(db, risk_service):
    _insert_order(db, realized_pnl=-15.0) # < 20 loss
    res = risk_service.evaluate_order_risk("live", "BTCUSDT", "OPEN_LONG", 1, 10, "test", initial_balance=1000)
    assert res["allowed"] is True

    _insert_order(db, realized_pnl=-10.0) # total loss = 25 > 20
    res = risk_service.evaluate_order_risk("live", "BTCUSDT", "OPEN_LONG", 1, 10, "test", initial_balance=1000)
    print(res)
    assert res["allowed"] is False
    assert res["reason"] == "MAX_DAILY_LOSS_EXCEEDED"

def test_daily_loss_pct(db, risk_service):
    _insert_order(db, realized_pnl=-10.0)
    res = risk_service.evaluate_order_risk("live", "BTCUSDT", "OPEN_LONG", 1, 10, "test", initial_balance=100) # 10% loss
    print(res)
    assert res["allowed"] is False
    assert res["reason"] == "MAX_DAILY_LOSS_PCT_EXCEEDED"

def test_close_intent_skips_daily_loss(db, risk_service):
    _insert_order(db, realized_pnl=-100.0)
    res = risk_service.evaluate_order_risk("live", "BTCUSDT", "CLOSE_LONG", 1, 10, "test")
    assert res["allowed"] is True

# ----------------------------------------
# Consecutive Loss Tests
# ----------------------------------------
def test_consecutive_losses_cooldown_active(db, risk_service):
    _insert_order(db, realized_pnl=-1.0, time_offset="now")
    _insert_order(db, realized_pnl=-1.0, time_offset="now")
    _insert_order(db, realized_pnl=-1.0, time_offset="now")
    
    res = risk_service.evaluate_order_risk("live", "ETHUSDT", "OPEN_LONG", 1, 10, "test")
    print(res)
    assert res["allowed"] is False
    assert res["reason"] == "CONSECUTIVE_LOSS_COOLDOWN"

# ----------------------------------------
# Trade Limits Tests
# ----------------------------------------
def test_daily_trades_per_symbol(db, risk_service):
    for _ in range(3):
        _insert_order(db, symbol="BTCUSDT")
        
    res = risk_service.evaluate_order_risk("live", "BTCUSDT", "OPEN_LONG", 1, 10, "test")
    print(res)
    assert res["allowed"] is False
    assert res["reason"] == "MAX_DAILY_TRADES_PER_SYMBOL_EXCEEDED"
    
    res2 = risk_service.evaluate_order_risk("live", "ETHUSDT", "OPEN_LONG", 1, 10, "test")
    assert res2["allowed"] is True

# ----------------------------------------
# Exposure Tests
# ----------------------------------------
def test_order_notional_exceeded(risk_service):
    # qty 1 * price 30 = 30 > 20
    res = risk_service.evaluate_order_risk("live", "BTCUSDT", "OPEN_LONG", 1, 30, "test")
    print(res)
    assert res["allowed"] is False
    assert res["reason"] == "ORDER_NOTIONAL_EXCEEDED"

def test_total_exposure_exceeded(db, risk_service):
    _insert_position(db, "BTCUSDT", 1, 50)
    _insert_position(db, "ETHUSDT", 2, 20)
    
    res = risk_service.evaluate_order_risk("live", "SOLUSDT", "OPEN_LONG", 1, 15, "test")
    print(res)
    assert res["allowed"] is False
    assert res["reason"] == "TOTAL_EXPOSURE_EXCEEDED"

# ----------------------------------------
# Market Anomaly Tests
# ----------------------------------------
def test_market_anomaly_huge_change(risk_service):
    kline = pd.Series({"open": 100, "close": 105, "high": 110, "low": 90}) # 5% > 3%
    res = risk_service.evaluate_order_risk("live", "BTCUSDT", "OPEN_LONG", 1, 10, "test", kline_row=kline)
    print(res)
    assert res["allowed"] is False
    assert res["reason"] == "KLINE_CHANGE_TOO_LARGE"

# ----------------------------------------
# Live Balance Tests
# ----------------------------------------
def test_balance_insufficient(risk_service):
    res = risk_service.evaluate_order_risk("live", "BTCUSDT", "OPEN_LONG", 1, 10, "test", available_balance=15.0)
    print(res)
    assert res["allowed"] is False
    assert res["reason"] == "INSUFFICIENT_BALANCE"

# ----------------------------------------
# Risk Event DB test
# ----------------------------------------
def test_record_risk_event(db, risk_service):
    risk_service.record_risk_event("BTCUSDT", "live", "test", "ORDER_REJECTED", False, "REASON", "Msg")
    row = db.query_one("SELECT * FROM risk_event")
    assert row["symbol"] == "BTCUSDT"
    assert row["reason"] == "REASON"

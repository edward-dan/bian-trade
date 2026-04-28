from __future__ import annotations

import pandas as pd
from tools.backtester import Backtester, Trade

def test_equity_and_drawdown():
    df = pd.DataFrame([
        # Bar 0: BUY at 100
        {"close": 100.0, "close_time": 1, "sma_10": 90.0, "sma_30": 80.0, "rsi": 30.0},
        # Bar 1: Price goes down to 50 (drawdown 50%)
        {"close": 50.0, "close_time": 2, "sma_10": 80.0, "sma_30": 70.0, "rsi": 30.0},
        # Bar 2: SELL at 50, open SHORT
        {"close": 50.0, "close_time": 3, "sma_10": 70.0, "sma_30": 80.0, "rsi": 80.0},
        # Bar 3: Price goes up to 200 (SHORT drawdown)
        {"close": 200.0, "close_time": 4, "sma_10": 80.0, "sma_30": 90.0, "rsi": 80.0},
        # Bar 4: BUY at 200, open LONG
        {"close": 200.0, "close_time": 5, "sma_10": 90.0, "sma_30": 80.0, "rsi": 30.0},
    ])
    
    bt = Backtester(
        symbol="BTC", interval="15m", limit=100, params={"short_window":10, "long_window":30, "buy_threshold":35, "sell_threshold":70},
        initial_balance=1000.0, fee_rate=0.0, slippage_bps=0.0
    )
    res = bt.run_on_dataframe(df)
    
    # 至少要有交易
    assert res.trade_count >= 2
    
    # Equity curve 必须每根 K 线都有
    assert len(res.equity_curve) == len(df)
    
    # 最大回撤应该是基于资金曲线的高点算出的
    # 初始 1000，开多后跌到 50，相当于腰斩，亏损 50%
    assert res.max_drawdown > 0
    assert res.max_drawdown_pct > 0
    
def test_consecutive_metrics():
    bt = Backtester("BTC", "15m", 100, {})
    # 伪造 trades
    bt.trades = []
    res = bt._calculate_advanced_metrics(bt.run_on_dataframe(pd.DataFrame()))
    
    res.trades = [
        Trade(1, "BTC", "LONG", "1", "2", 100, 110, 1, 10, 0, 10, 10, 1, ""), # Win
        Trade(2, "BTC", "LONG", "2", "3", 100, 110, 1, 10, 0, 10, 10, 1, ""), # Win
        Trade(3, "BTC", "LONG", "3", "4", 100, 90, 1, -10, 0, -10, -10, 1, ""), # Loss
        Trade(4, "BTC", "LONG", "4", "5", 100, 110, 1, 10, 0, 10, 10, 1, ""), # Win
    ]
    res.trade_count = 4
    
    res = bt._calculate_advanced_metrics(res)
    assert res.max_consecutive_wins == 2
    assert res.max_consecutive_losses == 1
    assert res.largest_win == 10
    assert res.largest_loss == 10

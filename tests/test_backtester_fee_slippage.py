from __future__ import annotations

import pandas as pd
from tools.backtester import Backtester

def test_fee_and_slippage():
    # 构造假数据: 一根 K线触发 BUY，另一根触发 SELL 平仓
    df = pd.DataFrame([
        {"close": 100.0, "close_time": 1, "sma_10": 90.0, "sma_30": 80.0, "rsi": 30.0}, # BUY
        {"close": 110.0, "close_time": 2, "sma_10": 80.0, "sma_30": 90.0, "rsi": 80.0}, # SELL (close long)
    ])
    
    # 无滑点，无手续费
    bt_no_fee = Backtester(
        symbol="BTC", interval="15m", limit=100, params={"short_window":10, "long_window":30, "buy_threshold":35, "sell_threshold":70},
        initial_balance=1000.0, fee_rate=0.0, slippage_bps=0.0, allow_short=False
    )
    res_no = bt_no_fee.run_on_dataframe(df)
    assert len(res_no.trades) == 1
    t_no = res_no.trades[0]
    assert t_no.entry_price == 100.0
    assert t_no.exit_price == 110.0
    assert t_no.gross_pnl > 0
    assert t_no.fee == 0.0
    assert t_no.net_pnl == t_no.gross_pnl
    
    # 启用滑点和手续费
    bt_fee = Backtester(
        symbol="BTC", interval="15m", limit=100, params={"short_window":10, "long_window":30, "buy_threshold":35, "sell_threshold":70},
        initial_balance=1000.0, fee_rate=0.001, slippage_bps=100.0, allow_short=False # 100 bps = 1%
    )
    res_fee = bt_fee.run_on_dataframe(df)
    t_fee = res_fee.trades[0]
    
    # BUY 滑点 1% -> entry_price 应该变大
    assert t_fee.entry_price == 101.0
    # SELL 滑点 1% -> exit_price 应该变小
    assert t_fee.exit_price == 108.9
    
    assert t_fee.gross_pnl < t_no.gross_pnl
    assert t_fee.fee > 0
    assert t_fee.net_pnl < t_fee.gross_pnl

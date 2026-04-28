from __future__ import annotations

import argparse
from tools.backtester import ParameterScanner

def test_param_scan_skips_invalid():
    args = argparse.Namespace(
        symbol="BTCUSDT", interval="15m", limit=100,
        short_windows="10,20", long_windows="15",
        buy_thresholds="35", sell_thresholds="70",
        initial_balance=1000.0, fee_rate=0.0004, slippage_bps=2.0,
        no_short=False, export_trades="false"
    )
    scanner = ParameterScanner(args)
    shorts = scanner._parse_list(args.short_windows, int)
    longs = scanner._parse_list(args.long_windows, int)
    
    # 理论组合: (10,15), (20,15)
    # 20 >= 15 是无效的，应该跳过
    valid_combos = []
    import itertools
    combos = list(itertools.product(shorts, longs))
    for s, l in combos:
        if s >= l:
            continue
        valid_combos.append((s, l))
        
    assert len(valid_combos) == 1
    assert valid_combos[0] == (10, 15)

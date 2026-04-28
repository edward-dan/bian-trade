"""测试 walk-forward 参数选择评分逻辑。"""
import pytest
from dataclasses import dataclass

@dataclass
class MockResult:
    profit_factor: float
    trade_count: int
    net_pnl: float
    max_drawdown_pct: float
    sharpe_ratio: float
    max_consecutive_losses: int

def test_score_key_logic():
    """验证评分排序逻辑是否符合预期优先级。"""
    # 模拟 run_walk_forward 中的 score_key
    def score_key(r):
        pf_ok = 1 if r.profit_factor >= 1.1 else 0
        trades_ok = 1 if r.trade_count >= 30 else 0
        pnl_ok = 1 if r.net_pnl > 0 else 0
        return (pf_ok, trades_ok, pnl_ok, -r.max_drawdown_pct, r.sharpe_ratio, -r.max_consecutive_losses)

    # R1: PF 达标，Trades 达标，PnL > 0, DD=10
    r1 = MockResult(1.2, 40, 100, 10.0, 1.5, 3)
    # R2: PF 不达标 (1.05)，其他项很好
    r2 = MockResult(1.05, 100, 500, 5.0, 2.0, 1)
    
    # R1 的分级权重更高 (pf_ok=1)，应排在前面
    assert score_key(r1) > score_key(r2)
    
    # R3: PF 达标，Trades 达标，PnL > 0, DD=5 (优于 R1)
    r3 = MockResult(1.2, 40, 100, 5.0, 1.5, 3)
    assert score_key(r3) > score_key(r1)

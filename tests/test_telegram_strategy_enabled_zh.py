from __future__ import annotations

from tools.enable_paper_strategy import build_paper_enable_message


def test_strategy_enabled_message_zh_format() -> None:
    text = build_paper_enable_message(
        {
            "symbol": "ETHUSDT",
            "interval": "1h",
            "strategy_code": "striker_v1",
            "strategy_version": "v_c2fd2b6b",
        },
        {
            "avg_test_return_pct": 5.528255982751122,
            "avg_test_profit_factor": 1.4771082575310357,
            "avg_test_max_drawdown_pct": 5.200722802494131,
        },
    )
    assert "【策略参数启用】" in text
    assert "模式：模拟盘" in text
    assert "策略版本：v_c2fd2b6b" in text
    assert "参数来源：Walk-forward" in text
    assert "参数状态：模拟盘启用" in text
    assert "真实下单：否" in text

from __future__ import annotations

from services.strategy_config_service import StrategyConfigService
from tools.compare_strategies import compare_strategies


def test_compare_strategies_returns_saved_config(db) -> None:
    service = StrategyConfigService(db)
    row = service.save_config(
        {
            "strategy_code": "striker_v1",
            "symbol": "ETHUSDT",
            "interval": "15m",
            "short_window": 9,
            "long_window": 21,
            "rsi_period": 14,
            "buy_threshold": 35,
            "sell_threshold": 65,
            "atr_period": 14,
            "tuning_enabled": False,
        },
        status="candidate",
        source="manual",
    )

    rows = compare_strategies()

    assert any(item["param_hash"] == row["param_hash"] for item in rows)

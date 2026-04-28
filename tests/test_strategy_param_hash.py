from __future__ import annotations

from services.strategy_config_service import generate_param_hash


def test_same_params_generate_same_hash() -> None:
    params_a = {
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
    }
    params_b = dict(reversed(list(params_a.items())))

    assert generate_param_hash(params_a) == generate_param_hash(params_b)


def test_different_params_generate_different_hash() -> None:
    params = {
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
    }
    changed = {**params, "short_window": 12}

    assert generate_param_hash(params) != generate_param_hash(changed)

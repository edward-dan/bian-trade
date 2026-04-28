from __future__ import annotations

from services.strategy_config_service import StrategyConfigValidator


def _enable_symbol(db, symbol: str = "ETHUSDT") -> None:
    cols = {r["name"] for r in db.query_all("PRAGMA table_info(symbol_config)")}
    if "market_type" not in cols:
        db.execute("ALTER TABLE symbol_config ADD COLUMN market_type TEXT NOT NULL DEFAULT 'spot'")
    db.execute(
        """
        INSERT INTO symbol_config (symbol, market_type, is_enabled)
        VALUES (?, 'usdm_futures', 1)
        ON CONFLICT(symbol) DO UPDATE SET is_enabled=1, market_type='usdm_futures'
        """,
        (symbol,),
    )


def _params() -> dict:
    return {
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
        "source": "manual",
        "status": "candidate",
    }


def test_validator_accepts_valid_candidate(db) -> None:
    _enable_symbol(db)
    validator = StrategyConfigValidator(db)

    result = validator.validate(_params(), status="candidate")

    assert result["valid"] is True
    assert result["reason"] == "PASS"


def test_validator_rejects_invalid_window(db) -> None:
    _enable_symbol(db)
    params = _params()
    params["short_window"] = 30
    params["long_window"] = 21

    result = StrategyConfigValidator(db).validate(params)

    assert result["valid"] is False
    assert result["reason"] == "INVALID_WINDOW"


def test_live_enabled_requires_evaluation(db) -> None:
    _enable_symbol(db)
    params = _params()
    params["status"] = "live_enabled"

    result = StrategyConfigValidator(db).validate(params, status="live_enabled")

    assert result["valid"] is False
    assert result["reason"] == "LIVE_REQUIRES_VERIFICATION"

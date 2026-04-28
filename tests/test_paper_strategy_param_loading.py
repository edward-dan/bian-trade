from __future__ import annotations

from services.signal_service import SignalService
from services.strategy_config_service import StrategyConfigService


def _seed_rows(db) -> None:
    db.execute("DELETE FROM strategy_config")
    db.execute("INSERT OR IGNORE INTO symbol_config (symbol, is_enabled) VALUES ('ETHUSDT', 1)")
    service = StrategyConfigService(db)
    service.save_config(
        {
            "strategy_code": "striker_v1",
            "strategy_version": "v_old",
            "symbol": "ETHUSDT",
            "interval": "1h",
            "short_window": 9,
            "long_window": 21,
            "rsi_period": 14,
            "buy_threshold": 35,
            "sell_threshold": 65,
            "atr_period": 14,
            "tuning_enabled": False,
        },
        status="candidate",
        source="walk_forward",
    )
    service.save_config(
        {
            "strategy_code": "striker_v1",
            "strategy_version": "v_c2fd2b6b",
            "symbol": "ETHUSDT",
            "interval": "1h",
            "short_window": 10,
            "long_window": 60,
            "rsi_period": 14,
            "buy_threshold": 35,
            "sell_threshold": 65,
            "atr_period": 14,
            "tuning_enabled": False,
        },
        status="paper_enabled",
        source="walk_forward",
    )


def test_paper_prefers_paper_enabled(monkeypatch, db) -> None:
    _seed_rows(db)
    monkeypatch.setenv("ORDER_MODE", "paper")

    svc = SignalService(db=db, default_strategy_code="striker_v1")
    cfg = svc.load_strategy_config("striker_v1")

    assert cfg is not None
    assert cfg["status"] == "paper_enabled"
    assert str(cfg["strategy_version"]).startswith("v_") or cfg["strategy_version"] == "v_c2fd2b6b"


def test_paper_no_qualified_param_returns_none(monkeypatch, db) -> None:
    db.execute("DELETE FROM strategy_config")
    monkeypatch.setenv("ORDER_MODE", "paper")

    svc = SignalService(db=db, default_strategy_code="striker_v1")
    cfg = svc.load_strategy_config("striker_v1")
    assert cfg is None

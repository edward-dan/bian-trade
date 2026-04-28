from __future__ import annotations

import pytest

from services.signal_service import SignalService


def test_live_rejects_paper_enabled(monkeypatch, db) -> None:
    db.execute("DELETE FROM strategy_config")
    db.execute(
        """
        INSERT INTO strategy_config (
            strategy_code, strategy_name, params_json, strategy_version, symbol, interval,
            source, status, param_hash, is_enabled
        ) VALUES (
            'striker_v1', 'Striker V1',
            '{"short_window":10,"long_window":60,"rsi_period":14,"buy_threshold":35,"sell_threshold":65}',
            'v_c2fd2b6b', 'ETHUSDT', '1h',
            'walk_forward', 'paper_enabled', 'c2fd2b6b2e9fcd91', 1
        )
        """
    )
    monkeypatch.setenv("ORDER_MODE", "live")
    svc = SignalService(db=db, default_strategy_code="striker_v1")
    with pytest.raises(RuntimeError, match="No live_enabled"):
        svc.load_strategy_config("striker_v1")

from __future__ import annotations

import pytest

from services.signal_service import SignalService


def _insert_strategy(db, status: str) -> None:
    db.execute("DELETE FROM strategy_config")
    db.execute(
        """
        INSERT INTO strategy_config (
            strategy_code, strategy_name, params_json, is_enabled, status
        ) VALUES ('striker_v1', 'Striker V1', ?, 1, ?)
        """,
        ('{"short_window":9,"long_window":21,"rsi_period":14,"buy_threshold":35,"sell_threshold":65}', status),
    )


def test_signal_only_can_load_draft(monkeypatch, db) -> None:
    monkeypatch.setenv("ORDER_MODE", "signal_only")
    _insert_strategy(db, "draft")

    cfg = SignalService(db=db).load_strategy_config("striker_v1")

    assert cfg is not None
    assert cfg["status"] == "draft"


def test_paper_rejects_draft(monkeypatch, db) -> None:
    monkeypatch.setenv("ORDER_MODE", "paper")
    _insert_strategy(db, "draft")

    cfg = SignalService(db=db).load_strategy_config("striker_v1")

    assert cfg is None


def test_live_rejects_candidate(monkeypatch, db) -> None:
    monkeypatch.setenv("ORDER_MODE", "live")
    _insert_strategy(db, "candidate")

    with pytest.raises(RuntimeError, match="No live_enabled"):
        SignalService(db=db).load_strategy_config("striker_v1")


def test_disabled_not_loaded(monkeypatch, db) -> None:
    monkeypatch.setenv("ORDER_MODE", "signal_only")
    _insert_strategy(db, "disabled")

    cfg = SignalService(db=db).load_strategy_config("striker_v1")

    assert cfg is None

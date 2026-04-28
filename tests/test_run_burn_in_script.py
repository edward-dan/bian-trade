from __future__ import annotations

import pytest

from tests.test_burn_in_service import CountingClient, _set_live_burn_in_env


def test_run_burn_in_disabled_exits_without_create_order(monkeypatch: pytest.MonkeyPatch, db) -> None:
    _set_live_burn_in_env(monkeypatch)
    monkeypatch.setenv("BURN_IN_ENABLED", "false")

    import tools.run_burn_in as run_burn_in_module

    client = CountingClient()
    monkeypatch.setattr(run_burn_in_module, "BinanceClient", lambda: client)

    report = run_burn_in_module.run_burn_in()

    assert report["started"] is False
    assert report["live_orders"] == 0
    assert len(client.create_order_calls) == 0
    assert report["errors"]

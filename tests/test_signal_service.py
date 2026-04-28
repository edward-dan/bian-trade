from __future__ import annotations

import json

import pandas as pd
import pytest

from db.database import Database
from services.signal_service import SignalService


@pytest.fixture()
def seeded_configs(db: Database) -> None:
    db.execute(
        """
        INSERT INTO symbol_config (symbol, is_enabled)
        VALUES (?, 1)
        """,
        ("BTCUSDT",),
    )
    db.execute(
        """
        INSERT INTO strategy_config (
            strategy_code,
            strategy_name,
            params_json,
            is_enabled
        ) VALUES (?, ?, ?, 1)
        """,
        (
            "striker_v1",
            "Striker V1",
            json.dumps(
                {
                    "short_window": 10,
                    "long_window": 30,
                    "rsi_period": 14,
                    "buy_threshold": 35,
                    "sell_threshold": 70,
                }
            ),
        ),
    )


@pytest.fixture()
def signal_service(db: Database) -> SignalService:
    return SignalService(db=db, default_strategy_code="striker_v1")


@pytest.fixture()
def buy_dataframe() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "open_time": pd.to_datetime(
                [
                    "2026-04-23 10:00:00",
                    "2026-04-23 10:15:00",
                    "2026-04-23 10:30:00",
                ]
            ),
            "close_time": pd.to_datetime(
                [
                    "2026-04-23 10:14:59",
                    "2026-04-23 10:29:59",
                    "2026-04-23 10:44:59",
                ]
            ),
            "close": [100.0, 101.0, 102.0],
            "sma_10": [99.0, 100.2, 101.2],
            "sma_30": [99.5, 99.8, 100.6],
            "rsi": [45.0, 38.0, 30.0],
        }
    )


def test_load_default_strategy_config(signal_service: SignalService, seeded_configs: None) -> None:
    config = signal_service.load_strategy_config()

    assert config is not None
    assert config["strategy_code"] == "striker_v1"
    assert config["is_enabled"] == 1


def test_generate_buy_signal(
    signal_service: SignalService,
    seeded_configs: None,
    buy_dataframe: pd.DataFrame,
) -> None:
    signal = signal_service.generate_signal_for_symbol("BTCUSDT", buy_dataframe)

    assert signal["symbol"] == "BTCUSDT"
    assert signal["strategy_code"] == "striker_v1"
    assert signal["signal_type"] == "BUY"
    assert signal["signal_price"] == pytest.approx(102.0)
    assert isinstance(signal["signal_time"], str)

    extra = json.loads(signal["extra_json"])
    assert extra["short_window"] == 10
    assert extra["long_window"] == 30
    assert extra["latest_short_sma"] == pytest.approx(101.2)
    assert extra["latest_long_sma"] == pytest.approx(100.6)
    assert extra["latest_rsi"] == pytest.approx(30.0)


def test_generate_hold_signal_when_dataframe_invalid(
    signal_service: SignalService,
    seeded_configs: None,
) -> None:
    invalid_df = pd.DataFrame()

    signal = signal_service.generate_signal_for_symbol("BTCUSDT", invalid_df)

    assert signal["symbol"] == "BTCUSDT"
    assert signal["strategy_code"] == "striker_v1"
    assert signal["signal_type"] == "HOLD"
    assert signal["signal_price"] is None


def test_save_signal_to_db(
    signal_service: SignalService,
    seeded_configs: None,
    buy_dataframe: pd.DataFrame,
    db: Database,
) -> None:
    signal = signal_service.generate_signal_for_symbol("BTCUSDT", buy_dataframe)

    affected = signal_service.save_signal(signal)

    assert affected == 1

    row = db.query_one(
        """
        SELECT symbol, strategy_code, signal_type, signal_price, signal_time, extra_json
        FROM trade_signal
        WHERE symbol = ? AND strategy_code = ?
        ORDER BY id DESC
        LIMIT 1
        """,
        ("BTCUSDT", "striker_v1"),
    )

    assert row is not None
    assert row["symbol"] == "BTCUSDT"
    assert row["strategy_code"] == "striker_v1"
    assert row["signal_type"] == "BUY"
    assert row["signal_price"] == pytest.approx(102.0)
    assert isinstance(row["signal_time"], str)
    assert isinstance(row["extra_json"], str)

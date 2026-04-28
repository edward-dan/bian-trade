from __future__ import annotations

import csv
from pathlib import Path

from services.strategy_config_service import StrategyConfigService, generate_param_hash
from tools.enable_live_strategy import enable_live
from tools.enable_paper_strategy import build_paper_enable_message, enable_paper
from tools.import_walk_forward_candidates import import_walk_forward_candidates


def _write_walk_forward_csv(path: Path, rows: list[dict[str, str]]) -> None:
    headers = [
        "window_id",
        "window_status",
        "overfit_warning",
        "symbol",
        "interval",
        "selected_short_window",
        "selected_long_window",
        "selected_buy_threshold",
        "selected_sell_threshold",
        "test_profit_factor",
        "test_total_return_pct",
        "test_max_drawdown_pct",
        "test_total_trades",
    ]
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=headers)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def _seed_symbol(db) -> None:
    cols = {r["name"] for r in db.query_all("PRAGMA table_info(symbol_config)")}
    if "market_type" not in cols:
        db.execute("ALTER TABLE symbol_config ADD COLUMN market_type TEXT NOT NULL DEFAULT 'spot'")
    db.execute(
        """
        INSERT INTO symbol_config (symbol, market_type, is_enabled)
        VALUES ('ETHUSDT', 'usdm_futures', 1)
        ON CONFLICT(symbol) DO UPDATE SET
            market_type = excluded.market_type,
            is_enabled = excluded.is_enabled
        """
    )


def test_enable_paper_requires_walk_forward_thresholds(db, tmp_path) -> None:
    _seed_symbol(db)
    report = tmp_path / "walk_forward_ETHUSDT_1h.csv"
    _write_walk_forward_csv(
        report,
        [
            {
                "window_id": "1",
                "window_status": "SUCCESS",
                "overfit_warning": "false",
                "symbol": "ETHUSDT",
                "interval": "1h",
                "selected_short_window": "10",
                "selected_long_window": "60",
                "selected_buy_threshold": "35",
                "selected_sell_threshold": "65",
                "test_profit_factor": "1.30",
                "test_total_return_pct": "4.2",
                "test_max_drawdown_pct": "8.0",
                "test_total_trades": "18",
            },
            {
                "window_id": "2",
                "window_status": "SUCCESS",
                "overfit_warning": "false",
                "symbol": "ETHUSDT",
                "interval": "1h",
                "selected_short_window": "10",
                "selected_long_window": "60",
                "selected_buy_threshold": "35",
                "selected_sell_threshold": "65",
                "test_profit_factor": "1.20",
                "test_total_return_pct": "2.5",
                "test_max_drawdown_pct": "9.5",
                "test_total_trades": "16",
            },
        ],
    )

    args = type(
        "Args",
        (),
        {
            "source_report": str(report),
            "target_status": "candidate",
            "strategy_code": "striker_v1",
            "symbol": "ETHUSDT",
            "interval": "1h",
            "rsi_period": 14,
            "atr_period": 14,
            "tuning_enabled": "false",
            "min_total_trades": 10,
        },
    )()
    imported = import_walk_forward_candidates(args)
    assert imported["success"] is True
    assert imported["imported_count"] == 1

    param_hash = imported["items"][0]["param_hash"]
    rejected = enable_paper("missing_hash")
    accepted = enable_paper(param_hash)

    assert rejected["success"] is False
    assert accepted["success"] is True
    assert accepted["param_hash"] == param_hash
    assert accepted["metrics"]["avg_test_profit_factor"] >= 1.1
    assert accepted["metrics"]["avg_test_return_pct"] > 0
    assert accepted["metrics"]["avg_test_max_drawdown_pct"] <= 15
    assert accepted["metrics"]["negative_test_window_ratio"] <= 0.4


def test_enable_paper_rejects_low_profit_factor(db, tmp_path) -> None:
    _seed_symbol(db)
    report = tmp_path / "walk_forward_ETHUSDT_1h.csv"
    _write_walk_forward_csv(
        report,
        [
            {
                "window_id": "1",
                "window_status": "SUCCESS",
                "overfit_warning": "false",
                "symbol": "ETHUSDT",
                "interval": "1h",
                "selected_short_window": "20",
                "selected_long_window": "80",
                "selected_buy_threshold": "35",
                "selected_sell_threshold": "65",
                "test_profit_factor": "1.01",
                "test_total_return_pct": "1.2",
                "test_max_drawdown_pct": "8.0",
                "test_total_trades": "20",
            }
        ],
    )
    args = type(
        "Args",
        (),
        {
            "source_report": str(report),
            "target_status": "candidate",
            "strategy_code": "striker_v1",
            "symbol": "ETHUSDT",
            "interval": "1h",
            "rsi_period": 14,
            "atr_period": 14,
            "tuning_enabled": "false",
            "min_total_trades": 10,
        },
    )()
    imported = import_walk_forward_candidates(args)
    param_hash = imported["items"][0]["param_hash"]
    result = enable_paper(param_hash)
    assert result["success"] is False
    assert result["reason"] == "LOW_TEST_PROFIT_FACTOR"


def test_enable_live_requires_confirmation(db) -> None:
    _seed_symbol(db)
    service = StrategyConfigService(db)
    params = {
        "strategy_code": "striker_v1",
        "symbol": "ETHUSDT",
        "interval": "1h",
        "short_window": 10,
        "long_window": 60,
        "rsi_period": 14,
        "buy_threshold": 35,
        "sell_threshold": 65,
        "atr_period": 14,
        "tuning_enabled": False,
    }
    row = service.save_config(params, status="candidate", source="walk_forward")
    param_hash = row["param_hash"] or generate_param_hash(params)

    result = enable_live([param_hash], confirm="WRONG")
    assert result["success"] is False
    assert result["reason"] == "CONFIRMATION_REQUIRED"


def test_enable_live_requires_paper_and_burn_in_evaluations(db) -> None:
    _seed_symbol(db)
    service = StrategyConfigService(db)
    params = {
        "strategy_code": "striker_v1",
        "symbol": "ETHUSDT",
        "interval": "1h",
        "short_window": 10,
        "long_window": 60,
        "rsi_period": 14,
        "buy_threshold": 35,
        "sell_threshold": 65,
        "atr_period": 14,
        "tuning_enabled": False,
    }
    row = service.save_config(params, status="candidate", source="walk_forward")
    param_hash = row["param_hash"] or generate_param_hash(params)

    db.execute(
        """
        INSERT INTO strategy_evaluation (
            strategy_code, strategy_version, symbol, interval, param_hash,
            evaluation_type, total_trades, sample_sufficient, overfit_warning
        ) VALUES ('striker_v1', 'v1', 'ETHUSDT', '1h', ?, 'paper', 20, 1, 0)
        """,
        (param_hash,),
    )

    missing_burn = enable_live([param_hash], confirm="I_UNDERSTAND_STRATEGY_RISK")
    db.execute(
        """
        INSERT INTO strategy_evaluation (
            strategy_code, strategy_version, symbol, interval, param_hash,
            evaluation_type, total_trades, sample_sufficient, overfit_warning
        ) VALUES ('striker_v1', 'v1', 'ETHUSDT', '1h', ?, 'burn_in', 20, 1, 0)
        """,
        (param_hash,),
    )
    accepted = enable_live([param_hash], confirm="I_UNDERSTAND_STRATEGY_RISK")

    assert missing_burn["success"] is False
    assert missing_burn["reason"] == "BURN_IN_OR_LIVE_EVALUATION_REQUIRED"
    assert accepted["success"] is True


def test_paper_enable_message_is_chinese() -> None:
    msg = build_paper_enable_message(
        {
            "symbol": "ETHUSDT",
            "interval": "1h",
            "strategy_code": "striker_v1",
        },
        {
            "avg_test_return_pct": 3.5,
            "avg_test_profit_factor": 1.24,
            "avg_test_max_drawdown_pct": 7.15,
        },
    )
    assert "【策略参数启用】" in msg
    assert "模式：模拟盘" in msg
    assert "参数来源：Walk-forward" in msg
    assert "不代表未来收益" in msg

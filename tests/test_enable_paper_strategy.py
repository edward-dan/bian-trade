from __future__ import annotations

from services.strategy_config_service import StrategyConfigService, generate_param_hash
from tools.enable_paper_strategy import enable_paper


def _seed_symbol(db) -> None:
    db.execute("INSERT OR IGNORE INTO symbol_config (symbol, is_enabled) VALUES ('ETHUSDT', 1)")


def _seed_candidate(db, *, short_window: int, long_window: int, status: str = "candidate") -> str:
    service = StrategyConfigService(db)
    params = {
        "strategy_code": "striker_v1",
        "symbol": "ETHUSDT",
        "interval": "1h",
        "short_window": short_window,
        "long_window": long_window,
        "rsi_period": 14,
        "buy_threshold": 35,
        "sell_threshold": 65,
        "atr_period": 14,
        "tuning_enabled": False,
        "take_profit_pct": 0.03,
        "stop_loss_pct": 0.01,
        "cooldown_bars_after_stop_loss": 12,
        "max_consecutive_stop_losses": 2,
        "cooldown_bars_after_consecutive_stop_losses": 24,
    }
    row = service.save_config(params, status=status, source="walk_forward")
    return str(row.get("param_hash") or generate_param_hash(params))


def _seed_walk_forward_eval(db, param_hash: str, *, pf: float, ret: float, dd: float, neg_ratio: float = 0.0) -> None:
    db.execute(
        """
        INSERT INTO strategy_evaluation (
            strategy_code, strategy_version, symbol, interval, param_hash,
            evaluation_type, source_report, window_ids,
            avg_test_return_pct, avg_test_profit_factor, avg_test_max_drawdown_pct,
            negative_test_window_ratio, overfit_warning, sample_sufficient, report_path,
            total_bars, total_trades, win_rate, total_return_pct, max_drawdown_pct, profit_factor, expectancy
        ) VALUES (
            'striker_v1', 'v1', 'ETHUSDT', '1h', ?,
            'walk_forward', 'reports/walk_forward_ETHUSDT_1h.csv', '[3,4,5]',
            ?, ?, ?, ?, 0, 1, 'reports/walk_forward_ETHUSDT_1h.csv',
            3, 30, 66.7, ?, ?, ?, ?
        )
        """,
        (param_hash, ret, pf, dd, neg_ratio, ret, dd, pf, neg_ratio),
    )


def test_candidate_can_promote_to_paper_enabled(db) -> None:
    _seed_symbol(db)
    target_hash = _seed_candidate(db, short_window=10, long_window=60, status="candidate")
    _seed_walk_forward_eval(db, target_hash, pf=1.47, ret=5.53, dd=5.20, neg_ratio=0.0)

    result = enable_paper(
        target_hash,
        strategy_code="striker_v1",
        symbol="ETHUSDT",
        interval="1h",
    )
    assert result["success"] is True
    row = db.query_one("SELECT status FROM strategy_config WHERE param_hash = ?", (target_hash,))
    assert row["status"] == "paper_enabled"


def test_only_one_paper_enabled_per_scope(db) -> None:
    _seed_symbol(db)
    old_hash = _seed_candidate(db, short_window=9, long_window=50, status="paper_enabled")
    new_hash = _seed_candidate(db, short_window=10, long_window=60, status="candidate")
    _seed_walk_forward_eval(db, new_hash, pf=1.3, ret=3.0, dd=8.0, neg_ratio=0.0)

    result = enable_paper(new_hash, strategy_code="striker_v1", symbol="ETHUSDT", interval="1h")
    assert result["success"] is True
    assert old_hash in result["downgraded_param_hashes"]

    old_row = db.query_one("SELECT status FROM strategy_config WHERE param_hash = ?", (old_hash,))
    new_row = db.query_one("SELECT status FROM strategy_config WHERE param_hash = ?", (new_hash,))
    assert old_row["status"] == "candidate"
    assert new_row["status"] == "paper_enabled"


def test_enable_paper_idempotent(db) -> None:
    _seed_symbol(db)
    target_hash = _seed_candidate(db, short_window=12, long_window=80, status="candidate")
    _seed_walk_forward_eval(db, target_hash, pf=1.2, ret=2.0, dd=7.0, neg_ratio=0.0)

    first = enable_paper(target_hash, strategy_code="striker_v1", symbol="ETHUSDT", interval="1h")
    second = enable_paper(target_hash, strategy_code="striker_v1", symbol="ETHUSDT", interval="1h")

    assert first["success"] is True
    assert second["success"] is True
    assert second.get("idempotent") is True

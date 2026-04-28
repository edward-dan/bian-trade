from __future__ import annotations

from services.strategy_config_service import detect_overfit_warning


def test_train_good_test_bad_marks_overfit() -> None:
    assert detect_overfit_warning(
        {
            "train_sharpe": 2.5,
            "test_sharpe": 0,
            "train_return_pct": 15,
            "test_return_pct": -1,
            "total_trades": 20,
        }
    )


def test_too_few_trades_marks_overfit() -> None:
    assert detect_overfit_warning({"total_trades": 4})


def test_reasonable_metrics_no_warning() -> None:
    assert not detect_overfit_warning(
        {
            "train_sharpe": 1.2,
            "test_sharpe": 0.8,
            "train_return_pct": 6,
            "test_return_pct": 3,
            "total_trades": 12,
            "max_drawdown_pct": 8,
        }
    )

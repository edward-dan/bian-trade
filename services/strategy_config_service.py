from __future__ import annotations

import hashlib
import json
import logging
from typing import Any

from db.database import Database
from services.schema_service import ensure_core_schema
from utils.config_loader import get_env, load_project_env


SUPPORTED_INTERVALS = {
    "1m",
    "3m",
    "5m",
    "15m",
    "30m",
    "1h",
    "2h",
    "4h",
    "1d",
}

STRATEGY_SOURCES = {"manual", "backtest", "param_scan", "walk_forward", "paper_verified", "live_verified"}
STRATEGY_STATUSES = {"draft", "candidate", "paper_enabled", "live_enabled", "disabled"}
MODE_ALLOWED_STATUSES = {
    "signal_only": {"draft", "candidate", "paper_enabled"},
    "paper": {"candidate", "paper_enabled"},
    "live": {"live_enabled"},
}


def normalize_strategy_params(params: dict[str, Any]) -> dict[str, Any]:
    """Return canonical strategy parameter payload for hashing and storage."""
    return {
        "strategy_code": str(params.get("strategy_code", "striker_v1")).strip().lower(),
        "symbol": str(params.get("symbol", "")).strip().upper(),
        "interval": str(params.get("interval", "15m")).strip(),
        "short_window": int(params.get("short_window", 10)),
        "long_window": int(params.get("long_window", 30)),
        "rsi_period": int(params.get("rsi_period", 14)),
        "buy_threshold": float(params.get("buy_threshold", 35)),
        "sell_threshold": float(params.get("sell_threshold", 70)),
        "atr_period": int(params.get("atr_period", 14)),
        "tuning_enabled": bool(params.get("tuning_enabled", False)),
    }


def generate_param_hash(params: dict[str, Any]) -> str:
    """Generate stable hash for one strategy parameter set."""
    normalized = normalize_strategy_params(params)
    payload = json.dumps(normalized, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def detect_overfit_warning(metrics: dict[str, Any]) -> bool:
    """Detect common overfit patterns without blocking result persistence."""
    train_sharpe = float(metrics.get("train_sharpe", metrics.get("sharpe_ratio", 0)) or 0)
    test_sharpe = float(metrics.get("test_sharpe", train_sharpe) or 0)
    train_return = float(metrics.get("train_return_pct", metrics.get("total_return_pct", 0)) or 0)
    test_return = float(metrics.get("test_return_pct", train_return) or 0)
    total_trades = int(float(metrics.get("total_trades", metrics.get("test_total_trades", 0)) or 0))
    max_drawdown = float(metrics.get("max_drawdown_pct", metrics.get("test_max_drawdown_pct", 0)) or 0)
    largest_win_pct = float(metrics.get("largest_win_pct", 0) or 0)
    total_return_pct = abs(float(metrics.get("total_return_pct", test_return) or 0))
    multi_symbol_failed = bool(metrics.get("multi_symbol_underperform", False))

    if train_sharpe > 2 and test_sharpe <= 0:
        return True
    if train_return > 10 and test_return <= 0:
        return True
    if total_trades < 5:
        return True
    if multi_symbol_failed:
        return True
    if max_drawdown > 25:
        return True
    if total_return_pct > 0 and largest_win_pct > total_return_pct * 0.8:
        return True
    return False


class StrategyConfigValidator:
    """Validate strategy parameters and promotion readiness."""

    def __init__(self, db: Database | None = None) -> None:
        load_project_env()
        self.db = db or Database()
        ensure_core_schema(self.db)
        self.logger = logging.getLogger(self.__class__.__name__)

    @staticmethod
    def _result(valid: bool, reason: str, message: str, **extra: Any) -> dict[str, Any]:
        return {"valid": valid, "reason": reason, "message": message, **extra}

    def _symbol_enabled(self, symbol: str) -> bool:
        cols = {r["name"] for r in self.db.query_all("PRAGMA table_info(symbol_config)")}
        if "is_enabled" in cols:
            cond = "is_enabled = 1"
        elif "enabled" in cols:
            cond = "enabled = 1"
        elif "status" in cols:
            cond = "LOWER(status) = 'enabled'"
        else:
            cond = "1 = 1"
        row = self.db.query_one(
            f"""
            SELECT 1
            FROM symbol_config
            WHERE symbol = ? AND {cond}
            LIMIT 1
            """,
            (symbol.upper(),),
        )
        return row is not None

    def _has_verification(self, param_hash: str, min_total_trades: int = 10) -> bool:
        row = self.db.query_one(
            """
            SELECT 1
            FROM strategy_evaluation
            WHERE param_hash = ?
              AND sample_sufficient = 1
              AND overfit_warning = 0
              AND total_trades >= ?
              AND evaluation_type IN ('backtest', 'walk_forward', 'paper', 'burn_in', 'live')
            LIMIT 1
            """,
            (param_hash, min_total_trades),
        )
        return row is not None

    def validate(
        self,
        params: dict[str, Any],
        *,
        status: str | None = None,
        require_symbol_enabled: bool = True,
        min_live_trades: int = 10,
    ) -> dict[str, Any]:
        try:
            p = normalize_strategy_params(params)
        except Exception as exc:
            return self._result(False, "INVALID_PARAMS", str(exc))

        if p["short_window"] <= 1:
            return self._result(False, "INVALID_WINDOW", "short_window must be > 1")
        if p["long_window"] <= p["short_window"]:
            return self._result(False, "INVALID_WINDOW", "short_window must be less than long_window")
        if p["rsi_period"] <= 1:
            return self._result(False, "INVALID_RSI_PERIOD", "rsi_period must be > 1")
        if p["buy_threshold"] >= p["sell_threshold"]:
            return self._result(False, "INVALID_RSI_THRESHOLD", "buy_threshold must be less than sell_threshold")
        if not 20 <= p["buy_threshold"] <= 50:
            return self._result(False, "INVALID_BUY_THRESHOLD", "buy_threshold should be between 20 and 50")
        if not 50 <= p["sell_threshold"] <= 80:
            return self._result(False, "INVALID_SELL_THRESHOLD", "sell_threshold should be between 50 and 80")
        if p["interval"] not in SUPPORTED_INTERVALS:
            return self._result(False, "INVALID_INTERVAL", f"unsupported interval: {p['interval']}")
        if require_symbol_enabled and p["symbol"] and not self._symbol_enabled(p["symbol"]):
            return self._result(False, "SYMBOL_NOT_ENABLED", f"symbol is not enabled: {p['symbol']}")

        target_status = status or str(params.get("status", "candidate"))
        if target_status not in STRATEGY_STATUSES:
            return self._result(False, "INVALID_STATUS", f"unsupported status: {target_status}")
        if str(params.get("source", "manual")) not in STRATEGY_SOURCES:
            return self._result(False, "INVALID_SOURCE", f"unsupported source: {params.get('source')}")

        param_hash = params.get("param_hash") or generate_param_hash(p)
        if target_status == "live_enabled":
            backtest_report_id = params.get("backtest_report_id")
            if not backtest_report_id and not self._has_verification(str(param_hash), min_live_trades):
                return self._result(
                    False,
                    "LIVE_REQUIRES_VERIFICATION",
                    "live_enabled params require sufficient evaluation records",
                    param_hash=param_hash,
                )

        return self._result(True, "PASS", "strategy params valid", param_hash=param_hash, normalized=p)


class StrategyConfigService:
    """Persistence helper for versioned strategy configs and evaluations."""

    def __init__(self, db: Database | None = None) -> None:
        load_project_env()
        self.db = db or Database()
        self.logger = logging.getLogger(self.__class__.__name__)
        self.ensure_schema()

    def ensure_schema(self) -> None:
        """Make existing SQLite databases compatible with strategy governance."""
        ensure_core_schema(self.db)

        columns = {row["name"] for row in self.db.query_all("PRAGMA table_info(strategy_config)")}
        additions = {
            "strategy_name": "TEXT NOT NULL DEFAULT ''",
            "params_json": "TEXT NOT NULL DEFAULT '{}'",
            "strategy_version": "TEXT NOT NULL DEFAULT 'v1'",
            "symbol": "TEXT NOT NULL DEFAULT ''",
            "interval": "TEXT NOT NULL DEFAULT '15m'",
            "short_window": "INTEGER NOT NULL DEFAULT 10",
            "long_window": "INTEGER NOT NULL DEFAULT 30",
            "rsi_period": "INTEGER NOT NULL DEFAULT 14",
            "buy_threshold": "REAL NOT NULL DEFAULT 35",
            "sell_threshold": "REAL NOT NULL DEFAULT 70",
            "take_profit_pct": "REAL NOT NULL DEFAULT 0",
            "stop_loss_pct": "REAL NOT NULL DEFAULT 0",
            "same_bar_policy": "TEXT NOT NULL DEFAULT 'conservative'",
            "cooldown_scope": "TEXT NOT NULL DEFAULT 'symbol'",
            "cooldown_bars_after_loss": "INTEGER NOT NULL DEFAULT 0",
            "cooldown_bars_after_stop_loss": "INTEGER NOT NULL DEFAULT 12",
            "max_consecutive_stop_losses": "INTEGER NOT NULL DEFAULT 3",
            "cooldown_bars_after_consecutive_stop_losses": "INTEGER NOT NULL DEFAULT 24",
            "atr_period": "INTEGER NOT NULL DEFAULT 14",
            "tuning_enabled": "INTEGER NOT NULL DEFAULT 0",
            "source": "TEXT NOT NULL DEFAULT 'manual'",
            "status": "TEXT NOT NULL DEFAULT 'candidate'",
            "param_hash": "TEXT NOT NULL DEFAULT ''",
            "evaluation_json": "TEXT NOT NULL DEFAULT '{}'",
            "backtest_report_id": "INTEGER",
            "is_enabled": "INTEGER NOT NULL DEFAULT 1",
            "created_at": "DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP",
            "updated_at": "DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP",
        }
        for column, ddl in additions.items():
            if column not in columns:
                self.db.execute(f"ALTER TABLE strategy_config ADD COLUMN {column} {ddl}")

        self.db.execute("CREATE INDEX IF NOT EXISTS idx_strategy_config_status ON strategy_config (strategy_code, status)")
        self.db.execute("CREATE INDEX IF NOT EXISTS idx_strategy_config_hash ON strategy_config (param_hash)")

        # Deduplicate non-empty hashes before creating unique index to keep migration idempotent.
        dup_rows = self.db.query_all(
            """
            SELECT id, param_hash
            FROM strategy_config
            WHERE param_hash IS NOT NULL AND TRIM(param_hash) <> ''
            ORDER BY param_hash, id DESC
            """
        )
        seen_hashes: set[str] = set()
        for row in dup_rows:
            row_hash = str(row.get("param_hash") or "").strip()
            if not row_hash:
                continue
            if row_hash in seen_hashes:
                self.db.execute("UPDATE strategy_config SET param_hash = '' WHERE id = ?", (row["id"],))
            else:
                seen_hashes.add(row_hash)

        self.db.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_strategy_config_param_hash
            ON strategy_config(param_hash)
            WHERE param_hash <> ''
            """
        )
        self.db.execute(
            """
            CREATE TABLE IF NOT EXISTS strategy_evaluation (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                strategy_code TEXT NOT NULL,
                strategy_version TEXT NOT NULL DEFAULT 'v1',
                symbol TEXT NOT NULL,
                interval TEXT NOT NULL DEFAULT '15m',
                param_hash TEXT NOT NULL,
                evaluation_type TEXT NOT NULL CHECK (evaluation_type IN ('backtest', 'walk_forward', 'paper', 'burn_in', 'live')),
                start_time DATETIME,
                end_time DATETIME,
                total_bars INTEGER NOT NULL DEFAULT 0,
                total_trades INTEGER NOT NULL DEFAULT 0,
                win_rate REAL NOT NULL DEFAULT 0,
                total_return_pct REAL NOT NULL DEFAULT 0,
                net_pnl REAL NOT NULL DEFAULT 0,
                max_drawdown_pct REAL NOT NULL DEFAULT 0,
                sharpe_ratio REAL NOT NULL DEFAULT 0,
                profit_factor REAL NOT NULL DEFAULT 0,
                expectancy REAL NOT NULL DEFAULT 0,
                max_consecutive_losses INTEGER NOT NULL DEFAULT 0,
                fee_rate REAL NOT NULL DEFAULT 0,
                slippage_bps REAL NOT NULL DEFAULT 0,
                sample_sufficient INTEGER NOT NULL DEFAULT 0 CHECK (sample_sufficient IN (0, 1)),
                overfit_warning INTEGER NOT NULL DEFAULT 0 CHECK (overfit_warning IN (0, 1)),
                report_path TEXT NOT NULL DEFAULT '',
                create_time DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        self.db.execute("CREATE INDEX IF NOT EXISTS idx_strategy_evaluation_hash ON strategy_evaluation (param_hash)")
        self.db.execute(
            "CREATE INDEX IF NOT EXISTS idx_strategy_evaluation_lookup ON strategy_evaluation (strategy_code, symbol, interval, evaluation_type)"
        )
        self.db.execute(
            """
            CREATE TABLE IF NOT EXISTS strategy_signal_stats (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                strategy_code TEXT NOT NULL,
                strategy_version TEXT NOT NULL DEFAULT 'v1',
                symbol TEXT NOT NULL,
                interval TEXT NOT NULL DEFAULT '15m',
                param_hash TEXT NOT NULL DEFAULT '',
                buy_count INTEGER NOT NULL DEFAULT 0,
                sell_count INTEGER NOT NULL DEFAULT 0,
                hold_count INTEGER NOT NULL DEFAULT 0,
                signal_to_order_ratio REAL NOT NULL DEFAULT 0,
                risk_reject_ratio REAL NOT NULL DEFAULT 0,
                n_bar_price_change REAL NOT NULL DEFAULT 0,
                mfe REAL NOT NULL DEFAULT 0,
                mae REAL NOT NULL DEFAULT 0,
                avg_holding_minutes REAL NOT NULL DEFAULT 0,
                avg_net_pnl REAL NOT NULL DEFAULT 0,
                create_time DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )

    @staticmethod
    def allowed_statuses_for_mode(order_mode: str) -> set[str]:
        return MODE_ALLOWED_STATUSES.get(order_mode, MODE_ALLOWED_STATUSES["signal_only"])

    def row_to_params(self, row: dict[str, Any]) -> dict[str, Any]:
        try:
            params = json.loads(row.get("params_json") or "{}")
            if not isinstance(params, dict):
                params = {}
        except Exception:
            params = {}
        param_keys = {
            "short_window",
            "long_window",
            "rsi_period",
            "buy_threshold",
            "sell_threshold",
            "atr_period",
            "tuning_enabled",
            "take_profit_pct",
            "stop_loss_pct",
            "same_bar_policy",
            "cooldown_scope",
            "cooldown_bars_after_loss",
            "cooldown_bars_after_stop_loss",
            "max_consecutive_stop_losses",
            "cooldown_bars_after_consecutive_stop_losses",
        }
        for key in (
            "strategy_code",
            "strategy_version",
            "symbol",
            "interval",
            *sorted(param_keys),
            "source",
            "status",
            "param_hash",
            "backtest_report_id",
        ):
            if key in row and row.get(key) not in (None, ""):
                if key in param_keys and key in params:
                    continue
                params[key] = row.get(key)
        return params

    def load_config(
        self,
        strategy_code: str,
        *,
        symbol: str | None = None,
        interval: str | None = None,
        order_mode: str | None = None,
    ) -> dict[str, Any] | None:
        mode = (order_mode or str(get_env("ORDER_MODE", "signal_only"))).strip().lower()
        allowed = self.allowed_statuses_for_mode(mode)
        placeholders = ", ".join("?" for _ in allowed)
        params: list[Any] = [strategy_code, *sorted(allowed)]
        where = ["strategy_code = ?", "is_enabled = 1", f"status IN ({placeholders})"]
        if symbol:
            where.append("(symbol = ? OR symbol = '')")
            params.append(symbol.upper())
        if interval:
            where.append("(interval = ? OR interval = '')")
            params.append(interval)
        sql = f"""
            SELECT *
            FROM strategy_config
            WHERE {' AND '.join(where)}
            ORDER BY
                CASE status
                    WHEN 'live_enabled' THEN 1
                    WHEN 'paper_enabled' THEN 2
                    WHEN 'candidate' THEN 3
                    WHEN 'draft' THEN 4
                    ELSE 9
                END,
                updated_at DESC,
                id DESC
            LIMIT 1
        """
        return self.db.query_one(sql, tuple(params))

    def save_config(self, params: dict[str, Any], *, status: str = "candidate", source: str = "manual") -> dict[str, Any]:
        payload = normalize_strategy_params({**params, "status": status, "source": source})
        param_hash = generate_param_hash(payload)
        strategy_version = str(params.get("strategy_version") or f"v_{param_hash[:8]}")
        take_profit_pct = float(params.get("take_profit_pct", 0.0) or 0.0)
        stop_loss_pct = float(params.get("stop_loss_pct", 0.0) or 0.0)
        same_bar_policy = str(params.get("same_bar_policy", "conservative") or "conservative")
        cooldown_scope = str(params.get("cooldown_scope", "symbol") or "symbol")
        cooldown_bars_after_loss = int(params.get("cooldown_bars_after_loss", 0) or 0)
        cooldown_bars_after_stop_loss = int(params.get("cooldown_bars_after_stop_loss", 12) or 12)
        max_consecutive_stop_losses = int(params.get("max_consecutive_stop_losses", 3) or 3)
        cooldown_bars_after_consecutive_stop_losses = int(
            params.get("cooldown_bars_after_consecutive_stop_losses", 24) or 24
        )
        evaluation_json = params.get("evaluation_json") or {}
        if not isinstance(evaluation_json, dict):
            evaluation_json = {}
        params_json = json.dumps(
            {
                "short_window": payload["short_window"],
                "long_window": payload["long_window"],
                "rsi_period": payload["rsi_period"],
                "buy_threshold": payload["buy_threshold"],
                "sell_threshold": payload["sell_threshold"],
                "atr_period": payload["atr_period"],
                "tuning_enabled": payload["tuning_enabled"],
                "take_profit_pct": take_profit_pct,
                "stop_loss_pct": stop_loss_pct,
                "same_bar_policy": same_bar_policy,
                "cooldown_scope": cooldown_scope,
                "cooldown_bars_after_loss": cooldown_bars_after_loss,
                "cooldown_bars_after_stop_loss": cooldown_bars_after_stop_loss,
                "max_consecutive_stop_losses": max_consecutive_stop_losses,
                "cooldown_bars_after_consecutive_stop_losses": cooldown_bars_after_consecutive_stop_losses,
            },
            ensure_ascii=False,
            sort_keys=True,
        )
        evaluation_json_str = json.dumps(evaluation_json, ensure_ascii=False, sort_keys=True)
        existing = self.db.query_one("SELECT id FROM strategy_config WHERE param_hash = ? LIMIT 1", (param_hash,))
        if existing:
            self.db.execute(
                """
                UPDATE strategy_config
                SET strategy_code = ?,
                    params_json = ?,
                    strategy_version = ?,
                    symbol = ?,
                    interval = ?,
                    short_window = ?,
                    long_window = ?,
                    rsi_period = ?,
                    buy_threshold = ?,
                    sell_threshold = ?,
                    take_profit_pct = ?,
                    stop_loss_pct = ?,
                    same_bar_policy = ?,
                    cooldown_scope = ?,
                    cooldown_bars_after_loss = ?,
                    cooldown_bars_after_stop_loss = ?,
                    max_consecutive_stop_losses = ?,
                    cooldown_bars_after_consecutive_stop_losses = ?,
                    atr_period = ?,
                    tuning_enabled = ?,
                    source = ?,
                    status = ?,
                    evaluation_json = ?,
                    is_enabled = 1,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (
                    payload["strategy_code"],
                    params_json,
                    strategy_version,
                    payload["symbol"],
                    payload["interval"],
                    payload["short_window"],
                    payload["long_window"],
                    payload["rsi_period"],
                    payload["buy_threshold"],
                    payload["sell_threshold"],
                    take_profit_pct,
                    stop_loss_pct,
                    same_bar_policy,
                    cooldown_scope,
                    cooldown_bars_after_loss,
                    cooldown_bars_after_stop_loss,
                    max_consecutive_stop_losses,
                    cooldown_bars_after_consecutive_stop_losses,
                    payload["atr_period"],
                    1 if payload["tuning_enabled"] else 0,
                    source,
                    status,
                    evaluation_json_str,
                    existing["id"],
                ),
            )
            row_id = existing["id"]
        else:
            self.db.execute(
                """
                INSERT INTO strategy_config (
                    strategy_code, strategy_name, params_json, strategy_version, symbol, interval,
                    short_window, long_window, rsi_period, buy_threshold, sell_threshold,
                    take_profit_pct, stop_loss_pct, same_bar_policy, cooldown_scope,
                    cooldown_bars_after_loss, cooldown_bars_after_stop_loss, max_consecutive_stop_losses,
                    cooldown_bars_after_consecutive_stop_losses, atr_period, tuning_enabled,
                    source, status, param_hash, evaluation_json, is_enabled
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    payload["strategy_code"],
                    str(params.get("strategy_name") or payload["strategy_code"]),
                    params_json,
                    strategy_version,
                    payload["symbol"],
                    payload["interval"],
                    payload["short_window"],
                    payload["long_window"],
                    payload["rsi_period"],
                    payload["buy_threshold"],
                    payload["sell_threshold"],
                    take_profit_pct,
                    stop_loss_pct,
                    same_bar_policy,
                    cooldown_scope,
                    cooldown_bars_after_loss,
                    cooldown_bars_after_stop_loss,
                    max_consecutive_stop_losses,
                    cooldown_bars_after_consecutive_stop_losses,
                    payload["atr_period"],
                    1 if payload["tuning_enabled"] else 0,
                    source,
                    status,
                    param_hash,
                    evaluation_json_str,
                    1,
                ),
            )
            row = self.db.query_one("SELECT id FROM strategy_config WHERE param_hash = ?", (param_hash,))
            row_id = row["id"] if row else None
        out = self.db.query_one("SELECT * FROM strategy_config WHERE id = ?", (row_id,))
        return out or {"param_hash": param_hash}

import json
import sqlite3
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from db.db_path import ensure_database_parent_dir, get_database_path

DEFAULT_SYMBOLS = ["BTCUSDT", "ETHUSDT", "SOLUSDT"]

DEFAULT_SYMBOL_CONFIG = {
    "market_type": "usdm_futures",
    "contract_type": "PERPETUAL",
    "margin_asset": "USDT",
    "default_leverage": 3,
    "default_margin_type": "ISOLATED",
    "default_position_mode": "one_way",
    "is_enabled": 1,
}

DEFAULT_STRATEGY = {
    "strategy_code": "striker_v1",
    "strategy_name": "Striker V1",
    "params_json": {
        "short_window": 9,
        "long_window": 21,
        "rsi_period": 14,
        "buy_threshold": 30,
        "sell_threshold": 70,
        "atr_period": 14,
        "tuning_enabled": False,
    },
    "strategy_version": "v1",
    "symbol": "",
    "interval": "15m",
    "source": "manual",
    "status": "candidate",
    "is_enabled": 1,
}


def seed_symbol_config(conn: sqlite3.Connection) -> tuple[int, int]:
    inserted = 0
    updated = 0

    for symbol in DEFAULT_SYMBOLS:
        existed = conn.execute(
            "SELECT 1 FROM symbol_config WHERE symbol = ? LIMIT 1",
            (symbol,),
        ).fetchone()

        conn.execute(
            """
            INSERT INTO symbol_config (
                symbol,
                market_type,
                contract_type,
                margin_asset,
                default_leverage,
                default_margin_type,
                default_position_mode,
                is_enabled
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(symbol) DO UPDATE SET
                market_type = excluded.market_type,
                contract_type = excluded.contract_type,
                margin_asset = excluded.margin_asset,
                default_leverage = excluded.default_leverage,
                default_margin_type = excluded.default_margin_type,
                default_position_mode = excluded.default_position_mode,
                is_enabled = excluded.is_enabled,
                updated_at = CURRENT_TIMESTAMP
            """,
            (
                symbol,
                DEFAULT_SYMBOL_CONFIG["market_type"],
                DEFAULT_SYMBOL_CONFIG["contract_type"],
                DEFAULT_SYMBOL_CONFIG["margin_asset"],
                DEFAULT_SYMBOL_CONFIG["default_leverage"],
                DEFAULT_SYMBOL_CONFIG["default_margin_type"],
                DEFAULT_SYMBOL_CONFIG["default_position_mode"],
                DEFAULT_SYMBOL_CONFIG["is_enabled"],
            ),
        )

        if existed:
            updated += 1
            print(f"[symbol_config] updated: {symbol}")
        else:
            inserted += 1
            print(f"[symbol_config] inserted: {symbol}")

    return inserted, updated


def seed_strategy_config(conn: sqlite3.Connection) -> tuple[int, int]:
    strategy_code = DEFAULT_STRATEGY["strategy_code"]
    params_json = json.dumps(DEFAULT_STRATEGY["params_json"], ensure_ascii=False)

    existed = conn.execute(
        "SELECT 1 FROM strategy_config WHERE strategy_code = ? LIMIT 1",
        (strategy_code,),
    ).fetchone()

    conn.execute(
        """
        INSERT INTO strategy_config (
            strategy_code,
            strategy_name,
            params_json,
            strategy_version,
            symbol,
            interval,
            short_window,
            long_window,
            rsi_period,
            buy_threshold,
            sell_threshold,
            atr_period,
            tuning_enabled,
            source,
            status,
            is_enabled
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(strategy_code) DO UPDATE SET
            strategy_name = excluded.strategy_name,
            params_json = excluded.params_json,
            strategy_version = excluded.strategy_version,
            symbol = excluded.symbol,
            interval = excluded.interval,
            short_window = excluded.short_window,
            long_window = excluded.long_window,
            rsi_period = excluded.rsi_period,
            buy_threshold = excluded.buy_threshold,
            sell_threshold = excluded.sell_threshold,
            atr_period = excluded.atr_period,
            tuning_enabled = excluded.tuning_enabled,
            source = excluded.source,
            status = excluded.status,
            is_enabled = excluded.is_enabled,
            updated_at = CURRENT_TIMESTAMP
        """,
        (
            strategy_code,
            DEFAULT_STRATEGY["strategy_name"],
            params_json,
            DEFAULT_STRATEGY["strategy_version"],
            DEFAULT_STRATEGY["symbol"],
            DEFAULT_STRATEGY["interval"],
            DEFAULT_STRATEGY["params_json"]["short_window"],
            DEFAULT_STRATEGY["params_json"]["long_window"],
            DEFAULT_STRATEGY["params_json"]["rsi_period"],
            DEFAULT_STRATEGY["params_json"]["buy_threshold"],
            DEFAULT_STRATEGY["params_json"]["sell_threshold"],
            DEFAULT_STRATEGY["params_json"]["atr_period"],
            1 if DEFAULT_STRATEGY["params_json"]["tuning_enabled"] else 0,
            DEFAULT_STRATEGY["source"],
            DEFAULT_STRATEGY["status"],
            DEFAULT_STRATEGY["is_enabled"],
        ),
    )

    if existed:
        print(f"[strategy_config] updated: {strategy_code}")
        return 0, 1

    print(f"[strategy_config] inserted: {strategy_code}")
    return 1, 0


def seed_data() -> None:
    db_path = get_database_path()
    ensure_database_parent_dir(db_path)

    with sqlite3.connect(db_path) as conn:
        conn.execute("PRAGMA foreign_keys = ON;")
        symbol_inserted, symbol_updated = seed_symbol_config(conn)
        strategy_inserted, strategy_updated = seed_strategy_config(conn)
        conn.commit()

    print("\nSeed completed.")
    print(f"database -> {db_path}")
    print(f"symbol_config -> inserted: {symbol_inserted}, updated: {symbol_updated}")
    print(f"strategy_config -> inserted: {strategy_inserted}, updated: {strategy_updated}")


def main() -> None:
    try:
        seed_data()
    except sqlite3.OperationalError as exc:
        print(f"Seed failed: {exc}")
        print("Hint: run `python3 db/init_db.py` and migration scripts first.")
        raise SystemExit(1)
    except Exception as exc:
        print(f"Seed failed: {exc}")
        raise SystemExit(1)


if __name__ == "__main__":
    main()

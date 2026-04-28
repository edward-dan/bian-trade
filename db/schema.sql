PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS symbol_config (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol TEXT NOT NULL UNIQUE,
    base_asset TEXT NOT NULL DEFAULT '',
    quote_asset TEXT NOT NULL DEFAULT 'USDT',
    timeframe TEXT NOT NULL DEFAULT '1m',
    price_precision INTEGER NOT NULL DEFAULT 8,
    qty_precision INTEGER NOT NULL DEFAULT 8,
    min_qty REAL NOT NULL DEFAULT 0,
    min_notional REAL NOT NULL DEFAULT 0,
    is_enabled INTEGER NOT NULL DEFAULT 1 CHECK (is_enabled IN (0, 1)),
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS strategy_config (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    strategy_code TEXT NOT NULL UNIQUE,
    strategy_name TEXT NOT NULL DEFAULT '',
    params_json TEXT NOT NULL DEFAULT '{}',
    strategy_version TEXT NOT NULL DEFAULT 'v1',
    symbol TEXT NOT NULL DEFAULT '',
    interval TEXT NOT NULL DEFAULT '15m',
    short_window INTEGER NOT NULL DEFAULT 10,
    long_window INTEGER NOT NULL DEFAULT 30,
    rsi_period INTEGER NOT NULL DEFAULT 14,
    buy_threshold REAL NOT NULL DEFAULT 35,
    sell_threshold REAL NOT NULL DEFAULT 70,
    atr_period INTEGER NOT NULL DEFAULT 14,
    tuning_enabled INTEGER NOT NULL DEFAULT 0 CHECK (tuning_enabled IN (0, 1)),
    source TEXT NOT NULL DEFAULT 'manual' CHECK (source IN ('manual', 'backtest', 'param_scan', 'walk_forward', 'paper_verified', 'live_verified')),
    status TEXT NOT NULL DEFAULT 'candidate' CHECK (status IN ('draft', 'candidate', 'paper_enabled', 'live_enabled', 'disabled')),
    param_hash TEXT NOT NULL DEFAULT '',
    backtest_report_id INTEGER,
    is_enabled INTEGER NOT NULL DEFAULT 1 CHECK (is_enabled IN (0, 1)),
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS trade_signal (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol TEXT NOT NULL,
    strategy_code TEXT NOT NULL,
    signal_type TEXT NOT NULL CHECK (signal_type IN ('BUY', 'SELL', 'HOLD', 'CLOSE', 'REDUCE')),
    signal_price REAL NOT NULL DEFAULT 0,
    signal_time DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    extra_json TEXT NOT NULL DEFAULT '{}',
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (symbol) REFERENCES symbol_config(symbol),
    FOREIGN KEY (strategy_code) REFERENCES strategy_config(strategy_code)
);

CREATE TABLE IF NOT EXISTS trade_order (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    client_order_id TEXT NOT NULL UNIQUE,
    exchange_order_id TEXT UNIQUE,
    symbol TEXT NOT NULL,
    side TEXT NOT NULL CHECK (side IN ('BUY', 'SELL')),
    order_type TEXT NOT NULL DEFAULT 'LIMIT' CHECK (order_type IN ('MARKET', 'LIMIT', 'STOP', 'STOP_MARKET', 'TAKE_PROFIT', 'TAKE_PROFIT_MARKET')),
    price REAL NOT NULL DEFAULT 0,
    quantity REAL NOT NULL DEFAULT 0,
    executed_qty REAL NOT NULL DEFAULT 0,
    avg_fill_price REAL NOT NULL DEFAULT 0,
    realized_pnl REAL NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'NEW' CHECK (status IN ('NEW', 'PARTIALLY_FILLED', 'FILLED', 'CANCELED', 'REJECTED', 'EXPIRED')),
    strategy_code TEXT NOT NULL,
    market_type TEXT NOT NULL DEFAULT 'usdm_futures',
    position_side TEXT NOT NULL DEFAULT 'BOTH' CHECK (position_side IN ('LONG', 'SHORT', 'BOTH')),
    reduce_only INTEGER NOT NULL DEFAULT 0,
    entry_price REAL,
    take_profit_price REAL,
    stop_loss_price REAL,
    risk_reward_ratio REAL,
    extra_json TEXT NOT NULL DEFAULT '{}',
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (symbol) REFERENCES symbol_config(symbol),
    FOREIGN KEY (strategy_code) REFERENCES strategy_config(strategy_code)
);

CREATE TABLE IF NOT EXISTS trade_fill (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL,
    fill_price REAL NOT NULL DEFAULT 0,
    fill_qty REAL NOT NULL DEFAULT 0,
    fee_asset TEXT NOT NULL DEFAULT '',
    fee_amount REAL NOT NULL DEFAULT 0,
    fill_time DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (order_id) REFERENCES trade_order(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS position (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol TEXT NOT NULL,
    position_side TEXT NOT NULL DEFAULT 'NET' CHECK (position_side IN ('LONG', 'SHORT', 'NET')),
    quantity REAL NOT NULL DEFAULT 0,
    avg_price REAL NOT NULL DEFAULT 0,
    market_price REAL NOT NULL DEFAULT 0,
    unrealized_pnl REAL NOT NULL DEFAULT 0,
    realized_pnl REAL NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN', 'CLOSED')),
    opened_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (symbol) REFERENCES symbol_config(symbol),
    UNIQUE (symbol, position_side)
);

CREATE TABLE IF NOT EXISTS account_balance_snapshot (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    asset TEXT NOT NULL DEFAULT 'USDT',
    free_amount REAL NOT NULL DEFAULT 0,
    locked_amount REAL NOT NULL DEFAULT 0,
    total_amount REAL NOT NULL DEFAULT 0,
    usdt_value REAL NOT NULL DEFAULT 0,
    snapshot_time DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS runtime_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    level TEXT NOT NULL DEFAULT 'INFO' CHECK (level IN ('DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL')),
    module TEXT NOT NULL DEFAULT '',
    message TEXT NOT NULL DEFAULT '',
    detail_json TEXT NOT NULL DEFAULT '{}',
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_symbol_config_enabled ON symbol_config (is_enabled);
CREATE INDEX IF NOT EXISTS idx_strategy_config_enabled ON strategy_config (is_enabled);
CREATE INDEX IF NOT EXISTS idx_strategy_config_status ON strategy_config (strategy_code, status);
CREATE INDEX IF NOT EXISTS idx_strategy_config_hash ON strategy_config (param_hash);

CREATE INDEX IF NOT EXISTS idx_trade_signal_symbol_time ON trade_signal (symbol, signal_time);
CREATE INDEX IF NOT EXISTS idx_trade_signal_strategy_time ON trade_signal (strategy_code, signal_time);
CREATE INDEX IF NOT EXISTS idx_trade_signal_type_time ON trade_signal (signal_type, signal_time);

CREATE INDEX IF NOT EXISTS idx_trade_order_symbol_status ON trade_order (symbol, status);
CREATE INDEX IF NOT EXISTS idx_trade_order_strategy_created ON trade_order (strategy_code, created_at);
CREATE INDEX IF NOT EXISTS idx_trade_order_exchange_order_id ON trade_order (exchange_order_id);
CREATE INDEX IF NOT EXISTS idx_trade_order_created_at ON trade_order (created_at);

CREATE INDEX IF NOT EXISTS idx_trade_fill_order_id ON trade_fill (order_id);
CREATE INDEX IF NOT EXISTS idx_trade_fill_fill_time ON trade_fill (fill_time);

CREATE INDEX IF NOT EXISTS idx_position_symbol_status ON position (symbol, status);
CREATE INDEX IF NOT EXISTS idx_position_updated_at ON position (updated_at);

CREATE INDEX IF NOT EXISTS idx_account_balance_snapshot_time ON account_balance_snapshot (snapshot_time);
CREATE INDEX IF NOT EXISTS idx_account_balance_snapshot_asset_time ON account_balance_snapshot (asset, snapshot_time);

CREATE INDEX IF NOT EXISTS idx_runtime_log_level_time ON runtime_log (level, created_at);
CREATE INDEX IF NOT EXISTS idx_runtime_log_module_time ON runtime_log (module, created_at);

CREATE TABLE IF NOT EXISTS risk_event (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol TEXT NOT NULL,
    order_mode TEXT NOT NULL,
    strategy_code TEXT NOT NULL,
    risk_type TEXT NOT NULL,
    allowed INTEGER NOT NULL DEFAULT 0,
    reason TEXT NOT NULL,
    message TEXT NOT NULL,
    context_json TEXT NOT NULL DEFAULT '{}',
    create_time DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_risk_event_time ON risk_event (create_time);

CREATE TABLE IF NOT EXISTS burn_in_event (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_ms INTEGER NOT NULL DEFAULT 0,
    event_type TEXT NOT NULL DEFAULT '',
    symbol TEXT NOT NULL DEFAULT '',
    order_id INTEGER,
    client_order_id TEXT,
    allowed INTEGER NOT NULL DEFAULT 0 CHECK (allowed IN (0, 1)),
    reason TEXT NOT NULL DEFAULT '',
    message TEXT NOT NULL DEFAULT '',
    context_json TEXT NOT NULL DEFAULT '{}',
    create_time DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_burn_in_event_time ON burn_in_event (create_time);
CREATE INDEX IF NOT EXISTS idx_burn_in_event_type_time ON burn_in_event (event_type, create_time);
CREATE INDEX IF NOT EXISTS idx_burn_in_event_symbol_time ON burn_in_event (symbol, create_time);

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
);

CREATE INDEX IF NOT EXISTS idx_strategy_evaluation_hash ON strategy_evaluation (param_hash);
CREATE INDEX IF NOT EXISTS idx_strategy_evaluation_lookup ON strategy_evaluation (strategy_code, symbol, interval, evaluation_type);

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
);

CREATE INDEX IF NOT EXISTS idx_strategy_signal_stats_lookup ON strategy_signal_stats (strategy_code, symbol, interval, param_hash);

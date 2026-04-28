# bian-trade

个人使用的币安多币种量化交易系统骨架（Python + SQLite）。

## 快速开始

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python3 app.py
```

## 目录说明

- `config/` 多币种与策略配置
- `db/` SQLite 连接、建表与初始化
- `exchange/` 交易所客户端封装
- `indicators/` 指标计算
- `strategy/` 策略逻辑
- `services/` 业务服务层
- `repositories/` 数据访问层
- `utils/` 工具与日志

## Burn-in 小额实盘预热

Burn-in 用于在极小额度下验证 live 链路是否完整，包括 live 守卫、风控拦截、真实下单、订单状态回写、持仓同步、Telegram 告警和自动平仓。它不是正式实盘策略，也不是盈利模式。

加密货币合约交易风险极高，即使 burn-in 也可能产生真实亏损。首次运行前请确认 `APP_PROFILE=live`、`BINANCE_TESTNET=false`、`ORDER_MODE=live`，并确认 `LIVE_CONFIRMATION_CODE=I_UNDERSTAND_THE_RISK`。

示例：

```bash
GLOBAL_TRADING_ENABLED=true \
ENABLE_LIVE_TRADING=true \
APP_PROFILE=live \
ORDER_MODE=live \
REQUIRE_LIVE_CONFIRMATION=true \
LIVE_CONFIRMATION_CODE=I_UNDERSTAND_THE_RISK \
BURN_IN_ENABLED=true \
BURN_IN_MAX_LOOPS=3 \
BURN_IN_MAX_LIVE_ORDERS=1 \
BURN_IN_SYMBOLS=ETHUSDT \
BURN_IN_MAX_ORDER_NOTIONAL=6 \
BURN_IN_AUTO_CLOSE=true \
python3 tools/run_burn_in.py
```

常用检查命令：

```bash
python3 tools/runtime_status_report.py
python3 tools/check_exchange_sync.py
python3 tools/burn_in_report.py
```

关键表：

- `trade_order`：本地订单记录
- `trade_fill`：真实成交确认后写入
- `position`：本地持仓账本
- `risk_event`：风控事件
- `burn_in_event`：burn-in 启动、循环、preflight、下单、回写、同步、自动平仓和异常事件

如果自动平仓失败，请立即到 Binance Futures 页面核对真实仓位，必要时手动 reduce-only 平仓，然后运行：

```bash
python3 tools/sync_positions_once.py
python3 tools/check_exchange_sync.py
```

## 策略优化与参数治理

策略参数现在通过 `strategy_config` 做状态治理，并通过 `strategy_evaluation` 保存回测、walk-forward、paper、burn-in、live 的评估记录。参数优化不能保证未来盈利，回测和参数扫描都可能过拟合，任何参数进入 live 前都必须经过状态流转和人工确认。

`strategy_config.status` 含义：

- `draft`：草稿，只允许 `signal_only` 观察。
- `candidate`：候选参数，允许 `signal_only` / `paper`。
- `paper_enabled`：paper 验证参数，允许 `paper`。
- `live_enabled`：live 参数，仅 live 模式允许加载。
- `disabled`：禁用，任何模式都不会加载。

加载规则：

- `signal_only`：可加载 `draft` / `candidate` / `paper_enabled`。
- `paper`：只加载 `candidate` / `paper_enabled`。
- `live`：只加载 `live_enabled`，没有时拒绝运行，不回退默认参数。

Walk-forward 示例：

```bash
python3 tools/walk_forward.py \
  --symbol ETHUSDT \
  --interval 15m \
  --limit 3000 \
  --train_bars 1000 \
  --test_bars 500 \
  --step_bars 500 \
  --short_windows 5,9,12 \
  --long_windows 21,30,50 \
  --buy_thresholds 35,40,45 \
  --sell_thresholds 55,60,65 \
  --fee_rate 0.0004 \
  --slippage_bps 2
```

参数提升流程：

```bash
python3 tools/promote_strategy_params.py \
  --source_report reports/walk_forward_summary.csv \
  --top_n 5 \
  --min_total_trades 10 \
  --max_drawdown_pct 15 \
  --min_sharpe 0.5 \
  --target_status candidate

python3 tools/enable_paper_strategy.py --param_hash <PARAM_HASH>

python3 tools/enable_live_strategy.py \
  --param_hash <PARAM_HASH> \
  --confirm I_UNDERSTAND_STRATEGY_RISK
```

策略对比：

```bash
python3 tools/compare_strategies.py
```

输出 `reports/strategy_compare.csv`，可对比不同 `strategy_version`、`symbol`、`interval` 和 `param_hash` 的表现。

过拟合提示会在以下情况标记 `overfit_warning=true`：训练表现明显好于测试、训练 Sharpe 很高但测试 Sharpe 不佳、训练收益高但测试收益不佳、交易样本少于 5、单币种表现孤立、最大回撤过高、收益主要来自单笔异常大盈利。

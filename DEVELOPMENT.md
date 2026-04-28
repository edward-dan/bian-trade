# Bian-Trade 量化交易系统开发指南

## 1. 项目概述
`bian-trade` 是一个基于 Python 构建的异步、事件驱动架构的加密货币量化交易系统。它支持多交易对、多运行模式，核心策略基于移动平均线交叉与 RSI 过滤，并具备动态参数调优、风控拦截和完善的 Telegram 实时监控能力。

目前系统主要针对 **Binance U本位合约 (usdm_futures)** 设计，支持单向 (one_way) 模式。

## 2. 核心架构与模块

系统采用高度模块化的设计，主入口为 `app.py` 中的 `TradingApp` 循环，协调各 Service 层进行工作：

```mermaid
flowchart TD
    App[app.py 主循环] --> Market[MarketService]
    Market --> |获取 K线| Indicator[IndicatorEngine]
    Indicator --> |计算 SMA/RSI| Tuner[StrategyTuner]
    Tuner --> |波动率动态调参| Strategy[StrikerV1Strategy]
    Strategy --> |生成信号| Signal[SignalService]
    Signal --> |持久化| Order[OrderService]
    Order --> |风控拦截/执行下单| Position[PositionService]
    Position --> |更新持仓与同步| TG[TelegramNotifier]
```

### 核心模块职责
- **`MarketService`**: 与 Binance API 交互，拉取并缓存 K 线数据。
- **`IndicatorEngine`**: 基于 `pandas` 计算 SMA 均线、RSI 指标及 ATR 波动率。
- **`StrategyTuner`**: 动态策略参数调整。根据近期 ATR 判定波动率等级 (HIGH/NORMAL/LOW)，动态放缩均线窗口并调整 RSI 阈值。
- **`StrikerV1Strategy`**: 核心策略。触发条件：SMA 金叉且 RSI 处于超卖区间 (BUY)，或 SMA 死叉且 RSI 处于超买区间 (SELL)。
- **`OrderService`**: 处理下单逻辑，包含严格的风控校验（总敞口、单币种持仓上限）和交易所规则自动适配（如 `minNotional` 最小交易额不足时自动上调数量）。
- **`PositionService`**: 维护本地持仓数据库，并在 Live 模式下与交易所真实持仓进行自动同步与对账。
- **`TelegramNotifier` & `Logger`**: 提供完善的系统日志轮转及 TG 通知（启动、信号、下单、成交明细、风控预警、心跳健康检查）。

## 3. 运行模式 (ORDER_MODE)

通过 `.env` 中的 `ORDER_MODE` 配置，系统支持三种渐进式的运行模式：
1. **`signal_only`**: 仅跑策略生成信号并入库，不执行任何模拟或真实交易。用于策略前期验证。
2. **`paper`**: 模拟盘模式。生成信号后在本地数据库模拟成交与持仓更新，不连接真实交易所接口。
3. **`live`**: 实盘模式。连接 Binance API 下单，触发真实的资产变动。

**其他特殊模式：**
- **Burn-in (预热模式)**: 设置 `BURN_IN_ENABLED=true`，系统会在指定轮次内进行小规模的实盘跑单与持仓同步测试，完成后自动退出。

## 4. 关键配置 (.env)

配置项均通过环境变量读取，核心配置分类：
- **API 凭证**: `BINANCE_LIVE_API_KEY`, `BINANCE_LIVE_API_SECRET`
- **合约配置**: `BINANCE_FUTURES_POSITION_MODE` (one_way), `BINANCE_FUTURES_LEVERAGE`
- **策略基础**: `DEFAULT_STRATEGY_CODE`, `STRATEGY_SHORT_WINDOW`, `STRATEGY_LONG_WINDOW`, `STRATEGY_RSI_PERIOD`
- **动态调优**: `ENABLE_STRATEGY_TUNING`, `VOLATILITY_HIGH_THRESHOLD`, `VOLATILITY_LOW_THRESHOLD`
- **风控参数**: `ORDER_QUOTE_AMOUNT` (单笔下单U数), `MAX_SYMBOL_POSITION` (单币种最大持仓U数)
- **通知告警**: `TG_ENABLED`, `TG_NOTIFY_FILL`, `TG_NOTIFY_RISK`, `TG_NOTIFY_HEARTBEAT`

## 5. 开发与测试

### 环境要求
- Python 3.9+ 
- `requirements.txt` 中指定的依赖 (包含 `pandas`, `pytest`, `python-binance` 等)

### 数据库
系统使用 SQLite (`data/trade.db`) 存储运行时数据，主要表结构：
- `symbol_config`: 启用的交易对列表
- `strategy_config`: 策略参数持久化
- `trade_signal`: 策略生成的历史信号
- `local_order`: 本地订单流水
- `position`: 当前持仓快照

### 测试框架
使用 `pytest` 进行单元测试与流程集成测试。新增功能务必补充测试用例。
```bash
# 运行指定文件测试
python3 -m pytest tests/test_strategy_tuner.py
```

## 6. Paper 模式本地试跑

对于完成策略修改后需要验证数据流向、或确认风控拦截规则是否符合预期，可使用试跑工具进行端到端验证。

### 6.1 单次试跑 (Smoke Test)
该脚本严格以 `ORDER_MODE=paper` 运行执行单次完整循环后立即退出，用于快速验证：
```bash
python3 tools/run_paper_smoke.py
```

### 6.2 连续运行稳定性验证 (Loop Test)
对于高频、连续的运行场景，系统内建了**重复发单保护**（防止在同一根 K 线上由于反复触发信号而无限下单）。
可以通过连续试跑脚本验证系统的长时间运行稳定性：
```bash
python3 tools/run_paper_loop.py --symbols ETHUSDT,BTCUSDT,SOLUSDT --interval 15m --loops 30 --sleep 5
```
**参数说明：**
- `--symbols`: 要测试的交易对，逗号分隔。
- `--interval`: K 线时间级别。
- `--loops`: 模拟运行的循环次数（例如 30 次）。
- `--sleep`: 每次循环之间的休眠时间（秒）。

**期望输出示例：**
```
============================================================
Paper Mode Continuous Run Report
============================================================
  Total Loops:          30
  Successful Loops:     30
  Failed Loops:         0
  Exceptions:           0
  Total Symbols Proc:   90
  Total Signals Gen:    30
  Total Paper Orders:   2
  Total HOLD Signals:   28
  Final Open Positions: 2
  Duplicate Protection: Active (HOLD count >= Loops-1 if market is static)
  Real API Called:      False
============================================================
```
**如何判断运行正常：**
- `Failed Loops` 和 `Exceptions` 应为 0。
- `Total Paper Orders` 应该远小于 `Total Loops`，由于去重保护，大量的重复信号应该被转化为 `HOLD` 信号。
- `Real API Called` 始终为 `False`，表明绝对没有触及底层真实下单逻辑。

## 7. 离线回测引擎与参数扫描 (Backtester)

项目内置了增强型的独立回测引擎 `tools/backtester.py`，复用线上策略逻辑在历史 K 线上模拟交易，支持手续费模型、滑点模型、资金曲线导出和大规模参数组合扫描。

**特点：**
- **直接拉取**：从 Binance 实时拉取历史数据，无需维护本地数据源。
- **高阶指标**：计算最大回撤（基于资金曲线）、夏普比率、期望值、盈亏比等 20+ 指标。
- **真实模拟**：支持设置 `--fee_rate` 和 `--slippage_bps`，还原实盘磨损。
- **多模式支持**：单币种深度评估、多币种批量对比、策略参数地毯式扫描。
- **文件导出**：自动在 `reports/` 下生成 `trades` 交易明细、`equity` 资金曲线以及扫描排名 CSV。

> [!WARNING]
> 回测结果仅用于策略逻辑评估与参数敏感度分析，**绝对不代表未来收益保证**！请勿仅凭回测高收益直接实盘！

### 7.1 单币种深度回测
验证单个参数组在特定交易对上的表现，并导出每一笔交易记录：
```bash
python3 tools/backtester.py \
  --symbol ETHUSDT \
  --interval 15m \
  --limit 1000 \
  --initial_balance 1000 \
  --fee_rate 0.0004 \
  --slippage_bps 2 \
  --short_window 9 \
  --long_window 21 \
  --buy_threshold 45 \
  --sell_threshold 55 \
  --export_trades true
```

### 7.2 多币种批量回测
对比同一套参数在不同币种上的表现，生成 Aggregate Summary 聚合报告：
```bash
python3 tools/backtester.py \
  --symbols ETHUSDT,BTCUSDT,SOLUSDT \
  --interval 15m \
  --limit 1000 \
  --initial_balance 1000 \
  --fee_rate 0.0004 \
  --slippage_bps 2
```

### 7.3 参数扫描与排名 (Parameter Scan)
对核心参数进行排列组合穷举测试，自动跳过无效组合（如短均线>=长均线），并在控制台输出经过夏普和回撤排序的 **Top 10 推荐参数**：
```bash
python3 tools/backtester.py \
  --symbol ETHUSDT \
  --interval 15m \
  --limit 1000 \
  --short_windows 5,9,12 \
  --long_windows 21,30,50 \
  --buy_thresholds 35,40,45 \
  --sell_thresholds 55,60,65 \
  --fee_rate 0.0004 \
  --slippage_bps 2
```
> [!NOTE]
> 组合扫描将生成 `reports/backtest_param_scan_ETHUSDT.csv`，方便导入 Excel 进行热力图分析。为防止触发交易所接口频控，建议在扫描时适当调小 `limit`。

## 交易风控系统 (Risk Management)
系统内置强大的实盘前风控引擎 (RiskService)，避免因策略失效、行情剧烈波动导致的不可控损失。

### 风控配置项 (支持在 .env 中修改)
- `MAX_DAILY_LOSS`: 每日最大绝对亏损额 (USDT)
- `MAX_DAILY_LOSS_PCT`: 每日最大亏损比例 (基于初始余额)
- `MAX_CONSECUTIVE_LOSSES`: 连续亏损熔断笔数
- `RISK_COOLDOWN_MINUTES`: 连续亏损后强制冷却时间 (分钟)
- `MAX_DAILY_TRADES`: 每日全局最大开仓次数
- `MAX_DAILY_TRADES_PER_SYMBOL`: 单币种每日最大开仓次数
- `MAX_TOTAL_EXPOSURE`: 总最大多空敞口 (USDT)
- `MAX_ORDER_NOTIONAL`: 单笔订单最大名义价值 (USDT)
- `ENABLE_MARKET_ANOMALY_FILTER`: 是否开启异常行情拦截
- `MAX_KLINE_CHANGE_PCT`: K线最大允许振幅
- `MIN_AVAILABLE_BALANCE`: 实盘最小保留可用余额 (USDT)

### 拦截排查指南
当 `OrderService` 在 live 模式拦截订单时，系统会进行以下动作：
1. **Telegram 告警**: 实时推送拦截原因。
2. **审计日志**: 将拦截事件永久记录到 `risk_event` 数据表。你可以使用如下 SQL 查询：
   `SELECT * FROM risk_event ORDER BY create_time DESC LIMIT 10;`
3. **恢复交易**: 
   - 如果是由于**每日限额或频次限制**触发，系统会在次日(UTC)自动重置。
   - 必须立即交易（如平仓），系统默认**意图识别**会自动放行 `CLOSE` 或 `REDUCE` 操作。

## 10. 本地行情数据管理

### 为什么建议下载本地数据
- **避免 API 频率限制**: 大量回测和参数扫描时频繁调用 Binance API 容易触发 IP 限制。
- **支持长周期回测**: 本地数据可以跨越数年，而 API 单次最多返回 1500 根 K 线。
- **提高回测速度**: 本地 Parquet 文件读取速度远快于网络请求。
- **数据可审计**: 本地数据可以校验、去重、补齐，确保回测结果可复现。

### 本地数据目录结构

```
data/market/binance/futures_um/klines/{SYMBOL}/{INTERVAL}/{YYYY-MM}.parquet
```

示例：
```
data/market/binance/futures_um/klines/ETHUSDT/15m/2024-01.parquet
data/market/binance/futures_um/klines/BTCUSDT/1h/2024-06.parquet
```

### K 线字段说明

| 字段 | 类型 | 说明 |
|------|------|------|
| `open_time` | int64 | 开盘时间（毫秒时间戳） |
| `open` | float64 | 开盘价 |
| `high` | float64 | 最高价 |
| `low` | float64 | 最低价 |
| `close` | float64 | 收盘价 |
| `volume` | float64 | 成交量 |
| `close_time` | int64 | 收盘时间（毫秒时间戳） |

### 下载历史数据

```bash
# 从 Binance Vision 批量下载（推荐用于历史数据）
python3 tools/download_klines.py \
  --market futures_um \
  --symbols ETHUSDT,BTCUSDT,SOLUSDT \
  --interval 15m \
  --start 2024-01-01 \
  --end 2026-04-27 \
  --storage parquet \
  --mode bulk

# 使用 API 下载（适合补齐最近数据）
python3 tools/download_klines.py \
  --market futures_um \
  --symbols ETHUSDT \
  --interval 15m \
  --start 2026-04-01 \
  --end 2026-04-27 \
  --mode api
```

### 增量更新数据

```bash
python3 tools/update_klines.py \
  --market futures_um \
  --symbols ETHUSDT,BTCUSDT,SOLUSDT \
  --intervals 15m,30m,1h \
  --lookback_days 7 \
  --mode api
```

### 查看本地数据

```bash
python3 tools/inspect_local_data.py \
  --market futures_um \
  --symbol ETHUSDT \
  --interval 15m
```

### 回测数据源 (`--data_source`)

`tools/backtester.py` 支持三种数据来源：

| 模式 | 说明 |
|------|------|
| `local` | **默认**。仅使用本地仓库数据，缺失时报错并提示先运行 `download_klines.py` |
| `binance` | 保持原有的在线 API 即时拉取（兼容旧用法） |
| `auto` | 优先加载本地数据，缺失部分自动通过 API 补齐并保存到本地 |

```bash
# 使用本地数据回测
python3 tools/backtester.py \
  --data_source local \
  --symbol ETHUSDT \
  --interval 15m \
  --start 2024-01-01 \
  --end 2026-04-27 \
  --initial_balance 1000 \
  --fee_rate 0.0004 \
  --slippage_bps 2 \
  --export_trades true

# 使用 Binance API 回测（兼容旧用法）
python3 tools/backtester.py \
  --data_source binance \
  --symbol SOLUSDT \
  --interval 15m \
  --limit 1000
```

### 数据校验规则

`MarketDataRepository.verify_klines()` 检查以下规则：
1. `open_time` 不为空
2. `open_time` 不重复
3. `open_time` 单调递增
4. `open / high / low / close` 都大于 0
5. `high >= max(open, close)`
6. `low <= min(open, close)`
7. `volume >= 0`
8. `close_time > open_time`

### Parquet 依赖

本地数据功能依赖 `pyarrow`（已添加到 `requirements.txt`），安装：
```bash
pip install pyarrow
```

### 删除并重新下载

如需删除某个交易对的所有本地数据：
```bash
rm -rf data/market/binance/futures_um/klines/ETHUSDT/
```
然后重新运行 `download_klines.py` 即可。

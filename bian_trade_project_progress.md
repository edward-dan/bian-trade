# bian-trade 项目进度与 AI 接手提示词

> 本文档用于解决上下文长度限制问题。后续任何 AI 工具、开发者或自动化代理接手 `bian-trade` 项目前，应先阅读本文件，再阅读代码。  
> 本文件记录项目当前阶段、已完成能力、核心业务流程、安全边界、当前策略参数、验证结果和后续开发规划。

---

## 1. 给 AI 的第一条指令

你正在接手一个本地运行的 Python Binance USDⓈ-M Futures 量化交易系统。

当前项目不是从零搭建阶段，而是已经进入：

**Paper 模拟盘前向验证阶段**

当前重点不是继续堆功能，而是围绕当前 `paper_enabled` 策略做：

1. 模拟盘连续观察。
2. 日报和周期报告。
3. 交易行为、风控行为、冷却行为和持仓行为验证。
4. 判断是否继续观察、暂停策略、重新优化，或未来是否可以进入 burn-in 候选。

除非用户明确授权，否则不要：

1. 启用 live。
2. 启动 burn-in。
3. 修改策略为 `live_enabled`。
4. 调用真实 Binance 下单接口。
5. 读取或打印完整 API secret。
6. 将未经验证的参数用于 live。

---

## 2. 当前项目快照

| 项目项 | 当前状态 |
|---|---|
| 项目名 | `bian-trade` |
| 项目路径 | `/Users/xiaoshen/Downloads/ideaworkspace/bian-trade` |
| 当前阶段 | Paper 模拟盘前向验证 |
| 当前交易对 | `ETHUSDT` |
| 当前周期 | `1h` |
| 当前策略 | `striker_v1` |
| 当前策略版本 | `v_c2fd2b6b` |
| 当前 param_hash | `c2fd2b6b2e9fcd91` |
| 当前策略状态 | `paper_enabled` |
| 参数来源 | Walk-forward |
| 当前数据库 | `data/trading_dev.db` |
| 当前运行模式 | `paper` |
| 真实下单 | 否 |
| 交易客户端 | paper 模式下未初始化 |
| 行情客户端 | public market data client |
| 最新测试状态 | 已通过，历史记录为 `288 passed`，后续扩展后约 `294 passed` |

当前禁止：

1. 禁止进入 live。
2. 禁止进入 burn-in。
3. 禁止真实下单。
4. 禁止把 `candidate` 或 `paper_enabled` 参数直接升为 `live_enabled`。

---

## 3. 当前安全边界

### 3.1 模式隔离

项目支持三种运行模式：

| ORDER_MODE | 含义 | 是否允许真实下单 |
|---|---|---|
| `signal_only` | 只生成信号并落库 | 否 |
| `paper` | 生成信号，允许本地模拟订单和本地模拟持仓 | 否 |
| `live` | 真实交易模式 | 只有 live guards 全部通过才允许 |

### 3.2 paper 模式安全要求

paper 模式已经修复为：

1. 不读取 `BINANCE_LIVE_API_KEY`。
2. 不读取 `BINANCE_LIVE_API_SECRET`。
3. 不初始化 live TradingClient。
4. 不执行 futures authenticated ping。
5. 只允许使用 public 行情客户端。
6. 真实 Binance `create_order` 调用次数必须为 0。
7. 日志必须显示：
   - `真实下单：否`
   - `交易客户端：未初始化`
   - `行情客户端：public`

### 3.3 live 模式启动保护

live 模式必须同时满足：

| 条件 | 要求 |
|---|---|
| `ORDER_MODE` | 必须为 `live` |
| `APP_PROFILE` | 必须为 `live` |
| `ENABLE_LIVE_TRADING` | 必须为 `true` |
| `GLOBAL_TRADING_ENABLED` | 必须为 `true` |
| `REQUIRE_LIVE_CONFIRMATION` | 建议为 `true` |
| `LIVE_CONFIRMATION_CODE` | 必须为 `I_UNDERSTAND_THE_RISK` |
| `REQUIRE_APP_PROFILE_LIVE_FOR_REAL_TRADING` | 为 `true` 时，必须 `APP_PROFILE=live` |

任意条件不满足：

1. 拒绝启动真实交易。
2. 不初始化交易客户端。
3. 不创建真实订单。
4. 记录 error 日志。
5. Telegram 可用时发送告警。

---

## 4. 当前策略参数状态

### 4.1 当前启用的 paper 参数

| 字段 | 值 |
|---|---|
| `strategy_code` | `striker_v1` |
| `strategy_version` | `v_c2fd2b6b` |
| `symbol` | `ETHUSDT` |
| `interval` | `1h` |
| `status` | `paper_enabled` |
| `source` | `walk_forward` |
| `param_hash` | `c2fd2b6b2e9fcd91` |

已知核心参数：

| 参数 | 值 |
|---|---|
| `short_window` | 10 |
| `long_window` | 80 |
| `rsi_period` | 14 |
| `take_profit_pct` | 0.03 |
| `stop_loss_pct` | 0.01 |
| `same_bar_policy` | conservative |
| `cooldown_bars_after_stop_loss` | 12 |
| `max_consecutive_stop_losses` | 2 |
| `cooldown_bars_after_consecutive_stop_losses` | 24 |

### 4.2 Walk-forward 评估摘要

当前最优参数：

| 指标 | 值 |
|---|---|
| `param_hash` | `c2fd2b6b2e9fcd91` |
| `window_ids` | `[3, 4, 5]` |
| `avg_test_profit_factor` | 1.4771082575310357 |
| `avg_test_return_pct` | 5.528255982751122 |
| `avg_test_max_drawdown_pct` | 5.200722802494131 |
| `negative_test_window_ratio` | 0.0 |
| `overfit_warning` | false |
| `sample_sufficient` | true |

备选候选参数：

| 字段 | 值 |
|---|---|
| `param_hash` | `420954d8a1ea231c` |
| `strategy_version` | `v_420954d8` |
| `status` | `candidate` |
| `source` | `walk_forward` |
| `avg_test_profit_factor` | 1.2260955531648945 |
| `avg_test_return_pct` | 3.207432222515831 |
| `avg_test_max_drawdown_pct` | 10.916879120846398 |

### 4.3 策略状态加载规则

| 模式 | 允许加载状态 | 禁止加载状态 |
|---|---|---|
| `signal_only` | `draft`, `candidate`, `paper_enabled` | `disabled` |
| `paper` | `candidate`, `paper_enabled` | `draft`, `disabled`, `live_enabled` |
| `live` | `live_enabled` | `draft`, `candidate`, `paper_enabled`, `disabled` |

重点：

1. paper 优先加载 `paper_enabled`。
2. paper 没有合格参数时，不允许回退默认参数。
3. live 没有 `live_enabled` 时，必须拒绝交易。
4. `disabled` 参数任何模式都不能使用。

---

## 5. 项目目录与模块职责

### 5.1 核心入口

| 文件 | 作用 |
|---|---|
| `app.py` | 主程序，负责启动检查、行情、指标、信号、订单、持仓、循环、通知 |
| `.env.example` | 完整配置模板和默认值 |
| `.env` | 本地真实覆盖配置，不应提交敏感信息 |
| `README.md` | 项目基础说明和部分流程说明 |
| `DEVELOPMENT.md` | 开发说明 |
| `bian_trade_project_progress.md` | 当前 AI 接手上下文文档 |

### 5.2 数据库模块

| 文件 | 作用 |
|---|---|
| `db/db_path.py` | 根据 `APP_PROFILE` / `BINANCE_TESTNET` / `DB_PATH` 解析数据库路径 |
| `db/database.py` | SQLite 通用访问层，返回 dict |
| `db/init_db.py` | 初始化当前环境数据库 schema |
| `db/seed_data.py` | 写入默认 symbol 和策略数据 |
| `db/schema.sql` | 核心表结构 |
| `services/schema_service.py` | 运行时补齐核心 schema |

数据库分库规则：

| 条件 | 默认数据库 |
|---|---|
| `DB_PATH` 有值 | 使用 `DB_PATH` |
| `APP_PROFILE=live` | `data/trading_live.db` |
| `APP_PROFILE=testnet` | `data/trading_testnet.db` |
| `BINANCE_TESTNET=true` | `data/trading_testnet.db` |
| 其他 | `data/trading_dev.db` |

当前 paper 阶段使用：

```bash
data/trading_dev.db
```

### 5.3 行情与交易所模块

| 文件 | 作用 |
|---|---|
| `exchange/binance_client.py` | Binance client，支持 public-only / futures / spot / testnet / live |
| `services/market_service.py` | 读取启用 symbol，拉取 K 线 |
| `services/exchange_rule_service.py` | 解析 exchangeInfo，处理 stepSize / minQty / minNotional |
| `tools/testnet_smoke.py` | Binance futures testnet 冒烟测试 |

重要规则：

1. 不允许用 `pricePrecision` 代替 `tickSize`。
2. 不允许用 `quantityPrecision` 代替 `stepSize`。
3. 下单前必须通过 `ExchangeRuleService`。
4. MARKET 单使用 `newOrderRespType=RESULT` 以尽量获取成交结果。

### 5.4 指标与策略模块

| 文件 | 作用 |
|---|---|
| `indicators/indicator_engine.py` | K 线转 DataFrame，计算 SMA / EMA / RSI / ATR 等指标 |
| `strategy/base_strategy.py` | 策略抽象基类和统一 signal dict |
| `strategy/striker_v1.py` | 当前主策略，均线 + RSI + TP/SL / 冷却相关参数 |
| `services/strategy_config_service.py` | 策略参数治理、版本、状态、param_hash、schema |
| `services/strategy_tuner.py` | 根据市场状态调整策略参数 |

### 5.5 信号、订单、持仓、风控

| 文件 | 作用 |
|---|---|
| `services/signal_service.py` | 加载策略配置，生成信号，保存 signal |
| `services/order_service.py` | signal 转订单，paper/live/signal_only 分支，规则校验，仓位限制 |
| `services/position_service.py` | 本地持仓账本，交易所仓位同步 |
| `services/risk_service.py` | 风控检查，风险事件记录 |
| `services/burn_in_service.py` | 小额 burn-in 模式守卫和事件记录 |

### 5.6 报告、回测、优化工具

| 文件 | 作用 |
|---|---|
| `tools/download_klines.py` | 下载 Binance public data bulk / API K 线 |
| `tools/update_klines.py` | 增量更新本地 K 线 |
| `tools/inspect_local_data.py` | 检查本地数据 |
| `tools/backtester.py` | 本地回测，手续费、滑点、资金曲线、交易明细 |
| `tools/walk_forward.py` | Walk-forward 滚动优化 |
| `tools/import_walk_forward_candidates.py` | 导入 walk-forward candidate 参数 |
| `tools/enable_paper_strategy.py` | candidate 提升为 paper_enabled |
| `tools/enable_live_strategy.py` | paper/burn-in 验证后人工确认提升 live_enabled |
| `tools/compare_strategies.py` | 策略参数对比报告 |
| `tools/report_paper_daily.py` | Paper 单日中文日报 |
| `tools/report_paper_period.py` | Paper 7～14 天周期汇总 |
| `tools/runtime_status_report.py` | 当前运行状态报告 |
| `tools/check_exchange_sync.py` | 本地持仓与交易所仓位一致性检查 |
| `tools/sync_positions_once.py` | 手动同步交易所仓位到本地 |
| `tools/close_position_once.py` | 一次性 reduce-only 平仓工具 |
| `tools/run_burn_in.py` | 小额 burn-in 验证入口 |

---

## 6. 核心业务流程

本节是后续 AI 接手时最重要的部分。不要只看文件名，要理解系统业务闭环。

### 6.1 配置加载流程

业务目标：保证所有模块读取同一套配置，避免 `.env.example` 占位符被当作真实密钥。

流程：

```text
.env.example
  ↓ 作为默认配置
.env
  ↓ 覆盖默认配置
操作系统环境变量
  ↓ 最高优先级覆盖
utils/config_loader.py
  ↓
各业务模块读取配置
```

敏感字段规则：

1. `.env.example` 可以放占位符。
2. `.env` 或系统环境变量才应放真实 key。
3. `your_api_key`、`DUMMY_KEY`、`changeme`、`replace_me` 等必须视为无效。
4. 日志只允许打印 mask 后的 API key，不允许打印 secret。

### 6.2 数据库路径解析流程

业务目标：dev / testnet / live 分库，避免 paper 数据和 live 数据混写。

```text
读取 DB_PATH
  ├─ 有值：使用 DB_PATH
  └─ 无值：
       ├─ APP_PROFILE=live → data/trading_live.db
       ├─ APP_PROFILE=testnet → data/trading_testnet.db
       ├─ BINANCE_TESTNET=true → data/trading_testnet.db
       └─ 其他 → data/trading_dev.db
```

当前阶段：

```text
APP_PROFILE=paper
ORDER_MODE=paper
数据库：data/trading_dev.db
```

### 6.3 Paper 模拟盘主流程

业务目标：验证策略在前向行情中的行为，但不产生真实资产变动。

```text
启动 app.py
  ↓
加载配置和数据库
  ↓
确认 ORDER_MODE=paper
  ↓
不初始化 live TradingClient
  ↓
初始化 public MarketDataClient
  ↓
读取启用 symbol
  ↓
拉取 public K 线
  ↓
IndicatorEngine 计算指标
  ↓
SignalService 加载 paper_enabled 策略参数
  ↓
StrikerV1Strategy 生成 BUY / SELL / HOLD
  ↓
trade_signal 落库
  ↓
判断 GLOBAL_TRADING_ENABLED
  ├─ false：只记录信号，不创建 paper 订单
  └─ true：允许创建本地 paper 模拟订单
        ↓
        OrderService 规则校验
        ↓
        RiskService 风控校验
        ↓
        local_order / trade_order 写入 paper 订单
        ↓
        trade_fill 写入模拟成交
        ↓
        PositionService 更新本地模拟持仓
```

paper 模式必须满足：

1. 真实下单数量为 0。
2. 不调用 Binance `create_order`。
3. 不读取 live key。
4. 不初始化 live client。
5. 可生成信号、模拟订单、模拟持仓和日报。

### 6.4 Signal-only 流程

业务目标：只观察策略信号，不做任何订单处理。

```text
行情 → 指标 → 策略 → trade_signal 落库 → 打印/通知信号
```

不允许：

1. 创建 paper order。
2. 创建 live order。
3. 更新 position。

### 6.5 Live 流程

业务目标：真实交易。当前阶段禁止使用，以下仅为后续设计边界。

```text
启动 app.py
  ↓
live guards 全部校验
  ↓
初始化 TradingClient
  ↓
启动前 ping
  ↓
行情 → 指标 → 策略
  ↓
只能加载 live_enabled 参数
  ↓
RiskService 风控
  ↓
ExchangeRuleService 规则校验
  ↓
OrderService 创建真实订单
  ↓
立即查询订单状态
  ↓
只有 FILLED 且 executedQty > 0 且 avgPrice > 0 才写 trade_fill
  ↓
PositionService 同步交易所真实仓位
  ↓
check_exchange_sync 校验本地与交易所一致性
```

live 当前禁止，除非用户未来明确进行 live 上线流程。

### 6.6 策略参数治理流程

业务目标：避免盲目优化、过拟合和未验证参数进入 live。

完整流程：

```text
下载历史 K 线
  ↓
本地回测
  ↓
参数扫描
  ↓
Walk-forward 滚动验证
  ↓
标记 overfit_warning / sample_sufficient
  ↓
导入 candidate
  ↓
人工选择最优 candidate
  ↓
enable_paper_strategy 提升为 paper_enabled
  ↓
Paper 前向观察 7～14 天
  ↓
日报 + 周期报告
  ↓
人工判断：
  ├─ 继续观察
  ├─ 暂停策略
  ├─ 重新优化
  ├─ 可考虑 burn-in 候选
  └─ 禁止 burn-in
```

禁止：

1. `candidate` 直接进入 live。
2. `paper_enabled` 直接进入 live。
3. 样本不足参数进入 live。
4. `overfit_warning=true` 参数默认提升。
5. 未经人工确认启用 live。

### 6.7 Walk-forward 到 paper_enabled 的业务流程

当前已完成：

```text
reports/walk_forward_ETHUSDT_1h.csv
  ↓
tools/import_walk_forward_candidates.py
  ↓
strategy_config 写入 candidate
  ↓
strategy_evaluation 写入 walk_forward 评估
  ↓
tools/enable_paper_strategy.py
  ↓
c2fd2b6b2e9fcd91 → paper_enabled
```

当前结果：

1. `c2fd2b6b2e9fcd91` 已启用为 `paper_enabled`。
2. `420954d8a1ea231c` 保持 `candidate`。
3. 不存在 `live_enabled`。

### 6.8 Paper 日报流程

业务目标：每天观察 paper 策略行为。

工具：

```bash
python3 tools/report_paper_daily.py \
  --date 2026-04-28 \
  --symbol ETHUSDT \
  --interval 1h \
  --strategy_code striker_v1 \
  --order_mode paper \
  --db data/trading_dev.db \
  --export_md true \
  --export_csv true \
  --send_tg false
```

输出：

1. 控制台中文日报。
2. Markdown 日报。
3. `reports/paper_daily_summary.csv`。
4. 可选 Telegram 中文日报。

日报重点检查：

1. 信号数量。
2. paper 订单数量。
3. 真实下单数量是否为 0。
4. 持仓状态。
5. 止盈止损。
6. 冷却与风控。
7. 是否有真实下单风险。

### 6.9 Paper 周期报告流程

业务目标：汇总 7～14 天 paper 表现，给出人工决策建议。

工具：

```bash
python3 tools/report_paper_period.py \
  --start 2026-04-28 \
  --end 2026-05-05 \
  --symbol ETHUSDT \
  --interval 1h \
  --strategy_code striker_v1 \
  --order_mode paper \
  --db data/trading_dev.db \
  --source_csv reports/paper_daily_summary.csv \
  --export_md true \
  --export_csv true \
  --send_tg false
```

输出：

1. 控制台中文周期报告。
2. Markdown 周期报告：
   - `reports/paper_period_ETHUSDT_1h_YYYYMMDD_YYYYMMDD.md`
3. CSV 周期汇总：
   - `reports/paper_period_summary.csv`
4. 可选 Telegram 中文周期报告。

周期报告结论只允许：

1. 数据不足，继续观察。
2. 继续观察。
3. 暂停策略，重新评估。
4. 禁止 burn-in。
5. 可考虑 burn-in 候选。

注意：即使结论为“可考虑 burn-in 候选”，也不能自动进入 burn-in。

### 6.10 Burn-in 业务流程

当前状态：已实现工具链，但当前阶段禁止运行。

目标：在极低风险条件下验证真实 live 链路。

入口：

```bash
python3 tools/run_burn_in.py
```

必须满足：

1. `ORDER_MODE=live`
2. `APP_PROFILE=live`
3. `BURN_IN_ENABLED=true`
4. `ENABLE_LIVE_TRADING=true`
5. `GLOBAL_TRADING_ENABLED=true`
6. `LIVE_CONFIRMATION_CODE=I_UNDERSTAND_THE_RISK`
7. `BURN_IN_MAX_LIVE_ORDERS` 很小，例如 1。
8. `BURN_IN_MAX_ORDER_NOTIONAL` 很小。
9. `BURN_IN_AUTO_CLOSE=true`。

burn-in 流程：

```text
preflight
  ↓
检查 live guards
  ↓
检查余额 / symbol / exchange rules / risk service
  ↓
只允许白名单 symbol
  ↓
只允许极小订单
  ↓
下单后立即查单
  ↓
同步真实 position
  ↓
自动 reduce-only 平仓
  ↓
再次同步 position
  ↓
输出最终报告
```

当前不要运行 burn-in，除非用户明确授权。

### 6.11 真实下单风险检查流程

日报和周期报告必须检查：

1. `real_order_count` 是否为 0。
2. 是否存在 `order_mode=live` 的订单。
3. 是否存在真实 Binance `exchange_order_id`。
4. 是否存在 create_order 真实调用标记。
5. 是否有 live guard 相关 risk_event。

如果发现风险：

```text
【严重警告】
检测到可能的真实下单记录，请立即停止程序并人工检查。
```

结论必须为：

```text
禁止 burn-in
```

---

## 7. 已完成能力清单

### 7.1 基础工程

已完成：

1. Python 项目骨架。
2. SQLite 数据库层。
3. `.env.example` + `.env` 配置体系。
4. 统一配置加载。
5. dev / testnet / live 分库。
6. 日志系统。
7. Telegram 通知。
8. pytest 测试体系。

### 7.2 Binance 接入

已完成：

1. Binance USDⓈ-M Futures testnet 接入。
2. futures testnet base URL 修复为 `https://demo-fapi.binance.com`。
3. futures live base URL 为 `https://fapi.binance.com`。
4. testnet smoke 验证。
5. public 行情与 private trading client 语义隔离。
6. paper 模式不再初始化 live client。
7. MARKET 单使用 `newOrderRespType=RESULT`。

### 7.3 数据与回测

已完成：

1. Binance public data bulk 下载。
2. CSV 表头 / 无表头兼容解析。
3. parquet 本地存储。
4. 本地数据 inspect。
5. 回测引擎。
6. 手续费、滑点。
7. 资金曲线。
8. trades CSV 导出。
9. 中文回测汇总。
10. TP/SL 止盈止损。
11. 冷却机制。
12. Walk-forward 滚动优化。

### 7.4 策略参数治理

已完成：

1. `strategy_config` 版本管理。
2. `strategy_version`。
3. `param_hash`。
4. `source`。
5. `status`。
6. `strategy_evaluation`。
7. overfit warning。
8. sample sufficient。
9. candidate 导入。
10. paper_enabled 启用。
11. live_enabled 启用保护。
12. 策略对比报告。

### 7.5 风控与执行

已完成：

1. `signal_only` / `paper` / `live` 隔离。
2. live 多层守卫。
3. `ExchangeRuleService` 交易规则校验。
4. minNotional / stepSize / tickSize 校验。
5. 单币种仓位限制。
6. 总敞口限制。
7. 每轮最大下单数。
8. 连续异常熔断。
9. 仓位同步失败停机配置。
10. close-only / reduce-only 工具。
11. 持仓本地账本 upsert 修复。

### 7.6 Paper 观察体系

已完成：

1. paper 单次运行。
2. paper 模拟订单。
3. paper 模拟持仓。
4. paper 不触发真实下单。
5. paper 策略启用中文 Telegram 通知。
6. paper 日报。
7. paper 周期报告。
8. paper 报告安全检查。

---

## 8. 当前建议运行命令

### 8.1 运行全部测试

```bash
python3 -m pytest -q
```

### 8.2 Paper 单轮观察，不创建 paper 订单

```bash
ORDER_MODE=paper \
APP_PROFILE=paper \
GLOBAL_TRADING_ENABLED=false \
ENABLE_LIVE_TRADING=false \
RUN_ONCE_ONLY=true \
python3 app.py
```

预期：

1. 不读取 live key。
2. 不初始化 TradingClient。
3. 不执行 futures authenticated ping。
4. 加载 `c2fd2b6b2e9fcd91`。
5. 真实下单：否。
6. 如果 HOLD，则保持观望。

### 8.3 Paper 单轮观察，允许本地模拟订单

```bash
ORDER_MODE=paper \
APP_PROFILE=paper \
GLOBAL_TRADING_ENABLED=true \
ENABLE_LIVE_TRADING=false \
RUN_ONCE_ONLY=true \
python3 app.py
```

预期：

1. 如果 BUY / SELL 信号出现，可以创建本地 paper 订单。
2. 真实 Binance create_order 调用次数为 0。
3. 日志显示真实下单：否，模拟下单：是。

### 8.4 生成 Paper 日报

```bash
python3 tools/report_paper_daily.py \
  --date 2026-04-28 \
  --symbol ETHUSDT \
  --interval 1h \
  --strategy_code striker_v1 \
  --order_mode paper \
  --db data/trading_dev.db \
  --export_md true \
  --export_csv true \
  --send_tg false
```

### 8.5 生成 Paper 周期报告

```bash
python3 tools/report_paper_period.py \
  --start 2026-04-28 \
  --end 2026-05-05 \
  --symbol ETHUSDT \
  --interval 1h \
  --strategy_code striker_v1 \
  --order_mode paper \
  --db data/trading_dev.db \
  --source_csv reports/paper_daily_summary.csv \
  --export_md true \
  --export_csv true \
  --send_tg false
```

### 8.6 查看当前运行状态

```bash
python3 tools/runtime_status_report.py
```

### 8.7 查看策略参数

```bash
sqlite3 data/trading_dev.db "
SELECT strategy_code, strategy_version, symbol, interval, status, source, param_hash
FROM strategy_config
WHERE symbol='ETHUSDT' AND interval='1h'
ORDER BY updated_at DESC;
"
```

### 8.8 查看 Walk-forward evaluation

```bash
sqlite3 data/trading_dev.db "
SELECT param_hash, evaluation_type, avg_test_profit_factor, avg_test_return_pct,
       avg_test_max_drawdown_pct, negative_test_window_ratio
FROM strategy_evaluation
WHERE symbol='ETHUSDT' AND interval='1h';
"
```

---

## 9. 禁止或高风险命令

除非用户明确授权，不要执行：

```bash
ORDER_MODE=live python3 app.py
```

不要执行：

```bash
python3 tools/run_burn_in.py
```

不要执行任何会修改 live 状态的命令，例如：

```bash
python3 tools/enable_live_strategy.py ...
```

不要随意修改：

```text
data/trading_live.db
```

不要把任何参数直接设置为：

```text
live_enabled
```

---

## 10. 后续开发规划

### 10.1 当前阶段：Paper 前向观察

目标：用 7～14 天 paper 数据判断策略是否值得继续。

需要持续做：

1. 每天运行 paper 模式。
2. 每天生成 paper 日报。
3. 累积 `reports/paper_daily_summary.csv`。
4. 每 7～14 天生成 period report。
5. 检查：
   - 是否真实下单为 0。
   - 是否有足够信号。
   - 是否有足够 paper 订单。
   - 是否有异常风控拦截。
   - 是否有冷却频繁触发。
   - 是否明显弱于 Walk-forward。

当前阶段结论只允许：

1. 继续观察。
2. 暂停策略。
3. 重新优化。
4. 可考虑 burn-in 候选。
5. 禁止 burn-in。

### 10.2 下一步建议：增强 Paper 统计

当前日报和周期报告已经有基础统计，但后续可以增强：

1. 完整 paper PnL 字段。
2. 每笔 paper 订单的 exit_reason。
3. TP/SL 触发记录。
4. MFE / MAE。
5. 信号后 N 根 K 线收益。
6. 平均持仓时间。
7. paper 胜率、盈亏比、profit factor。
8. `strategy_signal_stats` 表。

目标：让 period report 能更准确判断策略质量。

### 10.3 策略重新优化流程

触发条件：

1. paper 表现明显弱于 Walk-forward。
2. 风控拒绝频繁。
3. 连续止损过多。
4. 信号过少或过密。
5. 市场状态变化导致参数失效。

流程：

```text
下载最新数据
  ↓
重新 backtest
  ↓
重新 walk-forward
  ↓
导入 candidate
  ↓
人工选择 candidate
  ↓
启用 paper_enabled
  ↓
重新开始 paper 观察
```

禁止直接跳过 paper 进入 live。

### 10.4 Burn-in 候选流程

只有 period report 满足条件时，才可以考虑。

候选条件示例：

1. paper 观察天数 >= 7。
2. paper_order_count >= 5。
3. real_order_count = 0。
4. 没有 live 订单。
5. 没有真实下单风险。
6. 风控拒绝不异常。
7. 最大回撤不明显超过 Walk-forward。
8. paper 净收益不明显为负。
9. Telegram、日报、订单、持仓记录正常。

即使满足，也只能输出：

```text
可考虑 burn-in 候选
```

不能自动启动 burn-in。

### 10.5 Burn-in 实盘预热流程

未来用户明确授权后才可进入。

核心要求：

1. 极小订单。
2. 单 symbol。
3. 最大真实订单数 1。
4. 自动 reduce-only 平仓。
5. 全程记录 burn-in event。
6. 下单后查单。
7. 下单后同步仓位。
8. 失败立即告警。
9. 不允许无限重试。

### 10.6 Live 上线流程

当前不允许。

未来 live 必须满足：

1. paper 充分观察。
2. burn-in 验证成功。
3. 无真实下单风险。
4. 有人工确认。
5. `enable_live_strategy.py --confirm I_UNDERSTAND_STRATEGY_RISK`
6. `APP_PROFILE=live`
7. `ORDER_MODE=live`
8. `ENABLE_LIVE_TRADING=true`
9. `GLOBAL_TRADING_ENABLED=true`
10. `LIVE_CONFIRMATION_CODE=I_UNDERSTAND_THE_RISK`

---

## 11. 业务异常处理流程

### 11.1 Paper 出现真实下单风险

处理：

1. 立即停止 paper 主循环。
2. 运行 runtime 状态报告。
3. 检查 `local_order` / `trade_order` / `trade_fill`。
4. 检查是否出现 live order。
5. 检查 Binance 账户。
6. 结论强制为“禁止 burn-in”。

### 11.2 持仓不一致

如果 testnet/live 场景中发现本地与交易所持仓不一致：

1. 运行：

```bash
python3 tools/check_exchange_sync.py
```

2. 必要时只在明确安全的情况下运行：

```bash
python3 tools/sync_positions_once.py
```

3. 如果有真实仓位需要手工平仓，使用：

```bash
CLOSE_SYMBOL=SOLUSDT CLOSE_QUANTITY=0.33 python3 tools/close_position_once.py
```

注意：这些工具涉及真实交易所状态，不能在 paper 观察阶段随意使用 live 环境。

### 11.3 策略无合格参数

paper 模式如果没有合格参数：

1. 不交易。
2. 不创建订单。
3. 可发送中文 Telegram：

```text
【策略参数状态】
交易对：ETHUSDT
周期：1h
状态：无合格参数
处理：保持观望，不交易
真实下单：否
```

### 11.4 Telegram 失败

Telegram 发送失败不能影响主流程。

处理：

1. 记录 warning。
2. 继续主流程。
3. 不因通知失败而下单或停机，除非该失败本身属于用户定义的安全条件。

---

## 12. 后续 AI 接手工作方式

AI 接手时请按此顺序：

1. 阅读本文件。
2. 不要马上改 live 相关逻辑。
3. 查看最近用户目标。
4. 如果是报告、统计、paper 观察类任务，优先只读数据库和 reports。
5. 如果是策略优化类任务，确保不会修改 `live_enabled`。
6. 如果是 app / order / exchange 改动，必须运行 pytest。
7. 如果涉及真实 Binance 或 live，必须先提醒风险并等待用户明确授权。

建议每次开发后输出：

1. 修改文件列表。
2. 改动点。
3. 是否触及 live。
4. 是否存在真实下单风险。
5. 测试结果。
6. 后续建议。

---

## 13. 当前优先级排序

### P0：安全

1. paper 不触碰 live key。
2. paper 不初始化 live TradingClient。
3. live 必须有多层守卫。
4. 未验证参数不能 live。
5. 报告必须检测真实下单风险。

### P1：Paper 观察

1. 每日 paper report。
2. 周期 paper report。
3. paper 订单和持仓行为统计。
4. 冷却与风控统计。

### P2：策略质量

1. MFE / MAE。
2. 信号后 N 根 K 线表现。
3. paper PnL。
4. 策略稳定性。

### P3：Burn-in 准备

1. 只有 period report 支持时才考虑。
2. 必须人工确认。
3. 极小额度。
4. 自动平仓。

### P4：Live

当前不进入。

---

## 14. 当前 AI 可安全执行的任务示例

安全任务：

1. 完善 paper 日报字段。
2. 完善 paper 周期报告。
3. 增加只读 SQL 查询工具。
4. 增加策略统计测试。
5. 修复 paper 模式日志。
6. 修复本地历史数据解析。
7. 修改 README / DEVELOPMENT / 本进度文档。

需要谨慎但可做的任务：

1. 修改 OrderService，但必须保持 paper/live 隔离。
2. 修改 BinanceClient，但必须保证 paper 不读取 live key。
3. 修改 app 主流程，但必须运行测试。

需要用户明确授权的任务：

1. 启动 burn-in。
2. live 下单。
3. 修改 live_enabled。
4. 操作 `data/trading_live.db`。
5. 调用真实 Binance private endpoint。

---

## 15. 当前验收 SQL

### 15.1 查看策略参数

```sql
SELECT strategy_code, strategy_version, symbol, interval, status, source, param_hash
FROM strategy_config
WHERE symbol='ETHUSDT' AND interval='1h'
ORDER BY updated_at DESC;
```

期望：

1. `c2fd2b6b2e9fcd91` 为 `paper_enabled`。
2. `420954d8a1ea231c` 为 `candidate`。
3. 不存在 `live_enabled`。

### 15.2 查看 evaluation

```sql
SELECT param_hash, evaluation_type, avg_test_profit_factor, avg_test_return_pct,
       avg_test_max_drawdown_pct, negative_test_window_ratio
FROM strategy_evaluation
WHERE symbol='ETHUSDT' AND interval='1h';
```

期望：

1. `c2fd2b6b2e9fcd91` 有 walk-forward evaluation。
2. `overfit_warning=false`。
3. `sample_sufficient=true`。

### 15.3 检查真实下单风险

根据实际表结构检查：

```sql
SELECT *
FROM local_order
WHERE order_mode='live'
ORDER BY id DESC
LIMIT 20;
```

期望：

```text
0 rows
```

---

## 16. 风险提示

1. 加密货币合约交易风险极高。
2. Paper 模拟盘结果不代表未来实盘收益。
3. Walk-forward 结果不代表未来收益。
4. burn-in 也是真实交易，可能亏损。
5. live 必须人工确认，不允许 AI 自动推进。
6. 任何策略参数都可能过拟合。
7. 当前项目仍处于验证阶段，不是稳定盈利系统。

---

## 17. 当前一句话总结

`bian-trade` 当前已经完成基础交易链路、策略治理、Walk-forward 优化和 paper 模式安全隔离；当前核心任务是围绕 `ETHUSDT 1h striker_v1 v_c2fd2b6b` 的 `paper_enabled` 参数进行 7～14 天模拟盘前向观察，通过日报和周期报告判断是否继续观察、暂停、重新优化或未来考虑 burn-in 候选；当前禁止 live、禁止 burn-in、禁止真实下单。


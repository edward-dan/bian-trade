# bian-trade 服务器部署与运维手册

> 本文档用于把 `bian-trade` 从个人电脑迁移到稳定服务器运行。  
> 当前推荐部署目标：**Paper 模拟盘前向验证环境**。  
> 当前不建议直接部署 live 真实交易，除非已经完成 paper 周期观察、burn-in 验证和人工确认。

---

## 1. 给 AI / 运维接手者的第一条提示词

你正在部署一个 Python + SQLite 的 Binance USDⓈ-M Futures 量化交易项目。

当前项目阶段：

```text
Paper 模拟盘前向验证阶段
```

当前核心策略：

| 项目 | 值 |
|---|---|
| 交易对 | `ETHUSDT` |
| 周期 | `1h` |
| 策略 | `striker_v1` |
| 策略版本 | `v_c2fd2b6b` |
| param_hash | `c2fd2b6b2e9fcd91` |
| 策略状态 | `paper_enabled` |
| 数据库 | `data/trading_dev.db` |
| 真实下单 | 否 |
| 交易客户端 | paper 模式不初始化 |
| 行情客户端 | public |

服务器部署的主要目的：

1. 避免个人电脑关机导致主循环中断。
2. 避免个人网络断线影响 paper 前向观察。
3. 使用 systemd 保持进程常驻。
4. 使用日志、日报、周期报告持续观察策略表现。
5. 为未来 burn-in / live 做稳定运行基础。

除非用户明确授权，不要：

1. 启动 live。
2. 启动 burn-in。
3. 修改策略为 `live_enabled`。
4. 在服务器上保存不必要的高权限 API Key。
5. 执行真实下单命令。

---

## 2. 推荐服务器规格

### 2.1 Paper 阶段最低配置

| 项目 | 推荐 |
|---|---|
| CPU | 1 核以上 |
| 内存 | 1 GB 以上，推荐 2 GB |
| 磁盘 | 20 GB 以上 |
| 系统 | Ubuntu 22.04 LTS / Ubuntu 24.04 LTS |
| Python | 3.11 或 3.12 |
| 网络 | 能稳定访问 Binance public endpoints |
| 时区 | `Asia/Shanghai` |

### 2.2 Live 阶段建议配置

| 项目 | 推荐 |
|---|---|
| CPU | 2 核以上 |
| 内存 | 2 GB 以上 |
| 磁盘 | 40 GB 以上 |
| 系统 | Ubuntu LTS |
| 监控 | systemd + 日志轮转 + Telegram |
| 备份 | SQLite 每日自动备份 |
| 网络 | 稳定云服务器，不建议家宽 |

---

## 3. 服务器目录规划

建议使用独立系统用户运行，不要用 root 跑交易程序。

```text
/opt/bian-trade/                 # 项目代码
/opt/bian-trade/.venv/           # Python 虚拟环境
/opt/bian-trade/data/            # SQLite 数据库
/opt/bian-trade/logs/            # 应用日志
/opt/bian-trade/reports/         # 日报、周期报告、回测报告
/etc/bian-trade/bian-trade.env   # 服务器环境变量
/var/backups/bian-trade/         # 数据库备份
```

推荐用户：

```bash
biantrade
```

---

## 4. 服务器初始化

### 4.1 创建系统用户

```bash
sudo useradd -m -s /bin/bash biantrade
sudo mkdir -p /opt/bian-trade
sudo chown -R biantrade:biantrade /opt/bian-trade
```

### 4.2 安装系统依赖

```bash
sudo apt update
sudo apt install -y \
  git \
  python3 \
  python3-venv \
  python3-pip \
  sqlite3 \
  curl \
  rsync \
  unzip \
  ca-certificates \
  tzdata
```

### 4.3 设置时区

```bash
sudo timedatectl set-timezone Asia/Shanghai
timedatectl
```

---

## 5. 上传或拉取项目代码

### 5.1 方式 A：使用 git

如果项目已经放到私有仓库：

```bash
sudo -iu biantrade
cd /opt
git clone <你的私有仓库地址> bian-trade
cd /opt/bian-trade
```

### 5.2 方式 B：从本地同步到服务器

在本地电脑执行：

```bash
rsync -av --exclude ".venv" --exclude "__pycache__" \
  /Users/xiaoshen/Downloads/ideaworkspace/bian-trade/ \
  biantrade@你的服务器IP:/opt/bian-trade/
```

注意：

1. 不建议把本地 `.env` 直接同步到服务器。
2. 如果同步 `.env`，必须先检查里面是否包含 live key。
3. `.env.example` 中如果出现真实 key，应尽快迁移到服务器 env 文件，并从模板中清理或轮换 key。

---

## 6. Python 环境安装

在服务器上执行：

```bash
sudo -iu biantrade
cd /opt/bian-trade
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
```

验证：

```bash
python --version
python -m pytest -q
```

如果服务器性能较弱，首次运行 pytest 可能较慢。

---

## 7. 环境变量配置

### 7.1 推荐使用独立 env 文件

不要直接依赖项目根目录 `.env`。服务器建议使用：

```text
/etc/bian-trade/bian-trade.env
```

创建目录：

```bash
sudo mkdir -p /etc/bian-trade
sudo touch /etc/bian-trade/bian-trade.env
sudo chown root:biantrade /etc/bian-trade/bian-trade.env
sudo chmod 640 /etc/bian-trade/bian-trade.env
```

编辑：

```bash
sudo nano /etc/bian-trade/bian-trade.env
```

### 7.2 Paper 阶段推荐配置

当前阶段建议服务器先跑 paper，不跑 live。

```bash
APP_NAME=binance-quant
APP_PROFILE=paper
APP_ENV=server
TIMEZONE=Asia/Shanghai
LOG_LEVEL=INFO

ORDER_MODE=paper
GLOBAL_TRADING_ENABLED=false
ENABLE_LIVE_TRADING=false

BINANCE_PRODUCT_TYPE=usdm_futures
BINANCE_TESTNET=false

DEFAULT_INTERVAL=1h
DEFAULT_KLINE_LIMIT=300
DEFAULT_STRATEGY_CODE=striker_v1

RUN_ONCE_ONLY=false
LOOP_SLEEP_SECONDS=300

AUTO_INIT_DB=true
AUTO_SEED_DATA=false
CHECK_BINANCE_ON_STARTUP=false
STARTUP_PING_ENABLED=false
PAPER_STARTUP_PING_ENABLED=false

TG_ENABLED=true
TG_NOTIFY_STARTUP=true
TG_NOTIFY_SIGNAL=false
TG_NOTIFY_ORDER=true
TG_NOTIFY_ERROR=true
TG_NOTIFY_RISK=true
TG_BOT_TOKEN=你的TelegramBotToken
TG_CHAT_ID=你的TelegramChatId

DB_PATH=/opt/bian-trade/data/trading_dev.db

LOG_DIR=/opt/bian-trade/logs
LOG_FILE=app.log
```

说明：

1. `ORDER_MODE=paper`：只跑模拟盘。
2. `GLOBAL_TRADING_ENABLED=false`：只生成信号，不创建 paper 订单。
3. 如果你想让服务器创建本地 paper 模拟订单，可以改为：

```bash
GLOBAL_TRADING_ENABLED=true
```

4. 即使 `GLOBAL_TRADING_ENABLED=true`，只要 `ORDER_MODE=paper` 且 `ENABLE_LIVE_TRADING=false`，也不会真实下单。

### 7.3 Paper 模拟订单配置

如果希望服务器进行完整 paper 链路：

```bash
ORDER_MODE=paper
APP_PROFILE=paper
GLOBAL_TRADING_ENABLED=true
ENABLE_LIVE_TRADING=false
```

预期：

1. public 行情。
2. 生成信号。
3. 保存信号。
4. 创建本地 paper order。
5. 创建本地 fill。
6. 更新本地 position。
7. 不调用真实 Binance create_order。

### 7.4 Live 配置不要提前启用

以下配置只作为未来 live 参考，不建议当前启用：

```bash
ORDER_MODE=live
APP_PROFILE=live
ENABLE_LIVE_TRADING=true
GLOBAL_TRADING_ENABLED=true
REQUIRE_LIVE_CONFIRMATION=true
LIVE_CONFIRMATION_CODE=I_UNDERSTAND_THE_RISK
BINANCE_TESTNET=false
```

如果将来要 live，还必须配置：

```bash
BINANCE_LIVE_API_KEY=你的真实Key
BINANCE_LIVE_API_SECRET=你的真实Secret
```

live 前必须先运行：

```bash
python3 tools/pre_live_check.py
```

---

## 8. 服务器数据库准备

### 8.1 初始化数据库

使用服务器 env 文件执行：

```bash
sudo -iu biantrade
cd /opt/bian-trade
source .venv/bin/activate
set -a
source /etc/bian-trade/bian-trade.env
set +a
python3 db/init_db.py
```

### 8.2 不建议服务器自动 seed 覆盖策略

当前策略参数已经经过治理和 paper 启用，不建议服务器启动时 seed 覆盖。

确保：

```bash
AUTO_SEED_DATA=false
```

### 8.3 迁移本地开发数据库到服务器

如果你要把本地 `data/trading_dev.db` 带到服务器：

本地执行：

```bash
rsync -av \
  /Users/xiaoshen/Downloads/ideaworkspace/bian-trade/data/trading_dev.db \
  biantrade@你的服务器IP:/opt/bian-trade/data/trading_dev.db
```

服务器执行：

```bash
sudo chown biantrade:biantrade /opt/bian-trade/data/trading_dev.db
```

### 8.4 验证策略参数

服务器执行：

```bash
sqlite3 /opt/bian-trade/data/trading_dev.db "
SELECT strategy_code, strategy_version, symbol, interval, status, source, param_hash
FROM strategy_config
WHERE symbol='ETHUSDT' AND interval='1h'
ORDER BY updated_at DESC;
"
```

期望：

1. `c2fd2b6b2e9fcd91` 为 `paper_enabled`。
2. `420954d8a1ea231c` 为 `candidate`。
3. 不存在 `live_enabled`。

---

## 9. 手动运行验证

### 9.1 验证 paper 单轮，只生成信号

```bash
sudo -iu biantrade
cd /opt/bian-trade
source .venv/bin/activate
set -a
source /etc/bian-trade/bian-trade.env
set +a
RUN_ONCE_ONLY=true GLOBAL_TRADING_ENABLED=false python3 app.py
```

预期：

1. 不读取 live key。
2. 不初始化 live TradingClient。
3. 日志显示真实下单：否。
4. 策略加载 `c2fd2b6b2e9fcd91`。
5. HOLD 时保持观望。

### 9.2 验证 paper 单轮，允许模拟订单

```bash
RUN_ONCE_ONLY=true GLOBAL_TRADING_ENABLED=true ENABLE_LIVE_TRADING=false ORDER_MODE=paper APP_PROFILE=paper python3 app.py
```

预期：

1. 如出现 BUY / SELL 信号，创建本地 paper order。
2. 真实 Binance create_order 调用次数为 0。
3. 日志显示真实下单：否，模拟下单：是。

### 9.3 生成 paper 日报

```bash
python3 tools/report_paper_daily.py \
  --date $(date +%F) \
  --symbol ETHUSDT \
  --interval 1h \
  --strategy_code striker_v1 \
  --order_mode paper \
  --db /opt/bian-trade/data/trading_dev.db \
  --export_md true \
  --export_csv true \
  --send_tg false
```

### 9.4 生成 paper 周期报告

```bash
python3 tools/report_paper_period.py \
  --start 2026-04-28 \
  --end 2026-05-05 \
  --symbol ETHUSDT \
  --interval 1h \
  --strategy_code striker_v1 \
  --order_mode paper \
  --db /opt/bian-trade/data/trading_dev.db \
  --source_csv reports/paper_daily_summary.csv \
  --export_md true \
  --export_csv true \
  --send_tg false
```

---

## 10. systemd 常驻部署

### 10.1 创建 service 文件

创建：

```bash
sudo nano /etc/systemd/system/bian-trade.service
```

内容：

```ini
[Unit]
Description=bian-trade paper trading runtime
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=biantrade
Group=biantrade
WorkingDirectory=/opt/bian-trade
EnvironmentFile=/etc/bian-trade/bian-trade.env
ExecStart=/opt/bian-trade/.venv/bin/python /opt/bian-trade/app.py
Restart=always
RestartSec=15
TimeoutStopSec=30
KillSignal=SIGINT

# 基础安全限制
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=full
ReadWritePaths=/opt/bian-trade/data /opt/bian-trade/logs /opt/bian-trade/reports

[Install]
WantedBy=multi-user.target
```

说明：

1. `Restart=always`：进程异常退出后自动重启。
2. `After=network-online.target`：尽量等网络起来再启动。
3. `EnvironmentFile`：从服务器 env 文件读取配置。
4. `ReadWritePaths`：只允许写 data/logs/reports。

### 10.2 启动服务

```bash
sudo systemctl daemon-reload
sudo systemctl enable bian-trade
sudo systemctl start bian-trade
```

### 10.3 查看状态

```bash
sudo systemctl status bian-trade
```

### 10.4 查看日志

```bash
journalctl -u bian-trade -f
```

或者查看应用日志：

```bash
tail -f /opt/bian-trade/logs/app.log
```

### 10.5 停止服务

```bash
sudo systemctl stop bian-trade
```

### 10.6 重启服务

```bash
sudo systemctl restart bian-trade
```

---

## 11. 断网、重启、异常退出处理

### 11.1 断网

如果服务器短暂断网：

1. app 单轮可能拉行情失败。
2. 日志记录 warning / error。
3. systemd 不一定重启，因为程序可能继续下一轮。
4. 下一轮网络恢复后继续运行。

建议配置：

```bash
MAX_CONSECUTIVE_RUNTIME_ERRORS=3
STOP_ON_RUNTIME_CIRCUIT_BREAK=true
```

paper 阶段可保守一点：

```bash
MAX_CONSECUTIVE_RUNTIME_ERRORS=10
STOP_ON_RUNTIME_CIRCUIT_BREAK=false
```

### 11.2 服务器重启

如果服务器重启：

1. systemd 会自动启动 `bian-trade.service`。
2. SQLite 数据保存在 `/opt/bian-trade/data`。
3. 日志保存在 `/opt/bian-trade/logs`。
4. reports 保存在 `/opt/bian-trade/reports`。

验证：

```bash
sudo reboot
```

重启后：

```bash
sudo systemctl status bian-trade
journalctl -u bian-trade -n 100
```

### 11.3 程序异常退出

systemd 会根据：

```ini
Restart=always
RestartSec=15
```

自动拉起。

如果频繁重启：

```bash
journalctl -u bian-trade -n 300
```

检查 `.env`、数据库、网络、依赖。

---

## 12. 日报和备份自动化

### 12.1 Paper 日报 systemd service

创建：

```bash
sudo nano /etc/systemd/system/bian-trade-paper-daily.service
```

内容：

```ini
[Unit]
Description=bian-trade paper daily report

[Service]
Type=oneshot
User=biantrade
Group=biantrade
WorkingDirectory=/opt/bian-trade
EnvironmentFile=/etc/bian-trade/bian-trade.env
ExecStart=/opt/bian-trade/.venv/bin/python /opt/bian-trade/tools/report_paper_daily.py --date today --symbol ETHUSDT --interval 1h --strategy_code striker_v1 --order_mode paper --db /opt/bian-trade/data/trading_dev.db --export_md true --export_csv true --send_tg true
```

如果 `--date today` 当前脚本不支持，请改为每日由 shell 传入日期，或手动运行。

更稳妥的写法是创建脚本：

```bash
sudo nano /opt/bian-trade/scripts/run_daily_report.sh
```

内容：

```bash
#!/usr/bin/env bash
set -euo pipefail
cd /opt/bian-trade
source .venv/bin/activate
set -a
source /etc/bian-trade/bian-trade.env
set +a
python3 tools/report_paper_daily.py \
  --date "$(date +%F)" \
  --symbol ETHUSDT \
  --interval 1h \
  --strategy_code striker_v1 \
  --order_mode paper \
  --db /opt/bian-trade/data/trading_dev.db \
  --export_md true \
  --export_csv true \
  --send_tg true
```

授权：

```bash
chmod +x /opt/bian-trade/scripts/run_daily_report.sh
```

service：

```ini
[Unit]
Description=bian-trade paper daily report

[Service]
Type=oneshot
User=biantrade
Group=biantrade
WorkingDirectory=/opt/bian-trade
ExecStart=/opt/bian-trade/scripts/run_daily_report.sh
```

### 12.2 Paper 日报 timer

创建：

```bash
sudo nano /etc/systemd/system/bian-trade-paper-daily.timer
```

内容：

```ini
[Unit]
Description=Run bian-trade paper daily report every day

[Timer]
OnCalendar=*-*-* 21:05:00
Persistent=true

[Install]
WantedBy=timers.target
```

启用：

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now bian-trade-paper-daily.timer
systemctl list-timers | grep bian-trade
```

### 12.3 SQLite 每日备份

创建脚本：

```bash
sudo mkdir -p /var/backups/bian-trade
sudo chown biantrade:biantrade /var/backups/bian-trade
sudo nano /opt/bian-trade/scripts/backup_sqlite.sh
```

内容：

```bash
#!/usr/bin/env bash
set -euo pipefail

DB_PATH="/opt/bian-trade/data/trading_dev.db"
BACKUP_DIR="/var/backups/bian-trade"
TS="$(date +%Y%m%d_%H%M%S)"

mkdir -p "$BACKUP_DIR"
sqlite3 "$DB_PATH" ".backup '$BACKUP_DIR/trading_dev_$TS.db'"
find "$BACKUP_DIR" -type f -name "trading_dev_*.db" -mtime +14 -delete
```

授权：

```bash
chmod +x /opt/bian-trade/scripts/backup_sqlite.sh
```

创建 service：

```bash
sudo nano /etc/systemd/system/bian-trade-db-backup.service
```

```ini
[Unit]
Description=Backup bian-trade SQLite database

[Service]
Type=oneshot
User=biantrade
Group=biantrade
ExecStart=/opt/bian-trade/scripts/backup_sqlite.sh
```

创建 timer：

```bash
sudo nano /etc/systemd/system/bian-trade-db-backup.timer
```

```ini
[Unit]
Description=Run bian-trade SQLite backup daily

[Timer]
OnCalendar=*-*-* 03:10:00
Persistent=true

[Install]
WantedBy=timers.target
```

启用：

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now bian-trade-db-backup.timer
```

---

## 13. 日志轮转

如果项目自身日志轮转不足，可以使用 logrotate。

创建：

```bash
sudo nano /etc/logrotate.d/bian-trade
```

内容：

```text
/opt/bian-trade/logs/*.log {
    daily
    rotate 14
    compress
    missingok
    notifempty
    copytruncate
}
```

---

## 14. Telegram 告警

建议服务器启用 Telegram：

```bash
TG_ENABLED=true
TG_NOTIFY_STARTUP=true
TG_NOTIFY_ERROR=true
TG_NOTIFY_RISK=true
TG_NOTIFY_ORDER=true
TG_NOTIFY_SIGNAL=false
TG_NOTIFY_HEARTBEAT=false
```

paper 阶段建议：

1. 错误通知开启。
2. 风控通知开启。
3. 订单通知可开启。
4. 信号通知默认关闭，避免刷屏。

验证日报通知：

```bash
python3 tools/report_paper_daily.py \
  --date $(date +%F) \
  --symbol ETHUSDT \
  --interval 1h \
  --strategy_code striker_v1 \
  --order_mode paper \
  --db /opt/bian-trade/data/trading_dev.db \
  --export_md true \
  --export_csv true \
  --send_tg true
```

---

## 15. 服务器上的业务运行流程

### 15.1 当前推荐流程

```text
服务器启动
  ↓
systemd 启动 bian-trade.service
  ↓
app.py 加载 /etc/bian-trade/bian-trade.env
  ↓
使用 data/trading_dev.db
  ↓
public 行情客户端拉取 ETHUSDT 1h K 线
  ↓
计算指标
  ↓
加载 paper_enabled 策略 c2fd2b6b2e9fcd91
  ↓
生成信号
  ↓
保存 trade_signal
  ↓
根据 GLOBAL_TRADING_ENABLED 决定是否创建本地 paper order
  ↓
写入本地模拟订单 / 持仓
  ↓
每日 21:05 生成 paper 日报
  ↓
7～14 天后生成周期报告
  ↓
人工判断继续观察 / 暂停 / 重新优化 / burn-in 候选
```

### 15.2 服务器不应该做的事情

当前阶段服务器不应：

1. 启动 live。
2. 启动 burn-in。
3. 保存 live key，除非未来明确进入 live 准备。
4. 自动启用 `live_enabled`。
5. 自动运行 `enable_live_strategy.py`。

---

## 16. 安全加固建议

### 16.1 API Key 权限

paper 阶段不需要 live key。

如果未来 live：

1. Binance API Key 不要开启提现权限。
2. 尽量限制 IP 白名单为服务器公网 IP。
3. 使用子账户或小额账户。
4. 设置极小 `LIVE_ORDER_QUOTE_AMOUNT`。
5. 设置极小 `LIVE_MAX_TOTAL_EXPOSURE`。

### 16.2 文件权限

```bash
sudo chown -R biantrade:biantrade /opt/bian-trade
sudo chown root:biantrade /etc/bian-trade/bian-trade.env
sudo chmod 640 /etc/bian-trade/bian-trade.env
```

### 16.3 防火墙

如果只通过 SSH 管理：

```bash
sudo ufw allow OpenSSH
sudo ufw enable
sudo ufw status
```

### 16.4 不要暴露服务端口

当前项目不需要开放 Web 端口。

---

## 17. 升级流程

从本地开发完成后部署到服务器：

```bash
sudo systemctl stop bian-trade
cd /opt/bian-trade
git pull
source .venv/bin/activate
pip install -r requirements.txt
python3 -m pytest -q
python3 db/init_db.py
sudo systemctl start bian-trade
sudo systemctl status bian-trade
```

如果是 rsync 上传：

```bash
sudo systemctl stop bian-trade
rsync -av --exclude ".venv" --exclude "__pycache__" ./ biantrade@服务器:/opt/bian-trade/
sudo systemctl start bian-trade
```

升级前建议备份数据库：

```bash
/opt/bian-trade/scripts/backup_sqlite.sh
```

---

## 18. 回滚流程

### 18.1 代码回滚

如果使用 git：

```bash
cd /opt/bian-trade
git log --oneline -5
git checkout <上一个稳定commit>
sudo systemctl restart bian-trade
```

### 18.2 数据库回滚

先停止服务：

```bash
sudo systemctl stop bian-trade
```

恢复备份：

```bash
cp /var/backups/bian-trade/trading_dev_YYYYMMDD_HHMMSS.db /opt/bian-trade/data/trading_dev.db
sudo chown biantrade:biantrade /opt/bian-trade/data/trading_dev.db
sudo systemctl start bian-trade
```

---

## 19. 常见问题排查

### 19.1 服务没有启动

```bash
sudo systemctl status bian-trade
journalctl -u bian-trade -n 200
```

检查：

1. Python venv 是否存在。
2. `/etc/bian-trade/bian-trade.env` 是否存在。
3. 数据库路径是否可写。
4. 依赖是否安装。

### 19.2 拉行情失败

检查网络：

```bash
curl -i "https://fapi.binance.com/fapi/v1/ping"
```

paper 模式使用 public endpoint，不需要 API key。

### 19.3 SQLite locked

原因可能是多个进程同时写入。

检查是否启动了多个服务：

```bash
ps aux | grep app.py
```

只保留一个主循环。

### 19.4 日报为空

检查：

1. app 是否运行。
2. `trade_signal` 是否有记录。
3. `DB_PATH` 是否指向正确数据库。
4. 服务器日期是否正确。

查询：

```bash
sqlite3 /opt/bian-trade/data/trading_dev.db "
SELECT id, symbol, strategy_code, signal_type, signal_time
FROM trade_signal
ORDER BY id DESC
LIMIT 10;
"
```

### 19.5 paper 没有模拟订单

检查：

1. `GLOBAL_TRADING_ENABLED=true`
2. 策略是否出现 BUY / SELL。
3. RiskService 是否拒绝。
4. 当前是否处于冷却期。

---

## 20. Live 前最终检查清单

当前不建议执行 live。未来如果要 live，必须人工逐项确认。

### 20.1 策略条件

1. 至少 7～14 天 paper 周期报告。
2. 无真实下单风险。
3. paper 表现未明显弱于 Walk-forward。
4. burn-in 验证成功。
5. 当前策略已通过 `enable_live_strategy.py` 人工确认。
6. `strategy_config.status=live_enabled` 仅有一个目标参数。

### 20.2 系统条件

1. 服务器 systemd 稳定。
2. Telegram 可用。
3. 数据库备份可用。
4. 日志可追踪。
5. `pre_live_check.py` 通过。

### 20.3 配置条件

```bash
APP_PROFILE=live
ORDER_MODE=live
ENABLE_LIVE_TRADING=true
GLOBAL_TRADING_ENABLED=true
REQUIRE_LIVE_CONFIRMATION=true
LIVE_CONFIRMATION_CODE=I_UNDERSTAND_THE_RISK
BINANCE_TESTNET=false
```

建议首次 live：

```bash
LIVE_ORDER_QUOTE_AMOUNT=5
LIVE_MAX_SYMBOL_POSITION=20
LIVE_MAX_TOTAL_EXPOSURE=20
MAX_ORDERS_PER_CYCLE=1
MAX_CONSECUTIVE_RUNTIME_ERRORS=1
STOP_ON_POSITION_SYNC_ERROR=true
STOP_ON_SYNC_MISMATCH=true
STOP_ON_RUNTIME_CIRCUIT_BREAK=true
```

---

## 21. 最推荐的服务器部署路线

### 第一步：只部署 paper 只读观察

```bash
ORDER_MODE=paper
GLOBAL_TRADING_ENABLED=false
ENABLE_LIVE_TRADING=false
```

目标：

1. 验证服务器稳定运行。
2. 验证 public 行情。
3. 验证信号落库。
4. 验证日报生成。

### 第二步：开启 paper 本地模拟订单

```bash
ORDER_MODE=paper
GLOBAL_TRADING_ENABLED=true
ENABLE_LIVE_TRADING=false
```

目标：

1. 验证本地 paper order。
2. 验证 paper fill。
3. 验证 paper position。
4. 验证周期报告。

### 第三步：7～14 天观察

每天看：

1. `reports/paper_daily_summary.csv`
2. Markdown 日报。
3. Telegram 日报。
4. 周期报告。

### 第四步：人工判断

可能结果：

1. 继续观察。
2. 暂停策略。
3. 重新优化。
4. 可考虑 burn-in。
5. 禁止 burn-in。

### 第五步：未来再考虑 burn-in

只有明确人工确认后才进行。

---

## 22. 一句话总结

服务器部署的第一目标不是立刻 live，而是让 `bian-trade` 在云服务器上稳定地跑 `ETHUSDT 1h striker_v1 v_c2fd2b6b` 的 paper 前向验证：使用 public 行情、不初始化 live 交易客户端、不真实下单、用 systemd 保活、用 SQLite 备份保护数据、用日报和周期报告判断策略是否值得继续观察或未来进入 burn-in 候选。


#!/usr/bin/env bash
set -euo pipefail

# bian-trade safe startup script.
# Default target: paper forward-observation runtime.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

cd "${PROJECT_DIR}"

ENV_FILE="${BIAN_TRADE_ENV_FILE:-/etc/bian-trade/bian-trade.env}"
LOCAL_ENV_FILE="${PROJECT_DIR}/.env"
VENV_DIR="${BIAN_TRADE_VENV_DIR:-${PROJECT_DIR}/.venv}"
PYTHON_BIN="${VENV_DIR}/bin/python"

print_line() {
  printf '%s\n' "============================================================"
}

mask_value() {
  local value="${1:-}"
  local len="${#value}"
  if [[ -z "${value}" ]]; then
    printf '未设置'
  elif (( len <= 8 )); then
    printf '****'
  else
    printf '%s***%s' "${value:0:4}" "${value: -4}"
  fi
}

load_env() {
  if [[ -f "${ENV_FILE}" ]]; then
    set -a
    # shellcheck disable=SC1090
    source "${ENV_FILE}"
    set +a
    export BIAN_TRADE_LOADED_ENV="${ENV_FILE}"
    return
  fi

  if [[ -f "${LOCAL_ENV_FILE}" ]]; then
    set -a
    # shellcheck disable=SC1090
    source "${LOCAL_ENV_FILE}"
    set +a
    export BIAN_TRADE_LOADED_ENV="${LOCAL_ENV_FILE}"
    return
  fi

  export BIAN_TRADE_LOADED_ENV="未找到，依赖 .env.example 默认值"
}

ensure_runtime_dirs() {
  mkdir -p "${PROJECT_DIR}/data" "${PROJECT_DIR}/logs" "${PROJECT_DIR}/reports"
}

ensure_python() {
  if [[ ! -x "${PYTHON_BIN}" ]]; then
    echo "错误：未找到虚拟环境 Python：${PYTHON_BIN}" >&2
    echo "请先执行：" >&2
    echo "  cd ${PROJECT_DIR}" >&2
    echo "  python3 -m venv .venv" >&2
    echo "  source .venv/bin/activate" >&2
    echo "  pip install -r requirements.txt" >&2
    exit 1
  fi
}

print_startup_summary() {
  local order_mode="${ORDER_MODE:-signal_only}"
  local app_profile="${APP_PROFILE:-testnet}"
  local global_trading_enabled="${GLOBAL_TRADING_ENABLED:-false}"
  local enable_live_trading="${ENABLE_LIVE_TRADING:-false}"
  local binance_testnet="${BINANCE_TESTNET:-true}"
  local db_path="${DB_PATH:-按 APP_PROFILE / BINANCE_TESTNET 自动解析}"
  local default_interval="${DEFAULT_INTERVAL:-15m}"
  local loop_sleep="${LOOP_SLEEP_SECONDS:-60}"
  local tg_enabled="${TG_ENABLED:-false}"
  local live_key="${BINANCE_LIVE_API_KEY:-}"
  local testnet_key="${BINANCE_TESTNET_API_KEY:-}"

  print_line
  echo "bian-trade 启动脚本"
  print_line
  echo "项目目录：${PROJECT_DIR}"
  echo "环境文件：${BIAN_TRADE_LOADED_ENV}"
  echo "Python：${PYTHON_BIN}"
  echo
  echo "运行模式：${order_mode}"
  echo "应用环境：${app_profile}"
  echo "Binance Testnet：${binance_testnet}"
  echo "默认周期：${default_interval}"
  echo "循环间隔：${loop_sleep}s"
  echo "数据库：${db_path}"
  echo
  echo "GLOBAL_TRADING_ENABLED：${global_trading_enabled}"
  echo "ENABLE_LIVE_TRADING：${enable_live_trading}"
  echo "Telegram：${tg_enabled}"
  echo
  echo "Testnet API Key：$(mask_value "${testnet_key}")"
  echo "Live API Key：$(mask_value "${live_key}")"
  echo

  if [[ "${order_mode}" == "live" ]]; then
    echo "警告：当前 ORDER_MODE=live。脚本不会替你确认风险，请确保 live guards 已全部通过。"
    echo "必须确认：APP_PROFILE=live、ENABLE_LIVE_TRADING=true、GLOBAL_TRADING_ENABLED=true、LIVE_CONFIRMATION_CODE 正确。"
  else
    echo "安全提示：当前非 live 模式，预期不会真实下单。"
  fi
  print_line
}

run_preflight() {
  local order_mode="${ORDER_MODE:-signal_only}"

  if [[ "${order_mode}" == "live" ]]; then
    echo "执行 live preflight 检查..."
    "${PYTHON_BIN}" tools/pre_live_check.py
  fi
}

run_app() {
  local mode="${1:-forever}"

  case "${mode}" in
    once)
      echo "启动单轮 run_once..."
      RUN_ONCE_ONLY=true "${PYTHON_BIN}" app.py
      ;;
    forever)
      echo "启动持续运行..."
      RUN_ONCE_ONLY=false "${PYTHON_BIN}" app.py
      ;;
    test)
      echo "运行测试..."
      "${PYTHON_BIN}" -m pytest -q
      ;;
    report-daily)
      echo "生成今日 paper 日报..."
      "${PYTHON_BIN}" tools/report_paper_daily.py \
        --date "$(date +%F)" \
        --symbol "${REPORT_SYMBOL:-ETHUSDT}" \
        --interval "${REPORT_INTERVAL:-1h}" \
        --strategy_code "${REPORT_STRATEGY_CODE:-striker_v1}" \
        --order_mode "${REPORT_ORDER_MODE:-paper}" \
        --db "${DB_PATH:-${PROJECT_DIR}/data/trading_dev.db}" \
        --export_md true \
        --export_csv true \
        --send_tg "${REPORT_SEND_TG:-false}"
      ;;
    *)
      echo "未知启动模式：${mode}" >&2
      echo "可用模式：forever | once | test | report-daily" >&2
      exit 1
      ;;
  esac
}

main() {
  local mode="${1:-forever}"

  load_env
  ensure_runtime_dirs
  ensure_python
  print_startup_summary
  run_preflight
  run_app "${mode}"
}

main "$@"


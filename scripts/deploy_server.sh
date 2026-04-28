#!/usr/bin/env bash
set -euo pipefail

# Server deployment entrypoint for paper-only bian-trade runtime.
# This script deliberately never starts live mode and never runs burn-in tools.

DEPLOY_DIR="/opt/bian-trade"

log() {
  printf '[deploy] %s\n' "$*"
}

require_safe_mode() {
  if [[ "${ORDER_MODE:-}" == "live" ]]; then
    echo "Refused: ORDER_MODE=live is not allowed in deploy_server.sh" >&2
    exit 1
  fi
}

export_paper_safety_env() {
  export ORDER_MODE="paper"
  export APP_PROFILE="paper"
  export ENABLE_LIVE_TRADING="false"
  export GLOBAL_TRADING_ENABLED="false"
  export RUN_ONCE_ONLY="true"

  export BURN_IN_ENABLED="false"
  export CHECK_BINANCE_ON_STARTUP="${CHECK_BINANCE_ON_STARTUP:-false}"
  export PAPER_STARTUP_PING_ENABLED="${PAPER_STARTUP_PING_ENABLED:-false}"

  # Protect the process from any live or legacy credentials that may exist in
  # inherited shell state or project .env files. Paper mode must not need them.
  export BINANCE_LIVE_API_KEY=""
  export BINANCE_LIVE_API_SECRET=""
  export BINANCE_API_KEY=""
  export BINANCE_API_SECRET=""
}

main() {
  log "changing directory to ${DEPLOY_DIR}"
  cd "${DEPLOY_DIR}"

  log "updating main branch"
  git pull origin main

  if [[ ! -d ".venv" ]]; then
    log "creating virtual environment"
    python3 -m venv .venv
  fi

  # shellcheck disable=SC1091
  source .venv/bin/activate

  log "installing requirements"
  pip install -r requirements.txt

  log "running test suite"
  python3 -m pytest -q

  export_paper_safety_env
  require_safe_mode

  log "running one paper-only app verification"
  python3 app.py
}

main "$@"

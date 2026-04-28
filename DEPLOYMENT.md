# bian-trade Server Deployment

This project is deployed to a fixed server directory:

```bash
/opt/bian-trade
```

The current deployment boundary is paper simulation only. Do not use this deployment flow for live trading, burn-in, or real order placement.

## First Deployment

Prepare the server and clone the repository:

```bash
sudo mkdir -p /opt/bian-trade
sudo chown -R "$USER":"$USER" /opt/bian-trade
git clone <repo-url> /opt/bian-trade
cd /opt/bian-trade
chmod +x scripts/deploy_server.sh
```

Run the deployment script:

```bash
scripts/deploy_server.sh
```

The script performs:

```bash
cd /opt/bian-trade
git pull origin main
python3 -m venv .venv   # only when .venv does not exist
source .venv/bin/activate
pip install -r requirements.txt
python3 -m pytest -q
RUN_ONCE_ONLY=true python3 app.py
```

## Subsequent Updates

For every server update, run:

```bash
cd /opt/bian-trade
scripts/deploy_server.sh
```

The script always pulls `origin main`, refreshes dependencies, runs the full test suite, then starts `app.py` once in paper safety mode for verification.

## .env Configuration

Server `.env` may contain paper runtime settings such as:

```bash
DEFAULT_INTERVAL=1h
DEFAULT_STRATEGY_CODE=striker_v1
DEFAULT_KLINE_LIMIT=200
LOOP_SLEEP_SECONDS=60
AUTO_INIT_DB=true
AUTO_SEED_DATA=false
TG_ENABLED=false
```

The deployment script forcibly overrides these safety-critical values:

```bash
ORDER_MODE=paper
APP_PROFILE=paper
ENABLE_LIVE_TRADING=false
GLOBAL_TRADING_ENABLED=false
RUN_ONCE_ONLY=true
BURN_IN_ENABLED=false
```

Do not put live API keys in the server `.env` for this paper-only deployment. The deployment script does not require live credentials and clears `BINANCE_LIVE_API_KEY`, `BINANCE_LIVE_API_SECRET`, `BINANCE_API_KEY`, and `BINANCE_API_SECRET` in its own process before starting `app.py`.

## Safety Boundary

This deployment flow is intentionally limited:

- It never starts `ORDER_MODE=live`.
- It never enables `ENABLE_LIVE_TRADING`.
- It never enables `GLOBAL_TRADING_ENABLED`.
- It never runs `tools/run_burn_in.py`.
- It runs `app.py` with `RUN_ONCE_ONLY=true`.
- It does not require or use live API keys.

If live trading or burn-in is ever needed in the future, create a separate reviewed procedure with explicit authorization and new safety checks. Do not extend `scripts/deploy_server.sh` for live use.

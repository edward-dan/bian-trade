#!/usr/bin/env python3
from __future__ import annotations

import argparse
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from db.database import Database
from services.strategy_config_service import StrategyConfigValidator


CONFIRM = "I_UNDERSTAND_STRATEGY_RISK"


def enable_live(param_hashes: list[str], *, confirm: str, allow_batch: bool = False) -> dict:
    if confirm != CONFIRM:
        return {"success": False, "reason": "CONFIRMATION_REQUIRED"}
    if len(param_hashes) > 1 and not allow_batch:
        return {"success": False, "reason": "BATCH_NOT_ALLOWED"}

    db = Database()
    validator = StrategyConfigValidator(db)
    enabled: list[dict] = []
    for param_hash in param_hashes:
        row = db.query_one("SELECT * FROM strategy_config WHERE param_hash = ? LIMIT 1", (param_hash,))
        if not row:
            return {"success": False, "reason": "PARAM_NOT_FOUND", "param_hash": param_hash}
        params = dict(row)
        validation = validator.validate(params, status="live_enabled", min_live_trades=10)
        if not validation.get("valid"):
            return {"success": False, "reason": validation.get("reason"), "message": validation.get("message")}
        paper_eval = db.query_one(
            "SELECT 1 FROM strategy_evaluation WHERE param_hash = ? AND evaluation_type = 'paper' AND sample_sufficient = 1 AND overfit_warning = 0 LIMIT 1",
            (param_hash,),
        )
        burn_or_live_eval = db.query_one(
            "SELECT 1 FROM strategy_evaluation WHERE param_hash = ? AND evaluation_type IN ('burn_in', 'live') AND sample_sufficient = 1 AND overfit_warning = 0 LIMIT 1",
            (param_hash,),
        )
        if not paper_eval:
            return {"success": False, "reason": "PAPER_EVALUATION_REQUIRED", "param_hash": param_hash}
        if not burn_or_live_eval:
            return {"success": False, "reason": "BURN_IN_OR_LIVE_EVALUATION_REQUIRED", "param_hash": param_hash}
        db.execute(
            "UPDATE strategy_config SET status = 'live_enabled', source = 'live_verified', updated_at = CURRENT_TIMESTAMP WHERE param_hash = ?",
            (param_hash,),
        )
        enabled.append(db.query_one("SELECT * FROM strategy_config WHERE param_hash = ?", (param_hash,)) or {})
    return {"success": True, "enabled": enabled}


def main() -> int:
    parser = argparse.ArgumentParser(description="Promote paper-verified params to live_enabled")
    parser.add_argument("--param_hash", required=True, help="Single hash or comma-separated hashes")
    parser.add_argument("--confirm", default="")
    parser.add_argument("--allow_batch", default="false")
    args = parser.parse_args()
    hashes = [item.strip() for item in args.param_hash.split(",") if item.strip()]
    result = enable_live(
        hashes,
        confirm=args.confirm,
        allow_batch=str(args.allow_batch).lower() == "true",
    )
    print(result)
    return 0 if result.get("success") else 1


if __name__ == "__main__":
    raise SystemExit(main())

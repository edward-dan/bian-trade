from __future__ import annotations

import logging
import shutil
import sqlite3
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("split_legacy_db")


DATA_DIR = PROJECT_ROOT / "data"
LEGACY_DB = DATA_DIR / "trading.db"
LEGACY_BACKUP_DB = DATA_DIR / "trading_legacy_backup.db"
TESTNET_DB = DATA_DIR / "trading_testnet.db"
LIVE_DB = DATA_DIR / "trading_live.db"
SCHEMA_PATH = PROJECT_ROOT / "db" / "schema.sql"


def copy_if_missing(src: Path, dst: Path, label: str) -> bool:
    """Copy src to dst only when dst does not exist."""
    if dst.exists():
        logger.info("%s skipped, target already exists: %s", label, dst)
        return False

    shutil.copy2(src, dst)
    logger.info("%s created: %s", label, dst)
    return True


def init_empty_live_db() -> bool:
    """Initialize empty live database schema when live DB is missing."""
    if LIVE_DB.exists():
        logger.info("live db skipped, target already exists: %s", LIVE_DB)
        return False

    if not SCHEMA_PATH.exists():
        raise FileNotFoundError(f"Schema file not found: {SCHEMA_PATH}")

    schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")
    with sqlite3.connect(LIVE_DB) as conn:
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.executescript(schema_sql)
        conn.commit()

    logger.info("live db initialized with schema: %s", LIVE_DB)
    return True


def main() -> int:
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    if not LEGACY_DB.exists():
        logger.warning("legacy db not found, skip legacy copy steps: %s", LEGACY_DB)
    else:
        logger.info("legacy db found: %s", LEGACY_DB)
        copy_if_missing(LEGACY_DB, LEGACY_BACKUP_DB, "legacy backup")
        copy_if_missing(LEGACY_DB, TESTNET_DB, "testnet db")

    try:
        init_empty_live_db()
    except Exception as exc:
        logger.exception("failed to initialize live db: %s", exc)
        return 1

    summary = {
        "legacy_db_exists": LEGACY_DB.exists(),
        "legacy_backup_exists": LEGACY_BACKUP_DB.exists(),
        "testnet_db_exists": TESTNET_DB.exists(),
        "live_db_exists": LIVE_DB.exists(),
    }
    logger.info("summary | %s", summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

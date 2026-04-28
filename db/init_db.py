import sqlite3
import sys
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from db.db_path import ensure_database_parent_dir, get_database_path

SCHEMA_PATH = BASE_DIR / "db" / "schema.sql"


def init_db() -> None:
    if not SCHEMA_PATH.exists():
        raise FileNotFoundError(f"Schema file not found: {SCHEMA_PATH}")

    db_path = get_database_path()
    ensure_database_parent_dir(db_path)
    schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")

    with sqlite3.connect(db_path) as conn:
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.executescript(schema_sql)
        conn.commit()

    print(f"Database initialized successfully: {db_path}")


def main() -> None:
    try:
        init_db()
    except Exception as exc:
        print(f"Database initialization failed: {exc}")
        raise SystemExit(1)


if __name__ == "__main__":
    main()

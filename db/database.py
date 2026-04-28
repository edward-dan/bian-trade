import logging
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from db.db_path import ensure_database_parent_dir, get_database_path


logger = logging.getLogger(__name__)


class Database:
    def __init__(self, db_path: str | Path | None = None) -> None:
        resolved_path = str(db_path) if db_path is not None else get_database_path()
        ensure_database_parent_dir(resolved_path)
        self.db_path = Path(resolved_path)
        logger.info("SQLite database path: %s", self.db_path)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    @contextmanager
    def get_connection(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            yield conn
        finally:
            conn.close()

    def execute(self, sql: str, params: tuple[Any, ...] | dict[str, Any] | None = None) -> int:
        try:
            with self.get_connection() as conn:
                cur = conn.cursor()
                cur.execute(sql, params or ())
                conn.commit()
                return cur.rowcount
        except sqlite3.Error as exc:
            raise RuntimeError(f"Database execute failed: {exc}") from exc

    def execute_script(self, sql_script: str) -> None:
        try:
            with self.get_connection() as conn:
                conn.executescript(sql_script)
                conn.commit()
        except sqlite3.Error as exc:
            raise RuntimeError(f"Database execute_script failed: {exc}") from exc

    def executemany(self, sql: str, params_list: list[tuple[Any, ...]] | list[dict[str, Any]]) -> int:
        try:
            with self.get_connection() as conn:
                cur = conn.cursor()
                cur.executemany(sql, params_list)
                conn.commit()
                return cur.rowcount
        except sqlite3.Error as exc:
            raise RuntimeError(f"Database executemany failed: {exc}") from exc

    def query_one(
        self,
        sql: str,
        params: tuple[Any, ...] | dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        try:
            with self.get_connection() as conn:
                cur = conn.cursor()
                cur.execute(sql, params or ())
                row = cur.fetchone()
                return dict(row) if row else None
        except sqlite3.Error as exc:
            raise RuntimeError(f"Database query_one failed: {exc}") from exc

    def query_all(
        self,
        sql: str,
        params: tuple[Any, ...] | dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        try:
            with self.get_connection() as conn:
                cur = conn.cursor()
                cur.execute(sql, params or ())
                rows = cur.fetchall()
                return [dict(row) for row in rows]
        except sqlite3.Error as exc:
            raise RuntimeError(f"Database query_all failed: {exc}") from exc


_db = Database()


@contextmanager
def get_connection() -> Iterator[sqlite3.Connection]:
    with _db.get_connection() as conn:
        yield conn


def execute(sql: str, params: tuple[Any, ...] | dict[str, Any] | None = None) -> int:
    return _db.execute(sql, params)


def executemany(sql: str, params_list: list[tuple[Any, ...]] | list[dict[str, Any]]) -> int:
    return _db.executemany(sql, params_list)


def query_one(sql: str, params: tuple[Any, ...] | dict[str, Any] | None = None) -> dict[str, Any] | None:
    return _db.query_one(sql, params)


def query_all(sql: str, params: tuple[Any, ...] | dict[str, Any] | None = None) -> list[dict[str, Any]]:
    return _db.query_all(sql, params)

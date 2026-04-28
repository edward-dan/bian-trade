from db.database import get_connection


def upsert_position(symbol: str, qty: float) -> None:
    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO positions (symbol, qty) VALUES (?, ?)
            ON CONFLICT(symbol) DO UPDATE SET qty=excluded.qty, updated_at=CURRENT_TIMESTAMP
            """,
            (symbol, qty),
        )
        conn.commit()

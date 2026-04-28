from db.database import get_connection


def insert_order(symbol: str, side: str, qty: float, price: float) -> int:
    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO orders (symbol, side, qty, price, status) VALUES (?, ?, ?, ?, ?)",
            (symbol, side, qty, price, "NEW"),
        )
        conn.commit()
        return int(cur.lastrowid)

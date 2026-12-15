import sqlite3
from datetime import datetime, timezone

DB_PATH = "remzona.db"

def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with connect() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS searches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                query_type TEXT NOT NULL,
                query TEXT NOT NULL,
                make TEXT,
                result_count INTEGER NOT NULL
            )
        """)

def save_search(query_type, query, make, result_count):
    with connect() as db:
        db.execute(
            "INSERT INTO searches(created_at, query_type, query, make, result_count) VALUES(?,?,?,?,?)",
            (datetime.now(timezone.utc).isoformat(), query_type, query, make, result_count)
        )

def recent_searches(limit=30):
    with connect() as db:
        rows = db.execute(
            "SELECT * FROM searches ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(row) for row in rows]

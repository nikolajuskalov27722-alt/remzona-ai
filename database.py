

import sqlite3
from pathlib import Path
from datetime import datetime, timezone

# База данных всегда находится рядом с database.py
DB_PATH = Path(__file__).resolve().parent / "remzona.db"


def connect():
    conn = sqlite3.connect(DB_PATH, timeout=10)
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
                result_count INTEGER NOT NULL DEFAULT 0
            )
        """)

        db.execute("""
            CREATE INDEX IF NOT EXISTS idx_searches_created
            ON searches(id DESC)
        """)


def save_search(query_type, query, make, result_count):
    with connect() as db:
        db.execute(
            """
            INSERT INTO searches
            (created_at, query_type, query, make, result_count)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                datetime.now(timezone.utc).isoformat(),
                query_type,
                query,
                make,
                max(0, int(result_count))
            )
        )


def save_bulk_search(query_type, items, make, result_count):
    """Сохраняет весь пакет одной записью в истории."""
    clean_items = [
        str(item).strip()
        for item in items
        if str(item).strip()
    ]

    if not clean_items:
        return

    summary = f"Пакетный поиск: {len(clean_items)} позиций"

    with connect() as db:
        db.execute(
            """
            INSERT INTO searches
            (created_at, query_type, query, make, result_count)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                datetime.now(timezone.utc).isoformat(),
                query_type,
                summary,
                make,
                max(0, int(result_count))
            )
        )


def recent_searches(limit=30):
    limit = max(1, min(int(limit), 100))

    with connect() as db:
        rows = db.execute(
            """
            SELECT *
            FROM searches
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,)
        ).fetchall()

    return [dict(row) for row in rows]

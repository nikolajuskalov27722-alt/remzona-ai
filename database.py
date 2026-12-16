
import json
import sqlite3
from pathlib import Path
from datetime import datetime, timezone


# База данных находится рядом с database.py
DB_PATH = Path(__file__).resolve().parent / "remzona.db"

FEEDBACK_VALUES = {
    "fits",
    "does_not_fit",
    "not_checked",
}


def now_utc():
    return datetime.now(timezone.utc).isoformat()


def connect():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    with connect() as db:
        # Старая история поиска — сохраняем без изменений.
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

        # Полные результаты поиска.
        db.execute("""
            CREATE TABLE IF NOT EXISTS search_results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                search_id INTEGER,
                created_at TEXT NOT NULL,
                query TEXT NOT NULL,
                query_type TEXT NOT NULL,
                vehicle_ref TEXT,
                make TEXT,
                model TEXT,
                year TEXT,
                supplier TEXT NOT NULL DEFAULT 'ROSSKO',
                result_json TEXT NOT NULL,
                FOREIGN KEY (search_id)
                    REFERENCES searches(id)
                    ON DELETE SET NULL
            )
        """)

        db.execute("""
            CREATE INDEX IF NOT EXISTS idx_search_results_created
            ON search_results(id DESC)
        """)

        db.execute("""
            CREATE INDEX IF NOT EXISTS idx_search_results_vehicle
            ON search_results(vehicle_ref)
        """)

        # Аналоги, полученные в составе результата.
        db.execute("""
            CREATE TABLE IF NOT EXISTS search_analogs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                search_result_id INTEGER NOT NULL,
                article TEXT,
                brand TEXT,
                name TEXT,
                analog_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (search_result_id)
                    REFERENCES search_results(id)
                    ON DELETE CASCADE
            )
        """)

        db.execute("""
            CREATE INDEX IF NOT EXISTS idx_search_analogs_article
            ON search_analogs(article)
        """)

        # Выбранные пользователем детали.
        db.execute("""
            CREATE TABLE IF NOT EXISTS selected_parts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                search_result_id INTEGER NOT NULL,
                article TEXT,
                brand TEXT,
                name TEXT,
                part_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (search_result_id)
                    REFERENCES search_results(id)
                    ON DELETE CASCADE
            )
        """)

        # Подтверждение фактической совместимости.
        # Один результат может иметь несколько записей обратной связи.
        db.execute("""
            CREATE TABLE IF NOT EXISTS part_feedback (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                search_result_id INTEGER NOT NULL,
                article TEXT,
                brand TEXT,
                feedback TEXT NOT NULL
                    CHECK (
                        feedback IN (
                            'fits',
                            'does_not_fit',
                            'not_checked'
                        )
                    ),
                note TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (search_result_id)
                    REFERENCES search_results(id)
                    ON DELETE CASCADE
            )
        """)

        db.execute("""
            CREATE INDEX IF NOT EXISTS idx_feedback_result
            ON part_feedback(search_result_id)
        """)

        db.execute("""
            CREATE INDEX IF NOT EXISTS idx_feedback_article
            ON part_feedback(article)
        """)


def save_search(query_type, query, make, result_count):
    """Сохраняет одиночный запрос в старую историю."""
    with connect() as db:
        cursor = db.execute(
            """
            INSERT INTO searches
            (created_at, query_type, query, make, result_count)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                now_utc(),
                str(query_type),
                str(query),
                make,
                max(0, int(result_count)),
            ),
        )
        return cursor.lastrowid


def save_bulk_search(query_type, items, make, result_count):
    """Сохраняет пакетный запрос в старую историю."""
    clean_items = [
        str(item).strip()
        for item in items
        if str(item).strip()
    ]

    if not clean_items:
        return None

    summary = f"Пакетный поиск: {len(clean_items)} позиций"

    with connect() as db:
        cursor = db.execute(
            """
            INSERT INTO searches
            (created_at, query_type, query, make, result_count)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                now_utc(),
                str(query_type),
                summary,
                make,
                max(0, int(result_count)),
            ),
        )
        return cursor.lastrowid


def recent_searches(limit=30):
    """Возвращает последние запросы из старой истории."""
    limit = max(1, min(int(limit), 100))

    with connect() as db:
        rows = db.execute(
            """
            SELECT *
            FROM searches
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()

    return [dict(row) for row in rows]


def save_search_result(
    query,
    query_type,
    result,
    search_id=None,
    vehicle_ref=None,
    make=None,
    model=None,
    year=None,
    supplier="ROSSKO",
):
    """
    Сохраняет полный результат подбора и его аналоги.

    result должен быть словарём с данными найденной детали.
    Возвращает ID сохранённого результата.
    """
    if not isinstance(result, dict):
        raise ValueError("Результат поиска должен быть словарём.")

    result_json = json.dumps(
        result,
        ensure_ascii=False,
        allow_nan=False,
        default=str,
    )

    analogs = result.get("analogs") or []
    if not isinstance(analogs, list):
        analogs = []

    created_at = now_utc()

    with connect() as db:
        cursor = db.execute(
            """
            INSERT INTO search_results (
                search_id,
                created_at,
                query,
                query_type,
                vehicle_ref,
                make,
                model,
                year,
                supplier,
                result_json
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                search_id,
                created_at,
                str(query),
                str(query_type),
                vehicle_ref,
                make,
                model,
                str(year) if year is not None else None,
                str(supplier),
                result_json,
            ),
        )

        result_id = cursor.lastrowid

        for analog in analogs:
            if not isinstance(analog, dict):
                continue

            db.execute(
                """
                INSERT INTO search_analogs (
                    search_result_id,
                    article,
                    brand,
                    name,
                    analog_json,
                    created_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    result_id,
                    analog.get("article"),
                    analog.get("brand"),
                    analog.get("name"),
                    json.dumps(
                        analog,
                        ensure_ascii=False,
                        allow_nan=False,
                        default=str,
                    ),
                    created_at,
                ),
            )

        return result_id


def get_search_result(result_id):
    """Возвращает сохранённый результат по его ID."""
    with connect() as db:
        row = db.execute(
            """
            SELECT *
            FROM search_results
            WHERE id = ?
            """,
            (int(result_id),),
        ).fetchone()

    if row is None:
        return None

    item = dict(row)

    try:
        item["result"] = json.loads(item.pop("result_json"))
    except (TypeError, json.JSONDecodeError):
        item["result"] = None

    return item


def save_selected_part(
    search_result_id,
    part,
):
    """Сохраняет выбранную пользователем деталь."""
    if not isinstance(part, dict):
        raise ValueError("Данные выбранной детали должны быть словарём.")

    part_json = json.dumps(
        part,
        ensure_ascii=False,
        allow_nan=False,
        default=str,
    )

    with connect() as db:
        cursor = db.execute(
            """
            INSERT INTO selected_parts (
                search_result_id,
                article,
                brand,
                name,
                part_json,
                created_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                int(search_result_id),
                part.get("article"),
                part.get("brand"),
                part.get("name"),
                part_json,
                now_utc(),
            ),
        )

        return cursor.lastrowid


def save_feedback(
    search_result_id,
    feedback,
    article=None,
    brand=None,
    note=None,
):
    """
    Сохраняет обратную связь по совместимости.

    Допустимые значения:
    fits         — подошло;
    does_not_fit — не подошло;
    not_checked  — ещё не проверено.
    """
    if feedback not in FEEDBACK_VALUES:
        raise ValueError(
            "Недопустимый статус совместимости."
        )

    with connect() as db:
        cursor = db.execute(
            """
            INSERT INTO part_feedback (
                search_result_id,
                article,
                brand,
                feedback,
                note,
                created_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                int(search_result_id),
                article,
                brand,
                feedback,
                note,
                now_utc(),
            ),
        )

        return cursor.lastrowid


def recent_feedback(limit=50):
    """Возвращает последние подтверждения совместимости."""
    limit = max(1, min(int(limit), 200))

    with connect() as db:
        rows = db.execute(
            """
            SELECT *
            FROM part_feedback
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()

    return [dict(row) for row in rows]

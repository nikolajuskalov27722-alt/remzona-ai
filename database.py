import json
import sqlite3
import re
import os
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


def normalize_value(value):
    """Нормализует значение для сопоставления."""
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value).strip()).casefold()


def normalize_article(value):
    """Убирает пробелы и разделители из артикула."""
    if value is None:
        return ""
    return re.sub(r"[^a-zA-Z0-9]", "", str(value)).upper()


class _PostgresCursor:
    """Совместимость с sqlite cursor.lastrowid."""

    def __init__(self, cursor, lastrowid=None):
        self._cursor = cursor
        self.lastrowid = lastrowid

    def __getattr__(self, name):
        return getattr(self._cursor, name)


class _PostgresConnection:
    """Адаптер SQL для сохранения общего кода SQLite/PostgreSQL."""

    def __init__(self, connection):
        self._connection = connection

    def __enter__(self):
        self._connection.__enter__()
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return self._connection.__exit__(exc_type, exc_value, traceback)

    def execute(self, sql, params=()):
        sql = sql.replace("INTEGER PRIMARY KEY AUTOINCREMENT", "BIGSERIAL PRIMARY KEY")
        sql = re.sub(r"\b(search_id|search_result_id) INTEGER\b", r"\1 BIGINT", sql)
        sql = sql.replace("?", "%s")

        is_insert = bool(re.match(r"\s*INSERT\s+INTO\b", sql, re.IGNORECASE))
        if is_insert and "RETURNING" not in sql.upper():
            sql = sql.rstrip().rstrip(";") + " RETURNING id"

        cursor = self._connection.execute(sql, params)
        if is_insert:
            row = cursor.fetchone()
            return _PostgresCursor(cursor, row["id"] if row else None)
        return cursor

    def close(self):
        return self._connection.close()


DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
USE_POSTGRES = bool(DATABASE_URL)


def connect():
    if USE_POSTGRES:
        import psycopg
        from psycopg.rows import dict_row

        connection = psycopg.connect(
            DATABASE_URL,
            row_factory=dict_row,
            connect_timeout=10,
        )
        return _PostgresConnection(connection)

    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    with connect() as db:
        if not USE_POSTGRES:
            db.execute("PRAGMA foreign_keys = ON")

        # Старая история поиска.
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

        # Аналоги в составе результата.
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

        # Исходные оценки пользователя.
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

        # Обучающие примеры совместимости.
        # Каждая подтверждённая оценка хранится отдельной записью.
        db.execute("""
            CREATE TABLE IF NOT EXISTS compatibility_knowledge (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                search_result_id INTEGER NOT NULL,
                vehicle_ref TEXT,
                make TEXT,
                model TEXT,
                year TEXT,
                query TEXT,
                query_type TEXT,
                article TEXT NOT NULL,
                article_normalized TEXT NOT NULL,
                brand TEXT,
                part_name TEXT,
                supplier TEXT,
                feedback TEXT NOT NULL
                    CHECK (
                        feedback IN ('fits', 'does_not_fit')
                    ),
                note TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (search_result_id)
                    REFERENCES search_results(id)
                    ON DELETE CASCADE
            )
        """)

        db.execute("""
            CREATE INDEX IF NOT EXISTS idx_knowledge_vehicle
            ON compatibility_knowledge(vehicle_ref)
        """)

        db.execute("""
            CREATE INDEX IF NOT EXISTS idx_knowledge_article
            ON compatibility_knowledge(article_normalized)
        """)

        db.execute("""
            CREATE INDEX IF NOT EXISTS idx_knowledge_make_model
            ON compatibility_knowledge(make, model, year)
        """)

        db.execute("""
            CREATE INDEX IF NOT EXISTS idx_knowledge_feedback
            ON compatibility_knowledge(feedback)
        """)


def save_search(query_type, query, make, result_count):
    """Сохраняет одиночный запрос."""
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
    """Сохраняет пакетный запрос."""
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
    """Возвращает последние поисковые запросы."""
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
    """Сохраняет результат поиска и его аналоги."""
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
                search_id, created_at, query, query_type,
                vehicle_ref, make, model, year,
                supplier, result_json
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
                    search_result_id, article, brand,
                    name, analog_json, created_at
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
    """Возвращает сохранённый результат по ID."""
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


def get_search_results_for_search(search_id):
    """Возвращает все сохранённые позиции одного поискового запроса."""
    with connect() as db:
        rows = db.execute(
            """
            SELECT *
            FROM search_results
            WHERE search_id = ?
            ORDER BY id ASC
            """,
            (int(search_id),),
        ).fetchall()

    output = []
    for row in rows:
        item = dict(row)
        try:
            item["result"] = json.loads(item.pop("result_json"))
        except (TypeError, json.JSONDecodeError):
            item["result"] = None
        output.append(item)

    return output


def save_selected_part(search_result_id, part):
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
                search_result_id, article, brand,
                name, part_json, created_at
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


def _find_part_in_result(result, article=None, brand=None):
    """Находит ровно одну деталь по артикулу и производителю."""
    target_article = normalize_article(article)
    target_brand = normalize_value(brand)

    if not target_article:
        raise ValueError(
            "Для отзыва необходимо указать артикул детали."
        )

    if not isinstance(result, dict):
        raise ValueError(
            "Сохранённый результат не содержит данных детали."
        )

    candidates = [result]

    analogs = result.get("analogs") or []
    if isinstance(analogs, list):
        candidates.extend(
            item for item in analogs
            if isinstance(item, dict)
        )

    matches = []

    for item in candidates:
        item_article = normalize_article(
            item.get("article") or item.get("sku")
        )

        if item_article != target_article:
            continue

        if target_brand:
            item_brand = normalize_value(item.get("brand"))
            if item_brand != target_brand:
                continue

        matches.append(item)

    if not matches:
        raise ValueError(
            "Деталь с указанным артикулом и производителем "
            "не найдена."
        )

    if len(matches) > 1:
        raise ValueError(
            "Найдено несколько деталей. Уточните производителя."
        )

    return matches[0]


def save_feedback(
    search_result_id,
    feedback,
    article=None,
    brand=None,
    note=None,
):
    """
    Сохраняет отзыв только после точного определения детали.
    Подтверждённые оценки дополнительно попадают в базу обучения.
    """
    if feedback not in FEEDBACK_VALUES:
        raise ValueError("Недопустимый статус совместимости.")

    if not normalize_article(article):
        raise ValueError(
            "Для отзыва необходимо указать артикул детали."
        )

    with connect() as db:
        result_row = db.execute(
            """
            SELECT *
            FROM search_results
            WHERE id = ?
            """,
            (int(search_result_id),),
        ).fetchone()

        if result_row is None:
            raise ValueError("Результат поиска не найден.")

        result_row = dict(result_row)

        try:
            result_data = json.loads(result_row["result_json"])
        except (TypeError, json.JSONDecodeError):
            result_data = None

        part = _find_part_in_result(
            result_data,
            article=article,
            brand=brand,
        )

        actual_article = (
            part.get("article")
            or part.get("sku")
        )
        actual_brand = part.get("brand")

        if not actual_article:
            raise ValueError(
                "У найденной детали отсутствует артикул."
            )

        normalized = normalize_article(actual_article)

        if not normalized:
            raise ValueError(
                "Не удалось нормализовать артикул детали."
            )

        part_name = (
            part.get("name")
            or part.get("title")
            or part.get("description")
        )

        created_at = now_utc()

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
                str(actual_article),
                actual_brand,
                feedback,
                note,
                created_at,
            ),
        )

        feedback_id = cursor.lastrowid

        if feedback in ("fits", "does_not_fit"):
            db.execute(
                """
                INSERT INTO compatibility_knowledge (
                    search_result_id,
                    vehicle_ref,
                    make,
                    model,
                    year,
                    query,
                    query_type,
                    article,
                    article_normalized,
                    brand,
                    part_name,
                    supplier,
                    feedback,
                    note,
                    created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(search_result_id),
                    result_row.get("vehicle_ref"),
                    result_row.get("make"),
                    result_row.get("model"),
                    result_row.get("year"),
                    result_row.get("query"),
                    result_row.get("query_type"),
                    str(actual_article),
                    normalized,
                    actual_brand,
                    part_name,
                    result_row.get("supplier"),
                    feedback,
                    note,
                    created_at,
                ),
            )

        return feedback_id


def recent_feedback(limit=50):
    """Возвращает последние оценки совместимости."""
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


def get_compatibility_knowledge(
    vehicle_ref=None,
    make=None,
    model=None,
    year=None,
    article=None,
    brand=None,
    limit=100,
):
    """
    Ищет обучающие примеры по автомобилю и детали.
    Возвращает только подтверждённые оценки.
    """
    limit = max(1, min(int(limit), 500))

    conditions = []
    params = []

    if vehicle_ref:
        conditions.append("vehicle_ref = ?")
        params.append(str(vehicle_ref))

    if make:
        conditions.append("LOWER(make) = LOWER(?)")
        params.append(str(make))

    if model:
        conditions.append("LOWER(model) = LOWER(?)")
        params.append(str(model))

    if year:
        conditions.append("year = ?")
        params.append(str(year))

    if article:
        normalized = normalize_article(article)
        conditions.append("article_normalized = ?")
        params.append(normalized)

    if brand:
        conditions.append("LOWER(brand) = LOWER(?)")
        params.append(str(brand))

    where = " AND ".join(conditions) if conditions else "1=1"

    with connect() as db:
        rows = db.execute(
            f"""
            SELECT *
            FROM compatibility_knowledge
            WHERE {where}
            ORDER BY id DESC
            LIMIT ?
            """,
            (*params, limit),
        ).fetchall()

    return [dict(row) for row in rows]


def get_part_knowledge(
    article,
    vehicle_ref=None,
    make=None,
    model=None,
    year=None,
):
    """
    Возвращает сводку подтверждений по артикулу.
    Не делает автоматический вывод о совместимости,
    а показывает накопленные факты.
    """
    normalized = normalize_article(article)

    if not normalized:
        return []

    conditions = ["article_normalized = ?"]
    params = [normalized]

    if vehicle_ref:
        conditions.append("vehicle_ref = ?")
        params.append(str(vehicle_ref))

    if make:
        conditions.append("LOWER(make) = LOWER(?)")
        params.append(str(make))

    if model:
        conditions.append("LOWER(model) = LOWER(?)")
        params.append(str(model))

    if year:
        conditions.append("year = ?")
        params.append(str(year))

    where = " AND ".join(conditions)

    with connect() as db:
        rows = db.execute(
            f"""
            SELECT
                article,
                brand,
                make,
                model,
                year,
                COUNT(*) AS total_checks,
                SUM(CASE WHEN feedback = 'fits' THEN 1 ELSE 0 END)
                    AS fits_count,
                SUM(CASE WHEN feedback = 'does_not_fit' THEN 1 ELSE 0 END)
                    AS does_not_fit_count,
                MAX(created_at) AS last_checked
            FROM compatibility_knowledge
            WHERE {where}
            GROUP BY article_normalized, brand, make, model, year
            ORDER BY total_checks DESC, last_checked DESC
            """,
            params,
        ).fetchall()

    return [dict(row) for row in rows]


def recent_learning_examples(limit=50):
    """Последние подтверждённые обучающие примеры."""
    limit = max(1, min(int(limit), 200))

    with connect() as db:
        rows = db.execute(
            """
            SELECT *
            FROM compatibility_knowledge
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()

    return [dict(row) for row in rows]


def learning_stats():
    """Статистика накопленных обучающих примеров."""
    with connect() as db:
        row = db.execute(
            """
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN feedback = 'fits' THEN 1 ELSE 0 END)
                    AS fits,
                SUM(CASE WHEN feedback = 'does_not_fit' THEN 1 ELSE 0 END)
                    AS does_not_fit,
                COUNT(DISTINCT article_normalized) AS unique_articles,
                COUNT(DISTINCT vehicle_ref) AS unique_vehicles
            FROM compatibility_knowledge
            """
        ).fetchone()

    return dict(row) if row else {
        "total": 0,
        "fits": 0,
        "does_not_fit": 0,
        "unique_articles": 0,
        "unique_vehicles": 0,
    }

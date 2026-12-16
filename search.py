
import hashlib


def _demo_item(query, query_type, make=None, model=None, year=None):
    """Создаёт безопасный демонстрационный результат."""
    stable_hash = hashlib.sha256(
        query.strip().lower().encode("utf-8")
    ).hexdigest()[:8].upper()

    return {
        "name": f"Демонстрационный результат для «{query}»",
        "article": f"DEMO-{stable_hash}",
        "brand": "DEMO BRAND",
        "price": None,
        "availability": "Не проверено",
        "analogs": [],
        "fitment": "Совместимость не подтверждена",
        "status": "Требуется проверка",
        "searched_for": query,
        "query_type": query_type,
        "make": make,
        "model": model,
        "year": year
    }


def demo_search(query_type, query, make=None, model=None, year=None):
    """Демонстрационный поиск одной детали."""
    clean_query = query.strip()

    if not clean_query:
        return []

    return [
        _demo_item(
            clean_query,
            query_type,
            make,
            model,
            year
        )
    ]


def demo_bulk_search(items, query_type, make=None, model=None, year=None):
    """Демонстрационный подбор списка до 50 позиций."""
    output = []

    for query in items[:50]:
        clean_query = query.strip()

        if not clean_query:
            continue

        item = _demo_item(
            clean_query,
            query_type,
            make,
            model,
            year
        )

        item["status"] = "Демо — нужна проверка"
        output.append(item)

    return output

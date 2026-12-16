def _demo_item(query, query_type, make=None, model=None, year=None):
    return {
        "name": f"Демонстрационный результат для «{query}»",
        "article": "DEMO-" + str(abs(hash(query)) % 100000).zfill(5),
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
    return [_demo_item(query.strip(), query_type, make, model, year)]

def demo_bulk_search(items, query_type, make=None, model=None, year=None):
    output = []
    for query in items:
        q = query.strip()
        if not q:
            continue
        item = _demo_item(q, query_type, make, model, year)
        item["status"] = "Демо — нужна проверка"
        output.append(item)
    return output

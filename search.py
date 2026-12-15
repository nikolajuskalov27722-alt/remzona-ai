def demo_search(query_type: str, query: str, make: str | None = None):
    """Clearly-labelled local examples; never represent these as supplier inventory."""
    q = query.strip()
    samples = [
        {
            "name": "Масляный фильтр (пример)",
            "article": "DEMO-OF-001",
            "brand": "DEMO BRAND",
            "price": None,
            "availability": "Не проверено",
            "analogs": ["DEMO-OF-002"],
            "fitment": "Совместимость не подтверждена"
        },
        {
            "name": "Воздушный фильтр (пример)",
            "article": "DEMO-AF-001",
            "brand": "DEMO BRAND",
            "price": None,
            "availability": "Не проверено",
            "analogs": [],
            "fitment": "Совместимость не подтверждена"
        }
    ]
    # Keep the demo result useful for UI testing without inventing live fitment/prices.
    return [{**item, "searched_for": q, "query_type": query_type, "make": make} for item in samples]

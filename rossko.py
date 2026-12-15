import os

class RosskoNotConfigured(RuntimeError):
    pass

class RosskoClient:
    """
    Safe integration boundary.

    Do not guess ROSSKO endpoint paths, authentication, delivery IDs, or request fields.
    Implement the actual request only after the user's API documentation / issued
    credentials and required delivery identifier are confirmed.
    """
    def __init__(self, api_key: str, api_secret: str | None = None, delivery_id: str | None = None):
        self.api_key = api_key
        self.api_secret = api_secret
        self.delivery_id = delivery_id

    @classmethod
    def from_env(cls):
        api_key = os.getenv("ROSSKO_API_KEY")
        if not api_key:
            raise RosskoNotConfigured("ROSSKO_API_KEY не задан. Пока доступен только демонстрационный режим.")
        return cls(
            api_key=api_key,
            api_secret=os.getenv("ROSSKO_API_SECRET"),
            delivery_id=os.getenv("ROSSKO_DELIVERY_ID")
        )

    def search(self, **kwargs):
        raise NotImplementedError(
            "Реальный вызов ROSSKO не включён: сначала необходимо подтвердить актуальный API-контракт."
        )

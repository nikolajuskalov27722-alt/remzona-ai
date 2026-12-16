import os

class RosskoNotConfigured(RuntimeError):
    pass

class RosskoClient:
    """Адаптер ROSSKO. Реальный запрос добавляется только по официальной документации."""
    def __init__(self, api_key, api_secret=None, delivery_id=None):
        self.api_key = api_key
        self.api_secret = api_secret
        self.delivery_id = delivery_id

    @classmethod
    def from_env(cls):
        api_key = os.getenv("ROSSKO_API_KEY")
        if not api_key:
            raise RosskoNotConfigured("ROSSKO_API_KEY не задан. Доступен демонстрационный режим.")
        return cls(api_key, os.getenv("ROSSKO_API_SECRET"), os.getenv("ROSSKO_DELIVERY_ID"))

    def search(self, **kwargs):
        raise NotImplementedError("Живой запрос отключён до подтверждения API-контракта ROSSKO.")

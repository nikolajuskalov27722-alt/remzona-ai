import json
import os
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


BASE_URL = "https://solocatalog.com/api/v1"
LOOKUP_URL = f"{BASE_URL}/lookup"


class SoloCatalogNotConfigured(RuntimeError):
    pass


class SoloCatalogAPIError(RuntimeError):
    def __init__(self, message, status_code=None, quota=None):
        super().__init__(message)
        self.status_code = status_code
        self.quota = quota or {}


def _quota_headers(headers):
    names = (
        "X-Search-Plan",
        "X-Search-Limit",
        "X-Search-Remaining",
        "X-Search-Reset",
        "X-Search-Charged",
        "Retry-After",
    )
    return {
        name: headers.get(name)
        for name in names
        if headers.get(name) is not None
    }


class SoloCatalogClient:
    def __init__(self, api_key, timeout=25):
        self.api_key = api_key
        self.timeout = timeout

    @classmethod
    def from_env(cls):
        api_key = os.getenv("SOLOCATALOG_API_KEY")
        if not api_key or not api_key.strip():
            raise SoloCatalogNotConfigured(
                "Не задан SOLOCATALOG_API_KEY."
            )
        return cls(api_key.strip())

    def search_parts(self, vehicle_ref, query, lang="ru"):
        vehicle_ref = str(vehicle_ref or "").strip().upper()
        query = str(query or "").strip()
        lang = str(lang or "ru").strip().lower()

        if not re.fullmatch(r"[A-Z0-9-]{5,40}", vehicle_ref):
            raise ValueError(
                "VIN/FRAME должен содержать от 5 до 40 латинских букв, цифр или дефисов."
            )

        if not 2 <= len(query) <= 80:
            raise ValueError(
                "Название детали должно содержать от 2 до 80 символов."
            )

        if lang not in {"en", "az", "ru", "fr", "es", "de", "tr", "ar"}:
            lang = "ru"

        body = json.dumps(
            {
                "vin": vehicle_ref,
                "q": query,
                "lang": lang,
            },
            ensure_ascii=False,
        ).encode("utf-8")

        request = Request(
            LOOKUP_URL,
            data=body,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Accept": "application/json",
                "Content-Type": "application/json",
                "User-Agent": "RemzonaAI/0.8.6",
            },
            method="POST",
        )

        try:
            with urlopen(request, timeout=self.timeout) as response:
                raw = response.read().decode("utf-8")
                payload = json.loads(raw)
                quota = _quota_headers(response.headers)
                status_code = response.status

        except HTTPError as error:
            raw = error.read().decode("utf-8", errors="replace")
            quota = _quota_headers(error.headers)
            try:
                details = json.loads(raw)
            except json.JSONDecodeError:
                details = raw[:500]

            message = (
                details.get("detail")
                or details.get("message")
                or details.get("error")
                if isinstance(details, dict)
                else str(details)
            )
            raise SoloCatalogAPIError(
                str(message or f"HTTP {error.code}"),
                status_code=error.code,
                quota=quota,
            ) from error

        except URLError as error:
            raise SoloCatalogAPIError(
                f"Ошибка соединения с SoloCatalog: {error.reason}"
            ) from error

        except TimeoutError as error:
            raise SoloCatalogAPIError(
                "Превышено время ожидания ответа SoloCatalog."
            ) from error

        except json.JSONDecodeError as error:
            raise SoloCatalogAPIError(
                "SoloCatalog вернул некорректный JSON."
            ) from error

        if not isinstance(payload, (dict, list)):
            raise SoloCatalogAPIError(
                "SoloCatalog вернул неожиданный формат данных.",
                status_code=status_code,
                quota=quota,
            )

        return {
            "status": "ok",
            "source": "SoloCatalog",
            "vehicle_ref": vehicle_ref,
            "query": query,
            "http_status": status_code,
            "quota": quota,
            "data": payload,
        }

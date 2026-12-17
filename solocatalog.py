import json
import os
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen


BASE_URL = "https://solocatalog.com/api/v1"


class SoloCatalogError(RuntimeError):
    """Ошибка ответа или соединения с SoloCatalog."""


class SoloCatalogNotConfigured(SoloCatalogError):
    """Не задан API-ключ SoloCatalog."""


def _api_key():
    value = os.getenv("SOLOCATALOG_API_KEY")
    if not value or not value.strip():
        raise SoloCatalogNotConfigured(
            "SoloCatalog не настроен: отсутствует SOLOCATALOG_API_KEY."
        )
    return value.strip()


def _request_json(path, method="GET", payload=None, query=None):
    key = _api_key()
    url = BASE_URL + path

    if query:
        url += "?" + urlencode(query)

    body = None
    headers = {
        "Authorization": f"Bearer {key}",
        "Accept": "application/json",
        "X-Catalog-Lang": "ru",
        "User-Agent": "RemzonaAI/0.8.4",
    }

    if payload is not None:
        body = json.dumps(
            payload,
            ensure_ascii=False,
        ).encode("utf-8")
        headers["Content-Type"] = "application/json"

    request = Request(
        url,
        data=body,
        headers=headers,
        method=method,
    )

    try:
        with urlopen(request, timeout=30) as response:
            raw = response.read().decode(
                "utf-8",
                errors="replace",
            )
            try:
                data = json.loads(raw)
            except json.JSONDecodeError as error:
                raise SoloCatalogError(
                    "SoloCatalog вернул некорректный JSON."
                ) from error

            if not isinstance(data, dict):
                raise SoloCatalogError(
                    "SoloCatalog вернул неожиданный формат данных."
                )

            return {
                "data": data,
                "quota": {
                    "search_remaining": response.headers.get(
                        "X-Search-Remaining"
                    ),
                    "search_charged": response.headers.get(
                        "X-Search-Charged"
                    ),
                },
            }

    except HTTPError as error:
        raise SoloCatalogError(
            f"SoloCatalog отклонил запрос (HTTP {error.code})."
        ) from error
    except URLError as error:
        raise SoloCatalogError(
            "Не удалось подключиться к SoloCatalog."
        ) from error
    except TimeoutError as error:
        raise SoloCatalogError(
            "Истекло время ожидания ответа SoloCatalog."
        ) from error


def decode_vin(vin):
    vin = str(vin or "").strip().upper()

    if len(vin) != 17:
        raise ValueError(
            "Для каталога SoloCatalog требуется 17-значный VIN. "
            "Номер FRAME этим методом не поддерживается."
        )

    result = _request_json(
        "/vin/decode",
        method="POST",
        payload={
            "vin": vin,
            "lang": "ru",
        },
    )

    data = result["data"]
    region = data.get("catalogueRegion")
    group_code = data.get("catalogueGroupCode")

    if not region or not group_code:
        raise SoloCatalogError(
            "SoloCatalog не вернул регион или группу каталога для этого VIN."
        )

    return {
        "vin": data.get("vin") or vin,
        "manufacturer": data.get("manufacturer"),
        "model": data.get("model"),
        "catalogueRegion": str(region),
        "catalogueGroupCode": str(group_code),
        "productionDate": data.get("productionDate"),
        "engine": data.get("engine"),
        "quota": result["quota"],
    }


def list_figures(vin, region, group_code):
    vin = str(vin or "").strip().upper()
    region = str(region or "").strip()
    group_code = str(group_code or "").strip()

    if len(vin) != 17:
        raise ValueError("Для каталога требуется 17-значный VIN.")
    if not region.isalnum() or not group_code.isalnum():
        raise ValueError("Некорректные параметры каталога.")

    path = (
        "/catalogue/epc/"
        f"{quote(region, safe='')}/"
        f"{quote(group_code, safe='')}/figures"
    )
    result = _request_json(
        path,
        query={"vin": vin},
    )

    figures = result["data"].get("data")
    if isinstance(figures, dict):
        figures = figures.get("figures") or figures.get("items")
    if not isinstance(figures, list):
        raise SoloCatalogError(
            "SoloCatalog вернул список схем в неизвестном формате."
        )

    return {
        "figures": figures,
        "quota": result["quota"],
    }


def get_figure_details(vin, region, group_code, figure_number):
    vin = str(vin or "").strip().upper()
    region = str(region or "").strip()
    group_code = str(group_code or "").strip()
    figure_number = str(figure_number or "").strip()

    if len(vin) != 17:
        raise ValueError("Для каталога требуется 17-значный VIN.")
    if not region.isalnum() or not group_code.isalnum():
        raise ValueError("Некорректные параметры каталога.")
    if not figure_number.isalnum():
        raise ValueError("Некорректный номер схемы.")

    path = (
        "/catalogue/epc/"
        f"{quote(region, safe='')}/"
        f"{quote(group_code, safe='')}/figures/"
        f"{quote(figure_number, safe='')}"
    )
    result = _request_json(
        path,
        query={"vin": vin},
    )

    figure = result["data"].get("data")
    if not isinstance(figure, dict):
        raise SoloCatalogError(
            "SoloCatalog вернул детали схемы в неизвестном формате."
        )

    parts = figure.get("parts")
    if not isinstance(parts, list):
        figure["parts"] = []

    actual_number = figure.get("figureNumber")
    return {
        "figure": figure,
        "requested_figure_number": figure_number,
        "figure_number_matches": (
            actual_number is None
            or str(actual_number) == figure_number
        ),
        "quota": result["quota"],
    }

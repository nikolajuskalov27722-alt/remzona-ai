
import json
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError


API_URL = "https://vinroku.jp/api/v1/lookup"


def lookup_vehicle(value):
    value = value.strip().upper()

    if len(value) < 5:
        raise ValueError("Слишком короткий VIN или номер FRAME.")

    params = urlencode({"q": value})
    request = Request(
        f"{API_URL}?{params}",
        headers={"Accept": "application/json"},
        method="GET",
    )

    try:
        with urlopen(request, timeout=15) as response:
            data = json.loads(response.read().decode("utf-8"))

    except HTTPError as error:
        raise RuntimeError(
            f"Vinroku вернул ошибку HTTP {error.code}."
        ) from error

    except URLError as error:
        raise RuntimeError(
            "Не удалось связаться с Vinroku."
        ) from error

    except TimeoutError as error:
        raise RuntimeError(
            "Превышено время ожидания Vinroku."
        ) from error

    if not isinstance(data, dict) or not data.get("ok"):
        raise RuntimeError("Vinroku не смог определить автомобиль.")

    return data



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
        headers={
            "Accept": "application/json",
            "User-Agent": "RemzonaAI/0.2 (vehicle lookup)",
        },
        method="GET",
    )

    try:
        with urlopen(request, timeout=20) as response:
            data = json.loads(
                response.read().decode("utf-8")
            )

    except HTTPError as error:
        body = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(
            f"Vinroku HTTP {error.code}: {body[:500]}"
        ) from error

    except URLError as error:
        raise RuntimeError(
            f"Ошибка соединения с Vinroku: {error.reason}"
        ) from error

    except TimeoutError as error:
        raise RuntimeError(
            "Превышено время ожидания Vinroku."
        ) from error

    except json.JSONDecodeError as error:
        raise RuntimeError(
            "Vinroku вернул ответ не в формате JSON."
        ) from error

    if not isinstance(data, dict) or not data.get("ok"):
        raise RuntimeError(
            "Vinroku не смог определить автомобиль."
        )

    return data

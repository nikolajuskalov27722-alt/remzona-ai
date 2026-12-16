
import json
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError


VINROKU_API_URL = "https://vinroku.jp/api/v1/lookup"
NHTSA_API_URL = (
    "https://vpic.nhtsa.dot.gov/api/vehicles/"
    "DecodeVinValuesExtended/{vin}?format=json"
)


def _get_json(url, timeout=25):
    request = Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "RemzonaAI/0.8",
        },
        method="GET",
    )

    try:
        with urlopen(request, timeout=timeout) as response:
            return json.loads(
                response.read().decode("utf-8")
            )
    except HTTPError as error:
        body = error.read().decode(
            "utf-8", errors="replace"
        )
        raise RuntimeError(
            f"HTTP {error.code}: {body[:500]}"
        ) from error
    except URLError as error:
        raise RuntimeError(
            f"Ошибка соединения: {error.reason}"
        ) from error
    except TimeoutError as error:
        raise RuntimeError(
            "Превышено время ожидания ответа."
        ) from error
    except json.JSONDecodeError as error:
        raise RuntimeError(
            "Источник вернул некорректный JSON."
        ) from error


def _clean(value):
    if value is None:
        return None

    value = str(value).strip()

    if not value:
        return None

    return value


def _first_value(*values):
    for value in values:
        cleaned = _clean(value)
        if cleaned is not None:
            return cleaned
    return None


def lookup_vehicle(value):
    """
    Совместимость со старым кодом:
    возвращает исходный ответ Vinroku.
    """
    value = value.strip().upper()

    if len(value) < 5:
        raise ValueError(
            "Слишком короткий VIN или номер FRAME."
        )

    params = urlencode({"q": value})
    data = _get_json(
        f"{VINROKU_API_URL}?{params}"
    )

    if not isinstance(data, dict) or not data.get("ok"):
        raise RuntimeError(
            "Vinroku не смог определить автомобиль."
        )

    return data


def lookup_nhtsa(vin):
    """
    Расширенное декодирование 17-значного VIN.
    Для FRAME этот источник не вызывается.
    """
    vin = vin.strip().upper()

    if len(vin) != 17:
        return None

    data = _get_json(
        NHTSA_API_URL.format(vin=vin)
    )

    if not isinstance(data, dict):
        return None

    results = data.get("Results") or []

    if not results:
        return None

    result = results[0]

    if not isinstance(result, dict):
        return None

    return result


# Единая карта полей двух источников.
FIELD_MAP = {
    "vin": ("vin", "VIN"),
    "make": ("make", "Make"),
    "model": ("model", "Model"),
    "model_year": ("modelYear", "ModelYear"),
    "trim": ("trim", "Trim"),
    "manufacturer": ("manufacturer", "Manufacturer"),
    "vehicle_type": ("vehicleType", "VehicleType"),
    "body_style": ("bodyStyle", "BodyClass"),
    "drive_type": ("driveType", "DriveType"),
    "fuel_type": ("fuelType", "FuelTypePrimary"),
    "transmission_type": ("transmission", "TransmissionStyle"),
    "doors": ("doors", "Doors"),
    "cylinders": ("cylinders", "EngineCylinders"),
    "displacement_l": ("displacement", "DisplacementL"),
    "engine_code": (None, "EngineModel"),
    "engine_power_hp": (None, "EngineHP"),
    "transmission_gears": (None, "TransmissionSpeeds"),
    "plant_country": ("plantCountry", "PlantCountry"),
    "plant_city": ("plantCity", "PlantCity"),
    "market_region": ("region", None),
    "plant_state": (None, "PlantState"),
    "engine_configuration": (None, "EngineConfiguration"),
    "wheelbase": (None, "WheelBaseShort"),
    "seats": (None, "Seats"),
    "seat_rows": (None, "SeatRows"),
    "curb_weight_lb": (None, "CurbWeightLB"),
    "abs": (None, "ABS"),
    "brake_system_type": (None, "BrakeSystemType"),
    "steering_location": (None, "SteeringLocation"),
    "series": (None, "Series"),
    "series2": (None, "Series2"),
    "engine_manufacturer": (None, "EngineManufacturer"),
    "turbo": (None, "Turbo"),
    "fuel_injection_type": (None, "FuelInjectionType"),
}


def _normalize_compare(value):
    if value is None:
        return None

    return " ".join(
        str(value).strip().casefold().split()
    )


def _make_field(name, vinroku_value, nhtsa_value):
    """
    Сохраняет значения каждого источника.
    Не скрывает конфликты выбором одного источника.
    """
    values = []

    if vinroku_value is not None:
        values.append({
            "value": vinroku_value,
            "source": "vinroku",
        })

    if nhtsa_value is not None:
        values.append({
            "value": nhtsa_value,
            "source": "nhtsa_vpic",
        })

    if not values:
        return {
            "value": None,
            "values": [],
            "status": "not_found",
            "confidence": "unknown",
        }

    conflict = False

    if len(values) > 1:
        conflict = (
            _normalize_compare(values[0]["value"])
            != _normalize_compare(values[1]["value"])
        )

    # Если есть конфликт, основное значение не выбираем.
    if conflict:
        selected_value = None
        status = "conflict"
    else:
        selected_value = values[0]["value"]
        status = "found"

    # Несколько вариантов комплектации одного источника
    # также считаются неоднозначностью.
    if name == "trim" and selected_value:
        if "," in selected_value or "/" in selected_value:
            status = "ambiguous"

    return {
        "value": selected_value,
        "values": values,
        "status": status,
        "confidence": (
            "source_conflict" if conflict
            else "source_returned"
        ),
    }


def build_vehicle_profile(
    vinroku_data,
    nhtsa_data=None,
    identifier_type=None,
    identifier_value=None,
):
    match = (
        vinroku_data.get("match")
        or vinroku_data.get("exactMatch")
        or {}
    )

    if identifier_type is None:
        identifier_type = (
            vinroku_data.get("type") or "unknown"
        )

    identifier_type = str(identifier_type).lower()

    if identifier_value is None:
        identifier_value = (
            match.get("vin")
            or vinroku_data.get("query", {}).get("normalized")
            or vinroku_data.get("query", {}).get("vin")
        )

    fields = {}

    for field_name, mapping in FIELD_MAP.items():
        vinroku_key, nhtsa_key = mapping

        vinroku_value = (
            _clean(match.get(vinroku_key))
            if vinroku_key else None
        )

        nhtsa_value = (
            _clean(nhtsa_data.get(nhtsa_key))
            if nhtsa_data and nhtsa_key else None
        )

        fields[field_name] = _make_field(
            field_name,
            vinroku_value,
            nhtsa_value,
        )

    return {
        "schema_version": 2,
        "identifier": {
            "type": identifier_type,
            "value": _clean(identifier_value),
        },
        "fields": fields,
        "source_metadata": {
            "vinroku_sources": (
                vinroku_data.get("identificationSources")
                or match.get("identificationSources")
                or []
            ),
            "vinroku_decode_status": (
                match.get("decodeStatus")
            ),
            "vinroku_validation_scope": (
                match.get("validationScope")
            ),
            "vinroku_warnings": (
                match.get("warnings") or []
            ),
            "nhtsa_error_code": (
                nhtsa_data.get("ErrorCode")
                if nhtsa_data else None
            ),
            "nhtsa_error_text": (
                nhtsa_data.get("ErrorText")
                if nhtsa_data else None
            ),
        },
        "sources": {
            "vinroku": vinroku_data,
            "nhtsa_vpic": nhtsa_data,
        },
    }


def decode_vehicle(value, identifier_type=None):
    """
    Полное декодирование VIN или FRAME.

    lookup_vehicle() остаётся доступной отдельно
    для старых вызовов.
    """
    value = value.strip().upper()

    if len(value) < 5:
        raise ValueError(
            "Слишком короткий VIN или номер FRAME."
        )

    vinroku_data = lookup_vehicle(value)

    detected_type = (
        identifier_type
        or vinroku_data.get("type")
        or ("vin" if len(value) == 17 else "frame")
    )

    detected_type = str(detected_type).lower()

    nhtsa_data = None
    nhtsa_error = None

    if detected_type == "vin" and len(value) == 17:
        try:
            nhtsa_data = lookup_nhtsa(value)
        except Exception as error:
            # Ошибка NHTSA не отменяет успешный Vinroku.
            nhtsa_error = str(error)

    profile = build_vehicle_profile(
        vinroku_data=vinroku_data,
        nhtsa_data=nhtsa_data,
        identifier_type=detected_type,
        identifier_value=value,
    )

    return {
        "status": "ok",
        "vinroku": vinroku_data,
        "nhtsa": nhtsa_data,
        "nhtsa_error": nhtsa_error,
        "vehicle_profile": profile,
    }

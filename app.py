
from pathlib import Path
from decimal import Decimal, InvalidOperation
from typing import Literal
import json
import re

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from database import (
    init_db,
    save_search,
    save_bulk_search,
    recent_searches,
    save_search_result,
    get_search_result,
    save_selected_part,
    save_feedback,
    get_part_knowledge,
    learning_stats,
    recent_learning_examples,
)

from search import demo_search, demo_bulk_search

from rossko import (
    RosskoClient,
    RosskoNotConfigured,
    RosskoAPIError,
)

from vinroku import decode_vehicle


BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"

APP_VERSION = "0.8.0"

app = FastAPI(
    title="Ремзона — ИИ-подборщик запчастей",
    version=APP_VERSION,
)

app.mount(
    "/static",
    StaticFiles(directory=str(STATIC_DIR)),
    name="static",
)


@app.on_event("startup")
def startup():
    init_db()


SORT_OPTIONS = Literal[
    "relevance",
    "price_asc",
    "price_desc",
    "availability",
    "delivery",
]


class SearchRequest(BaseModel):
    query_type: Literal["vin", "frame", "oem", "name"]
    query: str = Field(min_length=2, max_length=120)
    make: str | None = None
    model: str | None = None
    year: str | None = None
    vehicle_ref: str | None = None
    brands: list[str] = Field(default_factory=list, max_length=50)
    sort_by: SORT_OPTIONS = "relevance"


class BulkRequest(BaseModel):
    query_type: Literal["oem", "name"]
    items: list[str] = Field(min_length=1, max_length=50)
    make: str | None = None
    model: str | None = None
    year: str | None = None
    vehicle_ref: str | None = None
    brands: list[str] = Field(default_factory=list, max_length=50)
    sort_by: SORT_OPTIONS = "relevance"


class VehicleRequest(BaseModel):
    kind: Literal["vin", "frame"]
    value: str = Field(min_length=5, max_length=120)


class SelectionRequest(BaseModel):
    article: str = Field(min_length=1, max_length=120)
    brand: str | None = Field(default=None, max_length=120)


class FeedbackRequest(BaseModel):
    feedback: Literal[
        "fits",
        "does_not_fit",
        "not_checked",
    ]
    article: str | None = Field(default=None, max_length=120)
    brand: str | None = Field(default=None, max_length=120)
    note: str | None = Field(default=None, max_length=500)


def get_rossko_client():
    try:
        return RosskoClient.from_env()
    except RosskoNotConfigured:
        return None


def parse_sort_number(value):
    if value is None or isinstance(value, bool):
        return None

    try:
        normalized = str(value).strip().replace(",", ".")

        if not normalized:
            return None

        number = Decimal(normalized)

        if not number.is_finite():
            return None

        return number

    except (InvalidOperation, ValueError, TypeError):
        return None


def get_delivery_sort_value(item):
    values = []

    for stock in item.get("stocks") or []:
        if not isinstance(stock, dict):
            continue

        value = parse_sort_number(
            stock.get("delivery_days")
        )

        if value is not None and value >= 0:
            values.append(value)

    return min(values) if values else None


def normalize_text(value):
    if value is None:
        return ""

    return str(value).casefold().replace("ё", "е")


def detect_side(text):
    text = normalize_text(text)

    front = bool(re.search(
        r"передн|перед\b|спереди|front",
        text,
    ))

    rear = bool(re.search(
        r"задн|сзади|зад\b|rear",
        text,
    ))

    if front and rear:
        return "mixed"

    if front:
        return "front"

    if rear:
        return "rear"

    return "unknown"


def detect_brake_type(text):
    text = normalize_text(text)

    disc = bool(re.search(
        r"диск|дисков|disc",
        text,
    ))

    drum = bool(re.search(
        r"барабан|drum",
        text,
    ))

    if disc and drum:
        return "mixed"

    if disc:
        return "disc"

    if drum:
        return "drum"

    return "unknown"


def get_result_text(item):
    values = [
        item.get("name"),
        item.get("article"),
        item.get("brand"),
    ]

    for stock in item.get("stocks") or []:
        if not isinstance(stock, dict):
            continue

        values.extend([
            stock.get("description"),
            stock.get("extra"),
        ])

    return " ".join(
        str(value)
        for value in values
        if value is not None
    )


def apply_part_intent(results, query):
    requested_side = detect_side(query)
    requested_brake_type = detect_brake_type(query)

    output = []

    for original in results:
        item = dict(original)

        # Основную позицию проверяем отдельно.
        # Описания аналогов не должны влиять на неё.
        result_text = get_result_text(item)

        found_side = detect_side(result_text)
        found_brake_type = detect_brake_type(result_text)

        if requested_side == "rear" and found_side == "front":
            continue

        if requested_side == "front" and found_side == "rear":
            continue

        if (
            requested_brake_type == "disc"
            and found_brake_type == "drum"
        ):
            continue

        if (
            requested_brake_type == "drum"
            and found_brake_type == "disc"
        ):
            continue

        if requested_side == "unknown":
            side_match = "not_requested"
        elif found_side == requested_side:
            side_match = "matched"
        elif found_side == "unknown":
            side_match = "unknown"
        else:
            side_match = "ambiguous"

        if requested_brake_type == "unknown":
            type_match = "not_requested"
        elif found_brake_type == requested_brake_type:
            type_match = "matched"
        elif found_brake_type == "unknown":
            type_match = "unknown"
        else:
            type_match = "ambiguous"

        item["side_match"] = side_match
        item["brake_type_match"] = type_match

        if (
            side_match == "matched"
            and type_match in ("matched", "not_requested")
        ):
            item["search_relevance"] = "high"

        elif (
            side_match in ("matched", "not_requested")
            and type_match in ("matched", "not_requested")
        ):
            item["search_relevance"] = "normal"

        else:
            item["search_relevance"] = "requires_check"

        item["fitment_verified"] = False

        output.append(item)

    return output


def apply_preferences(results, brands=None, sort_by="relevance"):
    output = list(results)

    selected_brands = {
        str(brand).strip().casefold()
        for brand in (brands or [])
        if str(brand).strip()
    }

    if selected_brands:
        output = [
            item
            for item in output
            if str(item.get("brand") or "").strip().casefold()
            in selected_brands
        ]

    if sort_by == "price_asc":
        output.sort(
            key=lambda item: (
                parse_sort_number(item.get("price")) is None,
                parse_sort_number(item.get("price"))
                if parse_sort_number(item.get("price")) is not None
                else Decimal("Infinity"),
            )
        )

    elif sort_by == "price_desc":
        output.sort(
            key=lambda item: (
                parse_sort_number(item.get("price")) is None,
                -parse_sort_number(item.get("price"))
                if parse_sort_number(item.get("price")) is not None
                else Decimal("Infinity"),
            )
        )

    elif sort_by == "availability":
        output.sort(
            key=lambda item: (
                item.get("stock_count") is None,
                -(item.get("stock_count") or 0),
            )
        )

    elif sort_by == "delivery":
        output.sort(
            key=lambda item: (
                get_delivery_sort_value(item) is None,
                get_delivery_sort_value(item)
                if get_delivery_sort_value(item) is not None
                else Decimal("Infinity"),
            )
        )

    elif sort_by == "relevance":
        priority = {
            "high": 0,
            "normal": 1,
            "requires_check": 2,
        }

        output.sort(
            key=lambda item: priority.get(
                item.get("search_relevance"),
                1,
            )
        )

    return output


def attach_vehicle_context(
    results,
    make=None,
    model=None,
    year=None,
):
    for item in results:
        item["vehicle_context"] = {
            "make": make,
            "model": model,
            "year": year,
        }

        item["fitment_verified"] = False
        item["fitment"] = (
            "Совместимость с автомобилем требует проверки"
        )

    return results


def apply_learning_to_part(
    part,
    vehicle_ref=None,
    make=None,
    model=None,
    year=None,
):
    """
    Получает исторические отзывы по артикулу.

    Исторические отзывы не являются автоматическим
    подтверждением совместимости с текущим автомобилем.
    """
    if not isinstance(part, dict):
        return part

    article = part.get("article")

    if not article or not str(article).strip():
        part["learning_evidence"] = {
            "fits": 0,
            "does_not_fit": 0,
        }
        part["learning_status"] = "no_article"
        part["learning_message"] = (
            "У детали нет артикула для поиска в базе обучения."
        )
        return part

    try:
        knowledge = get_part_knowledge(
            str(article),
            vehicle_ref=vehicle_ref,
            make=make,
            model=model,
            year=year,
        )

        if not isinstance(knowledge, list):
            knowledge = []

        fits = 0
        does_not_fit = 0

        for record in knowledge:
            if not isinstance(record, dict):
                continue

            fits += int(record.get("fits_count") or 0)
            does_not_fit += int(
                record.get("does_not_fit_count") or 0
            )

        fits = max(fits, 0)
        does_not_fit = max(does_not_fit, 0)

        part["learning_evidence"] = {
            "fits": fits,
            "does_not_fit": does_not_fit,
        }

        if fits > 0 and does_not_fit > 0:
            part["learning_status"] = "conflicting"
            part["learning_message"] = (
                "В базе есть противоречивые отзывы. "
                "Нужна дополнительная проверка."
            )

        elif fits > 0:
            part["learning_status"] = "previously_fits"
            part["learning_message"] = (
                "Есть предыдущие подтверждения, "
                "что эта деталь подходила. "
                "Это не гарантирует совместимость "
                "с текущим автомобилем."
            )

        elif does_not_fit > 0:
            part["learning_status"] = (
                "previously_does_not_fit"
            )
            part["learning_message"] = (
                "Есть предыдущие сообщения, "
                "что деталь не подошла. "
                "Перед выбором требуется проверка."
            )

        else:
            part["learning_status"] = "no_data"
            part["learning_message"] = (
                "Подтверждённых сведений о совместимости "
                "в базе обучения пока нет."
            )

    except Exception:
        part["learning_evidence"] = {
            "fits": 0,
            "does_not_fit": 0,
        }
        part["learning_status"] = "unavailable"
        part["learning_message"] = (
            "Не удалось получить сведения из базы обучения. "
            "Проверьте совместимость отдельно."
        )

    return part


def apply_learning_knowledge(
    results,
    vehicle_ref=None,
    make=None,
    model=None,
    year=None,
):
    """
    Обогащает обучающими сведениями основную позицию
    и каждый аналог.
    """
    output = []

    for original in results:
        if not isinstance(original, dict):
            continue

        item = dict(original)

        apply_learning_to_part(
            item,
            vehicle_ref=vehicle_ref,
            make=make,
            model=model,
            year=year,
        )

        analogs = item.get("analogs") or []

        if isinstance(analogs, list):
            enriched_analogs = []

            for original_analog in analogs:
                if not isinstance(original_analog, dict):
                    continue

                analog = dict(original_analog)

                apply_learning_to_part(
                    analog,
                    vehicle_ref=vehicle_ref,
                    make=make,
                    model=model,
                    year=year,
                )

                enriched_analogs.append(analog)

            item["analogs"] = enriched_analogs

        output.append(item)

    return output


def search_single_item(
    query,
    query_type,
    make=None,
    model=None,
    year=None,
):
    client = get_rossko_client()

    if client is None:
        results = demo_search(
            query_type,
            query,
            make,
            model,
            year,
        )

        return results, "demo"

    try:
        results = client.search(query)

        results = apply_part_intent(
            results,
            query,
        )

        results = attach_vehicle_context(
            results,
            make,
            model,
            year,
        )

        return results, "rossko"

    except ValueError as error:
        raise HTTPException(
            status_code=422,
            detail=str(error),
        )

    except RosskoAPIError as error:
        raise HTTPException(
            status_code=502,
            detail=f"Ошибка ROSSKO: {error}",
        )

    except Exception:
        raise HTTPException(
            status_code=502,
            detail="Не удалось выполнить запрос к ROSSKO.",
        )


def persist_search_results(
    results,
    query,
    query_type,
    search_id,
    vehicle_ref=None,
    make=None,
    model=None,
    year=None,
    supplier="ROSSKO",
):
    saved_results = []

    for original in results:
        if not isinstance(original, dict):
            continue

        item = dict(original)

        result_id = save_search_result(
            query=query,
            query_type=query_type,
            result=item,
            search_id=search_id,
            vehicle_ref=vehicle_ref,
            make=make,
            model=model,
            year=year,
            supplier=supplier,
        )

        item["result_id"] = result_id
        saved_results.append(item)

    return saved_results


def profile_field(profile, name):
    """
    Читает поле расширенного профиля.

    Поле может быть обычным значением или объектом:
    {
        "value": "...",
        "source": "...",
        "confidence": "...",
        "status": "..."
    }
    """
    if not isinstance(profile, dict):
        return None

    fields = profile.get("fields") or {}

    if not isinstance(fields, dict):
        return None

    item = fields.get(name)

    if isinstance(item, dict):
        return item.get("value")

    return item


def profile_field_details(profile, name):
    if not isinstance(profile, dict):
        return {}

    fields = profile.get("fields") or {}

    if not isinstance(fields, dict):
        return {}

    item = fields.get(name)

    return item if isinstance(item, dict) else {}


def build_vehicle_conflicts(profile):
    conflicts = []

    if not isinstance(profile, dict):
        return conflicts

    fields = profile.get("fields") or {}

    if not isinstance(fields, dict):
        return conflicts

    for field_name, field_data in fields.items():
        if not isinstance(field_data, dict):
            continue

        if field_data.get("status") == "conflict":
            conflicts.append({
                "field": field_name,
                "value": field_data.get("value"),
                "source": field_data.get("source"),
                "sources": (
                    field_data.get("sources")
                    or field_data.get("values")
                    or []
                ),
                "confidence": field_data.get("confidence"),
                "status": "conflict",
            })

    return conflicts


def build_engine_description(profile, nhtsa):
    parts = []

    engine_code = profile_field(profile, "engine_code")
    engine_model = profile_field(profile, "engine_model")
    displacement = profile_field(profile, "displacement_l")
    cylinders = profile_field(profile, "cylinders")
    power = profile_field(profile, "engine_power_hp")

    if engine_code:
        parts.append(str(engine_code))
    elif engine_model:
        parts.append(str(engine_model))

    if displacement:
        parts.append(f"{displacement} л")
    elif nhtsa.get("DisplacementL"):
        parts.append(f"{nhtsa.get('DisplacementL')} л")

    if cylinders:
        parts.append(f"{cylinders} цилиндров")
    elif nhtsa.get("EngineCylinders"):
        parts.append(
            f"{nhtsa.get('EngineCylinders')} цилиндров"
        )

    if power:
        parts.append(f"{power} л.с.")
    elif nhtsa.get("EngineHP"):
        parts.append(f"{nhtsa.get('EngineHP')} л.с.")

    if not parts:
        return []

    return [", ".join(parts)]


def build_vehicle_response(req, decoded):
    vinroku_data = decoded.get("vinroku") or {}
    nhtsa_data = decoded.get("nhtsa") or {}
    nhtsa_error = decoded.get("nhtsa_error")
    profile = decoded.get("vehicle_profile") or {}

    if not isinstance(vinroku_data, dict):
        vinroku_data = {}

    if not isinstance(nhtsa_data, dict):
        nhtsa_data = {}

    if not isinstance(profile, dict):
        profile = {}

    vehicle = (
        vinroku_data.get("match")
        or vinroku_data.get("exactMatch")
        or {}
    )

    if not isinstance(vehicle, dict):
        vehicle = {}

    if not vehicle:
        matches = vinroku_data.get("matches") or []

        if matches and isinstance(matches[0], dict):
            vehicle = matches[0]

    catalog_references = (
        vinroku_data.get("catalogReferences") or []
    )

    catalog = (
        catalog_references[0]
        if catalog_references
        and isinstance(catalog_references[0], dict)
        else {}
    )

    make = (
        profile_field(profile, "make")
        or vehicle.get("make")
        or vehicle.get("manufacturer")
        or catalog.get("make")
        or nhtsa_data.get("Make")
    )

    manufacturer = (
        profile_field(profile, "manufacturer")
        or vehicle.get("manufacturer")
        or catalog.get("manufacturer")
        or nhtsa_data.get("Manufacturer")
        or make
    )

    model = (
        profile_field(profile, "model")
        or vehicle.get("model")
        or vehicle.get("modelName")
        or catalog.get("model")
        or catalog.get("modelName")
        or nhtsa_data.get("Model")
    )

    year = (
        profile_field(profile, "model_year")
        or vehicle.get("modelYear")
        or vehicle.get("productionYear")
        or vehicle.get("year")
        or nhtsa_data.get("ModelYear")
    )

    model_code = (
        profile_field(profile, "model_code")
        or vehicle.get("modelCode")
        or catalog.get("modelCode")
    )

    country = (
        profile_field(profile, "plant_country")
        or vehicle.get("plantCountry")
        or vehicle.get("country")
        or nhtsa_data.get("PlantCountry")
    )

    body_class = (
        profile_field(profile, "body_style")
        or nhtsa_data.get("BodyClass")
    )

    fuel_type = (
        profile_field(profile, "fuel_type")
        or nhtsa_data.get("FuelTypePrimary")
    )

    transmission = (
        profile_field(profile, "transmission_type")
        or nhtsa_data.get("TransmissionStyle")
    )

    drive_type = profile_field(profile, "drive_type")

    engines = build_engine_description(
        profile,
        nhtsa_data,
    )

    if not engines:
        catalog_engines = (
            catalog.get("engines")
            or vehicle.get("engines")
            or []
        )

        if isinstance(catalog_engines, str):
            catalog_engines = [catalog_engines]

        if isinstance(catalog_engines, list):
            engines = catalog_engines

    drives = (
        catalog.get("drives")
        or ([drive_type] if drive_type else [])
    )

    gearboxes = (
        catalog.get("gearboxes")
        or ([transmission] if transmission else [])
    )

    warnings = (
        vehicle.get("warnings")
        or vinroku_data.get("warnings")
        or []
    )

    if isinstance(warnings, str):
        warnings = [warnings]

    conflicts = build_vehicle_conflicts(profile)

    decode_status = (
        vehicle.get("decodeStatus")
        or vinroku_data.get("decodeStatus")
        or decoded.get("status")
        or "unknown"
    )

    format_valid = (
        vehicle.get("formatValid")
        if "formatValid" in vehicle
        else vehicle.get("valid")
    )

    if not make and not manufacturer and not model:
        return {
            "status": "not_found",
            "message": (
                "Не удалось определить автомобиль. "
                "Проверьте VIN/FRAME или заполните "
                "характеристики вручную."
            ),
            "decode_status": decode_status,
            "format_valid": format_valid,
            "vinroku_status": (
                "ok" if vinroku_data else "error"
            ),
            "nhtsa_status": (
                "ok" if nhtsa_data
                else "unavailable" if nhtsa_error
                else "not_applicable"
            ),
            "nhtsa_error": nhtsa_error,
            "vehicle_profile": profile,
            "source_conflicts": conflicts,
            "warnings": warnings,
            "input_type": req.kind,
            "input": req.value.strip().upper(),
        }

    partial = (
        not model
        or not year
        or not engines
    )

    message = (
        f"Автомобиль: {make or manufacturer or 'не определён'}. "
        f"Модель: {model or 'не определена'}. "
        f"Год: {year or 'не определён'}. "
        f"Двигатель: "
        f"{engines[0] if engines else 'не определён'}."
    )

    if partial:
        message += (
            " Получена частичная расшифровка. "
            "Некоторые характеристики требуют уточнения."
        )
    else:
        message += " Основные характеристики определены."

    if conflicts:
        message += (
            " Обнаружены расхождения между источниками. "
            "Проверьте характеристики перед подбором."
        )

    if nhtsa_error:
        message += (
            " Дополнительная расшифровка NHTSA "
            "не получена."
        )

    return {
        "status": "identified",
        "message": message,

        # Прежние поля для совместимости интерфейса.
        "make": make or manufacturer,
        "manufacturer": manufacturer,
        "model": model,
        "year": year,
        "model_code": model_code,
        "engines": engines,
        "drives": drives,
        "gearboxes": gearboxes,
        "country": country,
        "body_class": body_class,
        "fuel_type": fuel_type,
        "transmission": transmission,

        # Расширенные характеристики.
        "vehicle_profile": profile,
        "trim": profile_field(profile, "trim"),
        "vehicle_type": profile_field(profile, "vehicle_type"),
        "drive_type": drive_type,
        "engine_code": profile_field(profile, "engine_code"),
        "displacement_l": profile_field(
            profile,
            "displacement_l",
        ),
        "engine_power_hp": profile_field(
            profile,
            "engine_power_hp",
        ),
        "transmission_gears": profile_field(
            profile,
            "transmission_gears",
        ),
        "plant_country": profile_field(
            profile,
            "plant_country",
        ),
        "plant_city": profile_field(
            profile,
            "plant_city",
        ),
        "market_region": profile_field(
            profile,
            "market_region",
        ),

        # Подробности источников и достоверности.
        "field_details": (
            profile.get("fields") or {}
        ),
        "source_metadata": (
            profile.get("sources") or {}
        ),
        "source_conflicts": conflicts,

        # Сырые данные NHTSA сохраняются для проверки.
        "nhtsa": nhtsa_data,
        "nhtsa_error": nhtsa_error,

        "accuracy": vinroku_data.get("accuracy"),
        "decode_status": decode_status,
        "format_valid": format_valid,
        "vinroku_status": (
            "ok" if vinroku_data else "error"
        ),
        "nhtsa_status": (
            "ok" if nhtsa_data
            else "unavailable" if nhtsa_error
            else "not_applicable"
        ),
        "warnings": warnings,
        "input_type": req.kind,
        "input": req.value.strip().upper(),
    }


@app.get("/", response_class=HTMLResponse)
def home():
    index_file = STATIC_DIR / "index.html"

    if not index_file.exists():
        raise HTTPException(
            status_code=500,
            detail="Файл static/index.html не найден.",
        )

    return index_file.read_text(encoding="utf-8")


@app.get("/api/health")
def health():
    configured = get_rossko_client() is not None

    return {
        "status": "ok",
        "version": APP_VERSION,
        "mode": "configured" if configured else "demo",
        "rossko_configured": configured,
        "live_supplier_search": "not_verified",
        "vin_decoder": "vinroku+nhtsa",
        "vehicle_profile": "extended",
        "result_storage": "enabled",
        "part_selection": "enabled",
        "compatibility_feedback": "enabled",
        "learning": "enabled",
    }


@app.post("/api/search")
def search(req: SearchRequest):
    query = req.query.strip()

    if len(query) < 2:
        raise HTTPException(
            status_code=422,
            detail="Введите минимум два символа.",
        )

    if req.query_type in ("oem", "name"):
        results, mode = search_single_item(
            query,
            req.query_type,
            req.make,
            req.model,
            req.year,
        )
    else:
        results = demo_search(
            req.query_type,
            query,
            req.make,
            req.model,
            req.year,
        )
        mode = "demo"

    results = apply_preferences(
        results,
        req.brands,
        req.sort_by,
    )

    results = apply_learning_knowledge(
        results,
        vehicle_ref=req.vehicle_ref,
        make=req.make,
        model=req.model,
        year=req.year,
    )

    search_id = save_search(
        req.query_type,
        query,
        req.make,
        len(results),
    )

    results = persist_search_results(
        results=results,
        query=query,
        query_type=req.query_type,
        search_id=search_id,
        vehicle_ref=req.vehicle_ref,
        make=req.make,
        model=req.model,
        year=req.year,
        supplier=mode.upper(),
    )

    if mode == "rossko":
        notice = (
            "Результаты получены от ROSSKO. "
            "Явно неподходящая сторона и тип детали "
            "исключены, если они указаны в описании. "
            "Сведения из базы обучения являются историческими "
            "подтверждениями и не заменяют проверку совместимости."
        )
    else:
        notice = (
            "Демонстрационные данные. "
            "Цена, наличие и совместимость не подтверждены."
        )

    return {
        "mode": mode,
        "notice": notice,
        "total": len(results),
        "search_id": search_id,
        "sort_by": req.sort_by,
        "selected_brands": req.brands,
        "results": results,
    }


@app.post("/api/bulk-search")
def bulk_search(req: BulkRequest):
    items = [
        item.strip()
        for item in req.items
        if isinstance(item, str) and item.strip()
    ]

    if not items:
        raise HTTPException(
            status_code=422,
            detail="Добавьте хотя бы одну деталь.",
        )

    if len(items) > 50:
        raise HTTPException(
            status_code=422,
            detail="Максимум 50 позиций за один запрос.",
        )

    client = get_rossko_client()
    errors = []
    results = []
    successful_queries = 0

    if client is None:
        results = demo_bulk_search(
            items,
            req.query_type,
            req.make,
            req.model,
            req.year,
        )

        successful_queries = len(items)
        mode = "demo"

    else:
        for item in items:
            try:
                item_results = client.search(item)

                item_results = apply_part_intent(
                    item_results,
                    item,
                )

                item_results = attach_vehicle_context(
                    item_results,
                    req.make,
                    req.model,
                    req.year,
                )

                if item_results:
                    successful_queries += 1

                    for result in item_results:
                        result["searched_for"] = item

                    results.extend(item_results)

                else:
                    results.append({
                        "name": "Подходящие результаты не найдены",
                        "article": None,
                        "brand": None,
                        "price": None,
                        "availability": "Не найдено",
                        "stock_count": 0,
                        "has_stock": False,
                        "analogs": [],
                        "fitment": "Не подтверждена",
                        "fitment_verified": False,
                        "status": (
                            "Нет результатов после фильтрации"
                        ),
                        "searched_for": item,
                    })

            except (ValueError, RosskoAPIError) as error:
                errors.append({
                    "query": item,
                    "error": str(error),
                })

                results.append({
                    "name": "Ошибка поиска",
                    "article": None,
                    "brand": None,
                    "price": None,
                    "availability": "Не проверено",
                    "stock_count": 0,
                    "has_stock": False,
                    "analogs": [],
                    "fitment": "Не подтверждена",
                    "fitment_verified": False,
                    "status": "Ошибка ROSSKO",
                    "searched_for": item,
                    "error": str(error),
                })

            except Exception:
                errors.append({
                    "query": item,
                    "error": "Ошибка обработки запроса.",
                })

                results.append({
                    "name": "Ошибка поиска",
                    "article": None,
                    "brand": None,
                    "price": None,
                    "availability": "Не проверено",
                    "stock_count": 0,
                    "has_stock": False,
                    "analogs": [],
                    "fitment": "Не подтверждена",
                    "fitment_verified": False,
                    "status": "Ошибка обработки",
                    "searched_for": item,
                })

        mode = "rossko"

    results = apply_preferences(
        results,
        req.brands,
        req.sort_by,
    )

    results = apply_learning_knowledge(
        results,
        vehicle_ref=req.vehicle_ref,
        make=req.make,
        model=req.model,
        year=req.year,
    )

    search_id = save_bulk_search(
        req.query_type,
        items,
        req.make,
        len(results),
    )

    persisted_results = []

    for result in results:
        if not isinstance(result, dict):
            continue

        result_query = result.get("searched_for") or ""

        saved = persist_search_results(
            results=[result],
            query=result_query,
            query_type=req.query_type,
            search_id=search_id,
            vehicle_ref=req.vehicle_ref,
            make=req.make,
            model=req.model,
            year=req.year,
            supplier=mode.upper(),
        )

        persisted_results.extend(saved)

    results = persisted_results

    notice = (
        "Пакетный поиск выполнен через ROSSKO. "
        "Фильтрация стороны и типа детали выполнена "
        "по доступным описаниям. "
        "Обучающие сведения показывают предыдущие отзывы "
        "и не заменяют проверку совместимости."
        if mode == "rossko"
        else
        "Демонстрационный режим: "
        "реальные каталоги поставщиков не использованы."
    )

    return {
        "mode": mode,
        "notice": notice,
        "total": len(results),
        "total_queries": len(items),
        "successful": successful_queries,
        "failed": len(errors),
        "search_id": search_id,
        "sort_by": req.sort_by,
        "selected_brands": req.brands,
        "errors": errors,
        "results": results,
    }


def find_saved_part(result, article, brand=None):
    if not isinstance(result, dict):
        return None

    candidates = [result]

    analogs = result.get("analogs") or []

    if isinstance(analogs, list):
        candidates.extend(
            item
            for item in analogs
            if isinstance(item, dict)
        )

    target_article = str(
        article or ""
    ).strip().casefold()

    target_brand = str(
        brand or ""
    ).strip().casefold()

    if not target_article:
        return None

    for candidate in candidates:
        candidate_article = str(
            candidate.get("article") or ""
        ).strip().casefold()

        candidate_brand = str(
            candidate.get("brand") or ""
        ).strip().casefold()

        if candidate_article != target_article:
            continue

        if target_brand and candidate_brand != target_brand:
            continue

        return candidate

    return None


@app.get("/api/results/{result_id}")
def get_result(result_id: int):
    saved = get_search_result(result_id)

    if saved is None:
        raise HTTPException(
            status_code=404,
            detail="Результат поиска не найден.",
        )

    return {
        "status": "ok",
        "result_id": result_id,
        "data": saved,
    }


@app.post("/api/results/{result_id}/select")
def select_part(
    result_id: int,
    req: SelectionRequest,
):
    saved = get_search_result(result_id)

    if saved is None:
        raise HTTPException(
            status_code=404,
            detail="Результат поиска не найден.",
        )

    part = find_saved_part(
        saved.get("result"),
        req.article,
        req.brand,
    )

    if part is None:
        raise HTTPException(
            status_code=404,
            detail=(
                "Такая деталь не найдена "
                "среди результата и аналогов."
            ),
        )

    selected_id = save_selected_part(
        result_id,
        part,
    )

    return {
        "status": "ok",
        "message": "Выбранная деталь сохранена.",
        "selection_id": selected_id,
        "result_id": result_id,
        "part": part,
    }


@app.post("/api/results/{result_id}/feedback")
def submit_feedback(
    result_id: int,
    req: FeedbackRequest,
):
    saved = get_search_result(result_id)

    if saved is None:
        raise HTTPException(
            status_code=404,
            detail="Результат поиска не найден.",
        )

    article = req.article
    brand = req.brand

    if article:
        part = find_saved_part(
            saved.get("result"),
            article,
            brand,
        )

        if part is None:
            raise HTTPException(
                status_code=404,
                detail=(
                    "Деталь не найдена "
                    "среди сохранённых результатов."
                ),
            )

        article = part.get("article")
        brand = part.get("brand")

    feedback_id = save_feedback(
        search_result_id=result_id,
        feedback=req.feedback,
        article=article,
        brand=brand,
        note=req.note,
    )

    messages = {
        "fits": "Совместимость подтверждена пользователем.",
        "does_not_fit": (
            "Пользователь сообщил, что деталь не подошла."
        ),
        "not_checked": "Деталь пока не проверена.",
    }

    return {
        "status": "ok",
        "feedback_id": feedback_id,
        "result_id": result_id,
        "feedback": req.feedback,
        "message": messages[req.feedback],
    }


@app.post("/api/vehicle/identify")
def identify_vehicle(req: VehicleRequest):
    normalized_value = req.value.strip().upper()

    try:
        decoded = decode_vehicle(normalized_value)

    except ValueError as error:
        raise HTTPException(
            status_code=422,
            detail=str(error),
        )

    except RuntimeError as error:
        raise HTTPException(
            status_code=502,
            detail=str(error),
        )

    except Exception:
        raise HTTPException(
            status_code=502,
            detail=(
                "Не удалось выполнить расширенную "
                "расшифровку VIN/FRAME."
            ),
        )

    if not isinstance(decoded, dict):
        raise HTTPException(
            status_code=502,
            detail="Декодер вернул некорректный ответ.",
        )

    # Сохраняем исходный тип идентификатора,
    # выбранный пользователем в интерфейсе.
    decoded["input_type"] = req.kind

    response = build_vehicle_response(
        req,
        decoded,
    )

    return response


@app.get("/api/learning")
def learning_status():
    try:
        statistics = learning_stats()
        examples = recent_learning_examples(20)

        return {
            "status": "ok",
            "statistics": statistics,
            "recent_examples": examples,
        }

    except Exception:
        raise HTTPException(
            status_code=500,
            detail=(
                "Не удалось получить статистику базы обучения."
            ),
        )


@app.get("/api/history")
def history():
    return {
        "items": recent_searches(),
    }


@app.get("/api/rossko-status")
def rossko_status():
    configured = get_rossko_client() is not None

    if not configured:
        return {
            "configured": False,
            "live_enabled": False,
            "message": "Не заданы ROSSKO_KEY1 и ROSSKO_KEY2.",
        }

    return {
        "configured": True,
        "live_enabled": "not_verified",
        "message": (
            "Ключи ROSSKO найдены. "
            "Работоспособность API проверяется реальным поиском."
        ),
    }

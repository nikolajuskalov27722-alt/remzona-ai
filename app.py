
from pathlib import Path
from decimal import Decimal, InvalidOperation
from typing import Literal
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
)
from search import demo_search, demo_bulk_search
from rossko import (
    RosskoClient,
    RosskoNotConfigured,
    RosskoAPIError,
)
from vinroku import lookup_vehicle


BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"

app = FastAPI(
    title="Ремзона — ИИ-подборщик запчастей",
    version="0.4.2",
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
    """
    Определяет сторону установки по явным обозначениям.
    Не пытается угадывать сторону, если данных недостаточно.
    """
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
    """
    Собирает описание детали и складских позиций.
    """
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

    for analog in item.get("analogs") or []:
        if not isinstance(analog, dict):
            continue

        values.extend([
            analog.get("name"),
            analog.get("article"),
            analog.get("brand"),
        ])

    return " ".join(
        str(value)
        for value in values
        if value is not None
    )


def apply_part_intent(results, query):
    """
    Убирает только явно противоположные варианты.
    Неизвестные и неоднозначные позиции сохраняет,
    но отмечает как требующие проверки.
    """
    requested_side = detect_side(query)
    requested_brake_type = detect_brake_type(query)

    output = []

    for original in results:
        item = dict(original)
        result_text = get_result_text(item)

        found_side = detect_side(result_text)
        found_brake_type = detect_brake_type(result_text)

        # Исключаем только однозначно противоположную сторону.
        if (
            requested_side == "rear"
            and found_side == "front"
        ):
            continue

        if (
            requested_side == "front"
            and found_side == "rear"
        ):
            continue

        # Исключаем противоположный тип колодок,
        # только если он определён однозначно.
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

        # Это не подтверждение применимости к автомобилю.
        item["fitment_verified"] = False

        output.append(item)

    return output


def apply_preferences(results, brands=None, sort_by="relevance"):
    """
    Фильтрация брендов и сортировка.
    """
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
    """
    Сохраняет известный контекст автомобиля в результатах.
    Не объявляет совместимость подтверждённой.
    """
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
        "version": "0.4.2",
        "mode": "configured" if configured else "demo",
        "rossko_configured": configured,
        "live_supplier_search": "not_verified",
        "vin_decoder": "vinroku",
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

    save_search(
        req.query_type,
        query,
        req.make,
        len(results),
    )

    if mode == "rossko":
        notice = (
            "Результаты получены от ROSSKO. "
            "Явно неподходящая сторона и тип детали "
            "исключены, если они указаны в описании. "
            "Совместимость с автомобилем требует проверки."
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

                # Фильтруем каждую деталь отдельно,
                # до объединения общей выдачи.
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

    save_bulk_search(
        req.query_type,
        items,
        req.make,
        len(results),
    )

    notice = (
        "Пакетный поиск выполнен через ROSSKO. "
        "Фильтрация стороны и типа детали выполнена "
        "по доступным описаниям. "
        "Совместимость с автомобилем требует проверки."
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
        "sort_by": req.sort_by,
        "selected_brands": req.brands,
        "errors": errors,
        "results": results,
    }


@app.post("/api/vehicle/identify")
def identify_vehicle(req: VehicleRequest):
    try:
        data = lookup_vehicle(req.value)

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

    vehicle = (
        data.get("match")
        or data.get("exactMatch")
        or {}
    )

    if not isinstance(vehicle, dict):
        vehicle = {}

    if not vehicle:
        matches = data.get("matches") or []

        if matches and isinstance(matches[0], dict):
            vehicle = matches[0]

    references = data.get("catalogReferences") or []
    catalog = references[0] if references else {}

    if not isinstance(catalog, dict):
        catalog = {}

    manufacturer = (
        vehicle.get("manufacturer")
        or vehicle.get("make")
        or catalog.get("manufacturer")
        or catalog.get("make")
    )

    make = (
        vehicle.get("make")
        or vehicle.get("manufacturer")
        or catalog.get("make")
        or catalog.get("manufacturer")
    )

    model = (
        vehicle.get("modelName")
        or vehicle.get("model")
        or catalog.get("modelName")
        or catalog.get("model")
    )

    year = (
        vehicle.get("productionYear")
        or vehicle.get("year")
        or catalog.get("productionYear")
        or catalog.get("year")
    )

    engine_list = (
        catalog.get("engines")
        or vehicle.get("engines")
        or []
    )

    if isinstance(engine_list, str):
        engine_list = [engine_list]

    country = (
        vehicle.get("country")
        or catalog.get("country")
    )

    warnings = (
        vehicle.get("warnings")
        or data.get("warnings")
        or []
    )

    if isinstance(warnings, str):
        warnings = [warnings]

    decode_status = (
        vehicle.get("decodeStatus")
        or data.get("decodeStatus")
        or "unknown"
    )

    format_valid = vehicle.get("formatValid")

    if not make and not manufacturer and not model:
        return {
            "status": "not_found",
            "message": (
                "Vinroku получил VIN, но не смог определить "
                "производителя или модель автомобиля."
            ),
            "accuracy": data.get("accuracy"),
            "decode_status": decode_status,
            "format_valid": format_valid,
            "warnings": warnings,
        }

    partial = (
        decode_status == "partial"
        or not model
        or not year
    )

    message = (
        f"Автомобиль: {make or manufacturer or '—'}. "
        f"Модель: {model or 'не определена'}. "
        f"Год: {year or 'не определён'}. "
        f"Двигатель: "
        f"{', '.join(engine_list) if engine_list else 'не определён'}."
    )

    if partial:
        message += (
            " Получена частичная расшифровка. "
            "Некоторые характеристики требуют уточнения."
        )

    return {
        "status": "identified",
        "message": message,
        "make": make or manufacturer,
        "model": model,
        "year": year,
        "model_code": (
            vehicle.get("modelCode")
            or catalog.get("modelCode")
        ),
        "engines": engine_list,
        "drives": catalog.get("drives") or [],
        "gearboxes": catalog.get("gearboxes") or [],
        "country": country,
        "accuracy": data.get("accuracy"),
        "decode_status": decode_status,
        "format_valid": format_valid,
        "warnings": warnings,
        "input_type": req.kind,
        "input": req.value.strip().upper(),
    }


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

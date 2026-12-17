from pathlib import Path
from decimal import Decimal, InvalidOperation
from typing import Literal
import re
import os
import logging
import time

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
    get_search_results_for_search,
    save_selected_part,
    save_feedback,
    get_part_knowledge,
    learning_stats,
    recent_learning_examples,
    recent_feedback,
)

from search import demo_search, demo_bulk_search

from rossko import (
    RosskoClient,
    RosskoNotConfigured,
    RosskoAPIError,
)

from vinroku import decode_vehicle
from solocatalog import (
    SoloCatalogClient,
    SoloCatalogNotConfigured,
    SoloCatalogAPIError,
)
from oem_lookup import extract_oem_candidates
from part_intent import filter_oil_filter_results, select_oil_filter_oem_candidates


logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"

APP_VERSION = "0.8.15"

app = FastAPI(
    title="Ремзона — ИИ-подборщик запчастей",
    version=APP_VERSION,
)
from diagnostics import router as diagnostics_router

app.include_router(diagnostics_router)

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

def get_solocatalog_client():
    try:
        return SoloCatalogClient.from_env()
    except SoloCatalogNotConfigured:
        return None


def search_name_for_vehicle(query, vehicle_ref, make=None, model=None, year=None):
    """
    Resolve a part name to VIN/frame-scoped OEM numbers, then query ROSSKO.
    SoloCatalog output is treated as candidate catalogue data unless it
    explicitly supplies a VIN-confirmed fitment status.
    """
    solo = get_solocatalog_client()
    rossko = get_rossko_client()

    if solo is None:
        raise HTTPException(
            status_code=503,
            detail="Не настроен SOLOCATALOG_API_KEY для автоматического определения OEM по VIN/FRAME.",
        )
    if rossko is None:
        raise HTTPException(
            status_code=503,
            detail="Не настроены ключи ROSSKO для поиска цен и наличия.",
        )

    try:
        lookup = solo.search_parts(vehicle_ref, query, lang="ru")
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))
    except SoloCatalogAPIError as error:
        raise HTTPException(
            status_code=502,
            detail=f"Ошибка SoloCatalog: {error}",
        )

    candidates = extract_oem_candidates(lookup.get("data"))
    if not candidates:
        raise HTTPException(
            status_code=502,
            detail=(
                "SoloCatalog ответил, но в структуре ответа не найдены "
                "распознаваемые OEM-артикулы. Автоматический поиск остановлен, "
                "чтобы не отправлять в ROSSKO неподтверждённые номера."
            ),
        )

    primary_candidates, related_catalog_parts, unclassified_catalog_parts = (
        select_oil_filter_oem_candidates(candidates, query)
    )
    if not primary_candidates:
        raise HTTPException(
            status_code=422,
            detail={
                "message": (
                    "SoloCatalog нашёл позиции узла масляного фильтра, "
                    "но не смог однозначно определить сам фильтрующий элемент. "
                    "Связанные компоненты не отправлены в ROSSKO как фильтры."
                ),
                "related_catalog_parts": related_catalog_parts,
                "unclassified_catalog_parts": unclassified_catalog_parts,
            },
        )

    results = []
    seen = {}
    supplier_failures = 0
    for candidate in primary_candidates:
        oem = candidate["article"]
        try:
            found = rossko.search(oem, query_type="oem")
        except (ValueError, RosskoAPIError):
            supplier_failures += 1
            continue

        for original in found:
            if not isinstance(original, dict):
                continue
            item = dict(original)
            key = (
                str(item.get("brand") or "").strip().casefold(),
                str(item.get("article") or "").strip().casefold(),
            )
            if not key[1]:
                continue
            if key in seen:
                existing = seen[key]
                references = existing.setdefault("oem_references", [])
                if oem not in references:
                    references.append(oem)
                continue
            item["searched_for"] = query
            item["oem_reference"] = oem
            item["oem_references"] = [oem]
            item["oem_lookup_source"] = "SoloCatalog"
            item["oem_lookup_fitment_status"] = candidate.get("fitment_status")
            item["oem_lookup_name"] = candidate.get("name")
            item["oem_lookup_original_name"] = candidate.get("original_name")
            item["oem_lookup_match_type"] = candidate.get("match_type")
            item["oem_lookup_figure"] = candidate.get("figure")
            item["oem_lookup_figure_number"] = candidate.get("figure_number")
            item["oem_lookup_callout"] = candidate.get("callout")
            item["oem_lookup_quantity"] = candidate.get("quantity")
            item["oem_lookup_component_role"] = candidate.get("catalog_component_role")
            item["related_catalog_parts"] = related_catalog_parts
            item["unclassified_catalog_parts"] = unclassified_catalog_parts
            item["oem_lookup_vehicle_ref"] = vehicle_ref
            item["fitment_verified"] = False
            item["fitment"] = "OEM найден в каталоге; применимость требует проверки"
            seen[key] = item
            results.append(item)

    if not results:
        message = (
            "ROSSKO не смог обработать OEM-кандидат фильтрующего элемента."
            if supplier_failures
            else "ROSSKO не вернул предложений для найденного фильтрующего элемента."
        )
        raise HTTPException(
            status_code=502,
            detail={
                "message": message,
                "related_catalog_parts": related_catalog_parts,
                "unclassified_catalog_parts": unclassified_catalog_parts,
            },
        )

    results = apply_part_intent(results, query)
    results = attach_vehicle_context(results, make, model, year)
    for item in results:
        candidate_status = item.get("oem_lookup_fitment_status")
        same_oem = (
            str(item.get("article") or "").strip().casefold()
            == str(item.get("oem_reference") or "").strip().casefold()
        )
        if same_oem and candidate_status == "vin-confirmed":
            item["fitment_verified"] = True
            item["fitment"] = "OEM-позиция подтверждена по VIN каталогом SoloCatalog"
    return results, "solocatalog+rossko"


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

        value = parse_sort_number(stock.get("delivery_days"))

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


def get_main_part_text(item):
    """
    Анализирует только основную позицию.
    Данные аналогов не смешиваются с основной деталью.
    """
    values = [
        item.get("name"),
        item.get("article"),
        item.get("brand"),
        item.get("description"),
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
    results = filter_oil_filter_results(results, query)
    requested_side = detect_side(query)
    requested_brake_type = detect_brake_type(query)

    output = []

    for original in results:
        if not isinstance(original, dict):
            continue

        item = dict(original)
        result_text = get_main_part_text(item)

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
    Получает исторические подтверждения по артикулу.

    get_part_knowledge() возвращает список сгруппированных
    записей, поэтому статистика агрегируется по всем строкам.
    История не является автоматическим подтверждением
    совместимости с текущим автомобилем.
    """
    if not isinstance(part, dict):
        return part

    article = part.get("article")

    if not article or not str(article).strip():
        part["learning_evidence"] = {
            "fits": 0,
            "does_not_fit": 0,
            "total": 0,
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

        for row in knowledge:
            if not isinstance(row, dict):
                continue

            fits += max(
                int(row.get("fits_count") or 0),
                0,
            )

            does_not_fit += max(
                int(row.get("does_not_fit_count") or 0),
                0,
            )

        part["learning_evidence"] = {
            "fits": fits,
            "does_not_fit": does_not_fit,
            "total": fits + does_not_fit,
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
            part["learning_status"] = "previously_does_not_fit"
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
            "total": 0,
        }
        part["learning_status"] = "unavailable"
        part["learning_message"] = (
            "Не удалось получить сведения из базы обучения."
        )

    return part


def apply_learning_knowledge(
    results,
    vehicle_ref=None,
    make=None,
    model=None,
    year=None,
):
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
    vehicle_ref=None,
):
    if query_type == "name" and vehicle_ref:
        return search_name_for_vehicle(
            query, vehicle_ref, make, model, year
        )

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
        results = client.search(
            query,
            query_type=query_type,
        )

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
    Безопасно получает значение из расширенного профиля.
    Поле может содержать value, values, status и confidence.
    """
    if not isinstance(profile, dict):
        return None

    fields = profile.get("fields") or {}
    field = fields.get(name)

    if not isinstance(field, dict):
        return None

    return field.get("value")


def profile_field_details(profile, name):
    if not isinstance(profile, dict):
        return None

    fields = profile.get("fields") or {}
    field = fields.get(name)

    return field if isinstance(field, dict) else None


def profile_conflicts(profile):
    """
    Собирает конфликты полей из расширенного профиля.
    Не выбирает произвольно один из конфликтующих вариантов.
    """
    conflicts = []

    if not isinstance(profile, dict):
        return conflicts

    fields = profile.get("fields") or {}

    for name, field in fields.items():
        if not isinstance(field, dict):
            continue

        if field.get("status") != "conflict":
            continue

        conflicts.append({
            "field": name,
            "values": field.get("values") or [],
            "status": "conflict",
            "confidence": field.get("confidence"),
        })

    return conflicts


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
    solocatalog_configured = get_solocatalog_client() is not None

    return {
        "status": "ok",
        "version": APP_VERSION,
        "mode": "configured" if configured else "demo",
        "rossko_configured": configured,
        "solocatalog_configured": solocatalog_configured,
        "automatic_oem_lookup": (
            "ready_for_live_test"
            if configured and solocatalog_configured
            else "missing_credentials"
        ),
        "live_supplier_search": "not_verified",
        "vin_decoder": "vinroku+nhtsa+extended_profile",
        "result_storage": "enabled",
        "part_selection": "enabled",
        "compatibil@app.post("/api/search")
def search(req: SearchRequest):
    request_started = time.perf_counter()
    logger.info(
        "[search] request received: query_type=%s, vehicle_ref_present=%s, brands_count=%s",
        req.query_type,
        bool(req.vehicle_ref),
        len(req.brands or []),
    )

    query = req.query.strip()

    if len(query) < 2:
        logger.warning("[search] rejected: query is shorter than 2 characters")
        raise HTTPException(
            status_code=422,
            detail="Введите минимум два символа.",
        )

    stage_started = time.perf_counter()
    logger.info("[search] stage=supplier_search started")
    if req.query_type in ("oem", "name"):
        results, mode = search_single_item(
            query,
            req.query_type,
            req.make,
            req.model,
            req.year,
            req.vehicle_ref,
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
    logger.info(
        "[search] stage=supplier_search completed: mode=%s, results=%s, elapsed=%.3fs",
        mode,
        len(results),
        time.perf_counter() - stage_started,
    )

    stage_started = time.perf_counter()
    logger.info("[search] stage=preferences started")
    results = apply_preferences(
        results,
        req.brands,
        req.sort_by,
    )
    logger.info(
        "[search] stage=preferences completed: results=%s, elapsed=%.3fs",
        len(results),
        time.perf_counter() - stage_started,
    )

    stage_started = time.perf_counter()
    logger.info("[search] stage=learning started")
    results = apply_learning_knowledge(
        results,
        vehicle_ref=req.vehicle_ref,
        make=req.make,
        model=req.model,
        year=req.year,
    )
    logger.info(
        "[search] stage=learning completed: results=%s, elapsed=%.3fs",
        len(results),
        time.perf_counter() - stage_started,
    )

    stage_started = time.perf_counter()
    logger.info("[search] stage=save_search started")
    search_id = save_search(
        req.query_type,
        query,
        req.make,
        len(results),
    )
    logger.info(
        "[search] stage=save_search completed: search_id=%s, elapsed=%.3fs",
        search_id,
        time.perf_counter() - stage_started,
    )

    stage_started = time.perf_counter()
    logger.info("[search] stage=persist_results started")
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
    logger.info(
        "[search] stage=persist_results completed: results=%s, elapsed=%.3fs",
        len(results),
        time.perf_counter() - stage_started,
    )

    if mode in ("rossko", "solocatalog+rossko"):
        notice = (
            (
                "OEM определены по VIN/FRAME через SoloCatalog, "
                "предложения получены от ROSSKO. "
                if mode == "solocatalog+rossko"
                else "Результаты получены от ROSSKO. "
            )
            + "Фильтрация стороны и типа детали выполняется "
            + "по доступным описаниям. "
            + "Обучающие сведения не заменяют проверку "
            + "совместимости к конкретному автомобилю."
        )
    else:
        notice = (
            "Демонстрационные данные. "
            "Цена, наличие и совместимость не подтверждены."
        )

    logger.info(
        "[search] request completed: mode=%s, results=%s, total_elapsed=%.3fs",
        mode,
        len(results),
        time.perf_counter() - request_started,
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


elected_brands": req.brands,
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

    if req.query_type == "name" and req.vehicle_ref:
        if client is None or get_solocatalog_client() is None:
            raise HTTPException(
                status_code=503,
                detail=(
                    "Для поиска по названию с VIN/FRAME нужны "
                    "SOLOCATALOG_API_KEY и ключи ROSSKO."
                ),
            )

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
                if req.query_type == "name" and req.vehicle_ref:
                    item_results, _ = search_name_for_vehicle(
                        item,
                        req.vehicle_ref,
                        req.make,
                        req.model,
                        req.year,
                    )
                else:
                    item_results = client.search(
                        item,
                        query_type=req.query_type,
                    )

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
                        "status": "Нет результатов после фильтрации",
                        "searched_for": item,
                    })

            except HTTPException as error:
                detail = error.detail
                errors.append({
                    "query": item,
                    "error": str(detail),
                })
                results.append({
                    "name": "Ошибка автоматического подбора",
                    "article": None,
                    "brand": None,
                    "price": None,
                    "availability": "Не проверено",
                    "stock_count": 0,
                    "has_stock": False,
                    "analogs": [],
                    "fitment": "Не подтверждена",
                    "fitment_verified": False,
                    "status": "Ошибка SoloCatalog/ROSSKO",
                    "searched_for": item,
                    "error": str(detail),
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

        mode = (
            "solocatalog+rossko"
            if req.query_type == "name" and req.vehicle_ref
            else "rossko"
        )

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

    if mode == "solocatalog+rossko":
        notice = (
            "OEM определены по VIN/FRAME через SoloCatalog; "
            "цены и наличие получены от ROSSKO. "
            "Фильтрация выполняется по доступным описаниям. "
            "Обучающие сведения не заменяют проверку совместимости."
        )
    elif mode == "rossko":
        notice = (
            "Пакетный поиск выполнен через ROSSKO. "
            "Фильтрация выполняется по доступным описаниям. "
            "Обучающие сведения не заменяют проверку совместимости."
        )
    else:
        notice = (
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
    value = req.value.strip().upper()

    if len(value) < 5:
        raise HTTPException(
            status_code=422,
            detail="Введите корректный VIN или номер FRAME.",
        )

    try:
        decoded = decode_vehicle(
            value,
            identifier_type=req.kind,
        )

    except ValueError as error:
        raise HTTPException(
            status_code=422,
            detail=str(error),
        )

    except RuntimeError as error:
        raise HTTPException(
            status_code=502,
            detail=f"Ошибка декодирования автомобиля: {error}",
        )

    except Exception as error:
        raise HTTPException(
            status_code=502,
            detail=(
                "Не удалось выполнить расшифровку автомобиля. "
                f"Техническая ошибка: {type(error).__name__}"
            ),
        )

    if not isinstance(decoded, dict):
        raise HTTPException(
            status_code=502,
            detail="Декодер вернул некорректный ответ.",
        )

    vinroku_data = decoded.get("vinroku") or {}
    nhtsa_data = decoded.get("nhtsa")
    nhtsa_error = decoded.get("nhtsa_error")
    vehicle_profile = decoded.get("vehicle_profile") or {}

    if not isinstance(vinroku_data, dict):
        vinroku_data = {}

    if not isinstance(vehicle_profile, dict):
        vehicle_profile = {}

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

    references = vinroku_data.get("catalogReferences") or []
    catalog = references[0] if references else {}

    if not isinstance(catalog, dict):
        catalog = {}

    make = (
        profile_field(vehicle_profile, "make")
        or vehicle.get("make")
        or vehicle.get("manufacturer")
        or catalog.get("make")
        or catalog.get("manufacturer")
    )

    manufacturer = (
        profile_field(vehicle_profile, "manufacturer")
        or vehicle.get("manufacturer")
        or vehicle.get("make")
        or catalog.get("manufacturer")
        or catalog.get("make")
    )

    model = (
        profile_field(vehicle_profile, "model")
        or vehicle.get("modelName")
        or vehicle.get("model")
        or catalog.get("modelName")
        or catalog.get("model")
    )

    year = (
        profile_field(vehicle_profile, "model_year")
        or vehicle.get("productionYear")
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

    if not engine_list:
        engine_parts = []

        engine_model = (
            profile_field(vehicle_profile, "engine_code")
            or (
                nhtsa_data.get("EngineModel")
                if isinstance(nhtsa_data, dict)
                else None
            )
        )

        displacement = profile_field(
            vehicle_profile,
            "displacement_l",
        )

        cylinders = profile_field(
            vehicle_profile,
            "cylinders",
        )

        power = profile_field(
            vehicle_profile,
            "engine_power_hp",
        )

        if engine_model:
            engine_parts.append(str(engine_model))

        details = []

        if displacement:
            details.append(f"{displacement} л")

        if cylinders:
            details.append(f"{cylinders} цилиндров")

        if power:
            details.append(f"{power} л.с.")

        if details:
            engine_parts.append(
                " (" + ", ".join(details) + ")"
            )

        if engine_parts:
            engine_list = ["".join(engine_parts)]

    country = (
        profile_field(vehicle_profile, "plant_country")
        or vehicle.get("country")
        or catalog.get("country")
    )

    body_class = (
        profile_field(vehicle_profile, "body_style")
        or (
            nhtsa_data.get("BodyClass")
            if isinstance(nhtsa_data, dict)
            else None
        )
    )

    fuel_type = (
        profile_field(vehicle_profile, "fuel_type")
        or (
            nhtsa_data.get("FuelTypePrimary")
            if isinstance(nhtsa_data, dict)
            else None
        )
    )

    transmission = (
        profile_field(vehicle_profile, "transmission_type")
        or (
            nhtsa_data.get("TransmissionStyle")
            if isinstance(nhtsa_data, dict)
            else None
        )
    )

    drives = catalog.get("drives") or []
    gearboxes = catalog.get("gearboxes") or []

    drive_type = profile_field(
        vehicle_profile,
        "drive_type",
    )

    transmission_gears = profile_field(
        vehicle_profile,
        "transmission_gears",
    )

    if drive_type and not drives:
        drives = [drive_type]

    if transmission_gears and not gearboxes:
        gearboxes = [{
            "transmission_gears": transmission_gears,
            "transmission_type": transmission,
        }]

    warnings = (
        vehicle.get("warnings")
        or vinroku_data.get("warnings")
        or []
    )

    if isinstance(warnings, str):
        warnings = [warnings]

    decode_status = (
        vehicle.get("decodeStatus")
        or vinroku_data.get("decodeStatus")
        or decoded.get("status")
        or "unknown"
    )

    format_valid = (
        vehicle.get("formatValid")
        if vehicle.get("formatValid") is not None
        else vinroku_data.get("formatValid")
    )

    conflicts = profile_conflicts(vehicle_profile)

    if isinstance(nhtsa_data, dict):
        comparisons = [
            ("make", make, nhtsa_data.get("Make")),
            ("model", model, nhtsa_data.get("Model")),
            ("model_year", year, nhtsa_data.get("ModelYear")),
        ]

        existing_conflict_fields = {
            item.get("field")
            for item in conflicts
            if isinstance(item, dict)
        }

        for field, primary, secondary in comparisons:
            if field in existing_conflict_fields:
                continue

            if primary and secondary:
                if (
                    str(primary).strip().casefold()
                    != str(secondary).strip().casefold()
                ):
                    conflicts.append({
                        "field": field,
                        "values": [
                            {
                                "value": str(primary),
                                "source": "vinroku_or_catalog",
                            },
                            {
                                "value": str(secondary),
                                "source": "nhtsa-vpic",
                            },
                        ],
                        "status": "conflict",
                    })

    if not make and not manufacturer and not model:
        return {
            "status": "not_found",
            "message": (
                "Не удалось определить автомобиль. "
                "Проверьте VIN или заполните данные вручную."
            ),
            "decode_status": decode_status,
            "format_valid": format_valid,
            "vinroku_status": (
                "error"
                if decoded.get("status") == "error"
                else "ok"
            ),
            "nhtsa_status": (
                "ok"
                if isinstance(nhtsa_data, dict)
                else "unavailable"
                if nhtsa_error
                else "no_data"
            ),
            "nhtsa_error": nhtsa_error,
            "vehicle_profile": vehicle_profile,
            "source_conflicts": conflicts,
            "warnings": warnings,
            "input_type": req.kind,
            "input": value,
        }

    engine_text = (
        ", ".join(str(x) for x in engine_list)
        if engine_list else None
    )

    partial = (
        not model
        or not year
        or not engine_text
    )

    message = (
        f"Автомобиль: {make or manufacturer or '—'}. "
        f"Модель: {model or 'не определена'}. "
        f"Год: {year or 'не определён'}. "
        f"Двигатель: {engine_text or 'не определён'}."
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
            " Внимание: источники обнаружили расхождения "
            "в характеристиках автомобиля."
        )

    if nhtsa_error:
        message += (
            " Дополнительный источник NHTSA "
            "не предоставил полный ответ."
        )

    return {
        "status": "identified",
        "message": message,

        "make": make or manufacturer,
        "manufacturer": manufacturer,
        "model": model,
        "year": year,
        "model_code": (
            vehicle.get("modelCode")
            or catalog.get("modelCode")
        ),
        "engines": engine_list,
        "drives": drives,
        "gearboxes": gearboxes,
        "country": country,
        "body_class": body_class,
        "fuel_type": fuel_type,
        "transmission": transmission,

        "vehicle_profile": vehicle_profile,
        "engine_code": profile_field(
            vehicle_profile,
            "engine_code",
        ),
        "engine_power_hp": profile_field(
            vehicle_profile,
            "engine_power_hp",
        ),
        "displacement_l": profile_field(
            vehicle_profile,
            "displacement_l",
        ),
        "drive_type": drive_type,
        "transmission_gears": transmission_gears,
        "trim": profile_field(
            vehicle_profile,
            "trim",
        ),
        "market_region": profile_field(
            vehicle_profile,
            "market_region",
        ),
        "plant_country": profile_field(
            vehicle_profile,
            "plant_country",
        ),
        "plant_city": profile_field(
            vehicle_profile,
            "plant_city",
        ),
        "body_style": profile_field(
            vehicle_profile,
            "body_style",
        ),
        "doors": profile_field(
            vehicle_profile,
            "doors",
        ),
        "steering_location": profile_field(
            vehicle_profile,
            "steering_location",
        ),
        "abs": profile_field(
            vehicle_profile,
            "abs",
        ),
        "brake_system_type": profile_field(
            vehicle_profile,
            "brake_system_type",
        ),

        "accuracy": vinroku_data.get("accuracy"),
        "decode_status": decode_status,
        "format_valid": format_valid,
        "vinroku_status": (
            "error"
            if decoded.get("status") == "error"
            else "ok"
        ),
        "nhtsa_status": (
            "ok"
            if isinstance(nhtsa_data, dict)
            else "unavailable"
            if nhtsa_error
            else "no_data"
        ),
        "nhtsa_error": nhtsa_error,
        "source_conflicts": conflicts,
        "warnings": warnings,
        "input_type": req.kind,
        "input": value,
    }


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


@app.get("/api/feedback")
def feedback_status():
    """
    Возвращает последние отзывы пользователей,
    включая fits, does_not_fit и not_checked.
    """
    try:
        items = recent_feedback(200)

        if not isinstance(items, list):
            items = []

        counts = {
            "fits": 0,
            "does_not_fit": 0,
            "not_checked": 0,
        }

        for item in items:
            if not isinstance(item, dict):
                continue

            feedback = item.get("feedback")

            if feedback in counts:
                counts[feedback] += 1

        return {
            "status": "ok",
            "total": len(items),
            "statistics": counts,
            "items": items,
        }

    except Exception as error:
        raise HTTPException(
            status_code=500,
            detail=(
                "Не удалось получить историю отзывов: "
                f"{type(error).__name__}"
            ),
        )


@app.get("/api/history")
def history():
    return {
        "items": recent_searches(),
    }


@app.get("/api/history/{search_id}/results")
def history_search_results(search_id: int):
    saved_results = get_search_results_for_search(search_id)
    if not saved_results:
        raise HTTPException(
            status_code=404,
            detail="Сохранённые результаты этого поиска не найдены.",
        )

    results = []
    for saved in saved_results:
        result = saved.get("result")
        if not isinstance(result, dict):
            continue
        item = dict(result)
        item["result_id"] = saved["id"]
        results.append(item)

    return {
        "status": "ok",
        "search_id": search_id,
        "results": results,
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




from pathlib import Path
from typing import Literal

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
    version="0.3.1",
)

app.mount(
    "/static",
    StaticFiles(directory=str(STATIC_DIR)),
    name="static",
)


@app.on_event("startup")
def startup():
    init_db()


class SearchRequest(BaseModel):
    query_type: Literal["vin", "frame", "oem", "name"]
    query: str = Field(min_length=2, max_length=120)
    make: str | None = None
    model: str | None = None
    year: str | None = None
    vehicle_ref: str | None = None


class BulkRequest(BaseModel):
    query_type: Literal["oem", "name"]
    items: list[str] = Field(min_length=1, max_length=50)
    make: str | None = None
    model: str | None = None
    year: str | None = None
    vehicle_ref: str | None = None


class VehicleRequest(BaseModel):
    kind: Literal["vin", "frame"]
    value: str = Field(min_length=5, max_length=120)


def get_rossko_client():
    try:
        return RosskoClient.from_env()
    except RosskoNotConfigured:
        return None


def search_single_item(query, query_type, make=None, model=None, year=None):
    client = get_rossko_client()

    if client is None:
        return demo_search(
            query_type, query, make, model, year
        ), "demo"

    try:
        return client.search(query), "rossko"

    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))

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
        "version": "0.3.1",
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

    save_search(
        req.query_type,
        query,
        req.make,
        len(results),
    )

    notice = (
        "Результаты получены от ROSSKO. "
        "Совместимость с автомобилем требует проверки."
        if mode == "rossko"
        else
        "Демонстрационные данные. "
        "Цена, наличие и совместимость не подтверждены."
    )

    return {
        "mode": mode,
        "notice": notice,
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

    if client is None:
        results = demo_bulk_search(
            items,
            req.query_type,
            req.make,
            req.model,
            req.year,
        )
        mode = "demo"

    else:
        for item in items:
            try:
                item_results = client.search(item)

                if item_results:
                    for result in item_results:
                        result.setdefault("searched_for", item)
                    results.extend(item_results)
                else:
                    results.append({
                        "name": "Результаты не найдены",
                        "article": None,
                        "brand": None,
                        "price": None,
                        "availability": "Не найдено",
                        "analogs": [],
                        "fitment": "Не подтверждена",
                        "status": "Нет результатов ROSSKO",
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
                    "analogs": [],
                    "fitment": "Не подтверждена",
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
                    "analogs": [],
                    "fitment": "Не подтверждена",
                    "status": "Ошибка обработки",
                    "searched_for": item,
                })

        mode = "rossko"

    save_bulk_search(
        req.query_type,
        items,
        req.make,
        len(results),
    )

    notice = (
        "Пакетный поиск выполнен через ROSSKO. "
        "Совместимость деталей требует проверки."
        if mode == "rossko"
        else
        "Демонстрационный режим: "
        "реальные каталоги поставщиков не использованы."
    )

    return {
        "mode": mode,
        "notice": notice,
        "total": len(results),
        "successful": len(results) - len(errors),
        "errors": errors,
        "results": results,
    }


@app.post("/api/vehicle/identify")
def identify_vehicle(req: VehicleRequest):
    try:
        data = lookup_vehicle(req.value)

    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))

    except RuntimeError as error:
        raise HTTPException(status_code=502, detail=str(error))

    vehicle = data.get("exactMatch") or {}

    if not vehicle:
        matches = data.get("matches") or []
        if matches:
            vehicle = matches[0]

    references = data.get("catalogReferences") or []
    catalog = references[0] if references else {}

    manufacturer = (
        vehicle.get("manufacturer")
        or catalog.get("manufacturer")
    )

    model = (
        vehicle.get("modelName")
        or vehicle.get("model")
        or catalog.get("model")
    )

    year = (
        vehicle.get("productionYear")
        or catalog.get("productionYear")
    )

    if not manufacturer and not model:
        return {
            "status": "not_found",
            "message": (
                "Автомобиль не удалось определить. "
                "Проверьте VIN или FRAME."
            ),
            "accuracy": data.get("accuracy"),
        }

    engine_list = catalog.get("engines") or []

    return {
        "status": "identified",
        "message": (
            f"Автомобиль: {manufacturer or '—'} "
            f"{model or ''}. "
            f"Год: {year or 'не определён'}. "
            f"Двигатель: "
            f"{', '.join(engine_list) if engine_list else 'не определён'}."
        ),
        "make": manufacturer,
        "model": model,
        "year": year,
        "model_code": vehicle.get("modelCode"),
        "engines": engine_list,
        "drives": catalog.get("drives") or [],
        "gearboxes": catalog.get("gearboxes") or [],
        "accuracy": data.get("accuracy"),
        "input_type": req.kind,
        "input": req.value.strip().upper(),
    }


@app.get("/api/history")
def history():
    return {"items": recent_searches()}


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

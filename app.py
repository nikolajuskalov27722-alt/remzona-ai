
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
from rossko import RosskoClient, RosskoNotConfigured
from vinroku import lookup_vehicle


BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"

app = FastAPI(
    title="Ремзона — ИИ-подборщик запчастей",
    version="0.2.0",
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
    try:
        RosskoClient.from_env()
        rossko_configured = True
    except RosskoNotConfigured:
        rossko_configured = False

    return {
        "status": "ok",
        "version": "0.2.0",
        "mode": "demo",
        "rossko_configured": rossko_configured,
        "live_supplier_search": False,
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

    results = demo_search(
        req.query_type,
        query,
        req.make,
        req.model,
        req.year,
    )

    save_search(
        req.query_type,
        query,
        req.make,
        len(results),
    )

    return {
        "mode": "demo",
        "notice": (
            "Демонстрационные данные. Это не ответ ROSSKO "
            "и не подтверждение цены, наличия или совместимости."
        ),
        "results": results,
    }


@app.post("/api/bulk-search")
def bulk_search(req: BulkRequest):
    items = [
        item.strip()
        for item in req.items
        if item and item.strip()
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

    results = demo_bulk_search(
        items,
        req.query_type,
        req.make,
        req.model,
        req.year,
    )

    save_bulk_search(
        req.query_type,
        items,
        req.make,
        len(results),
    )

    return {
        "mode": "demo",
        "notice": (
            "Демонстрационный режим: реальные каталоги "
            "поставщиков пока не подключены."
        ),
        "total": len(results),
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
    try:
        RosskoClient.from_env()

        return {
            "configured": True,
            "live_enabled": False,
            "message": (
                "Ключ найден, но API-контракт ещё не подтверждён. "
                "Живой поиск не включён."
            ),
        }

    except RosskoNotConfigured as error:
        return {
            "configured": False,
            "live_enabled": False,
            "message": str(error),
        }

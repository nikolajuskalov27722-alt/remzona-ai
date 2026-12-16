from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from typing import Optional, List
from database import init_db, save_search, recent_searches
from search import demo_search, demo_bulk_search
from rossko import RosskoClient, RosskoNotConfigured

app = FastAPI(title="Ремзона — ИИ-подборщик запчастей", version="0.2.0")
app.mount("/static", StaticFiles(directory="static"), name="static")

@app.on_event("startup")
def startup():
    init_db()

class SearchRequest(BaseModel):
    query_type: str = Field(pattern="^(vin|frame|oem|name)$")
    query: str = Field(min_length=2, max_length=120)
    make: Optional[str] = None
    model: Optional[str] = None
    year: Optional[str] = None
    vehicle_ref: Optional[str] = None

class BulkRequest(BaseModel):
    query_type: str = Field(pattern="^(oem|name)$")
    items: List[str] = Field(min_length=1, max_length=50)
    make: Optional[str] = None
    model: Optional[str] = None
    year: Optional[str] = None
    vehicle_ref: Optional[str] = None

@app.get("/", response_class=HTMLResponse)
def home():
    with open("static/index.html", encoding="utf-8") as f:
        return f.read()

@app.get("/api/health")
def health():
    return {"status": "ok", "version": "0.2.0", "mode": "demo",
            "rossko_configured": False, "live_supplier_search": False}

@app.post("/api/search")
def search(req: SearchRequest):
    results = demo_search(req.query_type, req.query, req.make, req.model, req.year)
    save_search(req.query_type, req.query, req.make, len(results))
    return {"mode": "demo", "notice": "Демонстрационные данные. Это не ответ ROSSKO и не подтверждение цены, наличия или совместимости.", "results": results}

@app.post("/api/bulk-search")
def bulk_search(req: BulkRequest):
    results = demo_bulk_search(req.items, req.query_type, req.make, req.model, req.year)
    for item in req.items:
        save_search(req.query_type, item, req.make, 0)
    return {"mode": "demo", "notice": "Демонстрационный режим: реальные каталоги поставщиков пока не подключены.", "total": len(results), "results": results}

@app.post("/api/vehicle/identify")
def identify_vehicle(payload: dict):
    raw = str(payload.get("value", "")).strip()
    kind = payload.get("kind")
    if len(raw) < 5:
        return {"status": "invalid", "message": "Проверьте VIN или номер FRAME."}
    return {
        "status": "needs_provider",
        "message": "Автоматическое определение автомобиля пока не подключено: нужен подтверждённый источник VIN/FRAME-декодирования. Укажите данные автомобиля вручную.",
        "input_type": kind,
        "input": raw
    }

@app.get("/api/history")
def history():
    return {"items": recent_searches()}

@app.get("/api/rossko-status")
def rossko_status():
    try:
        RosskoClient.from_env()
        return {"configured": True, "live_enabled": False, "message": "Ключ найден, но API-контракт ещё не подтверждён. Живой поиск не включён."}
    except RosskoNotConfigured as e:
        return {"configured": False, "live_enabled": False, "message": str(e)}

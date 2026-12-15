from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from typing import Optional
from database import init_db, save_search, recent_searches
from search import demo_search
from rossko import RosskoClient, RosskoNotConfigured

app = FastAPI(title="Ремзона — ИИ-подборщик запчастей", version="0.1.0")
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

@app.get("/", response_class=HTMLResponse)
def home():
    with open("static/index.html", encoding="utf-8") as f:
        return f.read()

@app.get("/api/health")
def health():
    return {"status": "ok", "mode": "demo", "rossko_configured": False}

@app.post("/api/search")
def search(req: SearchRequest):
    # First iteration deliberately uses clearly-labelled demo data.
    # Real ROSSKO integration is enabled only after its exact API contract is confirmed.
    results = demo_search(req.query_type, req.query, req.make)
    save_search(req.query_type, req.query, req.make, len(results))
    return {
        "mode": "demo",
        "notice": "Демонстрационные данные. Это не ответ ROSSKO и не подтверждение наличия.",
        "results": results
    }

@app.get("/api/history")
def history():
    return {"items": recent_searches()}

@app.get("/api/rossko-status")
def rossko_status():
    try:
        RosskoClient.from_env()
        return {"configured": True, "message": "Переменные доступа обнаружены; требуется проверка API-контракта."}
    except RosskoNotConfigured as e:
        return {"configured": False, "message": str(e)}

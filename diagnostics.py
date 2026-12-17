import hmac
import os

from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from rossko import RosskoClient, RosskoNotConfigured, RosskoAPIError
from solocatalog import (
    SoloCatalogClient,
    SoloCatalogNotConfigured,
    SoloCatalogAPIError,
)


router = APIRouter()


class RosskoDiagnosticRequest(BaseModel):
    query: str = Field(min_length=2, max_length=120)
    query_type: str = Field(default="oem")


class SoloCatalogDiagnosticRequest(BaseModel):
    vehicle_ref: str = Field(min_length=5, max_length=40)
    query: str = Field(min_length=2, max_length=80)


PAGE = """
<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Диагностика ROSSKO — Ремзона</title>
<style>
body{font-family:Arial,sans-serif;background:#111827;color:#f3f4f6;
padding:16px;max-width:800px;margin:auto}
input,select,button{box-sizing:border-box;width:100%;padding:13px;
margin:7px 0;border-radius:8px;border:1px solid #475569;font-size:16px}
input,select{background:#1f2937;color:white}
button{background:#2563eb;color:white;border:0;font-weight:bold}
pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#030712;
padding:12px;border-radius:8px;font-size:13px}
</style>
</head>
<body>
<h2>Диагностика ROSSKO</h2>
<p>Введите OEM или название детали и диагностический токен.</p>
<input id="token" type="password" placeholder="Диагностический токен">
<select id="type">
<option value="oem">Поиск по OEM</option>
<option value="name">Поиск по названию</option>
</select>
<input id="query" placeholder="Например, 04152-31090">
<button onclick="runSearch()">Выполнить поиск</button>
<pre id="result">Здесь появится ответ ROSSKO.</pre>
<script>
async function runSearch(){
 const output=document.getElementById("result");
 output.textContent="Выполняется запрос...";
 try{
  const response=await fetch("/api/diagnostics/rossko",{
   method:"POST",
   headers:{
    "Content-Type":"application/json",
    "X-Diagnostic-Token":document.getElementById("token").value
   },
   body:JSON.stringify({
    query:document.getElementById("query").value,
    query_type:document.getElementById("type").value
   })
  });
  const data=await response.json();
  output.textContent=JSON.stringify(data,null,2);
 }catch(error){
  output.textContent="Ошибка соединения: "+error.message;
 }
}
</script>
</body>
</html>
"""


def _check_diagnostic_token(token):
    expected_token = os.getenv("SOLOCATALOG_DIAGNOSTIC_TOKEN")

    if not expected_token:
        raise HTTPException(
            status_code=503,
            detail="Диагностический токен не настроен в Render.",
        )

    if (
        not token
        or not hmac.compare_digest(token, expected_token)
    ):
        raise HTTPException(
            status_code=403,
            detail="Доступ запрещён.",
        )



SOLOCATALOG_PAGE = """
<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Диагностика SoloCatalog — Ремзона</title>
<style>
body{font-family:Arial,sans-serif;background:#111827;color:#f3f4f6;padding:16px;max-width:800px;margin:auto}
input,button{box-sizing:border-box;width:100%;padding:13px;margin:7px 0;border-radius:8px;border:1px solid #475569;font-size:16px}
input{background:#1f2937;color:white}button{background:#2563eb;color:white;border:0;font-weight:bold}
pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#030712;padding:12px;border-radius:8px;font-size:13px}
</style>
</head>
<body>
<h2>Диагностика SoloCatalog</h2>
<p>Автоматический поиск OEM по VIN/FRAME и названию. Схемы и рисунки не загружаются.</p>
<input id="token" type="password" placeholder="Диагностический токен">
<input id="vehicle" autocomplete="off" placeholder="VIN или FRAME">
<input id="query" autocomplete="off" placeholder="Название детали, например масляный фильтр">
<button onclick="runSearch()">Найти OEM по автомобилю</button>
<pre id="result">Здесь появится ответ каталога.</pre>
<script>
async function runSearch(){
 const output=document.getElementById("result");
 output.textContent="Выполняется автоматический поиск...";
 try{
  const response=await fetch("/api/diagnostics/solocatalog",{
   method:"POST",
   headers:{"Content-Type":"application/json","X-Diagnostic-Token":document.getElementById("token").value},
   body:JSON.stringify({vehicle_ref:document.getElementById("vehicle").value,query:document.getElementById("query").value})
  });
  const data=await response.json();
  output.textContent=JSON.stringify(data,null,2);
 }catch(error){output.textContent="Ошибка соединения: "+error.message;}
}
</script>
</body>
</html>
"""


@router.get("/diagnostics/rossko", response_class=HTMLResponse)
def rossko_diagnostic_page():
    return PAGE


@router.post("/api/diagnostics/rossko")
def rossko_diagnostic_search(
    request: RosskoDiagnosticRequest,
    x_diagnostic_token: str | None = Header(
        default=None,
        alias="X-Diagnostic-Token",
    ),
):
    _check_diagnostic_token(x_diagnostic_token)

    try:
        client = RosskoClient.from_env()
        results = client.search(
            request.query.strip(),
            query_type=request.query_type,
        )

        return {
            "status": "ok",
            "source": "ROSSKO",
            "query": request.query,
            "query_type": request.query_type,
            "total": len(results),
            "results": results,
        }

    except RosskoNotConfigured:
        raise HTTPException(
            status_code=503,
            detail="Ключи ROSSKO не настроены.",
        )
    except (RosskoAPIError, ValueError) as error:
        raise HTTPException(
            status_code=502,
            detail=str(error),
        )
    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Внутренняя ошибка диагностики.",
        )


@router.post("/api/diagnostics/solocatalog")
def solocatalog_diagnostic_search(
    request: SoloCatalogDiagnosticRequest,
    x_diagnostic_token: str | None = Header(
        default=None,
        alias="X-Diagnostic-Token",
    ),
):
    _check_diagnostic_token(x_diagnostic_token)

    try:
        client = SoloCatalogClient.from_env()
        return client.search_parts(
            request.vehicle_ref,
            request.query,
            lang="ru",
        )

    except SoloCatalogNotConfigured:
        raise HTTPException(
            status_code=503,
            detail="Ключ SoloCatalog не настроен.",
        )
    except ValueError as error:
        raise HTTPException(
            status_code=422,
            detail=str(error),
        )
    except SoloCatalogAPIError as error:
        raise HTTPException(
            status_code=error.status_code or 502,
            detail={
                "message": str(error),
                "quota": error.quota,
            },
        )
    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Внутренняя ошибка диагностики SoloCatalog.",
        )


@router.get("/diagnostics/solocatalog", response_class=HTMLResponse)
def solocatalog_diagnostic_page():
    return SOLOCATALOG_PAGE

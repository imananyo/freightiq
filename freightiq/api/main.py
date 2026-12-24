"""FreightIQ backend: REST API under /api and the web app at /.

Run:  uvicorn freightiq.api.main:app --port 8600   ->  http://localhost:8600
"""
from __future__ import annotations

import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

import time as _time

from fastapi import APIRouter, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .. import cache, db
from ..agent import copilot
from ..agent import tools as T
from ..config import ROOT
from . import auth, jobs, views

WEB = ROOT / "web"

app = FastAPI(title="FreightIQ API", version="0.2.0",
              description="Freight optimisation intelligence: warehouse, OR solvers, ML and a tool-calling copilot.")
api = APIRouter(prefix="/api")
jobs.recover()


@app.middleware("http")
async def require_login(request: Request, call_next):
    path = request.url.path
    if auth.required() and path.startswith("/api") and path not in auth.OPEN_PATHS:
        if not auth.valid(request.cookies.get(auth.COOKIE)):
            return JSONResponse({"detail": "Please sign in."}, status_code=401)
    if auth.required() and path in ("/docs", "/redoc", "/openapi.json") and not auth.valid(request.cookies.get(auth.COOKIE)):
        return JSONResponse({"detail": "Please sign in at / first."}, status_code=401)
    return await call_next(request)


def _wrap(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except (KeyError, ValueError) as e:
        raise HTTPException(400, str(e).strip("'\"")) from e
    except FileNotFoundError as e:
        raise HTTPException(503, str(e)) from e


def _tomorrow() -> str:
    return f"{date.today() + timedelta(days=1)}T08:00"


# ------------------------------------------------------------------ session

class LoginRequest(BaseModel):
    password: str = Field(min_length=1, max_length=200)


@api.get("/session")
def session(request: Request):
    return {"auth_required": auth.required(), "signed_in": (not auth.required()) or auth.valid(request.cookies.get(auth.COOKIE))}


@api.post("/login")
def login(req: LoginRequest, response: Response):
    if not auth.required():
        return {"signed_in": True}
    if not auth.check_password(req.password):
        _time.sleep(1.0)  # slow down guessing
        raise HTTPException(401, "Wrong password.")
    response.set_cookie(auth.COOKIE, auth.make_token(), max_age=auth.TTL_S, httponly=True, samesite="strict")
    return {"signed_in": True}


@api.post("/logout")
def logout(response: Response):
    response.delete_cookie(auth.COOKIE)
    return {"signed_in": False}


# ------------------------------------------------------------------ status & reference

@api.get("/health")
def health():
    return {"status": "ok", "warehouse": db.warehouse_ready(), "claude_credentials": copilot.has_claude_credentials(),
            "building": jobs.running("pipeline")}


@api.get("/meta")
def meta():
    return {**views.meta(), "building": jobs.running("pipeline")}


@api.get("/stations")
def stations():
    return _wrap(views.stations)


@api.get("/segments")
def segments():
    return _wrap(views.segments)


@api.get("/stations/{code}/near")
def stations_near(code: str, radius_km: float = 200.0):
    return _wrap(T.stations_near, station=code, radius_km=radius_km)


# ------------------------------------------------------------------ analytics

@api.get("/overview")
def overview():
    return _wrap(views.overview)


@api.get("/kpis")
def kpis():
    return _wrap(T.network_kpis)


@api.get("/predict/delay")
def predict_delay(origin: str, destination: str, departure: str | None = None, commodity: str = "Coal",
                  tons: float = 3500.0, weather: float | None = None, congestion: float | None = None):
    if origin.upper() == destination.upper():
        raise HTTPException(400, "Origin and destination must differ.")
    return _wrap(views.delay_detail, origin, destination, departure or _tomorrow(), commodity, tons, weather, congestion)


@api.get("/route")
def route(origin: str, destination: str, departure: str | None = None, commodity: str = "Coal", tons: float = 3500.0):
    if origin.upper() == destination.upper():
        raise HTTPException(400, "Origin and destination must differ.")
    return _wrap(views.route_detail, origin, destination, departure or _tomorrow(), commodity, tons)


@api.get("/forecast")
def forecast(commodity: str = "All", days: int = 28, model: str = "best", backtest: bool = True):
    if model not in ("best", "sarimax", "lightgbm", "seasonal_naive"):
        raise HTTPException(400, "model must be best, sarimax, lightgbm or seasonal_naive")
    return _wrap(views.forecast_detail, commodity, max(1, min(days, 28)), model, backtest)


@api.get("/network/bottlenecks")
def bottlenecks(top_n: int = 12):
    return _wrap(views.bottlenecks, top_n)


class ClosureRequest(BaseModel):
    stations: list[str] | None = None
    segments: list[list[str]] | None = None


@api.post("/network/what-if")
def what_if(req: ClosureRequest):
    if not req.stations and not req.segments:
        raise HTTPException(400, "Close at least one station or segment.")
    return _wrap(views.what_if, req.stations, req.segments)


@api.get("/assets")
def assets():
    return _wrap(views.assets)


# ------------------------------------------------------------------ optimisation (background jobs)

class AssignRequest(BaseModel):
    max_indents: int = Field(60, ge=1, le=120)
    use_ml_costs: bool = True
    regions: list[str] | None = None
    time_limit: int = Field(20, ge=2, le=120)


@api.post("/optimize/assign", status_code=202)
def optimize_assign(req: AssignRequest):
    return {"job_id": jobs.submit("assign", views.allocation, req.max_indents, req.use_ml_costs, req.regions,
                                  req.time_limit)}


class ConsolidateRequest(BaseModel):
    depot: str
    stops: dict[str, float]
    rake_capacity_tons: float = Field(3800.0, gt=0)
    rakes: int = Field(3, ge=1, le=20)
    risk_aware: bool = True


def _consolidate(req: ConsolidateRequest):
    from ..optim import routing
    from .views import _clean
    stops = {k.upper(): v for k, v in req.stops.items() if k.upper() != req.depot.upper() and v > 0}
    if not stops:
        raise ValueError("Add at least one pickup stop other than the depot.")
    return _clean(routing.consolidate(req.depot, stops, req.rake_capacity_tons, req.rakes, risk_aware=req.risk_aware))


@api.post("/optimize/consolidate", status_code=202)
def optimize_consolidate(req: ConsolidateRequest):
    return {"job_id": jobs.submit("consolidate", _consolidate, req)}


@api.get("/jobs")
def list_jobs():
    return jobs.list_jobs()


@api.get("/jobs/{job_id}")
def job(job_id: str):
    j = jobs.get(job_id)
    if not j:
        raise HTTPException(404, "unknown job")
    return j


# ------------------------------------------------------------------ copilot

class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    backend: str = "auto"
    history: list[dict] = []
    context: dict | None = None
    force_tool: str | None = None


@api.post("/agent/chat")
def chat(req: ChatRequest):
    if req.backend not in ("auto", "claude", "ml", "keyword", "offline"):
        raise HTTPException(400, "backend must be auto, claude, ml or keyword")
    hist = [{"role": m["role"], "content": str(m["content"])} for m in req.history[-12:]
            if m.get("role") in ("user", "assistant") and m.get("content")]
    r = copilot.ask(req.question, history=hist, backend=req.backend, context=req.context,
                     force_tool=req.force_tool)
    return {"answer": r.text, "backend": r.backend, "error": r.error, "context": r.context,
            "suggestions": r.suggestions, "confidence": r.confidence,
            "tool_calls": [{"tool": c["tool"], "input": c["input"], "ok": c["ok"]} for c in r.tool_calls]}


# ------------------------------------------------------------------ evaluation, pipeline, SQL

@api.get("/eval")
def eval_report():
    return views.eval_report() or {}


def _run_eval(log):
    log("Running optimisation, ML and copilot evaluation...")
    out = subprocess.run([sys.executable, "-m", "freightiq.eval.run_eval"], cwd=ROOT, capture_output=True, text=True)
    if out.returncode != 0:
        raise RuntimeError(out.stderr[-2000:])
    log("Done.")
    return views.eval_report()


@api.post("/eval/run", status_code=202)
def run_eval():
    if jobs.running("eval"):
        raise HTTPException(409, "An evaluation is already running.")
    return {"job_id": jobs.submit("eval", _run_eval, with_log=True)}


@api.get("/pipeline")
def pipeline_summary():
    return views.pipeline_summary() or {}


class BuildRequest(BaseModel):
    shipments: int = Field(60_000, ge=2_000, le=1_000_000)
    days: int = Field(730, ge=200, le=730)
    seed: int = Field(7, ge=0, le=99_999)


def _build(req: BuildRequest, log):
    from .. import pipeline
    res = pipeline.run(req.shipments, req.days, req.seed, train=True, log=log)
    cache.clear_all()
    return {"rows": res["rows"], "seconds_total": res["seconds_total"]}


@api.post("/pipeline/build", status_code=202)
def build(req: BuildRequest):
    if jobs.running("pipeline"):
        raise HTTPException(409, "A build is already running.")
    return {"job_id": jobs.submit("pipeline", _build, req, with_log=True)}


class SqlRequest(BaseModel):
    sql: str = Field(min_length=1, max_length=5000)


@api.post("/sql")
def sql(req: SqlRequest):
    return _wrap(T.run_sql, sql=req.sql)


app.include_router(api)

# ------------------------------------------------------------------ web app
if WEB.exists():
    app.mount("/static", StaticFiles(directory=WEB), name="static")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})

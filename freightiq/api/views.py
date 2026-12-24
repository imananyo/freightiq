"""Data shaped for the web UI. Every function returns JSON-ready dicts."""
from __future__ import annotations

import json

import joblib
import numpy as np
import pandas as pd

from .. import db
from ..agent.tools import _clean
from ..config import ARTIFACTS
from ..data.reference import COMMODITIES
from ..ml import delay, demand, maintenance
from ..network import graph as gr
from ..optim import assignment, routing


def meta() -> dict:
    from ..agent.copilot import has_claude_credentials
    from ..config import LLM_MODEL
    summary = {}
    p = ARTIFACTS / "pipeline_summary.json"
    if p.exists():
        s = json.loads(p.read_text())
        summary = {"rows": s.get("rows"), "seconds_total": s.get("seconds_total"), "seed": s.get("seed"),
                   "shipments_requested": s.get("shipments_requested"), "days": s.get("days"),
                   "tests_passed": sum(t["passed"] for t in s.get("tests", [])), "tests_total": len(s.get("tests", []))}
    ready = db.warehouse_ready()
    data_range = None
    if ready:
        r = db.query("SELECT min(booked_date) lo, max(booked_date) hi FROM marts.fct_shipment").iloc[0]
        data_range = [str(r.lo)[:10], str(r.hi)[:10]]
    from ..agent import intent
    from . import auth
    return {"warehouse_ready": ready, "models_ready": delay.MODEL_PATH.exists(), "auth_required": auth.required(),
            "intent_model": intent.load()["metrics"] if ready else None,
            "claude_available": has_claude_credentials(), "llm_model": LLM_MODEL,
            "commodities": list(COMMODITIES), "regions": ["North", "East", "NorthEast", "Central", "West", "South"],
            "build": summary, "data_range": data_range}


def stations() -> list[dict]:
    df = db.query("""SELECT s.station_code code, s.station_name name, s.region, CAST(s.latitude AS DOUBLE) lat,
                            CAST(s.longitude AS DOUBLE) lon, s.role, CAST(s.max_daily_capacity_tons AS DOUBLE) capacity,
                            coalesce(sum(d.tons), 0) tons, coalesce(avg(d.delay_rate), 0) delay_rate,
                            coalesce(avg(d.avg_congestion), 0) congestion
                     FROM marts.dim_station s LEFT JOIN marts.mart_station_daily d ON d.station_id = s.station_id
                     GROUP BY ALL ORDER BY s.station_code""")
    return _clean(df)


def segments() -> list[dict]:
    df = db.query("""SELECT p.segment_id, p.origin_code origin, p.destination_code destination, p.corridor,
                            p.legs, p.tons, p.delay_rate, p.avg_delay_minutes, p.avg_congestion,
                            CAST(s.distance_km AS DOUBLE) km, CAST(s.base_transit_hours AS DOUBLE) AS "hours"
                     FROM marts.mart_segment_performance p JOIN marts.dim_route_segment s USING (segment_id)""")
    return _clean(df)


def overview() -> dict:
    k = db.query("SELECT * FROM marts.mart_kpi_monthly WHERE days_covered >= 28 ORDER BY year_month")
    com = db.query("""SELECT strftime(date_trunc('month', date_key), '%Y-%m') m, commodity, sum(tons) tons
                      FROM marts.mart_commodity_daily
                      WHERE date_trunc('month', date_key) IN (SELECT date_trunc('month', date_key)
                            FROM marts.mart_commodity_daily GROUP BY 1 HAVING count(DISTINCT date_key) >= 28)
                      GROUP BY 1, 2 ORDER BY 1""")
    cor = db.query("""SELECT corridor, sum(legs) legs, sum(tons) tons, sum(delay_rate * legs) / sum(legs) delay_rate,
                             sum(avg_delay_minutes * legs) / sum(legs) avg_delay_min, avg(avg_congestion) congestion
                      FROM marts.mart_corridor_daily
                      WHERE date_key >= (SELECT max(date_key) - INTERVAL 90 DAY FROM marts.mart_corridor_daily)
                      GROUP BY 1 ORDER BY tons DESC""")
    weekly = db.query("""SELECT date_trunc('week', date_key) wk, avg(is_delayed::INT) delay_rate, avg(weather_severity) weather,
                                avg(congestion_index) congestion
                         FROM marts.fct_shipment_leg GROUP BY 1 HAVING count(DISTINCT date_key) = 7 ORDER BY 1""")
    weekly["wk"] = weekly.wk.astype(str).str[:10]
    tot = db.query("""SELECT count(*) shipments, sum(tons) tons, avg(on_time::INT) on_time_rate,
                             avg(total_delay_minutes) avg_delay_min, sum(freight_cost_inr) cost_inr
                      FROM marts.fct_shipment""").iloc[0].to_dict()
    return _clean({"monthly": k, "commodity_monthly": com, "corridors": cor, "weekly": weekly, "all_time": tot})


def delay_detail(origin: str, destination: str, departure: str, commodity: str, tons: float,
                 weather: float | None, congestion: float | None) -> dict:
    g = gr.graph()
    path = gr.shortest(gr.code_to_id(origin), gr.code_to_id(destination), g=g)
    summ = gr.path_summary(g, path)
    sc = delay.score_path(summ["segment_ids"], pd.Timestamp(departure), commodity, tons,
                          weather_override=weather, congestion_override=congestion)
    legs = sc["legs"]
    legs["origin"] = legs.origin_station_id.map(gr.id_to_code)
    legs["destination"] = legs.destination_station_id.map(gr.id_to_code)
    legs = legs[["origin", "destination", "corridor", "distance_km", "base_transit_hours", "weather_severity",
                 "congestion_index", "p_delay", "delay_if_late_min", "expected_delay_min", "eta_hours"]]
    m = delay.load_models()["metrics"]
    out = {**summ, "departure": departure, "commodity": commodity, "tons": tons,
           "p_any_delay": sc["p_any_delay"], "p_late_arrival": sc["p_late_arrival"], "delay_p90_min": sc["delay_p90_min"],
           "expected_delay_min": sc["expected_delay_min"],
           "eta_hours": sc["eta_hours"], "scheduled_hours": sc["base_hours"],
           "model": {"feature_importance": m["feature_importance"], "classifier": m["delay_classifier"],
                     "eta": m["eta_hours"], "split": m["split"]}}
    out = _clean(out)
    out["legs"] = _clean(legs)
    return out


def route_detail(origin, destination, departure, commodity, tons) -> dict:
    r = routing.plan_route(origin, destination, departure, commodity, tons)
    alts = [{k: v for k, v in a.items() if k != "legs"} for a in r["alternatives"]]
    return _clean({"fastest": {k: v for k, v in r["fastest"].items() if k != "legs"},
                   "recommended": {k: v for k, v in r["recommended"].items() if k != "legs"},
                   "alternatives": alts, "departure": r["departure"]})


def allocation(max_indents: int, use_ml: bool, regions: list[str] | None, time_limit: int) -> dict:
    r = assignment.run(max_indents=max_indents, use_ml=use_ml, regions=regions or None, time_limit=time_limit)
    out = {"summary": r["summary"].to_dict(orient="records"), "plan": r["plan"], "best_solver": r["best_solver"],
           "use_ml": use_ml, "lp_bound": r["lp_bound"], "indents": len(r["indents"]),
           "rakes_available": len(r["rakes"])}
    if use_ml:
        naive = assignment.run(max_indents=max_indents, use_ml=False, regions=regions or None,
                               solvers=("cbc",), time_limit=time_limit)
        out["distance_only"] = naive["summary"].to_dict(orient="records")[0]
        out["distance_only_plan"] = naive["plan"]
    return _clean(out)


def forecast_detail(commodity: str, days: int, model: str, backtest: bool) -> dict:
    y = demand.series(commodity)
    requested = model
    model = demand.resolve_model(commodity, model)
    fc = demand.MODELS[model](y, days)
    b = ratios = None
    if backtest:
        b, ratios = demand.backtest(y, return_ratios=True)
    if "lo" not in fc and ratios is not None and len(ratios[model]) >= 20:
        # empirical 80% interval from this model's own backtest errors
        lo_r, hi_r = np.quantile(ratios[model], [0.1, 0.9])
        fc["lo"], fc["hi"] = fc.yhat * lo_r, fc.yhat * hi_r
    hist = y.iloc[-180:]
    out = {"commodity": commodity, "model": model, "requested_model": requested,
           "interval": "model" if model == "sarimax" else ("backtest errors" if "lo" in fc else None), "horizon": days,
           "history": [{"date": str(d.date()), "tons": float(v)} for d, v in hist.items()],
           "forecast": [{"date": str(d.date()), "yhat": float(r.yhat),
                         "lo": float(r.lo) if "lo" in fc else None, "hi": float(r.hi) if "hi" in fc else None}
                        for d, r in fc.iterrows()],
           "forecast_total": float(fc.yhat.sum()), "last_period_actual": float(y.iloc[-days:].sum()),
           "same_period_last_year": float(y.iloc[-365:-365 + days].sum()) if len(y) > 365 else None}
    if b is not None:
        out["backtest"] = _clean(b)
        out["backtest_summary"] = _clean(b.groupby("model").agg(wape=("wape", "mean"), bias_pct=("bias_pct", "mean"))
                                         .reset_index().sort_values("wape"))
    return _clean(out)


def bottlenecks(top_n: int) -> list[dict]:
    return _clean(gr.bottlenecks(top_n))


def what_if(stations_closed, segments_closed) -> dict:
    r = gr.what_if_closure(stations_closed, [tuple(s) for s in (segments_closed or [])])
    d = r.pop("detail")
    r["affected"] = d[d.status != "unaffected"][["origin", "destination", "tons", "base_hours", "new_hours",
                                                 "extra_hours", "status"]]
    return _clean(r)


def assets() -> dict:
    r = maintenance.rake_risk().copy()
    st = gr.stations().set_index("station_id").station_code
    r["station"] = r.current_station_id.map(st)
    mets = joblib.load(maintenance.MODEL_PATH)["metrics"] if maintenance.MODEL_PATH.exists() else None
    hist, edges = np.histogram(r.failure_risk_30d, bins=20, range=(0, 1))
    return _clean({"rakes": r.drop(columns=["current_station_id"]).sort_values("failure_risk_30d", ascending=False),
                   "histogram": {"counts": hist.tolist(), "edges": edges.tolist()}, "metrics": mets,
                   "by_type": r.groupby("wagon_type").failure_risk_30d.agg(["mean", "count"]).reset_index()})


def eval_report() -> dict | None:
    p = ARTIFACTS / "eval_report.json"
    return json.loads(p.read_text()) if p.exists() else None


def pipeline_summary() -> dict | None:
    p = ARTIFACTS / "pipeline_summary.json"
    return json.loads(p.read_text()) if p.exists() else None

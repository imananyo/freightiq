"""Typed tool functions exposed to the copilot (and the API).

Every tool returns JSON-serialisable data, so the same functions back the
LLM agent, the offline router and the FastAPI endpoints.
"""
from __future__ import annotations

import json
from datetime import date, timedelta

import numpy as np
import pandas as pd

from .. import db
from ..ml import delay, demand, maintenance
from ..network import graph as gr
from ..optim import assignment, routing


def _clean(obj):
    if isinstance(obj, pd.DataFrame):
        return json.loads(obj.to_json(orient="records", date_format="iso"))
    if isinstance(obj, dict):
        return {k: _clean(v) for k, v in obj.items() if k != "legs"}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if isinstance(obj, (np.floating, float)):
        return None if not np.isfinite(obj) else round(float(obj), 4)
    if isinstance(obj, np.integer):
        return int(obj)
    return obj


def network_kpis() -> dict:
    """Headline KPIs: volumes, on-time rate, delay, the latest month vs the one before."""
    k = db.query("SELECT * FROM marts.mart_kpi_monthly WHERE days_covered >= 28 ORDER BY year_month")
    tot = db.query("""SELECT count(*) shipments, sum(tons) tons, avg(on_time::INT) on_time_rate,
                             avg(total_delay_minutes) avg_delay_min, sum(freight_cost_inr) cost_inr
                      FROM marts.fct_shipment""").iloc[0]
    worst = db.query("""SELECT corridor, sum(legs) legs, sum(delay_rate*legs)/sum(legs) delay_rate
                        FROM marts.mart_corridor_daily WHERE date_key >= (SELECT max(date_key) - 30 FROM marts.mart_corridor_daily)
                        GROUP BY 1 HAVING sum(legs) > 20 ORDER BY delay_rate DESC LIMIT 3""")
    last, prev = k.iloc[-1], k.iloc[-2]
    return _clean({"all_time": tot.to_dict(), "latest_month": last.to_dict(), "previous_month": prev.to_dict(),
                   "worst_corridors_last_30d": worst})


def predict_delay(origin: str, destination: str, departure: str | None = None, commodity: str = "Coal",
                  tons: float = 3500.0) -> dict:
    """Delay probability, expected delay and ETA for a shipment on the fastest route."""
    dep = pd.Timestamp(departure) if departure else pd.Timestamp(date.today() + timedelta(days=1)) + pd.Timedelta(hours=8)
    o, d = gr.code_to_id(origin), gr.code_to_id(destination)
    g = gr.graph()
    path = gr.shortest(o, d, g=g)
    summ = gr.path_summary(g, path)
    sc = delay.score_path(summ["segment_ids"], dep, commodity, tons)
    worst = sc["legs"].sort_values("expected_delay_min", ascending=False).head(3)
    return _clean({**summ, "departure": str(dep), "commodity": commodity,
                   "p_any_delay": sc["p_any_delay"], "p_late_arrival": sc["p_late_arrival"],
                   "delay_p90_min": sc["delay_p90_min"], "expected_delay_min": sc["expected_delay_min"],
                   "eta_hours": sc["eta_hours"], "scheduled_hours": sc["base_hours"],
                   "riskiest_legs": [{"from": gr.id_to_code(r.origin_station_id), "to": gr.id_to_code(r.destination_station_id),
                                      "p_delay": r.p_delay, "expected_delay_min": r.expected_delay_min}
                                     for r in worst.itertuples()]})


def plan_route(origin: str, destination: str, departure: str | None = None, commodity: str = "Coal",
               tons: float = 3500.0) -> dict:
    """Shortest-running-time path vs the recommended (risk-aware, lowest predicted ETA) path."""
    dep = departure or str(pd.Timestamp(date.today() + timedelta(days=1)) + pd.Timedelta(hours=8))
    r = routing.plan_route(origin, destination, dep, commodity, tons)
    return _clean({"fastest_running_time": r["fastest"], "recommended": r["recommended"],
                   "alternatives_considered": len(r["alternatives"])})


def assign_rakes(max_indents: int = 60, use_ml_costs: bool = True, region: str | None = None) -> dict:
    """Solve the rake-to-indent assignment (CBC, CP-SAT and greedy) and return the best plan."""
    r = assignment.run(max_indents=max_indents, use_ml=use_ml_costs, regions=[region] if region else None)
    plan = r["plan"]
    return _clean({"best_solver": r["best_solver"], "solver_comparison": r["summary"],
                   "assigned": int((plan.status == "ASSIGNED").sum()), "unserved": int((plan.status == "UNSERVED").sum()),
                   "total_deadhead_km": float(plan.deadhead_km.fillna(0).sum()),
                   "plan_preview": plan.head(15)})


def consolidate_pickups(depot: str, stops: dict[str, float], rake_capacity_tons: float = 3800.0,
                        rakes: int = 3) -> dict:
    """Multi-stop consolidation (capacitated vehicle routing) from a depot."""
    return _clean(routing.consolidate(depot, stops, rake_capacity_tons, rakes))


def find_bottlenecks(top_n: int = 8) -> dict:
    """Most critical stations by weighted betweenness, traffic and delay pressure."""
    return _clean({"stations": gr.bottlenecks(top_n)[["station_code", "station_name", "region", "betweenness",
                                                      "hist_tons", "delay_rate", "criticality"]]})


def what_if_closure(stations: list[str] | None = None, segments: list[list[str]] | None = None) -> dict:
    """Impact of closing stations or segments on the top 300 origin-destination flows."""
    r = gr.what_if_closure(stations, [tuple(s) for s in (segments or [])])
    detail = r.pop("detail")
    r["most_affected_flows"] = detail[detail.status != "unaffected"].head(10)[
        ["origin", "destination", "tons", "base_hours", "new_hours", "extra_hours", "status"]]
    return _clean(r)


def forecast_demand(commodity: str = "All", days: int = 28, model: str = "best") -> dict:
    """Daily tonnage forecast for a commodity (or All). model="best" picks the lowest-backtest-error model."""
    days = int(min(max(days, 1), 28))
    model = demand.resolve_model(commodity, model)
    fc = demand.forecast(commodity, days, model)
    hist = demand.series(commodity)
    return _clean({"commodity": commodity, "model": model, "horizon_days": days,
                   "forecast_total_tons": float(fc.yhat.sum()),
                   "same_period_last_year_tons": float(hist.iloc[-365:-365 + days].sum()) if len(hist) > 365 else None,
                   "last_28d_actual_tons": float(hist.iloc[-28:].sum()),
                   "daily": fc.reset_index(names="date").assign(date=lambda d: d.date.dt.date.astype(str)).head(days)})


def rake_health(top_n: int = 10, station: str | None = None) -> dict:
    """Rakes with the highest predicted 30-day failure risk."""
    r = maintenance.rake_risk()
    if station:
        r = r[r.current_station_id == gr.code_to_id(station)]
    top = r.sort_values("failure_risk_30d", ascending=False).head(top_n)
    return _clean({"fleet_mean_risk": float(maintenance.rake_risk().failure_risk_30d.mean()),
                   "high_risk_rakes_over_30pct": int((maintenance.rake_risk().failure_risk_30d > 0.3).sum()),
                   "rakes": top[["rake_code", "wagon_type", "status", "age_years", "km_since_maintenance",
                                 "condition_score", "failure_risk_30d"]]})


def stations_near(station: str, radius_km: float = 200.0) -> dict:
    """Stations within a radius of a station (great-circle distance)."""
    st = gr.stations().set_index("station_id").loc[gr.code_to_id(station)]
    return _clean({"center": st.station_code, "radius_km": radius_km,
                   "stations": gr.stations_within(float(st.latitude), float(st.longitude), radius_km)})


def run_sql(sql: str) -> dict:
    """Read-only SELECT on the warehouse (marts.* tables). Max 200 rows."""
    return _clean({"rows": db.safe_select(sql)})


SCHEMA_HINT = """Warehouse tables (DuckDB):
marts.fct_shipment_leg(leg_id, shipment_id, leg_seq, segment_id, date_key, commodity, wagon_type, corridor,
  origin_code, destination_code, origin_region, tons, distance_km, base_transit_hours, actual_transit_hours,
  weather_severity, congestion_index, delay_minutes, is_delayed, freight_cost_inr)
marts.fct_shipment(shipment_id, customer_id, commodity, origin_station_id, destination_station_id, tons,
  booked_date, route_km, total_delay_minutes, arrival_variance_hours, on_time, freight_cost_inr)
marts.dim_station(station_id, station_code, station_name, latitude, longitude, region, max_daily_capacity_tons)
marts.dim_route_segment(segment_id, origin_station_id, destination_station_id, corridor, distance_km, base_transit_hours)
marts.dim_rake(rake_id, rake_code, wagon_type, capacity_tons, current_station_id, status, age_years, condition_score)
marts.mart_corridor_daily(date_key, corridor, legs, tons, delay_rate, avg_delay_minutes)
marts.mart_commodity_daily(date_key, commodity, shipments, tons)
marts.mart_kpi_monthly(year_month, shipments, tons, on_time_rate, avg_delay_minutes, freight_cost_inr)"""

TOOLS = {f.__name__: f for f in [network_kpis, predict_delay, plan_route, assign_rakes, consolidate_pickups,
                                 find_bottlenecks, what_if_closure, forecast_demand, rake_health,
                                 stations_near, run_sql]}

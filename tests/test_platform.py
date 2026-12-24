import numpy as np
import pytest


def test_generator_is_causal_and_consistent():
    from freightiq.data.generator import GenConfig, generate
    t = generate(GenConfig(shipments=3000, days=200, seed=3))
    legs, seg = t["shipment_leg"], t["route_segment"]
    assert set(legs.segment_id) <= set(seg.segment_id)
    assert (legs.actual_arrival_ts > legs.actual_departure_ts).all()
    # legs chain: each leg departs from where the previous one arrived
    nxt = legs.groupby("shipment_id").origin_station_id.shift(-1).dropna()
    assert (legs.loc[nxt.index, "destination_station_id"] == nxt).all()
    # delay rises with weather and congestion (the simulator's causal structure)
    hi_w = legs.weather_severity > legs.weather_severity.quantile(0.8)
    lo_w = legs.weather_severity < legs.weather_severity.quantile(0.2)
    assert legs[hi_w].is_delayed.mean() > legs[lo_w].is_delayed.mean() + 0.05
    hi_c = legs.congestion_index > legs.congestion_index.quantile(0.8)
    lo_c = legs.congestion_index < legs.congestion_index.quantile(0.2)
    assert legs[hi_c].is_delayed.mean() > legs[lo_c].is_delayed.mean() + 0.05


def test_warehouse_schema_tests_pass(built):
    assert all(t["passed"] for t in built["tests"]), [t for t in built["tests"] if not t["passed"]]


def test_models_beat_baselines(built):
    d = built["ml"]["delay"]
    assert d["delay_classifier"]["lightgbm"]["auc"] > d["delay_classifier"]["baseline_segment_rate"]["auc"]
    assert d["eta_hours"]["model_mae"] < d["eta_hours"]["baseline_mae"]


def test_assignment_feasible_and_optimal(built):
    from freightiq.optim import assignment
    r = assignment.run(max_indents=40, use_ml=True, time_limit=20)
    s = r["summary"].set_index("solver")
    cbc, cps, greedy = (s.loc[k, "objective_inr"] for k in ("CBC (PuLP)", "CP-SAT (OR-Tools)", "Greedy heuristic"))
    assert abs(cbc - cps) <= 0.001 * cbc + len(r["indents"])  # CP-SAT rounds costs to whole rupees
    assert cbc <= greedy + 1
    plan = r["plan"]
    used = plan.rake.dropna()
    assert used.is_unique
    rk = r["rakes"].set_index("rake_code")
    for row in plan.dropna(subset=["rake"]).itertuples():
        ind = r["indents"][r["indents"].indent_id == row.indent_id].iloc[0]
        assert rk.loc[row.rake, "wagon_type"] == ind.wagon_type


def test_ml_costs_lower_expected_cost(built):
    from freightiq.optim import assignment
    ml = assignment.run(max_indents=40, use_ml=True, solvers=("cbc",))["summary"].iloc[0]
    naive = assignment.run(max_indents=40, use_ml=False, solvers=("cbc",))["summary"].iloc[0]
    assert ml["expected_cost_inr (ML model)"] <= naive["expected_cost_inr (ML model)"]


def test_cvrp_respects_capacity(built):
    from freightiq.optim import routing
    r = routing.consolidate("JNPT", {"PUNE": 1200, "SUR": 900, "BRC": 1500, "ADI": 1300}, 3000, 3, time_limit_s=2)
    assert all(rt["load_tons"] <= 3000 for rt in r["routes"])
    served = {s for rt in r["routes"] for s in rt["stops"][1:-1]}
    assert served | set(r["dropped_stops"]) == {"PUNE", "SUR", "BRC", "ADI"}
    assert all(rt["stops"][0] == "JNPT" and rt["stops"][-1] == "JNPT" for rt in r["routes"])


def test_route_and_network(built):
    from freightiq.network import graph as gr
    from freightiq.optim import routing
    r = routing.plan_route("DHN", "JNPT", "2026-07-20 08:00")
    assert r["recommended"]["eta_hours"] <= r["fastest"]["eta_hours"] + 1e-6
    b = gr.bottlenecks(5)
    assert len(b) == 5 and b.criticality.is_monotonic_decreasing
    w = gr.what_if_closure(station_codes=["DDU"])
    assert w["flows_checked"] > 0 and w["tons_affected"] > 0


def test_safe_select_blocks_writes(built):
    from freightiq import db
    assert len(db.safe_select("SELECT * FROM marts.dim_station")) > 0
    for bad in ["DROP TABLE marts.dim_station", "SELECT 1; DELETE FROM marts.dim_station",
                "SELECT * FROM read_csv('C:/secret.csv')", "COPY marts.dim_station TO 'x.csv'"]:
        with pytest.raises(ValueError):
            db.safe_select(bad)


@pytest.mark.parametrize("q,tool", [
    ("Will coal from DHN to JNPT be late?", "predict_delay"),
    ("Best route from KRBA to MAS", "plan_route"),
    ("Allocate rakes to 30 indents", "assign_rakes"),
    ("What if we close the segment between ET and NGP?", "what_if_closure"),
    ("Forecast cement demand for 14 days", "forecast_demand"),
    ("Which rakes might fail?", "rake_health"),
    ("Where are the bottlenecks?", "find_bottlenecks"),
])
def test_offline_router(built, q, tool):
    from freightiq.agent import copilot
    r = copilot.ask(q, backend="offline")
    assert r.tool_calls and r.tool_calls[0]["tool"] == tool and r.tool_calls[0]["ok"], r.tool_calls
    assert r.text and "couldn't" not in r.text


def test_api(built):
    import time
    from fastapi.testclient import TestClient
    from freightiq.api.main import app
    c = TestClient(app)
    assert c.get("/api/health").json()["warehouse"] is True
    assert c.get("/").status_code == 200 and "FreightIQ" in c.get("/").text
    assert c.get("/static/js/main.js").status_code == 200
    meta = c.get("/api/meta").json()
    assert meta["warehouse_ready"] and "Coal" in meta["commodities"]
    for path in ("/api/stations", "/api/segments", "/api/overview", "/api/assets", "/api/network/bottlenecks"):
        assert c.get(path).status_code == 200, path
    d = c.get("/api/predict/delay", params={"origin": "DHN", "destination": "HWH"})
    assert d.status_code == 200 and len(d.json()["legs"]) >= 1
    assert c.get("/api/predict/delay", params={"origin": "XXX", "destination": "HWH"}).status_code == 400
    assert c.get("/api/route", params={"origin": "DHN", "destination": "DHN"}).status_code == 400
    assert c.post("/api/network/what-if", json={"stations": ["DDU"]}).json()["flows_checked"] > 0
    assert c.post("/api/sql", json={"sql": "DELETE FROM marts.dim_station"}).status_code == 400
    ans = c.post("/api/agent/chat", json={"question": "Which stations are the biggest bottlenecks?", "backend": "offline"}).json()
    assert ans["tool_calls"][0]["tool"] == "find_bottlenecks"

    def job(path, body):
        jid = c.post(path, json=body).json()["job_id"]
        for _ in range(240):
            j = c.get(f"/api/jobs/{jid}").json()
            if j["status"] in ("done", "failed"):
                return j
            time.sleep(0.5)
        return j

    j = job("/api/optimize/assign", {"max_indents": 20, "time_limit": 10})
    assert j["status"] == "done", j.get("error")
    assert j["result"]["distance_only"] and len(j["result"]["plan"]) == 20
    j = job("/api/optimize/consolidate", {"depot": "JNPT", "stops": {"PUNE": 1200, "SUR": 900}, "rakes": 2})
    assert j["status"] == "done", j.get("error")
    assert j["result"]["routes"]

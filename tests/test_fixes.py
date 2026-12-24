"""Tests for the ML router, late-arrival probability, demand model choice, login, job persistence
and the warehouse rebuild swap."""
import threading
import time
from datetime import date

import numpy as np
import pytest


# ------------------------------------------------------------------ ML router (no warehouse needed)

def test_entity_extraction():
    from freightiq.agent import intent as I
    today = date(2026, 12, 25)  # a Friday
    assert [c for _, c in I.find_stations("dhanbaad to nhava sheva")] == ["DHN", "JNPT"]
    assert I.station_roles("to Delhi from Talcher", I.find_stations("to Delhi from Talcher")) == ("TLHR", "DLI")
    assert [c for _, c in I.find_stations("Mughalsarai, Vizag and Kolkata")] == ["DDU", "VSKP", "HWH"]
    assert I.find_stations("st is short for street") == []          # short codes only in capitals
    assert I.find_commodity("ship the urea") == "Fertilizer"
    assert I.find_commodity("boxes from Mundra") == "Containers"
    assert I.find_days("over the next two weeks") == 14
    assert I.find_departure("tomorrow at 6 pm", today) == "2026-12-26T18:00"
    assert I.find_departure("on 15 jan", today) == "2027-01-15T08:00"
    assert I.find_departure("next monday", today) == "2026-12-28T08:00"
    assert I.find_departure("how late is it", today) is None
    assert I.find_stop_loads("PUNE 1200t, SUR 900 tons", I.find_stations("PUNE 1200t, SUR 900 tons")) == {"PUNE": 1200.0, "SUR": 900.0}


def test_ml_router_beats_keyword_router_on_unseen_questions(built):
    from freightiq.eval.run_eval import eval_routers
    r = eval_routers()
    assert r["ml"]["arg_accuracy"] >= 0.75
    assert r["ml"]["arg_accuracy"] > r["keyword"]["arg_accuracy"] + 0.2
    assert r["ml"]["followup_accuracy"] >= 0.85


def test_router_followups_and_clarification():
    from freightiq.agent import intent as I
    r = I.route("best route from TLHR")
    assert "clarify" in r and r["partial"]["args"]["origin"] == "TLHR"
    r2 = I.route("to Delhi", {**r["partial"], "pending": True})
    assert r2["tool"] == "plan_route" and r2["args"]["destination"] == "DLI"
    r3 = I.route("and for cement?", {"tool": "predict_delay", "args": {"origin": "DHN", "destination": "JNPT", "commodity": "Coal"}})
    assert r3["args"] == {"origin": "DHN", "destination": "JNPT", "commodity": "Cement"}
    assert "clarify" in I.route("hello")
    forced = I.route("DHN JNPT", force="plan_route")
    assert forced["tool"] == "plan_route"


# ------------------------------------------------------------------ ML fixes

def test_late_arrival_probability_is_calibrated_and_informative():
    from freightiq.ml.delay import late_arrival_probability
    p = np.full(10, 0.35)
    mag = np.full(10, 120.0)
    p_any = 1 - np.prod(1 - p)
    p_late, p90 = late_arrival_probability(p, mag, planned_hours=60)
    assert p_late < p_any            # a single late leg rarely makes the whole trip late
    assert 0 < p_late < 1 and p90 > 0
    assert late_arrival_probability(p, mag * 3, 60)[0] > p_late   # bigger delays -> more late arrivals
    assert late_arrival_probability(p, mag, 200)[0] < p_late       # longer trips have more tolerance


def test_delay_scoring_and_best_forecast_model(built):
    from freightiq.agent import tools as T
    from freightiq.ml import demand
    r = T.predict_delay("DHN", "JNPT")
    assert 0 <= r["p_late_arrival"] <= r["p_any_delay"] + 1e-9
    best = demand.best_model("All")
    assert best in demand.MODELS
    assert demand.resolve_model("All", "best") == best
    f = T.forecast_demand("Coal", 14)
    assert f["model"] in demand.MODELS and f["forecast_total_tons"] > 0


def test_forecast_view_has_interval_for_every_model(built):
    from freightiq.api import views
    for m in ("lightgbm", "seasonal_naive", "sarimax"):
        f = views.forecast_detail("All", 14, m, backtest=True)
        assert f["forecast"][0]["lo"] is not None and f["forecast"][0]["lo"] <= f["forecast"][0]["yhat"] <= f["forecast"][0]["hi"]


# ------------------------------------------------------------------ platform fixes

def test_login_required_when_password_set(built, monkeypatch):
    from fastapi.testclient import TestClient
    from freightiq.api.main import app
    monkeypatch.setenv("FREIGHTIQ_PASSWORD", "s3cret-test")
    c = TestClient(app)
    assert c.get("/api/session").json() == {"auth_required": True, "signed_in": False}
    assert c.get("/api/stations").status_code == 401
    assert c.post("/api/login", json={"password": "wrong"}).status_code == 401
    assert c.post("/api/login", json={"password": "s3cret-test"}).status_code == 200
    assert c.get("/api/stations").status_code == 200
    c.post("/api/logout")
    c.cookies.clear()
    assert c.get("/api/stations").status_code == 401


def test_jobs_persist_and_interrupted_jobs_are_marked(built):
    from freightiq.api import jobs
    jid = jobs.submit("test", lambda: {"ok": 1})
    for _ in range(50):
        if jobs.get(jid)["status"] == "done":
            break
        time.sleep(0.05)
    jobs._jobs.pop(jid)                       # simulate a restart: memory is gone
    assert jobs.get(jid)["result"] == {"ok": 1}
    stuck = {"id": "stuck123", "kind": "test", "status": "running", "submitted": time.time(), "started": time.time(),
             "finished": None, "result": None, "error": None, "log": []}
    jobs._persist(stuck)
    assert jobs.recover() >= 1
    assert jobs.get("stuck123")["status"] == "interrupted"


def test_swap_waits_for_running_queries(tmp_path):
    from freightiq import db
    events = []
    target, new = tmp_path / "w.duckdb", tmp_path / "w.new"
    target.write_text("old")
    new.write_text("new")

    def reader():
        with db.LOCK.read():
            events.append("read-start")
            time.sleep(0.3)
            events.append("read-end")

    t = threading.Thread(target=reader)
    t.start()
    time.sleep(0.05)
    db.swap_in(new, target)
    events.append("swapped")
    t.join()
    assert events == ["read-start", "read-end", "swapped"]
    assert target.read_text() == "new"


def test_rebuild_through_api(built):
    from fastapi.testclient import TestClient
    from freightiq.api.main import app
    c = TestClient(app)
    before = c.get("/api/meta").json()["build"]["rows"]["shipment"]
    jid = c.post("/api/pipeline/build", json={"shipments": 3000, "days": 365, "seed": 5}).json()["job_id"]
    for _ in range(600):
        # keep querying while it builds: reads must keep working across the swap
        assert c.get("/api/stations").status_code == 200
        j = c.get(f"/api/jobs/{jid}").json()
        if j["status"] in ("done", "failed"):
            break
        time.sleep(0.3)
    assert j["status"] == "done", j["error"]
    after = c.get("/api/meta").json()["build"]["rows"]["shipment"]
    assert after != before and c.get("/api/overview").status_code == 200
    # restore the shared fixture's dataset for any later tests
    from freightiq import cache, pipeline
    pipeline.run(shipments=6000, days=400, seed=11, train=True, log=lambda *_: None)
    cache.clear_all()

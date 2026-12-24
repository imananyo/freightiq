import json

import pandas as pd
import streamlit as st

from common import page_setup, synthetic_note
from freightiq import db
from freightiq.config import ARTIFACTS

page_setup("Data & Pipeline")
st.title("Data and pipeline")
st.write("The simulator runs in two passes. First it builds the network, seasonal demand and planned schedules. "
         "Then it derives congestion from the planned load, joins regional weather, and draws transit times "
         "(Weibull) and delays (logistic probability in weather, congestion and distance; log-normal size), "
         "carrying actual times forward leg by leg. The output loads into DuckDB and runs through SQL layers "
         "(staging → intermediate → marts) with schema tests.")
st.latex(r"P(\text{delayed}) = \sigma(\beta_0 + \beta_1\,\text{weather} + \beta_2\,\text{congestion} + "
         r"\beta_3\,\text{distance} + \varepsilon)")

c = st.columns(3)
ships = c[0].select_slider("Shipments", [10_000, 30_000, 60_000, 150_000, 300_000, 600_000, 1_000_000], 60_000)
days = c[1].select_slider("Days of history", [365, 548, 730], 730)
seed = c[2].number_input("Seed", 0, 9999, 7)
st.caption("About 5.5 legs per shipment: 60k shipments ≈ 330k fact rows, 1M ≈ 5.5M. Large builds take several "
           "minutes and a few GB of RAM.")

if st.button("Build platform (generate → warehouse → tests → train)", type="primary"):
    from freightiq import pipeline
    log = st.empty()
    lines = []

    def emit(msg):
        lines.append(msg)
        log.code("\n".join(lines))

    with st.spinner("Building..."):
        pipeline.run(ships, days, int(seed), train=True, log=emit)
    st.cache_data.clear()
    for mod in ("freightiq.network.graph", "freightiq.ml.delay", "freightiq.ml.maintenance"):
        import importlib
        m = importlib.import_module(mod)
        for fn in ("stations", "segments", "load_models", "_context_tables", "rake_risk"):
            if hasattr(m, fn) and hasattr(getattr(m, fn), "cache_clear"):
                getattr(m, fn).cache_clear()
    st.success("Platform rebuilt.")

p = ARTIFACTS / "pipeline_summary.json"
if p.exists():
    s = json.loads(p.read_text())
    st.subheader("Last build")
    st.json({"rows": s.get("rows"), "seconds_total": s.get("seconds_total"), "seed": s.get("seed")}, expanded=False)
    c1, c2 = st.columns(2)
    c1.markdown("**Models**")
    c1.dataframe(pd.DataFrame(s.get("models", [])), hide_index=True, width="stretch")
    c2.markdown("**Schema tests**")
    c2.dataframe(pd.DataFrame(s.get("tests", [])), hide_index=True, width="stretch")

if db.warehouse_ready():
    st.subheader("Explore the warehouse")
    sql = st.text_area("Read-only SQL", "SELECT corridor, count(*) legs, avg(delay_minutes) avg_delay\n"
                                        "FROM marts.fct_shipment_leg GROUP BY 1 ORDER BY legs DESC")
    if st.button("Run query"):
        try:
            st.dataframe(db.safe_select(sql, 500), hide_index=True, width="stretch")
        except Exception as e:  # noqa: BLE001
            st.error(str(e))
synthetic_note()

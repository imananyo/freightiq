import plotly.graph_objects as go
import pydeck as pdk
import streamlit as st

from common import SERIES, inr, page_setup, require_warehouse, style, synthetic_note
from freightiq.network import graph as gr
from freightiq.optim import assignment

page_setup("Rake Allocation")
require_warehouse()
st.title("Rake allocation (mixed-integer programming)")
st.latex(r"\min \sum_{i,j} c_{ij} x_{ij} + \sum_i P_i u_i \quad \text{s.t.}\ \sum_j x_{ij} + u_i = 1,\ "
         r"\sum_i x_{ij} \le 1,\ x_{ij}, u_i \in \{0,1\}")
st.write("Each pending indent gets one compatible available rake, or stays unserved at a priority-weighted penalty. "
         "With ML costs on, c_ij is the deadhead cost **plus** ML expected delay (deadhead and loaded run) × ₹/rake-hour "
         "**plus** predicted failure risk × failure cost. With it off, c_ij is distance only.")

c = st.columns(4)
n = c[0].slider("Indents to plan", 10, 120, 60, 10)
use_ml = c[1].toggle("Use ML costs (predict-then-optimise)", True)
regions = c[2].multiselect("Origin regions", ["North", "East", "NorthEast", "Central", "West", "South"])
tl = c[3].slider("Solver time limit (s)", 5, 60, 20, 5)

if st.button("Solve", type="primary"):
    with st.spinner("Solving with CBC, CP-SAT and the greedy baseline..."):
        st.session_state["alloc"] = assignment.run(max_indents=n, use_ml=use_ml, regions=regions or None, time_limit=tl)
        if use_ml:
            st.session_state["alloc_naive"] = assignment.run(max_indents=n, use_ml=False, regions=regions or None,
                                                             solvers=("cbc",), time_limit=tl)

r = st.session_state.get("alloc")
if not r:
    st.info("Choose settings and click **Solve**.")
    st.stop()

s = r["summary"]
st.subheader("Solver comparison")
st.dataframe(s, hide_index=True, width="stretch",
             column_config={"objective_inr": st.column_config.NumberColumn(format="₹%,.0f"),
                            "bound_inr": st.column_config.NumberColumn(format="₹%,.0f"),
                            "expected_cost_inr (ML model)": st.column_config.NumberColumn(format="₹%,.0f"),
                            "gap_pct": st.column_config.NumberColumn("gap % (vs bound)", format="%.3f")})
st.caption("CBC and greedy gaps are measured against the LP relaxation; CP-SAT reports its own proven bound. "
           "The last column scores every plan with the full ML cost model, so plans are compared on the same basis.")

naive = st.session_state.get("alloc_naive") if r["use_ml"] else None
plan = r["plan"]
m = st.columns(4)
best_cost = s["expected_cost_inr (ML model)"].min()
m[0].metric("Indents assigned", f"{(plan.status == 'ASSIGNED').sum()} / {len(plan)}")
m[1].metric("Empty running", f"{plan.deadhead_km.fillna(0).sum():,.0f} km")
m[2].metric("Expected cost (best plan)", inr(best_cost))
if naive is not None:
    naive_cost = naive["summary"]["expected_cost_inr (ML model)"].iloc[0]
    m[3].metric("Saving vs distance-only plan", inr(naive_cost - best_cost), f"{(naive_cost - best_cost) / naive_cost:.1%}")

fig = go.Figure(go.Bar(x=s.solver, y=s["expected_cost_inr (ML model)"] / 1e5,
                       marker=dict(color=[SERIES[0], SERIES[0], "#9c9c9c"][:len(s)], cornerradius=4),
                       hovertemplate="%{x}: ₹%{y:,.1f} L<extra></extra>"))
if naive is not None:
    fig.add_trace(go.Bar(x=["Distance-only plan (CBC)"], y=[naive_cost / 1e5], marker=dict(color=SERIES[1], cornerradius=4),
                         hovertemplate="%{x}: ₹%{y:,.1f} L<extra></extra>"))
fig.update_layout(showlegend=False, hovermode="closest")
st.plotly_chart(style(fig, height=320, title="Expected cost of each plan (₹ lakh, ML cost model)"), width="stretch")

st.subheader(f"Plan ({r['best_solver']})")
st.dataframe(plan, hide_index=True, width="stretch",
             column_config={"cost_inr": st.column_config.NumberColumn(format="₹%,.0f"),
                            "failure_risk": st.column_config.NumberColumn(format="percent")})

stns = gr.stations().set_index("station_code")
arcs = plan[plan.status == "ASSIGNED"].copy()
arcs["o"] = arcs.route.str.split("->").str[0]
arcs["d"] = arcs.route.str.split("->").str[1]
for p, col in (("rake_at", "r"), ("o", "o"), ("d", "d")):
    arcs[f"{col}lat"] = arcs[p].map(stns.latitude).astype(float)
    arcs[f"{col}lon"] = arcs[p].map(stns.longitude).astype(float)
arcs["label"] = arcs.rake + " at " + arcs.rake_at + " → indent " + arcs.indent_id.astype(str) + " " + arcs.route
layers = [
    pdk.Layer("ArcLayer", arcs, get_source_position=["rlon", "rlat"], get_target_position=["olon", "olat"],
              get_source_color=[244, 114, 48, 200], get_target_color=[244, 114, 48, 200], get_width=2, pickable=True),
    pdk.Layer("ArcLayer", arcs, get_source_position=["olon", "olat"], get_target_position=["dlon", "dlat"],
              get_source_color=[37, 125, 224, 160], get_target_color=[37, 125, 224, 160], get_width=2, pickable=True),
]
st.pydeck_chart(pdk.Deck(layers=layers, initial_view_state=pdk.ViewState(latitude=22.5, longitude=80.5, zoom=3.9, pitch=30),
                         map_style="light", tooltip={"text": "{label}"}), height=480)
st.caption("Orange arcs: empty (deadhead) moves from the rake's location to the loading point. "
           "Blue arcs: loaded runs to destination.")
synthetic_note()

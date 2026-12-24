import plotly.graph_objects as go
import streamlit as st

from common import SERIES, page_setup, require_warehouse, station_codes, style, synthetic_note
from freightiq.network import graph as gr

page_setup("Network Resilience")
require_warehouse()
st.title("Network resilience")

st.subheader("Critical stations")
st.write("Weighted betweenness centrality (the share of shortest paths, in transit hours, that pass through a "
         "station) combined with historical tonnage and delay rate: criticality = 0.5 × centrality + 0.3 × traffic + 0.2 × delay.")
top = st.slider("Show top", 5, 30, 12)
b = gr.bottlenecks(top)
fig = go.Figure(go.Bar(x=b.criticality[::-1], y=(b.station_code + " · " + b.station_name)[::-1], orientation="h",
                       marker=dict(color=SERIES[0], cornerradius=4),
                       customdata=b[["betweenness", "hist_tons", "delay_rate"]][::-1],
                       hovertemplate="%{y}<br>criticality %{x:.2f}<br>betweenness %{customdata[0]:.3f}"
                                     "<br>%{customdata[1]:,.0f} t departed<br>delay rate %{customdata[2]:.1%}<extra></extra>"))
fig.update_layout(hovermode="closest")
st.plotly_chart(style(fig, height=30 * top + 80), width="stretch")

st.subheader("What-if closure")
st.write("Close stations or segments (both directions) and see how the 300 largest origin-destination flows reroute.")
codes = station_codes()
c = st.columns(2)
closed_st = c[0].multiselect("Close stations", codes, default=["DDU"])
seg_txt = c[1].text_input("Close segments (pairs like ET-NGP, comma-separated)", "")
pairs = []
for tok in [t.strip() for t in seg_txt.split(",") if t.strip()]:
    if "-" in tok:
        a, bb = tok.split("-", 1)
        pairs.append((a.strip().upper(), bb.strip().upper()))
if st.button("Run scenario", type="primary"):
    try:
        st.session_state["whatif"] = gr.what_if_closure(closed_st, pairs)
    except KeyError as e:
        st.error(str(e))
w = st.session_state.get("whatif")
if w:
    m = st.columns(4)
    m[0].metric("Flows rerouted", f"{w['flows_rerouted']} / {w['flows_checked']}")
    m[1].metric("Flows losing service", w["flows_disconnected"])
    m[2].metric("Tons affected", f"{w['tons_affected'] / 1e3:,.0f} kt")
    m[3].metric("Extra hours (ton-weighted)", f"+{w['ton_weighted_extra_hours']:.1f} h")
    d = w["detail"]
    st.dataframe(d[d.status != "unaffected"][["origin", "destination", "tons", "base_hours", "new_hours", "extra_hours", "status"]],
                 hide_index=True, width="stretch")
synthetic_note()

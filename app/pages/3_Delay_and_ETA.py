import datetime as dt

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from common import SERIES, page_setup, require_warehouse, station_select, style, synthetic_note
from freightiq.data.reference import COMMODITIES
from freightiq.ml import delay
from freightiq.network import graph as gr

page_setup("Delay & ETA")
require_warehouse()
st.title("Delay and ETA prediction")
st.write("LightGBM predicts each leg's delay probability, the delay size if it is late, and the transit time. "
         "Weather and congestion default to their historical averages for that date and segment; override them "
         "to test a scenario.")

c = st.columns(4)
with c[0]:
    origin = station_select("Origin", "DHN", "d_o")
with c[1]:
    dest = station_select("Destination", "JNPT", "d_d")
with c[2]:
    commodity = st.selectbox("Commodity", list(COMMODITIES))
with c[3]:
    tons = st.number_input("Tons", 100.0, 6000.0, 3500.0, 100.0)
c = st.columns(4)
with c[0]:
    day = st.date_input("Departure date", dt.date(2026, 12, 26))
with c[1]:
    hour = st.slider("Departure hour", 0, 23, 8)
with c[2]:
    wx = st.slider("Weather severity override (0 = use history)", 0.0, 1.0, 0.0, 0.05)
with c[3]:
    cg = st.slider("Congestion override (0 = use history)", 0.0, 2.5, 0.0, 0.05)

if origin == dest:
    st.warning("Pick two different stations.")
    st.stop()

g = gr.graph()
path = gr.shortest(gr.code_to_id(origin), gr.code_to_id(dest), g=g)
summ = gr.path_summary(g, path)
dep = pd.Timestamp(day) + pd.Timedelta(hours=hour)
sc = delay.score_path(summ["segment_ids"], dep, commodity, tons,
                      weather_override=wx or None, congestion_override=cg or None)
legs = sc["legs"]

m = st.columns(4)
m[0].metric("Route", f"{summ['km']:,.0f} km", f"{len(path) - 1} legs", delta_color="off")
m[1].metric("Chance of arriving late", f"{sc['p_late_arrival']:.0%}", help="Late = more than 3 h + 10% of planned time")
m[2].metric("Expected delay", f"{sc['expected_delay_min']:,.0f} min")
m[3].metric("Predicted ETA", f"{sc['eta_hours']:.1f} h", f"{sc['eta_hours'] - sc['base_hours']:+.1f} h vs schedule",
            delta_color="inverse")
st.caption(" → ".join(summ["stations"]))

legs["leg"] = [f"{gr.id_to_code(a)}→{gr.id_to_code(b)}" for a, b in zip(legs.origin_station_id, legs.destination_station_id)]
fig = go.Figure(go.Bar(x=legs.leg, y=legs.p_delay, marker=dict(color=SERIES[0], cornerradius=4),
                       customdata=legs[["expected_delay_min", "weather_severity", "congestion_index"]],
                       hovertemplate="%{x}<br>P(delay) %{y:.0%}<br>expected delay %{customdata[0]:.0f} min"
                                     "<br>weather %{customdata[1]:.2f} · congestion %{customdata[2]:.2f}<extra></extra>"))
fig.update_yaxes(tickformat=".0%", range=[0, 1])
st.plotly_chart(style(fig, title="Delay probability by leg"), width="stretch")

with st.expander("Leg detail"):
    st.dataframe(legs[["leg", "corridor", "distance_km", "base_transit_hours", "weather_severity", "congestion_index",
                       "p_delay", "delay_if_late_min", "expected_delay_min", "eta_hours"]].round(3),
                 hide_index=True, width="stretch")

mets = delay.load_models()["metrics"]
imp = pd.Series(mets["feature_importance"]).head(10)[::-1]
fig = go.Figure(go.Bar(x=imp.values, y=imp.index, orientation="h", marker=dict(color=SERIES[0], cornerradius=4),
                       hovertemplate="%{y}: %{x:.1%}<extra></extra>"))
fig.update_xaxes(tickformat=".0%")
fig.update_layout(hovermode="closest")
st.plotly_chart(style(fig, height=320, title="What drives the delay model (share of gain)"), width="stretch")
cl = mets["delay_classifier"]
st.caption(f"Held-out (time split after {mets['split']['cutoff_date']}): AUC LightGBM {cl['lightgbm']['auc']:.3f}, "
           f"XGBoost {cl['xgboost']['auc']:.3f}, segment-history baseline {cl['baseline_segment_rate']['auc']:.3f}. "
           f"ETA MAE {mets['eta_hours']['model_mae']:.2f} h vs {mets['eta_hours']['baseline_mae']:.2f} h baseline.")
synthetic_note()

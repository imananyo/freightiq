import datetime as dt

import pandas as pd
import pydeck as pdk
import streamlit as st

from common import SERIES, page_setup, require_warehouse, station_codes, station_select, synthetic_note
from freightiq.data.reference import COMMODITIES
from freightiq.network import graph as gr
from freightiq.optim import routing

page_setup("Routes & Consolidation")
require_warehouse()
st.title("Routes and consolidation")
tab1, tab2 = st.tabs(["Risk-aware routing", "Multi-stop consolidation (CVRP)"])


def hex_rgb(h, a=220):
    h = h.lstrip("#")
    return [int(h[i:i + 2], 16) for i in (0, 2, 4)] + [a]


def path_df(codes, color):
    st_ = gr.stations().set_index("station_code")
    pts = [[float(st_.loc[c, "longitude"]), float(st_.loc[c, "latitude"])] for c in codes]
    return pd.DataFrame({"path": [pts], "color": [hex_rgb(color)]})


with tab1:
    st.write("Compares the path with the shortest running time against the path with the lowest **predicted** ETA, "
             "where every segment's cost includes the ML model's expected delay for that month.")
    c = st.columns(5)
    with c[0]:
        o = station_select("Origin", "TLHR", "r_o")
    with c[1]:
        d = station_select("Destination", "DLI", "r_d")
    com = c[2].selectbox("Commodity", list(COMMODITIES), key="r_c")
    day = c[3].date_input("Departure", dt.date(2026, 7, 20), key="r_day")
    tons = c[4].number_input("Tons", 100.0, 6000.0, 3500.0, 100.0, key="r_t")
    if o == d:
        st.warning("Pick two different stations.")
    else:
        with st.spinner("Scoring candidate routes..."):
            r = routing.plan_route(o, d, pd.Timestamp(day) + pd.Timedelta(hours=8), com, tons)
        f, rec = r["fastest"], r["recommended"]
        m = st.columns(3)
        m[0].metric("Shortest running time: predicted ETA", f"{f['eta_hours']:.1f} h", f"{f['km']:,.0f} km", delta_color="off")
        m[1].metric("Recommended: predicted ETA", f"{rec['eta_hours']:.1f} h",
                    f"{rec['eta_hours'] - f['eta_hours']:+.1f} h", delta_color="inverse")
        m[2].metric("Expected delay avoided", f"{f['expected_delay_min'] - rec['expected_delay_min']:,.0f} min")
        alts = pd.DataFrame([{k: v for k, v in a.items() if k not in ("legs", "segment_ids")} for a in r["alternatives"]])
        alts["stations"] = alts.stations.apply(" → ".join)
        st.dataframe(alts, hide_index=True, width="stretch")
        layers = [pdk.Layer("PathLayer", path_df(f["stations"], SERIES[1]), get_path="path", get_color="color",
                            width_min_pixels=5),
                  pdk.Layer("PathLayer", path_df(rec["stations"], SERIES[0]), get_path="path", get_color="color",
                            width_min_pixels=3)]
        st.pydeck_chart(pdk.Deck(layers=layers, initial_view_state=pdk.ViewState(latitude=23, longitude=81, zoom=4),
                                 map_style="light"), height=460)
        st.caption("Orange: shortest running time. Blue: recommended. Where they overlap you see blue on orange.")

with tab2:
    st.write("Rakes start at a depot, collect loads at several stations and return, within rake capacity. "
             "Solved with OR-Tools routing (cheapest-arc start, guided local search). The arc cost is km plus the "
             "expected delay converted to a km equivalent.")
    codes = station_codes()
    c = st.columns(4)
    with c[0]:
        depot = station_select("Depot", "JNPT", "v_dep")
    cap = c[1].number_input("Rake capacity (t)", 500.0, 6000.0, 3800.0, 100.0)
    nveh = c[2].slider("Rakes", 1, 8, 3)
    risk = c[3].toggle("Risk-aware arc costs", True)
    default = pd.DataFrame({"station": ["PUNE", "SUR", "BRC", "ADI", "ST", "SC"],
                            "tons": [1200.0, 900.0, 1500.0, 1300.0, 800.0, 1100.0]})
    stops = st.data_editor(default, num_rows="dynamic", width="stretch",
                           column_config={"station": st.column_config.SelectboxColumn(options=codes, required=True),
                                          "tons": st.column_config.NumberColumn(min_value=1.0)})
    if st.button("Plan consolidation", type="primary"):
        sd = {s: float(t) for s, t in zip(stops.station, stops.tons) if s and s != depot and t}
        with st.spinner("Solving the vehicle routing problem..."):
            try:
                st.session_state["cvrp"] = routing.consolidate(depot, sd, cap, nveh, risk_aware=risk)
            except Exception as e:  # noqa: BLE001
                st.error(str(e))
    res = st.session_state.get("cvrp")
    if res:
        m = st.columns(3)
        m[0].metric("Plan cost (km-eq)", f"{res['total_cost_km_eq']:,}")
        m[1].metric("vs separate out-and-back trips", f"{res['naive_out_and_back_km_eq']:,}", f"-{res['saving_pct']}%",
                    delta_color="inverse")
        m[2].metric("Stops not served", len(res["dropped_stops"]))
        if res["dropped_stops"]:
            st.warning("Not enough rake capacity for: " + ", ".join(res["dropped_stops"]))
        layers = []
        for i, rt in enumerate(res["routes"]):
            st.markdown(f"**{rt['rake']}**: {' → '.join(rt['stops'])} · {rt['load_tons']:,} t · {rt['utilisation']:.0%} full "
                        f"<span class='fiq-note'>(rail path: {' → '.join(rt['rail_path'])})</span>", unsafe_allow_html=True)
            layers.append(pdk.Layer("PathLayer", path_df(rt["rail_path"], SERIES[i % len(SERIES)]), get_path="path",
                                    get_color="color", width_min_pixels=4))
        st.pydeck_chart(pdk.Deck(layers=layers, initial_view_state=pdk.ViewState(latitude=20, longitude=75, zoom=4.6),
                                 map_style="light"), height=460)
synthetic_note()

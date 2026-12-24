import pydeck as pdk
import streamlit as st

from common import BLUE_RAMP, page_setup, q, require_warehouse, station_select, synthetic_note
from freightiq.network import graph as gr

page_setup("Network Map")
require_warehouse()
st.title("Network map")


def hex_rgb(h, a=255):
    h = h.lstrip("#")
    return [int(h[i:i + 2], 16) for i in (0, 2, 4)] + [a]


st_df = q("""SELECT s.station_code, s.station_name, s.region, CAST(s.latitude AS DOUBLE) lat, CAST(s.longitude AS DOUBLE) lon,
                    coalesce(sum(d.tons), 0) tons, coalesce(avg(d.delay_rate), 0) delay_rate
             FROM marts.dim_station s LEFT JOIN marts.mart_station_daily d ON d.station_id = s.station_id
             GROUP BY ALL""")
seg = q("""SELECT p.segment_id, p.origin_code, p.destination_code, p.corridor, p.delay_rate, p.tons, p.avg_congestion,
                  CAST(o.latitude AS DOUBLE) olat, CAST(o.longitude AS DOUBLE) olon,
                  CAST(d.latitude AS DOUBLE) dlat, CAST(d.longitude AS DOUBLE) dlon
           FROM marts.mart_segment_performance p
           JOIN marts.dim_station o ON o.station_code = p.origin_code
           JOIN marts.dim_station d ON d.station_code = p.destination_code""")

metric = st.radio("Colour segments by", ["Delay rate", "Congestion", "Tons"], horizontal=True)
col = {"Delay rate": "delay_rate", "Congestion": "avg_congestion", "Tons": "tons"}[metric]
v = seg[col]
norm = ((v - v.min()) / (v.max() - v.min() + 1e-9) * (len(BLUE_RAMP) - 2)).round().astype(int) + 1
seg["color"] = [hex_rgb(BLUE_RAMP[i]) for i in norm]
seg["width"] = 2 + 6 * (seg.tons / seg.tons.max())
seg["label"] = (seg.origin_code + " → " + seg.destination_code + " · " + seg.corridor
                + "<br/>delay rate " + (seg.delay_rate * 100).round(1).astype(str) + "%"
                + " · congestion " + seg.avg_congestion.round(2).astype(str)
                + "<br/>" + (seg.tons / 1e3).round(0).astype(int).astype(str) + " kt")
st_df["radius"] = 6000 + 30000 * (st_df.tons / st_df.tons.max()) ** 0.5
st_df["label"] = (st_df.station_code + " · " + st_df.station_name + "<br/>" + (st_df.tons / 1e3).round(0).astype(int).astype(str)
                  + " kt departed · delay rate " + (st_df.delay_rate * 100).round(1).astype(str) + "%")

layers = [
    pdk.Layer("LineLayer", seg, get_source_position=["olon", "olat"], get_target_position=["dlon", "dlat"],
              get_color="color", get_width="width", pickable=True, auto_highlight=True),
    pdk.Layer("ScatterplotLayer", st_df, get_position=["lon", "lat"], get_radius="radius",
              get_fill_color=[25, 25, 25, 200], get_line_color=[255, 255, 255], line_width_min_pixels=2,
              stroked=True, pickable=True, auto_highlight=True),
    pdk.Layer("TextLayer", st_df, get_position=["lon", "lat"], get_text="station_code", get_size=11,
              get_color=[60, 60, 60], get_pixel_offset=[0, -14]),
]
st.pydeck_chart(pdk.Deck(layers=layers, initial_view_state=pdk.ViewState(latitude=22.5, longitude=80.5, zoom=4.1),
                         map_style="light", tooltip={"html": "{label}"}), height=620)
st.caption(f"Line colour: {metric.lower()}, light (low) → dark blue (high). Line width: tons carried. "
           "Circle size: tons departing each station.")

st.subheader("Proximity search")
c1, c2 = st.columns([2, 1])
with c1:
    center = station_select("Centre station", "DHN", "near_center")
with c2:
    radius = st.slider("Radius (km)", 25, 600, 200, 25)
row = gr.stations().set_index("station_code").loc[center]
st.dataframe(gr.stations_within(float(row.latitude), float(row.longitude), radius), hide_index=True,
             width="stretch", column_config={"distance_km": st.column_config.NumberColumn(format="%.0f km")})
synthetic_note()

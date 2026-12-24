"""Shared Streamlit helpers: palette, chart styling, cached loaders, guards."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402
import plotly.graph_objects as go  # noqa: E402
import streamlit as st  # noqa: E402

from freightiq import db  # noqa: E402

# Validated categorical slots (fixed order, never cycled) and a blue sequential ramp.
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
BLUE_RAMP = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"]
STATUS = {"good": "#0aac23", "warning": "#fbb315", "serious": "#f18a59", "critical": "#dc3c3d"}
INK, INK2, GRID = "#191919", "#666666", "#ececec"
COMMODITY_ORDER = ["Coal", "Iron Ore", "Containers", "Cement", "Foodgrains", "Fertilizer", "Steel", "Petroleum",
                   "Automobiles"]


def color_for(name: str, order: list[str]) -> str:
    i = order.index(name) if name in order else len(order)
    return SERIES[i] if i < len(SERIES) else "#9c9c9c"


def style(fig: go.Figure, height: int = 360, title: str | None = None) -> go.Figure:
    fig.update_layout(
        height=height, title=dict(text=title, font=dict(size=15, color=INK)) if title else None,
        paper_bgcolor="#ffffff", plot_bgcolor="#ffffff", font=dict(color=INK2, size=12),
        margin=dict(l=10, r=10, t=40 if title else 10, b=30), hovermode="x unified",
        legend=dict(orientation="h", yanchor="top", y=-0.12, x=0, title=None),
    )
    fig.update_xaxes(showgrid=False, linecolor="#d0d0d0", ticks="outside", tickcolor="#d0d0d0")
    fig.update_yaxes(gridcolor=GRID, zeroline=False)
    fig.update_traces(selector=dict(type="scatter"), line=dict(width=2))
    return fig


def page_setup(title: str, icon: str = "🚆") -> None:
    st.set_page_config(page_title=f"FreightIQ - {title}", page_icon=icon, layout="wide")
    st.markdown("""<style>
        [data-testid="stMetricValue"] {font-size: 1.6rem;}
        .block-container {padding-top: 2rem;}
        .fiq-note {color:#666666; font-size:0.85rem;}
    </style>""", unsafe_allow_html=True)


def require_warehouse() -> None:
    if not db.warehouse_ready():
        st.warning("The warehouse hasn't been built yet. Open **Data & Pipeline** and click **Build platform**, "
                   "or run `python -m freightiq.pipeline`.")
        st.stop()


@st.cache_data(show_spinner=False)
def q(sql: str, params: tuple = ()) -> pd.DataFrame:
    return db.query(sql, list(params))


@st.cache_data(show_spinner=False)
def station_codes() -> list[str]:
    return q("SELECT station_code FROM marts.dim_station ORDER BY station_code").station_code.tolist()


@st.cache_data(show_spinner=False)
def station_labels() -> dict[str, str]:
    df = q("SELECT station_code, station_name FROM marts.dim_station ORDER BY station_code")
    return {r.station_code: f"{r.station_code} - {r.station_name}" for r in df.itertuples()}


def station_select(label: str, default: str, key: str) -> str:
    codes = station_codes()
    labels = station_labels()
    return st.selectbox(label, codes, index=codes.index(default) if default in codes else 0,
                        format_func=lambda c: labels.get(c, c), key=key)


def inr(x: float) -> str:
    if x is None or pd.isna(x):
        return "-"
    if abs(x) >= 1e7:
        return f"₹{x / 1e7:,.2f} Cr"
    if abs(x) >= 1e5:
        return f"₹{x / 1e5:,.1f} L"
    return f"₹{x:,.0f}"


def synthetic_note() -> None:
    st.caption("All data is synthetic, produced by FreightIQ's causal simulator. It is not operator data.")

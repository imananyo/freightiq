import json

import plotly.graph_objects as go
import streamlit as st

from common import SERIES, page_setup, require_warehouse, style, synthetic_note
from freightiq.config import ARTIFACTS
from freightiq.data.reference import COMMODITIES
from freightiq.ml import demand

page_setup("Demand Forecast")
require_warehouse()
st.title("Demand forecast")
st.write("Daily tons booked. Three models compete: seasonal naive (same weekday last week), SARIMAX (weekly "
         "seasonality + annual Fourier terms + trend) and LightGBM on 28-day+ lags. Accuracy is measured with a "
         "walk-forward backtest: four consecutive 28-day windows, each forecast only from data before it.")

c = st.columns(3)
com = c[0].selectbox("Commodity", ["All"] + list(COMMODITIES))
model = c[1].selectbox("Model", ["best", "sarimax", "lightgbm", "seasonal_naive"])
h = c[2].slider("Horizon (days)", 7, 28, 28, 7)


@st.cache_data(show_spinner="Forecasting...")
def run(com, model, h):
    y = demand.series(com)
    return y, demand.forecast(com, h, model)


@st.cache_data(show_spinner="Backtesting all three models...")
def bt(com):
    return demand.backtest(demand.series(com))


y, fc = run(com, model, h)
hist = y.iloc[-180:]
fig = go.Figure()
fig.add_trace(go.Scatter(x=hist.index, y=hist.values / 1e3, name="Actual", mode="lines", line=dict(color=SERIES[0]),
                         hovertemplate="%{y:,.1f} kt<extra>Actual</extra>"))
if "lo" in fc:
    fig.add_trace(go.Scatter(x=list(fc.index) + list(fc.index[::-1]), y=list(fc.hi / 1e3) + list(fc.lo[::-1] / 1e3),
                             fill="toself", fillcolor="rgba(244,114,48,0.15)", line=dict(width=0), name="80% interval",
                             hoverinfo="skip"))
fig.add_trace(go.Scatter(x=fc.index, y=fc.yhat / 1e3, name=f"Forecast ({model})", mode="lines", line=dict(color=SERIES[1]),
                         hovertemplate="%{y:,.1f} kt<extra>Forecast</extra>"))
st.plotly_chart(style(fig, height=400, title=f"{com}: daily tons (kt), last 180 days and forecast"), width="stretch")

m = st.columns(3)
m[0].metric(f"Forecast, next {h} days", f"{fc.yhat.sum() / 1e3:,.0f} kt")
m[1].metric(f"Last {h} days actual", f"{y.iloc[-h:].sum() / 1e3:,.0f} kt")
if len(y) > 365:
    ly = y.iloc[-365:-365 + h].sum()
    m[2].metric("Same period last year", f"{ly / 1e3:,.0f} kt", f"{fc.yhat.sum() / ly - 1:+.1%} forecast vs LY")

st.subheader("Backtest")
b = bt(com)
agg = b.groupby("model").agg(wape=("wape", "mean"), bias_pct=("bias_pct", "mean")).reset_index().sort_values("wape")
order = ["seasonal_naive", "sarimax", "lightgbm"]
fig = go.Figure(go.Bar(x=agg.model, y=agg.wape, marker=dict(color=[SERIES[order.index(mm)] for mm in agg.model], cornerradius=4),
                       hovertemplate="%{x}: WAPE %{y:.1%}<extra></extra>"))
fig.update_yaxes(tickformat=".0%")
fig.update_layout(hovermode="closest")
st.plotly_chart(style(fig, height=280, title="Mean WAPE across folds (lower is better)"), width="stretch")
with st.expander("Per-fold results"):
    st.dataframe(b, hide_index=True, width="stretch")
p = ARTIFACTS / "demand_metrics.json"
if p.exists():
    best = json.loads(p.read_text())["best_model"]
    st.caption("Best model per commodity in the pipeline backtest: " + ", ".join(f"{k}: {v}" for k, v in best.items()))
synthetic_note()

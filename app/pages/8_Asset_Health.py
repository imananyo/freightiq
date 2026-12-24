import plotly.graph_objects as go
import streamlit as st

from common import SERIES, STATUS, page_setup, require_warehouse, style, synthetic_note
from freightiq.ml import maintenance
from freightiq.network import graph as gr

page_setup("Asset Health")
require_warehouse()
st.title("Rake health")
st.write("A Random Forest predicts each rake's chance of failing within 30 days from age, km and days since "
         "maintenance, condition score and recent failures. Scores are out-of-fold, so no rake is scored by a model "
         "that saw its own label. The rake allocation optimiser prices this risk in.")

r = maintenance.rake_risk().copy()
r["station"] = r.current_station_id.map(gr.stations().set_index("station_id").station_code)
mets = maintenance.MODEL_PATH.exists() and __import__("joblib").load(maintenance.MODEL_PATH)["metrics"]

m = st.columns(4)
m[0].metric("Fleet", f"{len(r):,} rakes")
m[1].metric("Mean 30-day risk", f"{r.failure_risk_30d.mean():.1%}")
m[2].metric("High risk (>30%)", f"{(r.failure_risk_30d > 0.3).sum():,}")
if mets:
    m[3].metric("Model AUC", f"{mets['auc']:.3f}", f"vs {mets['baseline_condition_auc']:.3f} condition-only rule",
                delta_color="off")

c = st.columns(3)
status = c[0].multiselect("Status", sorted(r.status.unique()), default=["available"])
types = c[1].multiselect("Wagon type", sorted(r.wagon_type.unique()))
thr = c[2].slider("Flag rakes above risk", 0.05, 0.9, 0.3, 0.05)
f = r[r.status.isin(status or r.status.unique()) & r.wagon_type.isin(types or r.wagon_type.unique())]

fig = go.Figure(go.Histogram(x=f.failure_risk_30d, nbinsx=30, marker=dict(color=SERIES[0], line=dict(color="#ffffff", width=2)),
                             hovertemplate="risk %{x}<br>%{y} rakes<extra></extra>"))
fig.add_vline(x=thr, line=dict(color=STATUS["critical"], width=2, dash="dash"),
              annotation_text=f"flag threshold {thr:.0%}", annotation_font_color="#191919")
fig.update_xaxes(tickformat=".0%")
fig.update_layout(hovermode="closest", bargap=0)
st.plotly_chart(style(fig, height=300, title="Distribution of predicted 30-day failure risk"), width="stretch")

flag = f[f.failure_risk_30d > thr].sort_values("failure_risk_30d", ascending=False)
st.subheader(f"{len(flag):,} rakes flagged for inspection")
st.dataframe(flag[["rake_code", "wagon_type", "status", "station", "age_years", "km_since_maintenance",
                   "days_since_maintenance", "condition_score", "failure_risk_30d"]],
             hide_index=True, width="stretch",
             column_config={"failure_risk_30d": st.column_config.ProgressColumn("30-day risk", min_value=0, max_value=1,
                                                                                format="percent")})
if mets:
    imp = mets["feature_importance"]
    st.caption("Feature importance: " + ", ".join(f"{k} {v:.0%}" for k, v in list(imp.items())[:6]))
synthetic_note()

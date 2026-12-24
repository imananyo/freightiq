import plotly.graph_objects as go
import streamlit as st

from common import COMMODITY_ORDER, SERIES, color_for, inr, page_setup, q, require_warehouse, style, synthetic_note

page_setup("Overview")
require_warehouse()
st.title("Network overview")

k = q("SELECT * FROM marts.mart_kpi_monthly WHERE days_covered >= 28 ORDER BY year_month")  # complete months only
last, prev = k.iloc[-1], k.iloc[-2]
c = st.columns(5)
c[0].metric(f"Shipments ({last.year_month})", f"{last.shipments:,.0f}", f"{last.shipments / prev.shipments - 1:+.1%}")
c[1].metric("Tons moved", f"{last.tons / 1e6:,.2f} Mt", f"{last.tons / prev.tons - 1:+.1%}")
c[2].metric("On-time rate", f"{last.on_time_rate:.1%}", f"{(last.on_time_rate - prev.on_time_rate) * 100:+.1f} pts")
c[3].metric("Avg delay / shipment", f"{last.avg_delay_minutes:,.0f} min",
            f"{last.avg_delay_minutes - prev.avg_delay_minutes:+.0f} min", delta_color="inverse")
c[4].metric("Freight cost", inr(last.freight_cost_inr), f"{last.freight_cost_inr / prev.freight_cost_inr - 1:+.1%}",
            delta_color="off")

left, right = st.columns(2)
with left:
    fig = go.Figure(go.Scatter(x=k.year_month, y=k.on_time_rate, mode="lines+markers", name="On-time rate",
                               line=dict(color=SERIES[0]), marker=dict(size=8),
                               hovertemplate="%{y:.1%}<extra></extra>"))
    fig.update_yaxes(tickformat=".0%")
    st.plotly_chart(style(fig, title="On-time rate by month"), width="stretch")
with right:
    fig = go.Figure(go.Bar(x=k.year_month, y=k.tons / 1e6, marker=dict(color=SERIES[0], cornerradius=4),
                           hovertemplate="%{y:.2f} Mt<extra></extra>"))
    st.plotly_chart(style(fig, title="Tons moved by month (Mt)"), width="stretch")

cm = q("""SELECT date_trunc('month', date_key) m, commodity, sum(tons) tons
          FROM marts.mart_commodity_daily
          WHERE date_trunc('month', date_key) IN (
              SELECT date_trunc('month', date_key) FROM marts.mart_commodity_daily
              GROUP BY 1 HAVING count(DISTINCT date_key) >= 28)
          GROUP BY 1, 2 ORDER BY 1""")
fig = go.Figure()
for name in COMMODITY_ORDER[:5]:
    d = cm[cm.commodity == name]
    fig.add_trace(go.Scatter(x=d.m, y=d.tons / 1e3, name=name, mode="lines", line=dict(color=color_for(name, COMMODITY_ORDER)),
                             hovertemplate=f"{name}: %{{y:,.0f}} kt<extra></extra>"))
other = cm[~cm.commodity.isin(COMMODITY_ORDER[:5])].groupby("m").tons.sum().reset_index()
fig.add_trace(go.Scatter(x=other.m, y=other.tons / 1e3, name="Other", mode="lines", line=dict(color="#9c9c9c"),
                         hovertemplate="Other: %{y:,.0f} kt<extra></extra>"))
st.plotly_chart(style(fig, title="Monthly tons by commodity (kt): seasonality from the simulator", height=380),
                width="stretch")

st.subheader("Corridor performance, last 90 days")
cor = q("""SELECT corridor, sum(legs) legs, sum(tons) tons, sum(delay_rate * legs) / sum(legs) delay_rate,
                  sum(avg_delay_minutes * legs) / sum(legs) avg_delay_min, avg(avg_congestion) congestion
           FROM marts.mart_corridor_daily
           WHERE date_key >= (SELECT max(date_key) - INTERVAL 90 DAY FROM marts.mart_corridor_daily)
           GROUP BY 1 ORDER BY tons DESC""")
st.dataframe(cor, hide_index=True, width="stretch",
             column_config={"tons": st.column_config.NumberColumn("tons", format="%,.0f"),
                            "delay_rate": st.column_config.ProgressColumn("leg delay rate", format="percent",
                                                                         min_value=0, max_value=1),
                            "avg_delay_min": st.column_config.NumberColumn("avg delay (min)", format="%.0f"),
                            "congestion": st.column_config.NumberColumn("congestion index", format="%.2f")})
synthetic_note()

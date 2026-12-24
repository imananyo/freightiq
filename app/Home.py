import json

import streamlit as st

from common import page_setup, synthetic_note
from freightiq import db
from freightiq.agent.copilot import has_claude_credentials
from freightiq.config import ARTIFACTS

page_setup("Home")

st.title("FreightIQ")
st.markdown("#### Freight optimisation intelligence: data warehouse, OR solvers, machine learning and a tool-calling copilot")

ready = db.warehouse_ready()
summary_path = ARTIFACTS / "pipeline_summary.json"
c1, c2, c3 = st.columns(3)
c1.metric("Warehouse", "Ready" if ready else "Not built")
c2.metric("Models", "Trained" if (ARTIFACTS / "delay_models.joblib").exists() else "Not trained")
c3.metric("Copilot backend", "Claude" if has_claude_credentials() else "Offline router")

if summary_path.exists():
    s = json.loads(summary_path.read_text())
    rows = s.get("rows", {})
    st.caption(f"Current build: {rows.get('shipment', 0):,} shipments · {rows.get('shipment_leg', 0):,} shipment legs · "
               f"{rows.get('station', 0)} stations · {rows.get('route_segment', 0)} directed segments · "
               f"{rows.get('rake', 0):,} rakes · built in {s.get('seconds_total')} s")
if not ready:
    st.info("Start in **Data & Pipeline** (sidebar) to generate data, build the warehouse and train the models.")

st.markdown("""
### How it fits together
| Layer | What it does | Built with |
|---|---|---|
| **Data** | Causal simulator, then a star-schema warehouse (staging → intermediate → marts) with schema tests | NumPy, DuckDB, SQL |
| **Machine learning** | Delay probability, delay size and ETA; rake failure risk; demand forecasts | LightGBM, XGBoost, Random Forest, SARIMAX |
| **Optimisation** | Rake-to-indent assignment (MIP), multi-stop consolidation (CVRP), risk-aware routing | CBC via PuLP, OR-Tools CP-SAT and Routing |
| **Network** | Weighted betweenness, what-if closures, proximity search | NetworkX |
| **Serving** | REST API with background jobs, and this app | FastAPI, Streamlit |
| **Copilot** | Answers questions by calling the same typed tools | Claude tool runner, or an offline router |

**The key idea: predict, then optimise.** The delay and failure-risk models feed the
optimisers' cost functions, so plans avoid congested, weather-exposed segments and fragile rakes
instead of minimising distance alone.

### Pages
- **Overview** – KPIs, trends, corridor performance
- **Network Map** – stations, segment delay rates, proximity search
- **Delay & ETA** – predictions for any origin-destination pair
- **Rake Allocation** – MIP assignment with solver comparison and optimality gaps
- **Routes & Consolidation** – risk-aware routing and CVRP milk runs
- **Demand Forecast** – walk-forward backtests and forecasts
- **Network Resilience** – bottlenecks and what-if closures
- **Asset Health** – rake failure risk
- **Copilot** – ask in plain English
- **Evaluation** – optimality gaps, ML metrics, agent task suite
- **Data & Pipeline** – rebuild at any scale, warehouse tests
""")
synthetic_note()

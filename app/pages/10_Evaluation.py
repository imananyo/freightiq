import json
import subprocess
import sys

import pandas as pd
import streamlit as st

from common import ROOT, page_setup, require_warehouse, synthetic_note
from freightiq.config import ARTIFACTS

page_setup("Evaluation")
require_warehouse()
st.title("Evaluation")
st.write("Optimality gaps for every solver, held-out ML metrics, a check that the learned delay model moves in the "
         "same direction as the simulator's true parameters, and a scripted task suite for the copilot.")

if st.button("Run evaluation (offline copilot, about 1-2 minutes)", type="primary"):
    with st.spinner("Running..."):
        out = subprocess.run([sys.executable, "-m", "freightiq.eval.run_eval"], cwd=ROOT, capture_output=True, text=True)
    if out.returncode != 0:
        st.error(out.stderr[-3000:])
st.caption("To include Claude in the agent evaluation (billed API calls), run `python -m freightiq.eval.run_eval --llm`.")

p = ARTIFACTS / "eval_report.json"
if not p.exists():
    st.info("No evaluation report yet.")
    st.stop()
r = json.loads(p.read_text())
st.caption(f"Report generated {r['generated']}")

st.subheader("Optimisation")
st.dataframe(pd.DataFrame(r["optimisation"]["assignment"]), hide_index=True, width="stretch")
st.caption("greedy_extra_cost_pct and distance_only_plan_extra_cost_pct are measured against the optimal ML-cost plan, "
           "scored with the same expected-cost model. The second column is the value of predict-then-optimise.")

st.subheader("Machine learning")
ml = r["ml"]
rows = []
if "delay" in ml:
    c = ml["delay"]["delay_classifier"]
    rows += [{"model": "Delay classifier (LightGBM)", "metric": "AUC", "value": c["lightgbm"]["auc"],
              "baseline": c["baseline_segment_rate"]["auc"]},
             {"model": "Delay classifier (XGBoost)", "metric": "AUC", "value": c["xgboost"]["auc"],
              "baseline": c["baseline_segment_rate"]["auc"]},
             {"model": "Expected delay", "metric": "MAE (min)", "value": ml["delay"]["expected_delay_minutes"]["model_mae"],
              "baseline": ml["delay"]["expected_delay_minutes"]["baseline_mae"]},
             {"model": "ETA", "metric": "MAE (h)", "value": ml["delay"]["eta_hours"]["model_mae"],
              "baseline": ml["delay"]["eta_hours"]["baseline_mae"]}]
if "maintenance" in ml:
    rows.append({"model": "Rake failure (RF)", "metric": "AUC", "value": ml["maintenance"]["auc"],
                 "baseline": ml["maintenance"]["baseline_condition_auc"]})
if "demand" in ml:
    w = ml["demand"]["mean_wape"]["All"]
    rows += [{"model": f"Demand ({k})", "metric": "WAPE", "value": v, "baseline": w.get("seasonal_naive")}
             for k, v in w.items()]
st.dataframe(pd.DataFrame(rows).round(4), hide_index=True, width="stretch")
cr = ml.get("causal_recovery", {})
for k, v in cr.items():
    st.write(f"{'✅' if v['direction_correct'] else '❌'} **{k}**: predicted P(delay) {v['p_delay_low']:.3f} at low → "
             f"{v['p_delay_high']:.3f} at high (simulator: positive effect)")

st.subheader("Copilot task suite")
for a in r["agent"]:
    m = st.columns(3)
    m[0].metric(f"{a['backend']}: right tool", f"{a['tool_accuracy']:.0%}")
    m[1].metric("Right arguments", f"{a['arg_accuracy']:.0%}")
    m[2].metric("Answer reports the tool's number", f"{a['grounded_number_rate']:.0%}")
    st.dataframe(pd.DataFrame(a["detail"]), hide_index=True, width="stretch")
synthetic_note()

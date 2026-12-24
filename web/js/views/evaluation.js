import { api } from "../api.js";
import { $, busy, card, empty, esc, kpi, pct, table } from "../ui.js";
import { OTHER, SERIES, bars, plot } from "../charts.js";

export async function render(el) {
  el.innerHTML = `
    <p class="page-intro">How good is it? This page shows optimality gaps for every solver, the value of feeding ML predictions into the optimiser,
      held-out model metrics, a check that the delay model recovers the simulator's true cause-and-effect, and a scripted task suite for the copilot.</p>
    <div style="display:flex;gap:10px;align-items:center;margin-bottom:16px">
      <button class="btn primary" id="run">Run evaluation</button>
      <span class="note" id="when"></span>
    </div>
    <div id="out"></div>`;

  const show = (r) => {
    if (!r || !r.optimisation) { $("#out").innerHTML = card("", empty("No report yet. Click <b>Run evaluation</b> (about a minute).")); return; }
    $("#when").textContent = `Report generated ${r.generated.replace("T", " ")}`;
    const opt = r.optimisation.assignment, ml = r.ml, ag = r.agent;
    const d = ml.delay?.delay_classifier;
    const agMain = ag.find((a) => a.backend === "claude") || ag.find((a) => a.backend === "ml") || ag[0];
    const R = r.routers;
    const NAME = { keyword: "Keyword rules", ml: "ML router", claude: "Claude", offline: "Keyword rules" };
    $("#out").innerHTML = `
      <div class="grid g-4">
        ${kpi({ label: "Solver optimality gap", value: `${Math.max(...opt.map((o) => o.cbc_gap_pct)).toFixed(2)}%`, foot: "CBC and CP-SAT, all sizes", accent: true })}
        ${kpi({ label: "Value of ML costs", value: `${Math.min(...opt.map((o) => o.distance_only_plan_extra_cost_pct)).toFixed(0)}–${Math.max(...opt.map((o) => o.distance_only_plan_extra_cost_pct)).toFixed(0)}%`, foot: "extra cost of distance-only plans" })}
        ${d ? kpi({ label: "Delay model AUC", value: d.lightgbm.auc.toFixed(3), foot: `baseline ${d.baseline_segment_rate.auc.toFixed(3)}` }) : ""}
        ${R ? kpi({ label: "Copilot on unseen questions", value: pct(R.ml.arg_accuracy), foot: `ML router, ${R.ml.cases} cases · keyword rules ${pct(R.keyword.arg_accuracy)}` })
            : kpi({ label: "Copilot tasks passed", value: pct(agMain.tool_accuracy), foot: `${agMain.tasks} tasks · ${esc(NAME[agMain.backend] || agMain.backend)}` })}
      </div>
      <div class="grid g-2 mt">
        ${card("Extra cost vs the optimal ML-cost plan", `<div class="chart" id="c-opt"></div>`, { sub: "by problem size (indents)" })}
        ${card("Solver results", `<div id="t-opt"></div>`, { flush: true })}
      </div>
      <div class="grid g-2 mt">
        ${card("Model metrics vs baselines", `<div id="t-ml"></div>`, { flush: true })}
        ${card("Causal recovery", `<div class="check-list">${Object.entries(ml.causal_recovery || {}).map(([k, v]) => `
          <div class="check-item"><span class="${v.direction_correct ? "icon-ok" : "icon-bad"}">${v.direction_correct ? "✓" : "✗"}</span>
          <div><b>${esc(k.replaceAll("_", " "))}</b>: predicted delay probability goes from ${pct(v.p_delay_low, 1)} at low to ${pct(v.p_delay_high, 1)} at high.
          <div class="note">The simulator's true effect is positive, so the learned model should rise too.</div></div></div>`).join("")}</div>`)}
      </div>
      ${R ? `<div class="grid g-2 mt">
        ${card("Copilot routers on unseen phrasings", `<div class="chart short" id="c-rt"></div>`, { sub: `${R.ml.cases} held-out questions incl. typos, aliases and follow-ups` })}
        ${card("Router misses", `<div id="t-rt"></div>`, { flush: true, sub: "ML router · questions it got wrong" })}
      </div>` : ""}
      ${ag.map((a) => `<div class="mt">${card(`Copilot task suite · ${esc(NAME[a.backend] || a.backend)}`, `<div class="grid g-3" style="padding:0 18px 12px">
          ${kpi({ label: "Right tool", value: pct(a.tool_accuracy) })}${kpi({ label: "Right arguments", value: pct(a.arg_accuracy) })}${kpi({ label: "Answer reports the tool's number", value: pct(a.grounded_number_rate) })}
        </div><div class="t-agent" data-b="${esc(a.backend)}"></div>`, { flush: true })}</div>`).join("")}`;

    const sizes = opt.map((o) => `${o.indents} indents`);
    plot($("#c-opt"), [
      bars(sizes, opt.map((o) => o.greedy_extra_cost_pct / 100), OTHER, { name: "Greedy dispatcher", hovertemplate: "Greedy: %{y:.1%}<extra></extra>" }),
      bars(sizes, opt.map((o) => o.distance_only_plan_extra_cost_pct / 100), SERIES[1], { name: "Distance-only optimal plan", hovertemplate: "Distance-only: %{y:.1%}<extra></extra>" }),
    ], { barmode: "group", showlegend: true, xaxis: { type: "category" }, yaxis: { tickformat: ".0%" }, margin: { b: 60 } });
    table($("#t-opt"), opt, [
      { key: "indents", label: "Indents", num: true },
      { key: "cbc_gap_pct", label: "CBC gap", num: true, fmt: (v) => `${v.toFixed(2)}%` },
      { key: "cbc_seconds", label: "CBC time", num: true, fmt: (v) => `${v.toFixed(2)} s` },
      { key: "cpsat_gap_pct", label: "CP-SAT gap", num: true, fmt: (v) => `${v.toFixed(2)}%` },
      { key: "cpsat_seconds", label: "CP-SAT time", num: true, fmt: (v) => `${v.toFixed(2)} s` },
      { key: "greedy_gap_pct", label: "Greedy gap", num: true, fmt: (v) => `${v.toFixed(2)}%` },
    ], { sortKey: "indents", desc: false });
    const rows = [];
    if (d) rows.push(
      { model: "Delay classifier · LightGBM", metric: "AUC ↑", value: d.lightgbm.auc, base: d.baseline_segment_rate.auc, better: d.lightgbm.auc > d.baseline_segment_rate.auc },
      { model: "Delay classifier · XGBoost", metric: "AUC ↑", value: d.xgboost.auc, base: d.baseline_segment_rate.auc, better: d.xgboost.auc > d.baseline_segment_rate.auc },
      { model: "Expected delay", metric: "MAE min ↓", value: ml.delay.expected_delay_minutes.model_mae, base: ml.delay.expected_delay_minutes.baseline_mae, better: ml.delay.expected_delay_minutes.model_mae < ml.delay.expected_delay_minutes.baseline_mae },
      { model: "ETA", metric: "MAE h ↓", value: ml.delay.eta_hours.model_mae, base: ml.delay.eta_hours.baseline_mae, better: ml.delay.eta_hours.model_mae < ml.delay.eta_hours.baseline_mae });
    if (ml.maintenance) rows.push({ model: "Rake failure · Random Forest", metric: "AUC ↑", value: ml.maintenance.auc, base: ml.maintenance.baseline_condition_auc, better: ml.maintenance.auc > ml.maintenance.baseline_condition_auc });
    if (ml.demand) {
      const w = ml.demand.mean_wape.All;
      ["lightgbm", "sarimax"].forEach((k) => rows.push({ model: `Demand · ${k}`, metric: "WAPE ↓", value: w[k], base: w.seasonal_naive, better: w[k] < w.seasonal_naive }));
    }
    table($("#t-ml"), rows, [
      { key: "model", label: "Model", fmt: (v) => `<b>${esc(v)}</b>` },
      { key: "metric", label: "Metric" },
      { key: "value", label: "Model", num: true, fmt: (v) => v.toFixed(3) },
      { key: "base", label: "Baseline", num: true, fmt: (v) => v.toFixed(3) },
      { key: "better", label: "", fmt: (v) => `<span class="badge ${v ? "good" : "bad"}">${v ? "beats baseline" : "worse"}</span>` },
    ]);
    if (R) {
      const cats = ["Right tool", "Right arguments", "Follow-ups"];
      plot($("#c-rt"), ["keyword", "ml"].map((k, i) => bars(cats, [R[k].tool_accuracy, R[k].arg_accuracy, R[k].followup_accuracy],
        i ? SERIES[0] : OTHER, { name: NAME[k], hovertemplate: `${NAME[k]}: %{y:.0%}<extra></extra>` })),
        { barmode: "group", showlegend: true, xaxis: { type: "category" }, yaxis: { tickformat: ".0%", range: [0, 1] }, margin: { b: 60 } });
      const miss = R.ml.detail.filter((x) => !x.args_ok);
      if (miss.length) table($("#t-rt"), miss, [
        { key: "question", label: "Question", cls: "wrap" },
        { key: "expected_tool", label: "Expected", fmt: (v) => `<code>${esc(v)}</code>` },
        { key: "tool", label: "Chose", fmt: (v) => (v ? `<code>${esc(v)}</code>` : "asked to clarify") },
      ]);
      else $("#t-rt").innerHTML = '<div class="empty">No misses.</div>';
    }
    document.querySelectorAll(".t-agent").forEach((t) => {
      const a = ag.find((x) => x.backend === t.dataset.b);
      table(t, a.detail, [
        { key: "question", label: "Task" },
        { key: "expected_tool", label: "Expected tool", fmt: (v) => `<code>${esc(v)}</code>` },
        { key: "tools_called", label: "Called", fmt: (v) => esc((v || []).join(", ")) },
        { key: "tool_ok", label: "Tool", fmt: (v) => (v ? '<span class="icon-ok">✓</span>' : '<span class="icon-bad">✗</span>') },
        { key: "args_ok", label: "Args", fmt: (v) => (v ? '<span class="icon-ok">✓</span>' : '<span class="icon-bad">✗</span>') },
        { key: "number_reported", label: "Number", fmt: (v) => (v ? '<span class="icon-ok">✓</span>' : '<span class="icon-bad">✗</span>') },
        { key: "seconds", label: "Time", num: true, fmt: (v) => `${v.toFixed(2)} s` },
      ]);
    });
  };

  $("#run").addEventListener("click", (e) => busy(e.currentTarget, "Evaluating (about a minute)…", async () => {
    show(await api.job("/eval/run", {}, { interval: 1500 }));
  }));
  show(await api.get("/eval"));
}

import { api } from "../api.js";
import { $, $$, card, esc, kpi, num, pct, table } from "../ui.js";
import { SERIES, STATUS, bars, plot } from "../charts.js";

export async function render(el) {
  const d = await api.get("/assets");
  const rakes = d.rakes, m = d.metrics;
  const types = [...new Set(rakes.map((r) => r.wagon_type))].sort();
  const statuses = [...new Set(rakes.map((r) => r.status))].sort();
  el.innerHTML = `
    <p class="page-intro">A Random Forest predicts each rake's chance of failing within 30 days from age, km and days since maintenance,
      condition score and recent failures. Scores are out-of-fold: no rake is scored by a model that saw its own outcome.
      The rake allocation optimiser prices this risk into every assignment.</p>
    <div class="grid g-4">
      ${kpi({ label: "Fleet", value: num(rakes.length), unit: "rakes" })}
      ${kpi({ label: "Mean 30-day risk", value: pct(rakes.reduce((a, r) => a + r.failure_risk_30d, 0) / rakes.length, 1) })}
      ${kpi({ label: "High risk (over 30%)", value: num(rakes.filter((r) => r.failure_risk_30d > 0.3).length), accent: true })}
      ${m ? kpi({ label: "Model AUC", value: m.auc.toFixed(3), foot: `vs ${m.baseline_condition_auc.toFixed(3)} for a condition-score rule` }) : ""}
    </div>
    <div class="grid g-2 mt">
      ${card("Risk distribution", `<div class="chart" id="c-h"></div>`, { sub: "number of rakes by predicted 30-day failure risk" })}
      ${card("What drives risk", `<div class="chart" id="c-imp"></div>`, { sub: "Random Forest feature importance" })}
    </div>
    <div class="mt">${card("Inspection list", `
      <div class="form-row" style="padding:0 18px 12px">
        <div class="field"><label>Status</label><div class="checks" id="fs">${statuses.map((s) => `<label><input type="checkbox" value="${s}" ${s === "available" ? "checked" : ""}>${s}</label>`).join("")}</div></div>
        <div class="field"><label>Wagon type</label><div class="checks" id="ft">${types.map((t) => `<label><input type="checkbox" value="${t}">${t}</label>`).join("")}</div></div>
        <div class="field"><label>Flag above <span class="val" id="thr-val">30%</span></label><input type="range" id="thr" min="0.05" max="0.9" step="0.05" value="0.3"></div>
      </div><div id="t-r"></div>`, { flush: true, sub: '<span id="flag-count"></span>' })}</div>`;

  const thr = $("#thr");
  const drawHist = (t) => {
    const e = d.histogram.edges, mids = d.histogram.counts.map((_, i) => (e[i] + e[i + 1]) / 2);
    plot($("#c-h"), [bars(mids, d.histogram.counts, mids.map((x) => (x > t ? STATUS.serious : SERIES[0])), { width: 0.045, hovertemplate: "risk %{x:.0%}<br>%{y} rakes<extra></extra>" })],
      { xaxis: { tickformat: ".0%" }, hovermode: "closest", bargap: 0.05,
        shapes: [{ type: "line", x0: t, x1: t, yref: "paper", y0: 0, y1: 1, line: { color: STATUS.critical, width: 2, dash: "dash" } }] });
  };
  if (m) {
    const imp = Object.entries(m.feature_importance).slice(0, 8).reverse();
    plot($("#c-imp"), [bars(imp.map((x) => Number(x[1])), imp.map((x) => x[0].replaceAll("_", " ")), SERIES[0], { orientation: "h", hovertemplate: "%{y}: %{x:.1%}<extra></extra>" })],
      { xaxis: { tickformat: ".0%", type: "linear" }, yaxis: { type: "category" }, margin: { l: 160 }, hovermode: "closest" });
  }
  const refresh = () => {
    const t = +thr.value;
    $("#thr-val").textContent = pct(t);
    const st = $$("#fs input:checked", el).map((i) => i.value), ty = $$("#ft input:checked", el).map((i) => i.value);
    const rows = rakes.filter((r) => (!st.length || st.includes(r.status)) && (!ty.length || ty.includes(r.wagon_type)) && r.failure_risk_30d > t);
    $("#flag-count").textContent = `${rows.length} rakes flagged`;
    drawHist(t);
    table($("#t-r"), rows, [
      { key: "rake_code", label: "Rake", fmt: (v) => `<b>${esc(v)}</b>` },
      { key: "wagon_type", label: "Type" },
      { key: "status", label: "Status", fmt: (v) => `<span class="badge ${v === "available" ? "good" : v === "maintenance" ? "warn" : "info"}">${esc(v)}</span>` },
      { key: "station", label: "At" },
      { key: "age_years", label: "Age (y)", num: true, fmt: (v) => num(v, 1) },
      { key: "km_since_maintenance", label: "km since maint.", num: true, fmt: (v) => num(v) },
      { key: "days_since_maintenance", label: "Days since maint.", num: true },
      { key: "condition_score", label: "Condition", num: true, fmt: (v) => num(v, 0) },
      { key: "failure_risk_30d", label: "30-day risk", bar: { max: 1, color: STATUS.serious }, fmt: (v) => pct(v) },
    ], { sortKey: "failure_risk_30d", maxRows: 300 });
  };
  thr.addEventListener("input", refresh);
  $$("#fs input, #ft input", el).forEach((i) => i.addEventListener("change", refresh));
  refresh();
}

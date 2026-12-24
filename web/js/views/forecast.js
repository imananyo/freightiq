import { api } from "../api.js";
import { $, $$, busy, card, esc, kpi, pct, rememberFields, table, tons } from "../ui.js";
import { SERIES, bars, line, plot } from "../charts.js";

const MODELS = { sarimax: "SARIMAX", lightgbm: "LightGBM", seasonal_naive: "Seasonal naive" };
const CHOICES = { best: "Best (auto)", ...MODELS };
const MODEL_COLOR = { seasonal_naive: SERIES[2], sarimax: SERIES[1], lightgbm: SERIES[6] };

export async function render(el, ctx) {
  const meta = await ctx.meta();
  el.innerHTML = `
    <p class="page-intro">Daily tons booked, per commodity. Three models compete: <b>seasonal naive</b> (same weekday last week),
      <b>SARIMAX</b> (weekly seasonality, annual Fourier terms and trend) and <b>LightGBM</b> on lags of 28 days or more. Accuracy comes from a
      walk-forward backtest: four consecutive 28-day windows, each forecast only from the data before it.</p>
    ${card("", `<div class="form-row" style="grid-template-columns:minmax(160px,1fr) auto minmax(160px,1fr) auto">
      <div class="field"><label>Commodity</label><select class="input" id="c"><option>All</option>${meta.commodities.map((c) => `<option>${c}</option>`).join("")}</select></div>
      <div class="field"><label>Model</label><div class="seg" id="m">${Object.entries(CHOICES).map(([k, v], i) => `<button data-k="${k}" class="${i === 0 ? "on" : ""}">${v}</button>`).join("")}</div></div>
      <div class="field"><label>Horizon <span class="val" id="h-val">28 days</span></label><input type="range" id="h" min="7" max="28" step="7" value="28"></div>
      <div class="field"><button class="btn primary" id="go">Update forecast</button></div></div>`)}
    <div id="out" class="mt"></div>`;
  let model = "best";
  $$("#m button", el).forEach((b) => b.addEventListener("click", () => {
    $$("#m button", el).forEach((x) => x.classList.remove("on")); b.classList.add("on"); model = b.dataset.k; $("#go").click();
  }));
  const h = $("#h");
  h.addEventListener("input", () => { $("#h-val").textContent = `${h.value} days`; });
  rememberFields(el, "forecast:form", ["c", "h"]);

  async function run() {
    const c = $("#c").value;
    const r = await api.get(`/forecast?${api.qs({ commodity: c, days: h.value, model, backtest: true })}`);
    const vsLy = r.same_period_last_year ? r.forecast_total / r.same_period_last_year - 1 : null;
    const best = r.backtest_summary[0];
    $("#out").innerHTML = `
      <div class="grid g-4">
        ${kpi({ label: `Forecast · next ${r.horizon} days`, value: tons(r.forecast_total), accent: true, foot: esc(MODELS[r.model]) + (r.requested_model === "best" ? " · picked by backtest" : "") })}
        ${kpi({ label: `Last ${r.horizon} days, actual`, value: tons(r.last_period_actual) })}
        ${kpi({ label: "Same period last year", value: tons(r.same_period_last_year), delta: vsLy, deltaGood: "none", deltaText: vsLy === null ? "" : `${pct(vsLy, 1)} forecast vs last year` })}
        ${kpi({ label: "Best backtest model", value: esc(MODELS[best.model]), foot: `WAPE ${pct(best.wape, 1)}` })}
      </div>
      <div class="mt">${card(`${esc(c)}: daily tons`, `<div class="chart tall" id="c-fc"></div>`, { sub: `last 180 days and forecast${r.interval ? ` · shaded = 80% interval (${r.interval === "model" ? "from the model" : "from backtest errors"})` : ""}` })}</div>
      <div class="grid g-2 mt">
        ${card("Backtest error by model", `<div class="chart short" id="c-bt"></div>`, { sub: "mean WAPE across 4 folds · lower is better" })}
        ${card("Per-fold results", `<div id="t-bt"></div>`, { flush: true })}
      </div>`;
    const hx = r.history.map((p) => p.date), hy = r.history.map((p) => p.tons / 1e3);
    const fx = r.forecast.map((p) => p.date), fy = r.forecast.map((p) => p.yhat / 1e3);
    const traces = [line(hx, hy, "Actual", SERIES[0], { hovertemplate: "%{y:,.1f} kt<extra>actual</extra>" })];
    if (r.forecast[0].lo !== null) {
      traces.push({ x: [...fx, ...fx.slice().reverse()], y: [...r.forecast.map((p) => p.hi / 1e3), ...r.forecast.map((p) => p.lo / 1e3).reverse()],
        type: "scatter", mode: "lines", fill: "toself", fillcolor: "rgba(244,114,48,0.14)", line: { width: 0, color: "rgba(0,0,0,0)" }, hoverinfo: "skip", name: "80% interval" });
    }
    traces.push(line([hx[hx.length - 1], ...fx], [hy[hy.length - 1], ...fy], `Forecast (${MODELS[r.model]})`, SERIES[1], { hovertemplate: "%{y:,.1f} kt<extra>forecast</extra>" }));
    plot($("#c-fc"), traces, { showlegend: true, margin: { b: 60 }, yaxis: { title: { text: "kt / day", font: { size: 11 } } } });
    const bs = r.backtest_summary;
    plot($("#c-bt"), [bars(bs.map((b) => MODELS[b.model]), bs.map((b) => b.wape), bs.map((b) => MODEL_COLOR[b.model]), { hovertemplate: "%{x}: %{y:.1%}<extra></extra>" })],
      { xaxis: { type: "category" }, yaxis: { tickformat: ".0%" }, hovermode: "closest" });
    table($("#t-bt"), r.backtest, [
      { key: "fold_origin", label: "Fold origin" },
      { key: "model", label: "Model", fmt: (v) => esc(MODELS[v]) },
      { key: "wape", label: "WAPE", num: true, fmt: (v) => pct(v, 1) },
      { key: "bias_pct", label: "Bias", num: true, fmt: (v) => pct(v, 1) },
    ]);
  }
  $("#go").addEventListener("click", (e) => busy(e.currentTarget, "Forecasting…", run));
  $("#c").addEventListener("change", () => $("#go").click());
  $("#out").innerHTML = `<div class="loader"><span class="spinner"></span>Fitting models and backtesting…</div>`;
  await run();
}

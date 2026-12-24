import { api } from "../api.js";
import { $, busy, card, esc, hours, kpi, mins, num, pathHtml, pct, rememberFields, stationOptions, table } from "../ui.js";
import { SERIES, STATUS, bars, plot } from "../charts.js";

const localDate = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const tomorrow8 = () => `${localDate(new Date(Date.now() + 864e5))}T08:00`;

export async function render(el, ctx) {
  const [meta, stations] = await Promise.all([ctx.meta(), ctx.stations()]);
  el.innerHTML = `
    <p class="page-intro">LightGBM predicts, for each leg, the chance of a delay, the delay size if it happens, and the transit time.
      Weather and congestion default to their historical averages for that date and segment. Set an override to test a scenario.</p>
    <div class="grid g-side">
      ${card("Shipment", `<div class="form">
        <div class="field"><label>Origin</label><select class="input" id="o">${stationOptions(stations, "DHN")}</select></div>
        <div class="field"><label>Destination</label><select class="input" id="d">${stationOptions(stations, "JNPT")}</select></div>
        <div class="form-row">
          <div class="field"><label>Commodity</label><select class="input" id="c">${meta.commodities.map((c) => `<option>${c}</option>`).join("")}</select></div>
          <div class="field"><label>Tons</label><input class="input" id="t" type="number" min="100" max="6000" step="100" value="3500"></div>
        </div>
        <div class="field"><label>Departure</label><input class="input" id="dep" type="datetime-local" value="${tomorrow8()}"></div>
        <div class="field"><label>Weather override <span class="val" id="w-val">history</span></label><input type="range" id="w" min="0" max="1" step="0.05" value="0"></div>
        <div class="field"><label>Congestion override <span class="val" id="g-val">history</span></label><input type="range" id="g" min="0" max="2.5" step="0.05" value="0"></div>
        <button class="btn primary" id="go">Predict</button></div>`)}
      <div id="out"></div>
    </div>`;
  const w = $("#w"), g = $("#g");
  w.addEventListener("input", () => { $("#w-val").textContent = +w.value ? (+w.value).toFixed(2) : "history"; });
  g.addEventListener("input", () => { $("#g-val").textContent = +g.value ? (+g.value).toFixed(2) : "history"; });
  rememberFields(el, "delay:form", ["o", "d", "c", "t", "dep", "w", "g"]);

  async function run() {
    const q = api.qs({ origin: $("#o").value, destination: $("#d").value, commodity: $("#c").value, tons: $("#t").value,
      departure: $("#dep").value, weather: +w.value || null, congestion: +g.value || null });
    const r = await api.get(`/predict/delay?${q}`);
    const late = r.eta_hours - r.scheduled_hours;
    const risk = r.p_late_arrival > 0.6 ? ["bad", "High"] : r.p_late_arrival > 0.3 ? ["warn", "Elevated"] : ["good", "Low"];
    $("#out").innerHTML = `
      <div class="grid g-4">
        ${kpi({ label: "Route", value: num(r.km), unit: "km", foot: `${r.segment_ids.length} legs` })}
        ${kpi({ label: "Chance of arriving late", value: pct(r.p_late_arrival), foot: `<span class="badge ${risk[0]}">${risk[1]} risk</span> · late = over 3 h + 10% of plan` })}
        ${kpi({ label: "Expected delay", value: mins(r.expected_delay_min), foot: `1 in 10 chance of over ${mins(r.delay_p90_min)}` })}
        ${kpi({ label: "Predicted ETA", value: hours(r.eta_hours), delta: late, deltaGood: "down", deltaText: `${late >= 0 ? "+" : ""}${late.toFixed(1)} h vs schedule`, accent: true })}
      </div>
      <div class="mt">${card("Route", pathHtml(r.stations))}</div>
      <div class="grid g-2 mt">
        ${card("Delay probability by leg", `<div class="chart" id="c-legs"></div>`, { sub: "amber over 30% · orange over 50%" })}
        ${card("What drives the model", `<div class="chart" id="c-imp"></div>`, { sub: "share of total gain" })}
      </div>
      <div class="mt">${card("Leg detail", `<div id="t-legs"></div>`, { flush: true })}</div>
      <div class="note mt">Held-out test after ${esc(r.model.split.cutoff_date)}: AUC LightGBM ${r.model.classifier.lightgbm.auc.toFixed(3)} ·
        XGBoost ${r.model.classifier.xgboost.auc.toFixed(3)} · segment-history baseline ${r.model.classifier.baseline_segment_rate.auc.toFixed(3)}.
        ETA error ${r.model.eta.model_mae.toFixed(2)} h vs ${r.model.eta.baseline_mae.toFixed(2)} h baseline.</div>`;
    const legs = r.legs;
    const names = legs.map((l) => `${l.origin}→${l.destination}`);
    plot($("#c-legs"), [bars(names, legs.map((l) => l.p_delay), legs.map((l) => (l.p_delay > 0.5 ? STATUS.serious : l.p_delay > 0.3 ? STATUS.warning : SERIES[0])), {
      customdata: legs.map((l) => [l.expected_delay_min, l.weather_severity, l.congestion_index]),
      hovertemplate: "%{x}<br>P(delay) %{y:.0%}<br>expected %{customdata[0]:.0f} min<br>weather %{customdata[1]:.2f} · congestion %{customdata[2]:.2f}<extra></extra>" })],
      { yaxis: { tickformat: ".0%", range: [0, 1] }, hovermode: "closest", margin: { b: 60 } });
    const imp = Object.entries(r.model.feature_importance).slice(0, 9).reverse();
    plot($("#c-imp"), [bars(imp.map((x) => Number(x[1])), imp.map((x) => x[0].replaceAll("_", " ")), SERIES[0], { orientation: "h", hovertemplate: "%{y}: %{x:.1%}<extra></extra>" })],
      { xaxis: { tickformat: ".0%", type: "linear" }, yaxis: { type: "category" }, margin: { l: 130 }, hovermode: "closest" });
    table($("#t-legs"), legs, [
      { key: "origin", label: "From", fmt: (v) => `<b>${esc(v)}</b>` },
      { key: "destination", label: "To", fmt: (v) => `<b>${esc(v)}</b>` },
      { key: "corridor", label: "Corridor" },
      { key: "distance_km", label: "km", num: true, fmt: (v) => num(v) },
      { key: "base_transit_hours", label: "Scheduled", num: true, fmt: (v) => hours(v) },
      { key: "weather_severity", label: "Weather", num: true, fmt: (v) => num(v, 2) },
      { key: "congestion_index", label: "Congestion", num: true, fmt: (v) => num(v, 2) },
      { key: "p_delay", label: "P(delay)", bar: { max: 1 }, fmt: (v) => pct(v) },
      { key: "delay_if_late_min", label: "If late", num: true, fmt: mins },
      { key: "eta_hours", label: "Predicted", num: true, fmt: hours },
    ]);
  }
  $("#go").addEventListener("click", (e) => busy(e.currentTarget, "Predicting…", run));
  await run();
}

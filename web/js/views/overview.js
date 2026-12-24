import { api } from "../api.js";
import { $, card, esc, inr, kpi, loader, mins, num, pct, table, tons } from "../ui.js";
import { COMMODITY_ORDER, OTHER, SERIES, bars, line, plot } from "../charts.js";

export async function render(el) {
  el.innerHTML = loader("Loading network KPIs…");
  const d = await api.get("/overview");
  const m = d.monthly, last = m[m.length - 1], prev = m[m.length - 2];
  const ch = (a, b) => (b ? a / b - 1 : 0);
  const label = (ym) => new Date(`${ym}-01`).toLocaleString("en-IN", { month: "short", year: "numeric" });

  el.innerHTML = `
    <p class="page-intro">The network at a glance. KPIs compare <b>${label(last.year_month)}</b> with ${label(prev.year_month)} (complete months only).
      A shipment counts as on time if it arrives within 3 h plus 10% of its planned door-to-door time.</p>
    <div class="grid g-5">
      ${kpi({ label: "Shipments", value: num(last.shipments), delta: ch(last.shipments, prev.shipments), deltaText: pct(ch(last.shipments, prev.shipments), 1), foot: label(last.year_month) })}
      ${kpi({ label: "Tons moved", value: tons(last.tons), delta: ch(last.tons, prev.tons), deltaText: pct(ch(last.tons, prev.tons), 1) })}
      ${kpi({ label: "On-time rate", value: pct(last.on_time_rate, 1), delta: last.on_time_rate - prev.on_time_rate, deltaText: `${((last.on_time_rate - prev.on_time_rate) * 100).toFixed(1)} pts`, accent: true })}
      ${kpi({ label: "Avg delay per shipment", value: mins(last.avg_delay_minutes), delta: last.avg_delay_minutes - prev.avg_delay_minutes, deltaGood: "down", deltaText: `${Math.round(last.avg_delay_minutes - prev.avg_delay_minutes)} min` })}
      ${kpi({ label: "Freight cost", value: inr(last.freight_cost_inr), delta: ch(last.freight_cost_inr, prev.freight_cost_inr), deltaGood: "none", deltaText: pct(ch(last.freight_cost_inr, prev.freight_cost_inr), 1) })}
    </div>
    <div class="grid g-2 mt">
      ${card("On-time rate by month", `<div class="chart" id="c-ontime"></div>`, { sub: "share of shipments" })}
      ${card("Tons moved by month", `<div class="chart" id="c-tons"></div>`, { sub: "million tons" })}
    </div>
    <div class="grid g-2 mt">
      ${card("Weekly leg delay rate", `<div class="chart" id="c-weekly"></div>`, { sub: "monsoon and winter fog push delays up" })}
      ${card("Tons by commodity", `<div class="chart" id="c-com"></div>`, { sub: "thousand tons per month" })}
    </div>
    <div class="mt">${card("Corridor performance", `<div id="t-cor"></div>`, { sub: "last 90 days · click a column to sort", flush: true })}</div>
    <div class="grid g-4 mt">
      ${kpi({ label: "All-time shipments", value: num(d.all_time.shipments) })}
      ${kpi({ label: "All-time tons", value: tons(d.all_time.tons) })}
      ${kpi({ label: "All-time on-time rate", value: pct(d.all_time.on_time_rate, 1) })}
      ${kpi({ label: "All-time freight cost", value: inr(d.all_time.cost_inr) })}
    </div>`;

  const months = m.map((r) => `${r.year_month}-01`);
  plot($("#c-ontime"), [line(months, m.map((r) => r.on_time_rate), "On-time", SERIES[0], { mode: "lines+markers", marker: { size: 8, color: SERIES[0], line: { color: "#fff", width: 2 } }, hovertemplate: "%{y:.1%}<extra></extra>" })],
    { yaxis: { tickformat: ".0%" }, xaxis: { type: "date" } });
  plot($("#c-tons"), [bars(months, m.map((r) => r.tons / 1e6), SERIES[0], { hovertemplate: "%{y:.2f} Mt<extra></extra>" })], { xaxis: { type: "date" } });
  plot($("#c-weekly"), [line(d.weekly.map((r) => r.wk), d.weekly.map((r) => r.delay_rate), "Delay rate", SERIES[0], { hovertemplate: "%{y:.1%}<extra>delay rate</extra>" })],
    { yaxis: { tickformat: ".0%" } });

  const top = COMMODITY_ORDER.slice(0, 5);
  const byM = {};
  d.commodity_monthly.forEach((r) => {
    const k = top.includes(r.commodity) ? r.commodity : "Other";
    (byM[k] ||= {})[r.m] = ((byM[k] || {})[r.m] || 0) + r.tons;
  });
  const traces = [...top, "Other"].map((c, i) => {
    const xs = Object.keys(byM[c] || {}).sort();
    return line(xs.map((x) => `${x}-01`), xs.map((x) => byM[c][x] / 1e3), c, c === "Other" ? OTHER : SERIES[i], { hovertemplate: `${c}: %{y:,.0f} kt<extra></extra>` });
  });
  plot($("#c-com"), traces, { showlegend: true, margin: { b: 60 } });

  table($("#t-cor"), d.corridors, [
    { key: "corridor", label: "Corridor", fmt: (v) => `<b>${esc(v)}</b>` },
    { key: "legs", label: "Legs", num: true, fmt: (v) => num(v) },
    { key: "tons", label: "Tons", num: true, fmt: (v) => tons(v) },
    { key: "delay_rate", label: "Leg delay rate", bar: { max: 0.5 }, fmt: (v) => pct(v, 1) },
    { key: "avg_delay_min", label: "Avg delay", num: true, fmt: (v) => mins(v) },
    { key: "congestion", label: "Congestion index", num: true, fmt: (v) => num(v, 2) },
  ], { sortKey: "tons" });
}

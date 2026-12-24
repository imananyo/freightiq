import { api } from "../api.js";
import { $, busy, card, esc, num, table, toast } from "../ui.js";

const SIZES = [10_000, 30_000, 60_000, 150_000, 300_000, 600_000, 1_000_000];

export async function render(el, ctx) {
  const s = await api.get("/pipeline");
  el.innerHTML = `
    <div class="flow">
      <div class="step"><b>1 · Simulate</b><span>Network, seasonal demand, planned schedules, then congestion, weather, Weibull transit times and logistic delays</span></div>
      <span class="arrow">→</span>
      <div class="step"><b>2 · Warehouse</b><span>DuckDB: raw → staging → intermediate → marts, a star schema at shipment-leg grain</span></div>
      <span class="arrow">→</span>
      <div class="step"><b>3 · Test</b><span>Unique, not-null, relationship and range checks on every key table</span></div>
      <span class="arrow">→</span>
      <div class="step"><b>4 · Train</b><span>Delay, ETA, rake failure and demand models, with metrics saved for evaluation</span></div>
    </div>
    <div class="grid g-side mt">
      <div class="grid">
        ${card("Rebuild the platform", `<div class="form">
          <div class="field"><label>Shipments <span class="val" id="n-val">60,000</span></label><input type="range" id="n" min="0" max="${SIZES.length - 1}" step="1" value="2"></div>
          <div class="field"><label>Days of history</label><select class="input" id="days"><option value="365">365</option><option value="548">548</option><option value="730" selected>730</option></select></div>
          <div class="field"><label>Random seed</label><input class="input" id="seed" type="number" value="7" min="0"></div>
          <div class="note">About 5.5 legs per shipment, so 60k shipments make about 330k fact rows. Builds above 300k take several minutes and a few GB of RAM.</div>
          <button class="btn primary" id="build">Build platform</button>
          <div id="log"></div></div>`)}
        ${card("Formula", `<div class="formula">P(delayed) = σ(β₀ + β₁·weather + β₂·congestion + β₃·distance + ε)<br>transit = scheduled × (0.82 + 0.26·Weibull(k=2.2)) + delay</div>`)}
      </div>
      <div class="grid">
        ${card("Last build", s.rows ? `<div class="grid g-4" style="padding-bottom:6px">
            ${["shipment", "shipment_leg", "station", "rake"].map((k) => `<div class="stat"><div class="l">${k.replace("_", " ")}s</div><div class="v">${num(s.rows[k])}</div></div>`).join("")}</div>
            <div class="note">Seed ${s.seed} · ${s.days} days · built in ${s.seconds_total}s</div>` : `<div class="note">No build yet.</div>`)}
        <div class="grid g-2">
          ${card("SQL models", `<div id="t-models"></div>`, { flush: true })}
          ${card("Schema tests", `<div id="t-tests"></div>`, { flush: true })}
        </div>
        ${card("Recent jobs", `<div id="t-jobs"></div>`, { flush: true, sub: "saved across server restarts" })}
        ${card("Explore the warehouse", `<div class="form">
          <textarea class="input" id="sql" rows="4">SELECT corridor, count(*) AS legs, round(avg(delay_minutes), 1) AS avg_delay_min,
       round(avg(is_delayed::INT) * 100, 1) AS delay_pct
FROM marts.fct_shipment_leg GROUP BY 1 ORDER BY legs DESC</textarea>
          <div style="display:flex;gap:8px;align-items:center"><button class="btn" id="run">Run query</button><span class="note">Read-only · one SELECT · max 200 rows</span></div>
          <div id="sql-out"></div></div>`, { sub: "tables: marts.fct_shipment_leg, marts.fct_shipment, marts.dim_station, marts.dim_rake, marts.mart_*" })}
      </div>
    </div>`;

  api.get("/jobs").then((js) => {
    const when = (t) => (t ? new Date(t * 1000).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" }) : "–");
    const badge = { done: "good", failed: "bad", interrupted: "warn", running: "info", queued: "muted" };
    if (!js.length) { $("#t-jobs").innerHTML = '<div class="empty">No jobs yet.</div>'; return; }
    table($("#t-jobs"), js.slice(0, 12), [
      { key: "kind", label: "Job", fmt: (v) => `<b>${esc(v)}</b>` },
      { key: "status", label: "Status", fmt: (v) => `<span class="badge ${badge[v] || "muted"}">${esc(v)}</span>` },
      { key: "submitted", label: "Started", fmt: when },
      { key: "finished", label: "Took", num: true, fmt: (v, r) => (v && r.started ? `${(v - r.started).toFixed(1)} s` : "–") },
    ], { sortKey: "submitted" });
  }).catch(() => {});
  const n = $("#n");
  n.addEventListener("input", () => { $("#n-val").textContent = num(SIZES[+n.value]); });
  if (s.models) table($("#t-models"), s.models, [
    { key: "model", label: "Model", fmt: (v) => `<code>${esc(v)}</code>` },
    { key: "rows", label: "Rows", num: true, fmt: (v) => num(v) },
    { key: "seconds", label: "Time", num: true, fmt: (v) => `${v.toFixed(2)} s` },
  ]);
  if (s.tests) table($("#t-tests"), s.tests, [
    { key: "passed", label: "Result", fmt: (v) => `<span class="badge ${v ? "good" : "bad"}">${v ? "pass" : "fail"}</span>` },
    { key: "test", label: "Test", fmt: (v) => `<code>${esc(v)}</code>` },
  ]);

  $("#build").addEventListener("click", (e) => busy(e.currentTarget, "Building…", async () => {
    const log = $("#log");
    log.innerHTML = `<div class="log">Starting…</div>`;
    await api.job("/pipeline/build", { shipments: SIZES[+n.value], days: +$("#days").value, seed: +$("#seed").value }, {
      interval: 1000, onLog: (lines) => { log.innerHTML = `<div class="log">${esc(lines.join("\n"))}</div>`; } });
    toast("Platform rebuilt. Every page now uses the new data.");
    await ctx.refresh();
    setTimeout(() => render(el, ctx), 300);
  }));

  $("#run").addEventListener("click", (e) => busy(e.currentTarget, "Running…", async () => {
    const r = await api.post("/sql", { sql: $("#sql").value });
    const rows = r.rows;
    if (!rows.length) { $("#sql-out").innerHTML = `<div class="note">No rows.</div>`; return; }
    const cols = Object.keys(rows[0]).map((k) => ({ key: k, label: k, num: typeof rows[0][k] === "number", fmt: (v) => (typeof v === "number" ? num(v, Number.isInteger(v) ? 0 : 2) : esc(v ?? "–")) }));
    table($("#sql-out"), rows, cols);
  }));
}

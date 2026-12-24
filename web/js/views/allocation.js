import { api } from "../api.js";
import { $, $$, busy, card, empty, esc, inr, kpi, load, num, pct, rememberFields, save, table, tons, toggle } from "../ui.js";
import { OTHER, SERIES, bars, plot } from "../charts.js";
import { addStations, arc, fc, fitTo, lineFeature, makeMap, popupOnHover, setGeo } from "../map.js";

let last = load("allocation:last"); // the latest result, kept across page refreshes

export async function render(el, ctx) {
  const [meta, stations] = await Promise.all([ctx.meta(), ctx.stations()]);
  const byCode = Object.fromEntries(stations.map((s) => [s.code, s]));
  el.innerHTML = `
    <p class="page-intro">Assign each pending indent (customer order) one compatible available rake, or leave it unserved at a
      priority-weighted penalty. CBC and CP-SAT solve the same mixed-integer program, and a greedy "nearest rake" dispatcher
      is the baseline. With <b>ML costs</b> on, each assignment's cost includes the predicted delay and the rake's failure risk.</p>
    <div class="grid g-side">
      <div class="grid">
        ${card("Problem", `
          <div class="form">
            <div class="field"><label>Indents to plan <span class="val" id="n-val">60</span></label><input type="range" id="n" min="10" max="120" step="10" value="60"></div>
            <div class="field"><label>Origin regions</label><div class="checks" id="regions">${meta.regions.map((r) => `<label><input type="checkbox" value="${r}">${r}</label>`).join("")}</div>
              <div class="note">None selected = all regions.</div></div>
            <div class="field"><label>Solver time limit <span class="val" id="tl-val">20 s</span></label><input type="range" id="tl" min="5" max="60" step="5" value="20"></div>
            ${toggle("ml", "Use ML costs (predict-then-optimise)", true)}
            <button class="btn primary" id="solve">Solve allocation</button>
          </div>`)}
        ${card("Model", `<div class="formula">min Σ c<sub>ij</sub>·x<sub>ij</sub> + Σ P<sub>i</sub>·u<sub>i</sub><br>s.t. Σ<sub>j</sub> x<sub>ij</sub> + u<sub>i</sub> = 1 (each indent)<br>&nbsp;&nbsp;&nbsp;&nbsp; Σ<sub>i</sub> x<sub>ij</sub> ≤ 1 (each rake)<br>&nbsp;&nbsp;&nbsp;&nbsp; x, u ∈ {0,1}</div>
          <div class="note mt">c<sub>ij</sub> = empty-running km × ₹95 + expected delay × ₹4,200/rake-hour + failure risk × ₹3.5 L + capacity shortfall.
          Wagon types must match the commodity.</div>`)}
      </div>
      <div id="out">${last ? "" : card("", empty("Set the problem size and click <b>Solve allocation</b>. A 60-indent problem takes a few seconds."))}</div>
    </div>`;

  const n = $("#n"), tl = $("#tl");
  n.addEventListener("input", () => { $("#n-val").textContent = n.value; });
  tl.addEventListener("input", () => { $("#tl-val").textContent = `${tl.value} s`; });
  rememberFields(el, "allocation:form", ["n", "tl", "ml"]);
  let map = null;

  $("#solve").addEventListener("click", (e) => busy(e.currentTarget, "Solving…", async () => {
    const regions = $$("#regions input:checked", el).map((i) => i.value);
    last = await api.job("/optimize/assign", { max_indents: +n.value, use_ml_costs: $("#ml").checked, regions, time_limit: +tl.value });
    save("allocation:last", last);
    await show(last);
  }));

  async function show(r) {
    const s = r.summary, best = Math.min(...s.map((x) => x["expected_cost_inr (ML model)"]));
    const plan = r.plan, assigned = plan.filter((p) => p.status === "ASSIGNED");
    const dist = r.distance_only;
    const saving = dist ? dist["expected_cost_inr (ML model)"] - best : null;
    $("#out").innerHTML = `
      <div class="grid g-4">
        ${kpi({ label: "Indents assigned", value: `${assigned.length}<small>/ ${plan.length}</small>`, foot: `${r.rakes_available} rakes available` })}
        ${kpi({ label: "Empty running", value: num(assigned.reduce((a, p) => a + (p.deadhead_km || 0), 0)), unit: "km" })}
        ${kpi({ label: "Expected cost (best plan)", value: inr(best), foot: esc(r.best_solver) })}
        ${dist ? kpi({ label: "Saving vs distance-only plan", value: inr(saving), delta: saving, deltaText: pct(saving / dist["expected_cost_inr (ML model)"], 1), accent: true })
               : kpi({ label: "ML costs", value: "Off", foot: "Turn on to compare with distance-only planning" })}
      </div>
      <div class="grid mt" style="grid-template-columns:minmax(0,3fr) minmax(0,2fr)">
        ${card("Solver comparison", `<div id="t-solvers"></div>`, { flush: true, sub: "gap = distance from the proven bound" })}
        ${card("Expected cost of each plan", `<div class="chart short" id="c-cost"></div>`, { sub: "₹ lakh, scored with the ML cost model" })}
      </div>
      <div class="mt">${card("Assignment map", `<div class="map mid" id="amap"></div>`, { flush: true,
        actions: `<div class="legend"><span><i style="background:${SERIES[1]}"></i>empty move to load point</span><span><i style="background:${SERIES[0]}"></i>loaded run</span></div>` })}</div>
      <div class="mt">${card("Plan", `<div id="t-plan"></div>`, { flush: true, sub: "click a row to highlight it on the map" })}</div>`;

    table($("#t-solvers"), s, [
      { key: "solver", label: "Solver", fmt: (v) => `<b>${esc(v)}</b>` },
      { key: "status", label: "Status", fmt: (v) => `<span class="badge ${/optimal/i.test(v) ? "good" : "muted"}">${esc(v)}</span>` },
      { key: "objective_inr", label: "Objective", num: true, fmt: inr },
      { key: "gap_pct", label: "Gap", num: true, fmt: (v) => (v === null ? "–" : `${v.toFixed(2)}%`) },
      { key: "seconds", label: "Time", num: true, fmt: (v) => `${v.toFixed(2)} s` },
      { key: "served", label: "Served", num: true },
    ]);
    const xs = s.map((x) => x.solver.split(" ")[0]), ys = s.map((x) => x["expected_cost_inr (ML model)"] / 1e5);
    const colors = s.map((x) => (x.solver.startsWith("Greedy") ? OTHER : SERIES[0]));
    if (dist) { xs.push("Distance-only"); ys.push(dist["expected_cost_inr (ML model)"] / 1e5); colors.push(SERIES[1]); }
    plot($("#c-cost"), [bars(xs, ys, colors, { hovertemplate: "%{x}: ₹%{y:,.1f} L<extra></extra>" })], { xaxis: { type: "category" }, hovermode: "closest", margin: { b: 36 } });

    if (map) map.remove();
    map = await makeMap($("#amap"));
    const tableOnly = !map;
    const feats = (sel) => {
      const dead = [], loaded = [];
      assigned.forEach((p) => {
        const [o, d] = p.route.split("->");
        const R = byCode[p.rake_at], O = byCode[o], D = byCode[d];
        const hi = sel && sel.indent_id === p.indent_id;
        if (p.rake_at !== o) dead.push(lineFeature(arc([R.lon, R.lat], [O.lon, O.lat], 0.22), { hi: hi ? 1 : 0, label: `${p.rake} ${p.rake_at} → ${o} (empty, ${num(p.deadhead_km)} km)` }));
        loaded.push(lineFeature(arc([O.lon, O.lat], [D.lon, D.lat], 0.12), { hi: hi ? 1 : 0, label: `Indent ${p.indent_id}: ${p.commodity} ${o} → ${d}, ${tons(p.tons)}` }));
      });
      return { dead: fc(dead), loaded: fc(loaded) };
    };
    const draw = (sel) => { if (tableOnly) return; const f = feats(sel); setGeo(map, "dead", f.dead); setGeo(map, "loaded", f.loaded); };
    draw(null);
    if (!tableOnly) {
    const w = ["case", ["==", ["get", "hi"], 1], 5, 1.8];
    map.addLayer({ id: "loaded", type: "line", source: "loaded", paint: { "line-color": SERIES[0], "line-width": w, "line-opacity": 0.75 } });
    map.addLayer({ id: "dead", type: "line", source: "dead", paint: { "line-color": SERIES[1], "line-width": w, "line-dasharray": [2, 1.5] } });
    addStations(map, stations, { radius: 3.5 });
    popupOnHover(map, "loaded", (p) => esc(p.label));
    popupOnHover(map, "dead", (p) => esc(p.label));
    }

    table($("#t-plan"), plan, [
      { key: "indent_id", label: "Indent", num: true },
      { key: "commodity", label: "Commodity" },
      { key: "route", label: "Route", fmt: (v) => `<b>${esc(v.replace("->", " → "))}</b>` },
      { key: "tons", label: "Tons", num: true, fmt: (v) => num(v) },
      { key: "priority", label: "Priority", num: true, fmt: (v) => `<span class="badge ${v === 1 ? "bad" : v === 2 ? "warn" : "muted"}">P${v}</span>` },
      { key: "rake", label: "Rake", fmt: (v) => esc(v ?? "–") },
      { key: "rake_at", label: "Rake at", fmt: (v) => esc(v ?? "–") },
      { key: "deadhead_km", label: "Empty km", num: true, fmt: (v) => num(v) },
      { key: "exp_delay_min", label: "Exp. delay", num: true, fmt: (v) => (v === null ? "–" : `${num(v)} min`) },
      { key: "failure_risk", label: "Rake risk", num: true, fmt: (v) => pct(v, 1) },
      { key: "cost_inr", label: "Cost", num: true, fmt: inr },
      { key: "status", label: "Status", fmt: (v) => `<span class="badge ${v === "ASSIGNED" ? "good" : "bad"}">${esc(v)}</span>` },
    ], { sortKey: "cost_inr", onRow: (row) => {
      draw(row);
      const [o, d] = row.route.split("->");
      if (map) fitTo(map, [o, d, row.rake_at].filter(Boolean).map((c) => [byCode[c].lon, byCode[c].lat]), 80);
    } });
  }
  if (last) await show(last);
  return () => { if (map) map.remove(); };
}

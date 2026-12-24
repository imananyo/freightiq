import { api } from "../api.js";
import { $, $$, busy, card, empty, esc, hours, kpi, mins, num, pathHtml, pct, rememberFields, stationOptions, tons, toggle } from "../ui.js";
import { SERIES } from "../charts.js";
import { addStations, fc, fitTo, lineFeature, makeMap, popupOnHover, setGeo } from "../map.js";

// the next 20 July (peak monsoon), to show the risk-aware route differing from the shortest one
const nextMonsoon = () => { const t = new Date(); const y = t.getMonth() > 6 || (t.getMonth() === 6 && t.getDate() > 20) ? t.getFullYear() + 1 : t.getFullYear(); return `${y}-07-20T08:00`; };

export async function render(el, ctx) {
  const [meta, stations] = await Promise.all([ctx.meta(), ctx.stations()]);
  const byCode = Object.fromEntries(stations.map((s) => [s.code, s]));
  const coords = (codes) => codes.map((c) => [byCode[c].lon, byCode[c].lat]);
  el.innerHTML = `
    <div class="tabs"><button class="on" data-t="route">Risk-aware routing</button><button data-t="cvrp">Multi-stop consolidation</button></div>
    <div id="tab"></div>`;
  let map = null;
  const cleanupMap = () => { if (map) { map.remove(); map = null; } };

  async function routeTab() {
    $("#tab").innerHTML = `
      <p class="page-intro">Compare the route with the shortest scheduled running time against the route with the lowest <b>predicted</b> ETA,
        where every segment's cost includes the ML model's expected delay for that departure.</p>
      <div class="grid g-side">
        ${card("Shipment", `<div class="form">
          <div class="field"><label>Origin</label><select class="input" id="o">${stationOptions(stations, "TLHR")}</select></div>
          <div class="field"><label>Destination</label><select class="input" id="d">${stationOptions(stations, "DLI")}</select></div>
          <div class="form-row">
            <div class="field"><label>Commodity</label><select class="input" id="c">${meta.commodities.map((c) => `<option>${c}</option>`).join("")}</select></div>
            <div class="field"><label>Tons</label><input class="input" id="t" type="number" min="100" max="6000" step="100" value="3500"></div>
          </div>
          <div class="field"><label>Departure</label><input class="input" id="dep" type="datetime-local" value="${nextMonsoon()}"></div>
          <div class="note">Try a monsoon date (July) and then a winter one to see the recommendation change.</div>
          <button class="btn primary" id="go">Compare routes</button></div>`)}
        <div id="rout">${card("", empty("Pick a shipment and click <b>Compare routes</b>."))}</div>
      </div>`;
    rememberFields($("#tab"), "routes:form", ["o", "d", "c", "t", "dep"]);
    $("#go").addEventListener("click", (e) => busy(e.currentTarget, "Scoring routes…", async () => {
      const q = api.qs({ origin: $("#o").value, destination: $("#d").value, commodity: $("#c").value, tons: $("#t").value, departure: $("#dep").value });
      const r = await api.get(`/route?${q}`);
      const f = r.fastest, b = r.recommended, same = f.stations.join() === b.stations.join();
      const opt = (x, title, best) => `<div class="option ${best ? "best" : ""}"><h4>${title}${best ? ' <span class="badge info">Recommended</span>' : ""}</h4>
        ${pathHtml(x.stations)}
        <div class="stats">
          <div class="stat"><div class="l">Predicted ETA</div><div class="v">${hours(x.eta_hours)}</div></div>
          <div class="stat"><div class="l">Expected delay</div><div class="v">${mins(x.expected_delay_min)}</div></div>
          <div class="stat"><div class="l">Chance of late arrival</div><div class="v">${pct(x.p_late_arrival)}</div></div>
        </div><div class="note">${num(x.km)} km · ${x.stations.length - 1} legs · ${hours(x.base_hours)} scheduled running</div></div>`;
      $("#rout").innerHTML = `
        <div class="grid g-3">
          ${kpi({ label: "Time saved by recommendation", value: hours(Math.max(0, f.eta_hours - b.eta_hours)), accent: true })}
          ${kpi({ label: "Expected delay avoided", value: mins(Math.max(0, f.expected_delay_min - b.expected_delay_min)) })}
          ${kpi({ label: "Distance difference", value: num(Math.abs(b.km - f.km)), unit: "km", foot: b.km > f.km ? "longer than the shortest-time route" : b.km < f.km ? "shorter than the shortest-time route" : "same distance" })}
        </div>
        <div class="mt">${card("Options", same ? `${opt(b, "Shortest running time", true)}<div class="note mt">The shortest route is also the lowest-risk route for this departure.</div>`
          : `<div class="compare">${opt(f, "Shortest running time", false)}${opt(b, "Lowest predicted ETA", true)}</div>`)}</div>
        <div class="mt">${card("Map", `<div class="map mid" id="rmap"></div>`, { flush: true,
          actions: `<div class="legend"><span><i style="background:${SERIES[1]}"></i>shortest running time</span><span><i style="background:${SERIES[0]}"></i>recommended</span></div>` })}</div>
        <div class="mt">${card(`All ${r.alternatives.length} candidates`, `<table class="t"><thead><tr><th>Path</th><th class="num">km</th><th class="num">Scheduled</th><th class="num">Expected delay</th><th class="num">Predicted ETA</th></tr></thead>
          <tbody>${r.alternatives.map((a) => `<tr><td>${esc(a.stations.join(" › "))}</td><td class="num">${num(a.km)}</td><td class="num">${hours(a.base_hours)}</td><td class="num">${mins(a.expected_delay_min)}</td><td class="num"><b>${hours(a.eta_hours)}</b></td></tr>`).join("")}</tbody></table>`, { flush: true })}</div>`;
      cleanupMap();
      map = await makeMap($("#rmap"));
      if (!map) return;
      setGeo(map, "fast", fc([lineFeature(coords(f.stations))]));
      setGeo(map, "rec", fc([lineFeature(coords(b.stations))]));
      map.addLayer({ id: "fast", type: "line", source: "fast", layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": SERIES[1], "line-width": 7, "line-opacity": 0.85 } });
      map.addLayer({ id: "rec", type: "line", source: "rec", layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": SERIES[0], "line-width": 3.5 } });
      addStations(map, stations.filter((s) => f.stations.includes(s.code) || b.stations.includes(s.code)), { radius: 4 });
      fitTo(map, coords([...f.stations, ...b.stations]));
    }));
  }

  async function cvrpTab() {
    const defaults = [["PUNE", 1200], ["SUR", 900], ["BRC", 1500], ["ADI", 1300], ["ST", 800], ["SC", 1100]];
    $("#tab").innerHTML = `
      <p class="page-intro">Rakes start at a depot, collect loads from several stations and return, staying within rake capacity
        (capacitated vehicle routing, OR-Tools). With risk-aware costs, expected delay adds a km-equivalent penalty to each arc.</p>
      <div class="grid g-side">
        ${card("Pickups", `<div class="form">
          <div class="field"><label>Depot</label><select class="input" id="dep">${stationOptions(stations, "JNPT")}</select></div>
          <div class="form-row">
            <div class="field"><label>Rake capacity (t)</label><input class="input" id="cap" type="number" value="3800" min="500" step="100"></div>
            <div class="field"><label>Rakes</label><input class="input" id="nv" type="number" value="3" min="1" max="20"></div>
          </div>
          <div class="field"><label>Stops (station · tons)</label><div id="stops" class="grid" style="gap:8px"></div>
            <button class="btn sm ghost" id="add" style="justify-self:start">+ Add stop</button></div>
          ${toggle("risk", "Risk-aware arc costs", true)}
          <button class="btn primary" id="go">Plan consolidation</button></div>`)}
        <div id="vout">${card("", empty("Edit the stops and click <b>Plan consolidation</b>."))}</div>
      </div>`;
    const stopRow = (code, t) => `<div class="form-row stop" style="grid-template-columns:1fr 110px 32px">
      <select class="input">${stationOptions(stations, code)}</select><input class="input" type="number" min="1" value="${t}">
      <button class="btn sm ghost rm" title="Remove">✕</button></div>`;
    const addStop = (c, t) => {
      $("#stops").insertAdjacentHTML("beforeend", stopRow(c, t));
      const row = $("#stops").lastElementChild;
      $(".rm", row).addEventListener("click", () => row.remove());
    };
    defaults.forEach(([c, t]) => addStop(c, t));
    $("#add").addEventListener("click", () => addStop("NGP", 1000));
    $("#go").addEventListener("click", (e) => busy(e.currentTarget, "Solving routing problem…", async () => {
      const stops = {};
      $$(".stop", el).forEach((r) => { const c = $("select", r).value, t = +$("input", r).value; if (t > 0) stops[c] = (stops[c] || 0) + t; });
      const res = await api.job("/optimize/consolidate", { depot: $("#dep").value, stops, rake_capacity_tons: +$("#cap").value, rakes: +$("#nv").value, risk_aware: $("#risk").checked });
      $("#vout").innerHTML = `
        <div class="grid g-3">
          ${kpi({ label: "Plan cost", value: num(res.total_cost_km_eq), unit: "km-eq", foot: esc(res.objective_note) })}
          ${kpi({ label: "Saving vs separate trips", value: `${res.saving_pct}%`, accent: true, foot: `${num(res.naive_out_and_back_km_eq)} km-eq out-and-back` })}
          ${kpi({ label: "Stops not served", value: res.dropped_stops.length, foot: res.dropped_stops.length ? `Over capacity: ${esc(res.dropped_stops.join(", "))}` : "All stops fit" })}
        </div>
        <div class="mt">${card("Routes", res.routes.map((r, i) => `<div class="option mt" style="border-left:4px solid ${SERIES[i % SERIES.length]}">
          <h4>${esc(r.rake)} <span class="badge muted">${tons(r.load_tons)} · ${pct(r.utilisation)} full</span></h4>${pathHtml(r.stops)}
          <div class="note" style="margin-top:6px">Rail path: ${esc(r.rail_path.join(" › "))}</div></div>`).join("") || empty("No routes."))}</div>
        <div class="mt">${card("Map", `<div class="map mid" id="vmap"></div>`, { flush: true })}</div>`;
      cleanupMap();
      map = await makeMap($("#vmap"));
      if (!map) return;
      res.routes.forEach((r, i) => {
        setGeo(map, `r${i}`, fc([lineFeature(coords(r.rail_path), { label: `${r.rake}: ${r.stops.join(" › ")}` })]));
        map.addLayer({ id: `r${i}`, type: "line", source: `r${i}`, layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": SERIES[i % SERIES.length], "line-width": 4, "line-offset": i * 3 } });
        popupOnHover(map, `r${i}`, (p) => esc(p.label));
      });
      const used = new Set(res.routes.flatMap((r) => r.rail_path));
      addStations(map, stations.filter((s) => used.has(s.code) || s.code in stops), { radius: 4 });
      fitTo(map, coords([...used]));
    }));
  }

  $$(".tabs button", el).forEach((b) => b.addEventListener("click", () => {
    $$(".tabs button", el).forEach((x) => x.classList.remove("on"));
    b.classList.add("on");
    cleanupMap();
    (b.dataset.t === "route" ? routeTab : cvrpTab)();
  }));
  await routeTab();
  return cleanupMap;
}

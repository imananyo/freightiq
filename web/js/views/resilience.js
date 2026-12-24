import { api } from "../api.js";
import { $, $$, busy, card, empty, esc, hours, kpi, num, pct, table, tons } from "../ui.js";
import { SERIES, STATUS, bars, plot } from "../charts.js";
import { addStations, fc, lineFeature, makeMap, popupOnHover, pointFeature, setGeo } from "../map.js";

export async function render(el, ctx) {
  const [stations, segs] = await Promise.all([ctx.stations(), api.cached("/segments")]);
  const byCode = Object.fromEntries(stations.map((s) => [s.code, s]));
  const pairs = [...new Set(segs.map((s) => [s.origin, s.destination].sort().join("-")))].sort();
  el.innerHTML = `
    <p class="page-intro">Where the network is fragile. <b>Criticality</b> combines weighted betweenness centrality (the share of fastest paths
      through a station) with historical tonnage and delay rate. Close stations or lines to see how the 300 largest flows reroute.</p>
    <div class="grid g-2">
      ${card("Most critical stations", `<div class="chart tall" id="c-b"></div>`, { sub: "criticality = 0.5·centrality + 0.3·traffic + 0.2·delay" })}
      ${card("Closure scenario", `<div class="form">
        <div class="field"><label>Close stations</label>
          <select class="input" id="cs" multiple size="6">${stations.map((s) => `<option value="${s.code}" ${s.code === "DDU" ? "selected" : ""}>${esc(s.code)} · ${esc(s.name)}</option>`).join("")}</select>
          <div class="note">Ctrl/Cmd-click to select several.</div></div>
        <div class="field"><label>Close line segments</label>
          <select class="input" id="cg" multiple size="5">${pairs.map((p) => `<option value="${p}">${p.replace("-", " ↔ ")}</option>`).join("")}</select></div>
        <div style="display:flex;gap:8px"><button class="btn primary" id="go">Run scenario</button><button class="btn" id="clear">Clear</button></div>
      </div>`)}
    </div>
    <div id="out" class="mt"></div>`;

  const b = await api.get("/network/bottlenecks?top_n=12");
  const rb = [...b].reverse();
  plot($("#c-b"), [bars(rb.map((x) => x.criticality), rb.map((x) => `${x.station_code} · ${x.station_name}`), SERIES[0], {
    orientation: "h", customdata: rb.map((x) => [x.betweenness, x.hist_tons / 1e6, x.delay_rate]),
    hovertemplate: "%{y}<br>criticality %{x:.2f}<br>betweenness %{customdata[0]:.3f}<br>%{customdata[1]:.1f} Mt departed<br>delay rate %{customdata[2]:.1%}<extra></extra>" })],
    { margin: { l: 170 }, hovermode: "closest" });

  $("#clear").addEventListener("click", () => { $$("#cs option, #cg option", el).forEach((o) => { o.selected = false; }); });
  let map = null;
  $("#go").addEventListener("click", (e) => busy(e.currentTarget, "Rerouting flows…", async () => {
    const st = $$("#cs option:checked", el).map((o) => o.value);
    const sg = $$("#cg option:checked", el).map((o) => o.value.split("-"));
    const r = await api.post("/network/what-if", { stations: st, segments: sg });
    $("#out").innerHTML = `
      <div class="grid g-4">
        ${kpi({ label: "Flows rerouted", value: `${r.flows_rerouted}<small>/ ${r.flows_checked}</small>` })}
        ${kpi({ label: "Flows losing service", value: r.flows_disconnected, foot: r.flows_disconnected ? "origin or destination closed, or cut off" : "every flow still has a path" })}
        ${kpi({ label: "Tons affected", value: tons(r.tons_affected), accent: true })}
        ${kpi({ label: "Extra time per affected ton", value: `+${hours(r.ton_weighted_extra_hours)}` })}
      </div>
      <div class="grid g-2 mt">
        ${card("Scenario map", `<div class="map mid" id="wmap"></div>`, { flush: true,
          actions: `<div class="legend"><span><i style="background:${STATUS.critical}"></i>closed</span></div>` })}
        ${card("Affected flows", r.affected.length ? `<div id="t-a"></div>` : empty("No major flow is affected."), { flush: true })}
      </div>`;
    if (r.affected.length) table($("#t-a"), r.affected, [
      { key: "origin", label: "From", fmt: (v) => `<b>${esc(v)}</b>` },
      { key: "destination", label: "To", fmt: (v) => `<b>${esc(v)}</b>` },
      { key: "tons", label: "Tons", num: true, fmt: tons },
      { key: "base_hours", label: "Before", num: true, fmt: hours },
      { key: "new_hours", label: "After", num: true, fmt: (v) => (v === null ? "–" : hours(v)) },
      { key: "extra_hours", label: "Extra", num: true, fmt: (v) => (v === null ? "–" : `+${hours(v)}`) },
      { key: "status", label: "Status", fmt: (v) => `<span class="badge ${v === "rerouted" ? "warn" : "bad"}">${esc(v)}</span>` },
    ], { sortKey: "tons" });
    if (map) map.remove();
    map = await makeMap($("#wmap"));
    if (!map) return;
    const segFeat = segs.map((s) => lineFeature([[byCode[s.origin].lon, byCode[s.origin].lat], [byCode[s.destination].lon, byCode[s.destination].lat]],
      { closed: sg.some(([a, c]) => (a === s.origin && c === s.destination) || (c === s.origin && a === s.destination)) || st.includes(s.origin) || st.includes(s.destination) ? 1 : 0 }));
    setGeo(map, "net", fc(segFeat));
    map.addLayer({ id: "net", type: "line", source: "net", paint: {
      "line-color": ["case", ["==", ["get", "closed"], 1], STATUS.critical, "#9dc8f7"], "line-width": ["case", ["==", ["get", "closed"], 1], 4, 2] } });
    addStations(map, stations, { radius: 3.5 });
    setGeo(map, "closed", fc(st.map((c) => pointFeature([byCode[c].lon, byCode[c].lat], { code: c }))));
    map.addLayer({ id: "closed", type: "circle", source: "closed", paint: { "circle-radius": 9, "circle-color": STATUS.critical, "circle-stroke-color": "#fff", "circle-stroke-width": 2 } });
    popupOnHover(map, "closed", (p) => `<b>${esc(p.code)}</b> closed`);
    void num; void pct;
  }));
  $("#go").click();
  return () => { if (map) map.remove(); };
}

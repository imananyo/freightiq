import { api } from "../api.js";
import { $, $$, card, esc, num, pct, stationOptions, table, tons } from "../ui.js";
import { addStations, fc, lineFeature, makeMap, popupOnHover, setGeo } from "../map.js";

const METRICS = {
  delay_rate: { label: "Delay rate", fmt: (v) => pct(v, 1) },
  avg_congestion: { label: "Congestion", fmt: (v) => num(v, 2) },
  tons: { label: "Tons", fmt: (v) => tons(v) },
};

export async function render(el, ctx) {
  const [stations, segs] = await Promise.all([ctx.stations(), api.cached("/segments")]);
  const byCode = Object.fromEntries(stations.map((s) => [s.code, s]));
  el.innerHTML = `
    <div class="grid g-side">
      <div class="grid">
        ${card("Map layers", `
          <div class="form">
            <div class="field"><label>Colour segments by</label>
              <div class="seg" id="metric">${Object.entries(METRICS).map(([k, m], i) => `<button data-k="${k}" class="${i === 0 ? "on" : ""}">${m.label}</button>`).join("")}</div></div>
            <div class="ramp"><span>low</span><b></b><span>high</span></div>
            <div class="note">Line width shows tons carried. Circle size shows tons departing each station. Hover for detail.</div>
          </div>`)}
        ${card("Station detail", `<div id="st-detail" class="note">Click a station on the map or in the table.</div>`)}
        ${card("Proximity search", `
          <div class="form">
            <div class="field"><label>Centre station</label><select class="input" id="near-c">${stationOptions(stations, "DHN")}</select></div>
            <div class="field"><label>Radius <span class="val" id="near-r-val">200 km</span></label><input type="range" id="near-r" min="25" max="600" step="25" value="200"></div>
            <div id="near-out"></div>
          </div>`)}
      </div>
      <div class="grid">
        ${card("Freight network", `<div class="map" id="map"></div>`, { sub: `${stations.length} stations · ${segs.length} directed segments`, flush: true })}
        ${card("Segments", `<div id="t-seg"></div>`, { sub: "all-time performance", flush: true })}
      </div>
    </div>`;

  let map = null;
  let metric = "delay_rate";
  function showStation(code) {
    const s = byCode[code];
    const out = segs.filter((x) => x.origin === code), inn = segs.filter((x) => x.destination === code);
    $("#st-detail").innerHTML = `<div style="font-weight:700;font-size:15px">${esc(s.code)} · ${esc(s.name)}</div>
      <div class="note" style="margin:4px 0 10px">${esc(s.region)} region · role: ${esc(s.role)} · capacity ${tons(s.capacity)}/day</div>
      <div class="grid g-2">
        <div class="stat"><div class="l">Tons departed</div><div class="v">${tons(s.tons)}</div></div>
        <div class="stat"><div class="l">Delay rate</div><div class="v">${pct(s.delay_rate, 1)}</div></div>
        <div class="stat"><div class="l">Congestion</div><div class="v">${num(s.congestion, 2)}</div></div>
        <div class="stat"><div class="l">Connections</div><div class="v">${out.length}</div></div>
      </div>
      <div class="note mt">Links to: ${out.map((x) => esc(x.destination)).join(", ")}</div>`;
    if (map) map.flyTo({ center: [s.lon, s.lat], zoom: 5.5, duration: 800 });
    void inn;
  }

  table($("#t-seg"), segs, [
    { key: "origin", label: "From", fmt: (v) => `<b>${esc(v)}</b>` },
    { key: "destination", label: "To", fmt: (v) => `<b>${esc(v)}</b>` },
    { key: "corridor", label: "Corridor" },
    { key: "km", label: "km", num: true, fmt: (v) => num(v) },
    { key: "tons", label: "Tons", num: true, fmt: (v) => tons(v) },
    { key: "delay_rate", label: "Delay rate", bar: { max: 0.5 }, fmt: (v) => pct(v, 1) },
    { key: "avg_delay_minutes", label: "Avg delay", num: true, fmt: (v) => `${num(v)} min` },
    { key: "avg_congestion", label: "Congestion", num: true, fmt: (v) => num(v, 2) },
  ], { sortKey: "delay_rate", onRow: (r) => showStation(r.origin) });

  const nearC = $("#near-c"), nearR = $("#near-r");
  async function near() {
    $("#near-r-val").textContent = `${nearR.value} km`;
    const r = await api.get(`/stations/${nearC.value}/near?radius_km=${nearR.value}`);
    $("#near-out").innerHTML = r.stations.length
      ? `<table class="t"><tbody>${r.stations.map((s) => `<tr><td><b>${esc(s.station_code)}</b> ${esc(s.station_name)}</td><td class="num">${num(s.distance_km)} km</td></tr>`).join("")}</tbody></table>`
      : `<div class="note">No stations in range.</div>`;
  }
  nearC.addEventListener("change", near);
  nearR.addEventListener("change", near);
  nearR.addEventListener("input", () => { $("#near-r-val").textContent = `${nearR.value} km`; });
  near();
  map = await makeMap($("#map"));
  if (!map) return () => {};
  const maxT = Math.max(...segs.map((s) => s.tons));
  const maxSt = Math.max(...stations.map((s) => s.tons));

  // Merge both directions into one drawn line per station pair (keep the worse metric for colour).
  function segGeo() {
    const vals = segs.map((s) => s[metric]);
    const lo = Math.min(...vals), hi = Math.max(...vals);
    const pairs = {};
    segs.forEach((s) => {
      const k = [s.origin, s.destination].sort().join("|");
      const t = (s[metric] - lo) / (hi - lo || 1);
      if (!pairs[k] || t > pairs[k].t) pairs[k] = { s, t, tons: (pairs[k]?.tons || 0) + s.tons };
      else pairs[k].tons += s.tons;
    });
    return fc(Object.values(pairs).map(({ s, t, tons: tt }) => lineFeature(
      [[byCode[s.origin].lon, byCode[s.origin].lat], [byCode[s.destination].lon, byCode[s.destination].lat]],
      { t, w: 1.5 + 7 * (tt / (2 * maxT)), label: `${s.origin} ↔ ${s.destination}`, corridor: s.corridor,
        delay: pct(s.delay_rate, 1), cong: num(s.avg_congestion, 2), tons: tons(tt), km: num(s.km) })));
  }
  setGeo(map, "segs", segGeo());
  map.addLayer({ id: "segs", type: "line", source: "segs", layout: { "line-cap": "round" }, paint: {
    "line-width": ["get", "w"],
    "line-color": ["interpolate", ["linear"], ["get", "t"], 0, "#cce3fd", 0.35, "#6aabf1", 0.65, "#2370cd", 1, "#0e3d7e"] } });
  addStations(map, stations, { radius: ["+", 2.5, ["*", 6.5, ["sqrt", ["/", ["get", "tons"], maxSt]]]] });
  popupOnHover(map, "segs", (p) => `<div class="pop-title">${esc(p.label)}</div><div class="pop-row">${esc(p.corridor)} · ${p.km} km</div>
    <div class="pop-row">delay rate ${p.delay} · congestion ${p.cong} · ${p.tons}</div>`);
  popupOnHover(map, "stations-c", (p) => `<div class="pop-title">${esc(p.code)} · ${esc(p.name)}</div>
    <div class="pop-row">${esc(p.region)} · ${tons(p.tons)} departed</div><div class="pop-row">delay rate ${pct(p.delay_rate, 1)}</div>`);
  map.on("click", "stations-c", (e) => showStation(e.features[0].properties.code));

  $$("#metric button", el).forEach((b) => b.addEventListener("click", () => {
    $$("#metric button", el).forEach((x) => x.classList.remove("on"));
    b.classList.add("on");
    metric = b.dataset.k;
    setGeo(map, "segs", segGeo());
  }));

  return () => { if (map) map.remove(); };
}

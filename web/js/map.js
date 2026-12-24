// MapLibre helpers. Basemap: CARTO Positron (free, online). Offline, a bundled outline of
// South Asia (Natural Earth, public domain) is drawn instead, so maps still show context.
const STYLE_URL = "https://basemaps.cartocdn.com/gl/positron-gl-style/style.json";
const OFFLINE = {
  version: 8,
  sources: { land: { type: "geojson", data: "/static/vendor/south-asia.geojson" } },
  layers: [
    { id: "bg", type: "background", paint: { "background-color": "#dfe7ef" } },
    { id: "land", type: "fill", source: "land", paint: { "fill-color": ["case", ["==", ["get", "iso"], "IND"], "#fbfbf9", "#f0f0ec"] } },
    { id: "border", type: "line", source: "land", paint: { "line-color": "#c9cfd6", "line-width": 0.8 } },
  ],
};

let styleOk = null;
export const isOnline = () => styleOk === true;
async function styleFor() {
  if (styleOk === null) {
    try {
      const ctl = new AbortController();
      const t = setTimeout(() => ctl.abort(), 3000);
      const r = await fetch(STYLE_URL, { signal: ctl.signal });
      clearTimeout(t);
      styleOk = r.ok;
    } catch { styleOk = false; }
  }
  return styleOk ? STYLE_URL : OFFLINE;
}

function webglOk() {
  try { const c = document.createElement("canvas"); return !!(c.getContext("webgl2") || c.getContext("webgl")); } catch { return false; }
}

// Returns a loaded map, or null (with a message in el) when WebGL is unavailable.
export async function makeMap(el, { center = [80.5, 22.5], zoom = 3.9 } = {}) {
  if (!el) return null;
  if (!webglOk()) {
    el.innerHTML = `<div class="empty">The map needs WebGL, which this browser has turned off. Everything else on the page still works.</div>`;
    return null;
  }
  const map = new maplibregl.Map({ container: el, style: await styleFor(), center, zoom, attributionControl: { compact: true } });
  map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
  await new Promise((r) => (map.loaded() ? r() : map.once("load", r)));
  return map;
}

export function fitTo(map, coords, padding = 60) {
  if (!coords.length) return;
  const b = coords.reduce((bb, c) => bb.extend(c), new maplibregl.LngLatBounds(coords[0], coords[0]));
  map.fitBounds(b, { padding, duration: 600, maxZoom: 7 });
}

export function setGeo(map, id, data) {
  const src = map.getSource(id);
  if (src) src.setData(data);
  else map.addSource(id, { type: "geojson", data });
}

export const fc = (features) => ({ type: "FeatureCollection", features });
export const lineFeature = (coords, props = {}) => ({ type: "Feature", geometry: { type: "LineString", coordinates: coords }, properties: props });
export const pointFeature = (coord, props = {}) => ({ type: "Feature", geometry: { type: "Point", coordinates: coord }, properties: props });

// Stations layer (circles + labels).
export function addStations(map, stations, { id = "stations", radius = null, color = "#191919" } = {}) {
  setGeo(map, id, fc(stations.map((s) => pointFeature([s.lon, s.lat], { ...s }))));
  if (!map.getLayer(`${id}-c`)) {
    map.addLayer({ id: `${id}-c`, type: "circle", source: id, paint: {
      "circle-radius": radius || 4.5, "circle-color": color, "circle-stroke-color": "#ffffff", "circle-stroke-width": 2 } });
    if (!isOnline()) return; // labels need online fonts
    map.addLayer({ id: `${id}-l`, type: "symbol", source: id, layout: {
      "text-field": ["get", "code"], "text-size": 11, "text-offset": [0, -1.2], "text-font": ["Montserrat SemiBold", "Open Sans Bold", "Noto Sans Regular"],
      "text-allow-overlap": false }, paint: { "text-color": "#374151", "text-halo-color": "#ffffff", "text-halo-width": 1.5 } });
  }
}

export function popupOnHover(map, layerId, html) {
  const pop = new maplibregl.Popup({ closeButton: false, closeOnClick: false, offset: 10 });
  map.on("mousemove", layerId, (e) => {
    map.getCanvas().style.cursor = "pointer";
    pop.setLngLat(e.lngLat).setHTML(html(e.features[0].properties)).addTo(map);
  });
  map.on("mouseleave", layerId, () => { map.getCanvas().style.cursor = ""; pop.remove(); });
}

// Smooth great-circle-ish arc between two points (for deadhead/loaded moves).
export function arc(a, b, bend = 0.18, n = 24) {
  const [x1, y1] = a, [x2, y2] = b;
  const mx = (x1 + x2) / 2, my = (y1 + y2) / 2;
  const dx = x2 - x1, dy = y2 - y1;
  const cx = mx - dy * bend, cy = my + dx * bend;
  const pts = [];
  for (let i = 0; i <= n; i++) {
    const t = i / n;
    pts.push([(1 - t) ** 2 * x1 + 2 * (1 - t) * t * cx + t * t * x2, (1 - t) ** 2 * y1 + 2 * (1 - t) * t * cy + t * t * y2]);
  }
  return pts;
}

// Plotly wrappers with one consistent style.
// Categorical slots in fixed order (validated palette); blue sequential ramp.
export const SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"];
export const OTHER = "#9c9c9c";
export const RAMP = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"];
export const STATUS = { good: "#0aac23", warning: "#fbb315", serious: "#f18a59", critical: "#dc3c3d" };
export const COMMODITY_ORDER = ["Coal", "Iron Ore", "Containers", "Cement", "Foodgrains", "Fertilizer", "Steel", "Petroleum", "Automobiles"];

const base = {
  paper_bgcolor: "#ffffff", plot_bgcolor: "#ffffff",
  font: { family: "Inter, Segoe UI, system-ui, sans-serif", size: 12, color: "#4b5563" },
  margin: { l: 48, r: 16, t: 10, b: 36 },
  hovermode: "x unified",
  hoverlabel: { bgcolor: "#ffffff", bordercolor: "#d3d9e3", font: { color: "#191919" } },
  xaxis: { showgrid: false, linecolor: "#d3d9e3", ticks: "outside", tickcolor: "#d3d9e3", zeroline: false },
  yaxis: { gridcolor: "#eef1f5", zeroline: false, linecolor: "#ffffff" },
  legend: { orientation: "h", y: -0.16, x: 0, font: { size: 12 } },
  showlegend: false,
  bargap: 0.25,
};
const config = { displayModeBar: false, responsive: true };

function merge(a, b) {
  const out = { ...a };
  for (const [k, v] of Object.entries(b || {})) {
    out[k] = v && typeof v === "object" && !Array.isArray(v) && a[k] && typeof a[k] === "object" ? merge(a[k], v) : v;
  }
  return out;
}

export function plot(el, traces, layout = {}) {
  if (!el) return;
  traces.forEach((t) => {
    if ((t.type || "scatter") === "scatter" && t.mode !== "markers") t.line = { width: 2, ...(t.line || {}) };
    if (t.type === "bar") t.marker = { ...(t.marker || {}), line: { color: "#ffffff", width: 1 } };
  });
  // fresh copy each time: Plotly writes computed values (e.g. the auto-detected axis type) back into the
  // layout it is given, which would leak one chart's date axis into every chart drawn after it
  Plotly.react(el, traces, merge(structuredClone(base), layout), config);
}

export const line = (x, y, name, color, extra = {}) => ({ x, y, name, type: "scatter", mode: "lines", line: { color }, ...extra });
export const bars = (x, y, color, extra = {}) => ({ x, y, type: "bar", marker: { color, cornerradius: 4 }, ...extra });

export function rampColor(t) {
  const i = Math.max(0, Math.min(RAMP.length - 1, Math.round(t * (RAMP.length - 1))));
  return RAMP[i];
}

export function resizeAll(root) {
  root.querySelectorAll(".js-plotly-plot").forEach((p) => Plotly.Plots.resize(p));
}

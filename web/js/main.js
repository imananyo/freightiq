import { api } from "./api.js";
import { $, esc, toast } from "./ui.js";
import { resizeAll } from "./charts.js";

const I = (d) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${d}</svg>`;
const ICONS = {
  overview: I('<rect x="3" y="3" width="7" height="9" rx="1.5"/><rect x="14" y="3" width="7" height="5" rx="1.5"/><rect x="14" y="12" width="7" height="9" rx="1.5"/><rect x="3" y="16" width="7" height="5" rx="1.5"/>'),
  map: I('<path d="M9 4 3 6v14l6-2 6 2 6-2V4l-6 2-6-2z"/><path d="M9 4v14M15 6v14"/>'),
  delay: I('<circle cx="12" cy="13" r="8"/><path d="M12 9v4l2.5 2.5M9 2h6"/>'),
  allocation: I('<rect x="3" y="7" width="18" height="10" rx="2"/><circle cx="7.5" cy="19" r="1.5"/><circle cx="16.5" cy="19" r="1.5"/><path d="M3 12h18M8 7V4h8v3"/>'),
  routes: I('<circle cx="6" cy="18" r="2.5"/><circle cx="18" cy="6" r="2.5"/><path d="M8.5 18H15a3 3 0 0 0 0-6H9a3 3 0 0 1 0-6h6.5"/>'),
  forecast: I('<path d="M3 3v18h18"/><path d="m7 15 4-4 3 3 6-7"/>'),
  resilience: I('<circle cx="5" cy="12" r="2"/><circle cx="19" cy="5" r="2"/><circle cx="19" cy="19" r="2"/><circle cx="12" cy="12" r="2.5"/><path d="M7 12h2.5M14 10.5 17.5 6.5M14 13.5l3.5 4"/>'),
  assets: I('<path d="M14.7 6.3a4 4 0 0 0-5.4 5.4L3 18l3 3 6.3-6.3a4 4 0 0 0 5.4-5.4l-2.5 2.5-2.4-.6-.6-2.4z"/>'),
  copilot: I('<path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12z"/><path d="M8.5 11h.01M12 11h.01M15.5 11h.01"/>'),
  evaluation: I('<path d="M9 11l2 2 4-4"/><rect x="4" y="3" width="16" height="18" rx="2"/>'),
  data: I('<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5"/><path d="M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/>'),
};

const ROUTES = [
  { group: "Monitor" },
  { id: "overview", label: "Overview", crumb: "Network KPIs and trends", load: () => import("./views/overview.js") },
  { id: "map", label: "Network map", crumb: "Stations, segments and delay hot spots", load: () => import("./views/network.js") },
  { id: "resilience", label: "Resilience", crumb: "Bottlenecks and what-if closures", load: () => import("./views/resilience.js") },
  { group: "Plan" },
  { id: "allocation", label: "Rake allocation", crumb: "Mixed-integer assignment", load: () => import("./views/allocation.js") },
  { id: "routes", label: "Routes & pickups", crumb: "Risk-aware routing and consolidation", load: () => import("./views/routes.js") },
  { group: "Predict" },
  { id: "delay", label: "Delay & ETA", crumb: "Leg-level delay prediction", load: () => import("./views/delay.js") },
  { id: "forecast", label: "Demand forecast", crumb: "Daily tonnage forecasts", load: () => import("./views/forecast.js") },
  { id: "assets", label: "Asset health", crumb: "Rake failure risk", load: () => import("./views/assets.js") },
  { group: "Assist" },
  { id: "copilot", label: "Copilot", crumb: "Ask in plain English", load: () => import("./views/copilot.js") },
  { group: "Platform" },
  { id: "evaluation", label: "Evaluation", crumb: "Solver gaps, model metrics, agent tasks", load: () => import("./views/evaluation.js") },
  { id: "data", label: "Data & pipeline", crumb: "Build, tests and SQL", load: () => import("./views/data.js") },
];

const state = { meta: null, stations: null, cleanup: null, token: 0, session: null };

export const ctx = {
  async meta(force = false) {
    if (!state.meta || force) state.meta = await api.get("/meta");
    return state.meta;
  },
  async stations() {
    if (!state.stations) state.stations = await api.cached("/stations");
    return state.stations;
  },
  async refresh() {
    api.clearCache();
    state.stations = null;
    await ctx.meta(true);
    renderChips();
  },
  go: (id) => { location.hash = `#/${id}`; },
};

function renderNav(active) {
  $("#nav").innerHTML = ROUTES.map((r) => r.group
    ? `<div class="nav-group">${r.group}</div>`
    : `<a href="#/${r.id}" class="${r.id === active ? "active" : ""}">${ICONS[r.id]}<span>${esc(r.label)}</span></a>`).join("");
}

function renderLogin() {
  document.body.classList.remove("nav-open");
  $("#chip-data").innerHTML = `<span class="dot"></span>Signed out`;
  $("#chip-ai").innerHTML = `<span class="dot"></span>Copilot`;
  $("#view").innerHTML = `<div class="login card"><div class="brand-mark" style="margin:0 auto 14px">F</div>
    <h2>Sign in to FreightIQ</h2><p class="note">This server asks for a password.</p>
    <form id="login-form" class="form"><input class="input" id="pw" type="password" autocomplete="current-password" placeholder="Password" required>
    <button class="btn primary" type="submit">Sign in</button><div id="login-err" class="note" style="color:#a31f20"></div></form></div>`;
  $("#page-title").textContent = "Sign in";
  $("#page-crumb").textContent = "";
  $("#pw").focus();
  $("#login-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api.post("/login", { password: $("#pw").value });
      state.session = { auth_required: true, signed_in: true };
      renderFoot();
      navigate();
    } catch (err) { $("#login-err").textContent = err.message; }
  });
}

function renderFoot() {
  const s = state.session;
  $("#sidebar-foot").innerHTML = `Synthetic data from FreightIQ's causal simulator. Not operator data.
    ${s && s.auth_required && s.signed_in ? '<button class="btn sm ghost" id="logout" style="color:#c9d3e1;margin-top:10px;padding-left:0">Sign out</button>' : ""}`;
  const b = $("#logout");
  if (b) b.addEventListener("click", async () => { await api.post("/logout"); state.session.signed_in = false; renderLogin(); });
}

function renderChips() {
  const m = state.meta;
  const d = $("#chip-data"), a = $("#chip-ai");
  if (!m) { d.innerHTML = `<span class="dot bad"></span>Server offline`; return; }
  const rows = m.build?.rows;
  if (m.building) { d.innerHTML = `<span class="dot warn"></span>Rebuilding data…`; }
  else d.innerHTML = m.warehouse_ready
    ? `<span class="dot good"></span>${rows ? `${(rows.shipment / 1000).toFixed(0)}k shipments` : "Warehouse ready"} · ${esc(m.data_range?.[0] ?? "")} → ${esc(m.data_range?.[1] ?? "")}`
    : `<span class="dot warn"></span>Warehouse not built`;
  a.innerHTML = m.claude_available
    ? `<span class="dot good"></span>Copilot: Claude`
    : `<span class="dot"></span>Copilot: ML router`;
}

async function navigate() {
  document.body.classList.remove("nav-open");
  if (!state.session) {
    try { state.session = await api.get("/session"); } catch { state.session = { auth_required: false, signed_in: true }; }
    renderFoot();
  }
  if (state.session.auth_required && !state.session.signed_in) { renderLogin(); return; }
  const id = (location.hash.replace(/^#\//, "") || "overview").split("?")[0];
  const route = ROUTES.find((r) => r.id === id) || ROUTES[1];
  renderNav(route.id);
  $("#page-title").textContent = route.label;
  $("#page-crumb").textContent = route.crumb;
  document.title = `${route.label} · FreightIQ`;
  if (state.cleanup) { try { state.cleanup(); } catch { /* ignore */ } state.cleanup = null; }
  const token = ++state.token;
  const view = $("#view");
  view.scrollTop = 0;
  view.innerHTML = `<div class="loader"><span class="spinner"></span>Loading…</div>`;
  try {
    const meta = await ctx.meta();
    renderChips();
    if (!meta.warehouse_ready && route.id !== "data") {
      view.innerHTML = `<div class="banner"><b>The warehouse hasn't been built yet.</b>
        <span>Open <a href="#/data">Data &amp; pipeline</a> and build the platform first (about a minute).</span></div>`;
      return;
    }
    const mod = await route.load();
    if (token !== state.token) return;
    view.innerHTML = "";
    state.cleanup = (await mod.render(view, ctx)) || null;
  } catch (e) {
    if (token !== state.token) return;
    view.innerHTML = `<div class="banner"><b>Couldn't load this page.</b><span>${esc(e.message)}</span></div>`;
  }
}

window.addEventListener("hashchange", navigate);
window.addEventListener("fiq:signin", () => { if (state.session) state.session.signed_in = false; renderLogin(); });
document.addEventListener("click", (e) => {
  if (e.target.closest("#menu-btn")) document.body.classList.toggle("nav-open");
});
window.addEventListener("resize", () => resizeAll(document));
window.addEventListener("unhandledrejection", (e) => { if (e.reason?.message) console.warn(e.reason.message); });
renderNav("overview");
navigate().catch((e) => toast(e.message, "error"));

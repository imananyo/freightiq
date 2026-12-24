// UI helpers: escaping, formatting, components.

export const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

// ---------- formatting
const nf = (d = 0) => new Intl.NumberFormat("en-IN", { maximumFractionDigits: d, minimumFractionDigits: d });
export const num = (x, d = 0) => (x === null || x === undefined || Number.isNaN(x) ? "–" : nf(d).format(x));
export const pct = (x, d = 0) => (x === null || x === undefined ? "–" : `${(x * 100).toFixed(d)}%`);
export const inr = (x) => {
  if (x === null || x === undefined) return "–";
  const a = Math.abs(x);
  if (a >= 1e7) return `₹${(x / 1e7).toFixed(2)} Cr`;
  if (a >= 1e5) return `₹${(x / 1e5).toFixed(1)} L`;
  return `₹${nf(0).format(x)}`;
};
export const tons = (x) => {
  if (x === null || x === undefined) return "–";
  if (Math.abs(x) >= 1e6) return `${(x / 1e6).toFixed(2)} Mt`;
  if (Math.abs(x) >= 1e3) return `${(x / 1e3).toFixed(0)} kt`;
  return `${nf(0).format(x)} t`;
};
export const hours = (h) => (h === null || h === undefined ? "–" : h >= 48 ? `${(h / 24).toFixed(1)} d` : `${h.toFixed(1)} h`);
export const mins = (m) => (m === null || m === undefined ? "–" : m >= 120 ? `${(m / 60).toFixed(1)} h` : `${Math.round(m)} min`);

// ---------- components
export function kpi({ label, value, unit = "", delta = null, deltaGood = "up", deltaText = "", foot = "", accent = false }) {
  let d = "";
  if (delta !== null && delta !== undefined && !Number.isNaN(delta)) {
    const dir = Math.abs(delta) < 1e-9 ? "flat" : delta > 0 ? "up" : "down";
    const good = dir === "flat" ? "flat" : (dir === deltaGood ? "up" : "down");
    const arrow = dir === "up" ? "▲" : dir === "down" ? "▼" : "■";
    d = `<div class="delta ${deltaGood === "none" ? "flat" : good}">${arrow} ${esc(deltaText)}</div>`;
  }
  return `<div class="card kpi ${accent ? "accent" : ""}"><div class="label">${esc(label)}</div>
    <div class="value">${value}${unit ? `<small>${esc(unit)}</small>` : ""}</div>${d}${foot ? `<div class="foot">${foot}</div>` : ""}</div>`;
}

export function card(title, body, { sub = "", actions = "", flush = false, id = "" } = {}) {
  return `<div class="card" ${id ? `id="${id}"` : ""}>
    ${title ? `<div class="card-h"><h3>${title}</h3>${sub ? `<span class="sub">${sub}</span>` : ""}<span class="spacer"></span>${actions}</div>` : ""}
    <div class="card-b ${flush ? "flush" : ""}">${body}</div></div>`;
}

export const loader = (text = "Loading…") => `<div class="loader"><span class="spinner"></span>${esc(text)}</div>`;
export const empty = (text) => `<div class="empty">${text}</div>`;
export const pathHtml = (codes) => `<div class="path">${codes.map((c) => `<span>${esc(c)}</span>`).join("<i>›</i>")}</div>`;

export function toast(msg, kind = "info", ms = 4200) {
  const t = document.createElement("div");
  t.className = `toast ${kind}`;
  t.textContent = msg;
  $("#toasts").appendChild(t);
  setTimeout(() => t.remove(), ms);
}

// Busy state for a button while an async task runs.
export async function busy(btn, label, fn) {
  const old = btn.innerHTML;
  btn.disabled = true;
  btn.innerHTML = `<span class="spinner"></span>${esc(label)}`;
  try { return await fn(); }
  catch (e) { toast(e.message, "error"); throw e; }
  finally { btn.disabled = false; btn.innerHTML = old; }
}

// ---------- sortable table
// cols: [{key, label, num, fmt(v,row), bar:{max}, cls}]
export function table(el, rows, cols, { sortKey = null, desc = true, onRow = null, maxRows = 500 } = {}) {
  let key = sortKey, dir = desc;
  const render = () => {
    let data = [...rows];
    if (key) data.sort((a, b) => {
      const x = a[key], y = b[key];
      if (x === y) return 0;
      if (x === null || x === undefined) return 1;
      if (y === null || y === undefined) return -1;
      return (x > y ? 1 : -1) * (dir ? -1 : 1);
    });
    data = data.slice(0, maxRows);
    if (!data.length) { el.innerHTML = empty("No rows."); return; }
    const head = cols.map((c) => `<th class="${c.num ? "num" : ""}" data-k="${c.key}">${esc(c.label)}${key === c.key ? `<span class="arrow">${dir ? "↓" : "↑"}</span>` : ""}</th>`).join("");
    const body = data.map((r, i) => `<tr data-i="${i}">${cols.map((c) => {
      const v = r[c.key];
      if (c.bar) {
        const w = Math.max(0, Math.min(1, (v ?? 0) / c.bar.max)) * 100;
        return `<td><div class="bar-cell"><div class="bar"><i style="width:${w}%;${c.bar.color ? `background:${c.bar.color}` : ""}"></i></div><span>${c.fmt ? c.fmt(v, r) : v}</span></div></td>`;
      }
      return `<td class="${c.num ? "num" : ""} ${c.cls || ""}">${c.fmt ? c.fmt(v, r) : esc(v ?? "–")}</td>`;
    }).join("")}</tr>`).join("");
    el.innerHTML = `<div class="table-wrap"><table class="t"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`;
    $$("th", el).forEach((th) => th.addEventListener("click", () => {
      const k = th.dataset.k;
      dir = key === k ? !dir : true;
      key = k;
      render();
    }));
    if (onRow) $$("tbody tr", el).forEach((tr) => tr.addEventListener("click", () => {
      $$("tr.selected", el).forEach((x) => x.classList.remove("selected"));
      tr.classList.add("selected");
      onRow(data[+tr.dataset.i]);
    }));
  };
  render();
}

// ---------- form helpers
export function stationOptions(stations, selected) {
  return stations.map((s) => `<option value="${s.code}" ${s.code === selected ? "selected" : ""}>${esc(s.code)} · ${esc(s.name)}</option>`).join("");
}
export function rangeField(id, label, min, max, step, value, fmt = (v) => v) {
  return `<div class="field"><label for="${id}">${esc(label)} <span class="val" id="${id}-val">${fmt(value)}</span></label>
    <input type="range" id="${id}" min="${min}" max="${max}" step="${step}" value="${value}"></div>`;
}
export function bindRange(root, id, fmt = (v) => v) {
  const inp = $(`#${id}`, root), out = $(`#${id}-val`, root);
  inp.addEventListener("input", () => { out.textContent = fmt(+inp.value); });
  return inp;
}
export function toggle(id, label, checked) {
  return `<label class="toggle"><input type="checkbox" id="${id}" ${checked ? "checked" : ""}><span class="track"></span>${esc(label)}</label>`;
}

// Minimal, safe markdown: paragraphs, **bold**, `code`, bullet lists.
export function md(text) {
  const lines = esc(text || "").split(/\n/);
  let out = "", list = false;
  const inline = (s) => s.replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/`([^`]+)`/g, "<code>$1</code>");
  for (const raw of lines) {
    const l = raw.trim();
    const m = l.match(/^([-*]|\d+\.)\s+(.*)/);
    if (m) { if (!list) { out += "<ul>"; list = true; } out += `<li>${inline(m[2])}</li>`; continue; }
    if (list) { out += "</ul>"; list = false; }
    if (!l) continue;
    if (/^#{1,4}\s/.test(l)) { out += `<p><b>${inline(l.replace(/^#+\s/, ""))}</b></p>`; continue; }
    out += `<p>${inline(l)}</p>`;
  }
  if (list) out += "</ul>";
  return out;
}

// ---------- saved state (browser localStorage; survives page refresh)
const PREFIX = "freightiq:";
export function load(key, fallback = null) {
  try { const v = localStorage.getItem(PREFIX + key); return v === null ? fallback : JSON.parse(v); }
  catch { return fallback; }
}
export function save(key, value) {
  try {
    if (value === null || value === undefined) localStorage.removeItem(PREFIX + key);
    else localStorage.setItem(PREFIX + key, JSON.stringify(value));
  } catch { /* storage full or disabled: keep working without it */ }
}
// Remember form fields (by id) under one key: restore now, save on every change.
export function rememberFields(root, key, ids) {
  const saved = load(key, {});
  ids.forEach((id) => {
    const el = root.querySelector(`#${id}`);
    if (!el) return;
    if (saved[id] !== undefined) {
      if (el.type === "checkbox") el.checked = !!saved[id];
      else if ([...(el.options || [])].length ? [...el.options].some((o) => o.value === String(saved[id])) : true) el.value = saved[id];
      el.dispatchEvent(new Event("input"));
    }
    el.addEventListener("change", () => {
      const cur = load(key, {});
      cur[id] = el.type === "checkbox" ? el.checked : el.value;
      save(key, cur);
    });
  });
}

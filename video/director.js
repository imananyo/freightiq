// Injected into the running app while recording: a visible cursor that follows real mouse events,
// click ripples, chapter captions, and the title / end cards. Nothing here ships with the app.
(() => {
  if (window.__D) return;
  const css = `
  #__cur { position: fixed; left: 0; top: 0; z-index: 2147483647; pointer-events: none; will-change: transform;
    transform: translate(-60px, -60px); transition: none; }
  #__cur svg { display: block; filter: drop-shadow(0 2px 3px rgba(0,0,0,.35)); transition: transform .12s ease; transform-origin: 3px 2px; }
  #__cur.down svg { transform: scale(.86); }
  .__rip { position: fixed; z-index: 2147483646; pointer-events: none; width: 44px; height: 44px; margin: -22px 0 0 -22px;
    border-radius: 50%; border: 2.5px solid rgba(37,125,224,.9); background: rgba(37,125,224,.18);
    animation: __rip .55s ease-out forwards; }
  @keyframes __rip { from { transform: scale(.25); opacity: 1; } to { transform: scale(1.35); opacity: 0; } }
  #__cap { position: fixed; left: 268px; bottom: 30px; z-index: 2147483640; pointer-events: none; display: flex; gap: 18px; align-items: center;
    max-width: 760px; padding: 18px 26px 18px 20px; border-radius: 16px; background: rgba(11,18,32,.93); color: #fff;
    box-shadow: 0 18px 50px rgba(11,18,32,.35); backdrop-filter: blur(6px);
    opacity: 0; transform: translateY(18px); transition: opacity .5s ease, transform .5s cubic-bezier(.2,.8,.2,1); }
  #__cap.on { opacity: 1; transform: none; }
  #__cap .n { font: 700 15px/1 var(--font); color: #7fb6ff; letter-spacing: .06em; padding: 10px 12px; border-radius: 10px; background: rgba(37,125,224,.22); }
  #__cap .t { font: 700 22px/1.25 var(--font); letter-spacing: -.01em; }
  #__cap .s { font: 450 15px/1.45 var(--font); color: #b9c4d6; margin-top: 4px; }
  #__card { position: fixed; inset: 0; z-index: 2147483645; display: flex; align-items: center; justify-content: center; overflow: hidden;
    background: radial-gradient(1200px 700px at 70% 40%, #17305a 0%, #0b1220 62%); color: #fff; font-family: var(--font);
    opacity: 0; transition: opacity .8s ease; pointer-events: none; }
  #__card.on { opacity: 1; }
  #__card svg.net { position: absolute; right: 90px; top: 50%; height: 860px; transform: translateY(-50%); opacity: .9; }
  #__card svg.net line { stroke: #3b82f6; stroke-width: 1.6; stroke-linecap: round; opacity: .55; }
  #__card svg.net circle { fill: #9cc7ff; }
  #__card .wrap { position: absolute; left: 140px; top: 50%; transform: translateY(-50%); max-width: 880px; }
  #__card .rise { opacity: 0; transform: translateY(22px); transition: opacity .8s ease, transform .9s cubic-bezier(.2,.8,.2,1); }
  #__card.go .rise { opacity: 1; transform: none; }
  #__card .mark { width: 88px; height: 88px; border-radius: 22px; display: grid; place-items: center; font: 800 46px/1 var(--font);
    background: linear-gradient(145deg, #3d93f5, #1e63c4); box-shadow: 0 16px 40px rgba(37,125,224,.45); margin-bottom: 34px; }
  #__card h1 { font: 800 96px/1 var(--font); letter-spacing: -.035em; margin: 0 0 22px; }
  #__card .tag { font: 500 32px/1.3 var(--font); color: #c9d5e8; margin: 0 0 34px; letter-spacing: -.01em; }
  #__card .pills { display: flex; flex-wrap: wrap; gap: 12px; }
  #__card .pill { font: 600 17px/1 var(--font); padding: 11px 16px; border-radius: 999px; color: #dbe7f7;
    background: rgba(255,255,255,.07); border: 1px solid rgba(255,255,255,.14); }
  #__card .stats { display: grid; grid-template-columns: repeat(3, 1fr); gap: 18px; margin: 6px 0 36px; }
  #__card .stat { padding: 22px 24px; border-radius: 16px; background: rgba(255,255,255,.06); border: 1px solid rgba(255,255,255,.12); }
  #__card .stat b { display: block; font: 800 44px/1 var(--font); letter-spacing: -.02em; margin-bottom: 10px; color: #fff; }
  #__card .stat span { font: 500 16px/1.35 var(--font); color: #b9c4d6; }
  #__card .foot { font: 500 15px/1.4 var(--font); color: #8494ad; margin-top: 30px; }
  `;
  const st = document.createElement("style");
  st.textContent = css;
  document.head.appendChild(st);

  const cur = document.createElement("div");
  cur.id = "__cur";
  cur.innerHTML = `<svg width="26" height="30" viewBox="0 0 26 30"><path d="M3 2 L3 24 L9 18.5 L13.2 27.5 L17 25.8 L12.9 17 L21 17 Z"
    fill="#fff" stroke="#111827" stroke-width="1.7" stroke-linejoin="round"/></svg>`;
  document.body.appendChild(cur);
  addEventListener("mousemove", (e) => { cur.style.transform = `translate(${e.clientX - 3}px, ${e.clientY - 2}px)`; }, true);
  addEventListener("mousedown", (e) => {
    cur.classList.add("down");
    const r = document.createElement("div");
    r.className = "__rip";
    r.style.left = `${e.clientX}px`;
    r.style.top = `${e.clientY}px`;
    document.body.appendChild(r);
    setTimeout(() => r.remove(), 700 * SLOW);
  }, true);
  addEventListener("mouseup", () => cur.classList.remove("down"), true);

  const cap = document.createElement("div");
  cap.id = "__cap";
  document.body.appendChild(cap);
  const card = document.createElement("div");
  card.id = "__card";
  document.body.appendChild(card);

  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const SLOW = window.__SLOW || 1;
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms * SLOW));

  async function network() {
    // Draw the real network (stations + segments from the API) as the title-card backdrop.
    const [stations, segs] = await Promise.all([fetch("/api/stations").then((r) => r.json()), fetch("/api/segments").then((r) => r.json())]);
    const S = Array.isArray(stations) ? stations : stations.stations || [];
    const G = Array.isArray(segs) ? segs : segs.segments || [];
    const lon = S.map((s) => s.lon), lat = S.map((s) => s.lat);
    const x0 = Math.min(...lon), x1 = Math.max(...lon), y0 = Math.min(...lat), y1 = Math.max(...lat);
    const W = 640, H = 760, pad = 30, k = Math.min((W - 2 * pad) / (x1 - x0), (H - 2 * pad) / (y1 - y0));
    const P = (s) => [pad + (s.lon - x0) * k, H - pad - (s.lat - y0) * k];
    const by = Object.fromEntries(S.map((s) => [s.code || s.station_code, s]));
    const seen = new Set();
    const lines = G.map((g) => {
      const a = by[g.from_code || g.from_station || g.origin], b = by[g.to_code || g.to_station || g.destination];
      if (!a || !b) return "";
      const key = [a.code || a.station_code, b.code || b.station_code].sort().join("-");
      if (seen.has(key)) return "";
      seen.add(key);
      const [ax, ay] = P(a), [bx, by2] = P(b), len = Math.hypot(bx - ax, by2 - ay);
      return `<line x1="${ax}" y1="${ay}" x2="${bx}" y2="${by2}" stroke-dasharray="${len}" stroke-dashoffset="${len}"
        style="transition: stroke-dashoffset 1.6s ease ${(0.2 + Math.random() * 1.4).toFixed(2)}s"/>`;
    }).join("");
    const dots = S.map((s, i) => { const [x, y] = P(s); const r = 2.6 + Math.min(4, (s.tons || 0) / 4e6);
      return `<circle cx="${x}" cy="${y}" r="${r}" style="opacity:0;transition:opacity .6s ease ${(0.1 + i * 0.025).toFixed(2)}s"/>`; }).join("");
    return `<svg class="net" viewBox="0 0 ${W} ${H}">${lines}${dots}</svg>`;
  }

  window.__D = {
    async caption(n, title, sub, pos = "left") {
      if (cap.classList.contains("on")) { cap.classList.remove("on"); await sleep(380); }
      cap.style.left = pos === "right" ? "auto" : "268px";
      cap.style.right = pos === "right" ? "28px" : "auto";
      cap.style.maxWidth = pos === "right" ? "640px" : "760px";
      cap.innerHTML = `<div class="n">${esc(n)}</div><div><div class="t">${esc(title)}</div><div class="s">${esc(sub)}</div></div>`;
      cap.classList.add("on");
    },
    hideCaption() { cap.classList.remove("on"); },
    blank() { card.style.transition = "none"; card.innerHTML = ""; card.classList.add("on"); card.getBoundingClientRect(); card.style.transition = ""; },
    async title() {
      card.innerHTML = `${await network()}<div class="wrap">
        <div class="mark rise">F</div>
        <h1 class="rise" style="transition-delay:.15s">FreightIQ</h1>
        <p class="tag rise" style="transition-delay:.3s">Freight optimisation intelligence for rail logistics:<br>predict what will go wrong, then plan around it.</p>
        <div class="pills rise" style="transition-delay:.45s">
          <span class="pill">Machine learning</span><span class="pill">Operations research</span>
          <span class="pill">Data warehouse</span><span class="pill">Natural-language copilot</span></div></div>`;
      card.classList.add("on");
      card.getBoundingClientRect();
      await sleep(80);
      card.classList.add("go");
      card.querySelectorAll("line").forEach((l) => { l.style.strokeDashoffset = "0"; });
      card.querySelectorAll("circle").forEach((c) => { c.style.opacity = "1"; });
    },
    async end(stats) {
      cur.style.opacity = "0";
      card.innerHTML = `<div class="wrap" style="max-width:1260px">
        <div class="mark rise" style="width:64px;height:64px;font-size:34px;border-radius:16px;margin-bottom:26px">F</div>
        <h1 class="rise" style="font-size:64px;margin-bottom:30px;transition-delay:.1s">FreightIQ</h1>
        <div class="stats rise" style="transition-delay:.25s">${stats.map(([b, s]) => `<div class="stat"><b>${esc(b)}</b><span>${esc(s)}</span></div>`).join("")}</div>
        <div class="pills rise" style="transition-delay:.45s">${["Python", "FastAPI", "DuckDB", "LightGBM", "XGBoost", "scikit-learn", "statsmodels",
          "PuLP / CBC", "OR-Tools", "NetworkX", "MapLibre GL", "Plotly"].map((p) => `<span class="pill">${p}</span>`).join("")}</div>
        <div class="foot rise" style="transition-delay:.6s">Demo data from FreightIQ's causal freight simulator · 60,000 shipments · 53 stations · 26 automated tests</div></div>`;
      card.classList.add("on");
      card.getBoundingClientRect();
      setTimeout(() => card.classList.add("go"), 500 * SLOW);
    },
    hideCard() { card.classList.remove("on", "go"); },
    rect(sel) {
      const el = document.querySelector(sel);
      if (!el) return null;
      el.scrollIntoView({ block: "nearest" });
      const r = el.getBoundingClientRect();
      return { x: r.left + r.width / 2, y: r.top + r.height / 2, l: r.left, t: r.top, w: r.width, h: r.height };
    },
    // Eased scroll of the content pane, to an element (top aligned with a margin) or a pixel offset.
    scroll(target, ms = 1600) {
      const box = document.querySelector(".content");
      let y = typeof target === "number" ? target : (() => {
        const el = document.querySelector(target);
        if (!el) return box.scrollTop;
        return box.scrollTop + el.getBoundingClientRect().top - box.getBoundingClientRect().top - 24;
      })();
      y = Math.max(0, Math.min(y, box.scrollHeight - box.clientHeight));
      const y0 = box.scrollTop, t0 = performance.now();
      const ease = (t) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);
      return new Promise((res) => {
        // performance.now(), not the rAF timestamp: DevTools' animation playback rate also scales the latter
        const step = () => {
          const t = Math.min(1, (performance.now() - t0) / ms);
          box.scrollTop = y0 + (y - y0) * ease(t);
          t < 1 ? requestAnimationFrame(step) : res(true);
        };
        requestAnimationFrame(step);
      });
    },
    ready(sel) { return !!document.querySelector(sel) && !document.querySelector(".content .spinner, .content .skeleton"); },
  };
})();

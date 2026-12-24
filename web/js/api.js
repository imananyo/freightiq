// Thin client for the FreightIQ REST API (/api/*).
const cache = new Map();

async function request(method, path, body) {
  const opts = { method, headers: {} };
  if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  let res;
  try {
    res = await fetch(`/api${path}`, opts);
  } catch (e) {
    throw new Error("Can't reach the FreightIQ server. Is it running?");
  }
  const text = await res.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = text; }
  if (res.status === 401 && !path.startsWith("/login")) {
    window.dispatchEvent(new CustomEvent("fiq:signin"));
    throw new Error("Please sign in.");
  }
  if (!res.ok) {
    let msg = data && data.detail ? data.detail : `Request failed (${res.status})`;
    if (Array.isArray(msg)) msg = msg.map((d) => `${(d.loc || []).slice(-1)[0]}: ${d.msg}`).join("; ");
    throw new Error(msg);
  }
  return data;
}

export const api = {
  get: (path) => request("GET", path),
  post: (path, body) => request("POST", path, body ?? {}),
  // cached GET for reference data that only changes after a rebuild
  cached(path) {
    if (!cache.has(path)) cache.set(path, request("GET", path).catch((e) => { cache.delete(path); throw e; }));
    return cache.get(path);
  },
  clearCache: () => cache.clear(),
  qs: (params) => new URLSearchParams(Object.entries(params).filter(([, v]) => v !== null && v !== undefined && v !== "")).toString(),

  // Submit a background job and poll until it finishes. onLog receives progress lines.
  async job(path, body, { onLog, interval = 600 } = {}) {
    const { job_id } = await request("POST", path, body);
    for (;;) {
      await new Promise((r) => setTimeout(r, interval));
      const j = await request("GET", `/jobs/${job_id}`);
      if (onLog && j.log) onLog(j.log);
      if (j.status === "done") return j.result;
      if (j.status === "failed") throw new Error((j.error || "Job failed").split("\n")[0]);
    }
  },
};

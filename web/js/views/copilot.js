import { api } from "../api.js";
import { $, $$, card, esc, load, md, save, toast } from "../ui.js";

const SUGGESTIONS = [
  "How is the network doing this month?",
  "Will a coal rake from DHN to JNPT departing tomorrow be late?",
  "and for cement?",
  "Best route from Talcher to Delhi for coal?",
  "Allocate rakes to 40 pending indents",
  "What happens if we close the line between Itarsi and Nagpur?",
  "How much fertiliser will we load in the next two weeks?",
  "Which rakes should go to the workshop first?",
];
const TOOL_LABEL = {
  network_kpis: "network status", predict_delay: "delay & ETA", plan_route: "route options",
  assign_rakes: "rake allocation", consolidate_pickups: "multi-stop pickups", find_bottlenecks: "bottlenecks",
  what_if_closure: "closure impact", forecast_demand: "demand forecast", rake_health: "rake health",
  stations_near: "nearby stations",
};
const BACKENDS = { claude: "Claude", ml: "ML router", keyword: "Keyword" };

export async function render(el, ctx) {
  const meta = await ctx.meta();
  const chat = load("chat", { messages: [], backend: null, context: null });
  if (!chat.backend || !BACKENDS[chat.backend]) chat.backend = meta.claude_available ? "claude" : "ml";
  const persist = () => save("chat", { ...chat, messages: chat.messages.filter((m) => !m.pending).slice(-60) });

  el.innerHTML = `
    <div class="chat">
      <div class="card chat-main">
        <div class="messages" id="msgs"></div>
        <div class="composer">
          <textarea class="input" id="q" rows="1" placeholder="Ask about delays, routes, allocation, demand, bottlenecks…"></textarea>
          <button class="btn primary" id="send">Send</button>
        </div>
      </div>
      <div class="grid" style="align-content:start">
        ${card("Backend", `<div class="seg" id="be">${Object.entries(BACKENDS).map(([k, v]) => `<button data-k="${k}">${v}</button>`).join("")}</div>
          <div class="note mt" id="be-note"></div>`)}
        ${card("Try asking", `<div class="suggest">${SUGGESTIONS.map((s) => `<button>${esc(s)}</button>`).join("")}</div>`)}
        <button class="btn" id="clear">Clear conversation</button>
      </div>
    </div>`;

  const im = meta.intent_model;
  const setBackend = (k) => {
    chat.backend = k;
    persist();
    $$("#be button", el).forEach((b) => b.classList.toggle("on", b.dataset.k === k));
    $("#be-note").innerHTML = {
      claude: meta.claude_available
        ? `<b>${esc(meta.llm_model)}</b> plans several tool calls and explains the results. Each question is a billed API call.`
        : `<span class="badge warn">Not signed in</span> Run <span class="kbd">ant auth login</span> (or set <span class="kbd">ANTHROPIC_API_KEY</span>) and restart the server. Until then, questions go to the ML router.`,
      ml: `A trained intent classifier${im ? ` (${im.examples} examples, ${Math.round(im.cv_accuracy * 100)}% cross-validated)` : ""} picks the tool, and station names, misspellings, dates and numbers are extracted automatically. It remembers your last question for follow-ups like "and for cement?". Free and offline.`,
      keyword: "The original keyword rules, kept for comparison. One tool per question, no follow-ups.",
    }[k];
  };
  $$("#be button", el).forEach((b) => b.addEventListener("click", () => setBackend(b.dataset.k)));
  setBackend(chat.backend);

  const box = $("#msgs");
  const draw = () => {
    if (!chat.messages.length) {
      box.innerHTML = `<div class="msg bot"><div class="avatar">IQ</div><div class="bubble"><p>Hi, I'm the FreightIQ copilot. I answer with numbers from the
        platform's models and solvers: delay predictions, routes, rake allocation, demand forecasts, network bottlenecks and rake health.</p>
        <p>Use station codes or names (<b>DHN</b>, <b>Dhanbad</b>, even <b>Nhava Sheva</b>), and ask follow-ups such as "and for cement?".</p></div></div>`;
      return;
    }
    box.innerHTML = chat.messages.map((m, i) => m.role === "user"
      ? `<div class="msg user">${esc(m.content)}</div>`
      : `<div class="msg bot"><div class="avatar">IQ</div><div class="bubble">${m.pending ? '<span class="typing"><i></i><i></i><i></i></span>' : md(m.content)}
          ${m.suggestions?.length ? `<div class="chips">${m.suggestions.map((t) => `<button data-i="${i}" data-tool="${esc(t)}">Show ${esc(TOOL_LABEL[t] || t)}</button>`).join("")}</div>` : ""}
          ${!m.pending && m.backend ? `<div class="tools">${(m.tools || []).map((t) => `<code title="${esc(JSON.stringify(t.input))}">${t.ok ? "✓" : "✗"} ${esc(t.tool)}</code>`).join("")}<code>${esc(BACKENDS[m.backend] || m.backend)}${m.confidence ? ` · ${Math.round(m.confidence * 100)}% sure` : ""}</code></div>` : ""}
          ${m.error ? `<div class="warn">${esc(m.error)}</div>` : ""}</div></div>`).join("");
    $$(".chips button", box).forEach((b) => b.addEventListener("click", () => {
      const prevQ = chat.messages.slice(0, +b.dataset.i).reverse().find((m) => m.role === "user");
      if (prevQ) ask(prevQ.content, b.dataset.tool);
    }));
    box.scrollTop = box.scrollHeight;
  };
  draw();

  const q = $("#q"), send = $("#send");
  async function ask(text, forceTool = null) {
    text = text.trim();
    if (!text || send.disabled) return;
    // Claude gets the earlier Claude turns as history; the ML router uses the compact context instead
    const history = chat.messages.filter((m) => !m.pending && m.backend === "claude" && m.content)
      .map((m) => ({ role: m.role, content: m.content }));
    chat.messages.push({ role: "user", content: text, backend: chat.backend });
    const pending = { role: "assistant", pending: true };
    chat.messages.push(pending);
    q.value = "";
    send.disabled = true;
    draw();
    try {
      const r = await api.post("/agent/chat", { question: text, backend: chat.backend, history: chat.backend === "claude" ? history : [],
        context: chat.context, force_tool: forceTool });
      Object.assign(pending, { pending: false, content: r.answer || "_No answer._", tools: r.tool_calls, backend: r.backend,
        error: r.error, suggestions: r.suggestions, confidence: r.confidence });
      chat.context = r.context ?? null;
    } catch (e) {
      Object.assign(pending, { pending: false, content: "Sorry, that request failed.", error: e.message, backend: chat.backend });
      toast(e.message, "error");
    } finally {
      send.disabled = false;
      persist();
      draw();
      q.focus();
    }
  }

  send.addEventListener("click", () => ask(q.value));
  q.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ask(q.value); } });
  q.addEventListener("input", () => { q.style.height = "auto"; q.style.height = `${Math.min(q.scrollHeight, 140)}px`; });
  $$(".suggest button", el).forEach((b) => b.addEventListener("click", () => ask(b.textContent)));
  $("#clear").addEventListener("click", () => { chat.messages.length = 0; chat.context = null; persist(); draw(); });
  q.focus();
}

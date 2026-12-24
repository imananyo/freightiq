import json

import streamlit as st

from common import page_setup, require_warehouse, synthetic_note
from freightiq.agent import copilot

page_setup("Copilot")
require_warehouse()
st.title("FreightIQ Copilot")

has_key = copilot.has_claude_credentials()
options = ["Claude", "Offline router"] if has_key else ["Offline router", "Claude"]
backend = st.sidebar.radio("Backend", options)
if backend == "Claude" and not has_key:
    st.sidebar.warning("No Claude credentials found. Set ANTHROPIC_API_KEY (or sign in with `ant auth login`) "
                       "before starting the app.")
st.sidebar.caption("**Claude** (Opus 5.6) plans multi-step tool calls and explains results; each question is a billed "
                   "API call. **Offline router** matches keywords to a single tool: no LLM, no cost.")
if st.sidebar.button("Clear conversation"):
    st.session_state.chat = []
    st.session_state.llm_history = []

st.session_state.setdefault("chat", [])
st.session_state.setdefault("llm_history", [])

examples = ["How is the network doing this month?",
            "Will a coal rake from DHN to JNPT departing tomorrow be late?",
            "Best route from TLHR to DLI for coal?",
            "Allocate rakes to 40 pending indents",
            "What happens if we close the segment between ET and NGP?",
            "Forecast container demand for the next 21 days",
            "Which rakes are most likely to fail soon?"]
cols = st.columns(len(examples) // 2 + 1)
picked = None
for i, ex in enumerate(examples):
    if cols[i % len(cols)].button(ex, key=f"ex{i}", width="stretch"):
        picked = ex

for msg in st.session_state.chat:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])
        if msg.get("tools"):
            with st.expander(f"Tool calls ({len(msg['tools'])}) · {msg.get('backend')}"):
                for t in msg["tools"]:
                    st.markdown(f"`{t['tool']}({json.dumps(t['input'], default=str)})` → {'ok' if t['ok'] else 'error'}")

question = st.chat_input("Ask about delays, routes, allocation, demand, bottlenecks...") or picked
if question:
    st.session_state.chat.append({"role": "user", "content": question})
    with st.chat_message("user"):
        st.markdown(question)
    with st.chat_message("assistant"):
        with st.spinner("Working..."):
            r = copilot.ask(question, history=st.session_state.llm_history,
                            backend="claude" if backend == "Claude" else "offline")
        if r.error:
            st.warning(r.error)
        st.markdown(r.text or "_No answer._")
        tools = [{"tool": t["tool"], "input": t["input"], "ok": t["ok"]} for t in r.tool_calls]
        if tools:
            with st.expander(f"Tool calls ({len(tools)}) · {r.backend}"):
                for t in tools:
                    st.markdown(f"`{t['tool']}({json.dumps(t['input'], default=str)})` → {'ok' if t['ok'] else 'error'}")
    st.session_state.chat.append({"role": "assistant", "content": r.text, "tools": tools, "backend": r.backend})
    if r.backend == "claude" and r.text:
        st.session_state.llm_history += [{"role": "user", "content": question}, {"role": "assistant", "content": r.text}]
synthetic_note()

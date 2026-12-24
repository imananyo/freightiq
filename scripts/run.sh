#!/usr/bin/env sh
# Web app + API on http://localhost:8600 (pass --streamlit for the Streamlit app on :8620)
cd "$(dirname "$0")/.."
if [ "$1" = "--streamlit" ]; then
  exec .venv/bin/python -m streamlit run app/Home.py --server.port 8620
fi
echo "FreightIQ web app: http://localhost:8600   API docs: http://localhost:8600/docs"
exec .venv/bin/python -m uvicorn freightiq.api.main:app --port 8600

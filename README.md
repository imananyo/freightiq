# FreightIQ

An AI-powered freight optimisation intelligence platform, built in Python. It follows the architecture
described in the FreightIQ research write-up (Beacon AI Labs): a star-schema warehouse, production OR
solvers, gradient-boosted ML, network analytics, and a tool-calling LLM agent. Its central idea is
**predict-then-optimise**: forecast outputs (expected delay, failure risk) become terms in the optimiser's
cost function.

All data is synthetic, produced by the built-in causal simulator. Nothing here is operator data.

## Quick start (Windows)

```powershell
cd Desktop\freightiq
.\scripts\setup.ps1      # venv + dependencies + a 60k-shipment build (about 1 minute)
.\scripts\run.ps1        # web app at http://localhost:8600   (API docs at /docs)
.\scripts\run.ps1 -Streamlit   # optional: the Streamlit analyst app at http://localhost:8620
```

macOS/Linux: `scripts/setup.sh`, then `scripts/run.sh` (or `scripts/run.sh --streamlit`).

## Web app

`web/` is a single-page dashboard in plain HTML, CSS and JavaScript (ES modules, no build step), served by
the FastAPI backend and talking to it only through `/api/*`. MapLibre GL and Plotly are vendored in
`web/vendor/`; the basemap is CARTO Positron (needs internet; without it the maps show a plain background).

| Page | What you can do |
|---|---|
| Overview | Monthly KPIs with deltas, on-time and tonnage trends, weekly delay seasonality, corridor table |
| Network map | Segments coloured by delay rate, congestion or tons; station detail; radius search |
| Resilience | Criticality ranking; close stations or segments and see rerouted and disconnected flows on a map |
| Rake allocation | Solve the assignment MIP (CBC, CP-SAT, greedy) as a background job; savings vs distance-only plan; plan map |
| Routes & pickups | Shortest vs lowest-predicted-ETA route; multi-stop CVRP consolidation with an editable stop list |
| Delay & ETA | Per-leg delay probability with weather and congestion overrides; feature importance |
| Demand forecast | 7–28 day forecast with an 80% interval per model, walk-forward backtest |
| Asset health | Rake failure-risk distribution, drivers, filterable inspection list |
| Copilot | Chat with tool-call chips; Claude or the offline router |
| Evaluation | Solver gaps, value of ML costs, model metrics vs baselines, causal check, agent task suite; re-run |
| Data & pipeline | Rebuild at a chosen scale with live log, SQL models, schema tests, read-only SQL console |

Rebuild at another scale: `python -m freightiq.pipeline --shipments 300000 --days 730`, or use the
**Data & Pipeline** page.

## Copilot backends

- **ML router** (default without Claude, free, offline): a TF-IDF + logistic-regression intent classifier
  (trained on generated paraphrases, `freightiq/agent/intent.py`) picks the tool. A rule-based extractor fills
  the arguments: station codes, names, aliases and misspellings ("dhanbaad", "Nhava Sheva", "Mughalsarai"),
  commodity synonyms ("urea", "boxes"), dates ("tomorrow at 6 pm", "15 Jan", "next monday") and numbers.
  It remembers the last question for follow-ups ("and for cement?") and asks a clarifying question when it
  is unsure or something is missing.
- **Keyword rules**: the original regex router, kept as a baseline for evaluation.
- **Claude** (Opus 5.6 through the Anthropic SDK tool runner): plans multi-step tool calls and explains
  the results. It turns on automatically when credentials are present, and each question is a billed API call.
  `ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart`
  Requests include server-side refusal fallbacks (`fallbacks: "default"`). Opus 5.6 needs 30-day data
  retention; set `FREIGHTIQ_MODEL=claude-opus-5-5` for an org under zero data retention.

## Architecture

| Layer | Module | What it does |
|---|---|---|
| Synthetic data | `freightiq/data/generator.py` | Two-pass causal simulator. 53 India-like stations and 25 corridors (DFC corridors faster), seasonal demand per commodity, regional weather with monsoon and fog, congestion from planned load, Weibull transit times, logistic delay probability, log-normal delay size, actual times carried forward leg by leg |
| Warehouse | `freightiq/warehouse/` | DuckDB. `raw` → `staging` → `intermediate` → `marts` SQL models (dbt-style), 16 schema tests (unique, not-null, relationships, ranges), swapped in atomically |
| ML | `freightiq/ml/` | Delay P(late): LightGBM, with XGBoost as challenger. Delay size and ETA: LightGBM. Time-based split. Rake failure: Random Forest, OOB and out-of-fold scores. Demand: seasonal naive vs SARIMAX vs LightGBM, walk-forward backtest |
| OR | `freightiq/optim/` | Rake-to-indent assignment MIP (CBC via PuLP and OR-Tools CP-SAT, plus a greedy baseline) with optimality gaps. CVRP consolidation (OR-Tools routing). Risk-aware routing |
| Network/GIS | `freightiq/network/graph.py` | NetworkX DiGraph, weighted betweenness, k-shortest paths, what-if closures, great-circle radius search |
| Serving | `freightiq/api/` | FastAPI: REST API under `/api` and the web app at `/`. Heavy work runs as background jobs (`/api/optimize/*`, `/api/eval/run`, `/api/pipeline/build` → `/api/jobs/{id}`). Docs at `/docs` |
| Agent | `freightiq/agent/` | 11 typed tools shared by the copilot, the API and the UI. Read-only SQL tool with guards |
| UI | `web/`, `app/` | Web app (HTML/CSS/JS, MapLibre, Plotly) served by the API; plus a Streamlit analyst app with the same 11 views |
| Evaluation | `freightiq/eval/run_eval.py` | Optimality gaps, value of ML costs, held-out ML metrics, causal-direction check, 13-task agent suite |

## Results on the default build (60k shipments, 328k legs, seed 7)

- Assignment: CBC and CP-SAT prove optimality (0% gap) at 30, 60 and 120 indents, in under 3 s.
  The greedy dispatcher is 1.4 to 4.1% worse.
- **Predict-then-optimise**: plans built on distance alone have 6 to 19% higher expected cost than plans
  built on ML costs.
- Delay AUC: LightGBM 0.762, XGBoost 0.750, segment-history baseline 0.703. ETA MAE: 1.39 h vs 1.72 h baseline.
- Rake failure AUC: 0.761 vs 0.686 for a condition-score rule.
- Demand WAPE (28-day walk-forward): LightGBM 9.4%, seasonal naive 12.2%, SARIMAX 12.9%.
- Late-arrival risk: the delay page reports the chance a shipment arrives late by the on-time rule
  (Monte Carlo over legs), instead of "any leg late", which is ~99% on long routes and uninformative.
- Copilot routing on 59 held-out questions (new phrasings, typos, aliases, follow-ups): ML router 86% fully
  right and 8/8 follow-ups; keyword rules 37% and 0/8. Both pass the 13 scripted tasks.

Regenerate with `python -m freightiq.eval.run_eval` (add `--llm` to also score Claude; billed).

## Tests

`python -m pytest -q`: 26 tests (about 2 minutes). They run against an isolated small build and never touch
`data/`. They cover login, job persistence, the rebuild swap under concurrent queries, the router, and the
late-arrival estimate as well as the solvers and models.

## Security and deployment

- The server binds to 127.0.0.1 by default. To require a login, set `FREIGHTIQ_PASSWORD` before starting
  (sessions are signed cookies, 12 h; set `FREIGHTIQ_SECRET` to keep sessions valid across machines).
  Set a password before binding to another address with `--host`.
- The SQL console runs one read-only SELECT per request (read-only connection, keyword guard, no file access).
- Background jobs are stored in `data/jobs.sqlite`; jobs cut off by a restart show as "interrupted".
- Rebuilding swaps the warehouse file only after in-flight queries finish, and retries while another
  process (e.g. the Streamlit app) has it open.
- Maps use the CARTO basemap online and a bundled outline of South Asia offline.

## Differences from the paper's stack (single-laptop build)

| Paper | Here | Why |
|---|---|---|
| PostgreSQL + PostGIS (`ST_DWithin`, GiST) | DuckDB with great-circle SQL | No Docker or database server needed. Queries are the same shape |
| Apache Airflow + dbt | `freightiq.pipeline` + a dbt-style SQL runner | Same layering and tests, no scheduler service |
| Celery + Redis | In-process thread-pool job queue, persisted to SQLite | Same submit/poll API; single machine only |
| Prophet | SARIMAX with annual Fourier terms | Prophet needs a CmdStan toolchain. SARIMAX plays the same role |

## Limitations

All data is synthetic, and the network is a 53-station sketch of India's, so metrics show the method works
rather than real-world accuracy; running on real data needs an import of the operator's shipments, legs,
rakes and network into the `raw` tables. The causal structure of the synthetic data is a simplification: real delays also come from crew
availability, regulatory holds and interchange between operators. The optimisation models assume inputs
are known at solve time; a stochastic or rolling-horizon version would handle real-time uncertainty better.
Delay predictions for future dates use climatology (same-day historical weather) and month-average
congestion, not live feeds.

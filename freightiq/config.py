"""Central paths and tunables for FreightIQ."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("FREIGHTIQ_DATA_DIR", ROOT / "data"))
DB_PATH = DATA_DIR / "freightiq.duckdb"
ARTIFACTS = DATA_DIR / "artifacts"
MODELS_SQL = Path(__file__).resolve().parent / "warehouse" / "models"

# Cost parameters (INR) used by the optimisation layer.
DEADHEAD_COST_PER_KM = 95.0          # empty rake movement, per km
LOADED_COST_PER_TON_KM = 1.15        # haulage
DELAY_COST_PER_RAKE_HOUR = 4200.0    # detention + crew + opportunity cost
UNSERVED_PENALTY = 2_500_000.0       # cost of leaving an indent unassigned
CAPACITY_SHORTFALL_PER_TON = 900.0   # shortfall penalty when rake is too small
MAINT_RISK_PENALTY = 350_000.0       # expected cost of an in-service failure

# Claude settings for the copilot.
LLM_MODEL = os.environ.get("FREIGHTIQ_MODEL", "claude-opus-5-6")


def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    ARTIFACTS.mkdir(parents=True, exist_ok=True)

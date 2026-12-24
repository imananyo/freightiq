"""Rake failure-risk model (Random Forest, out-of-bag validated)."""
from __future__ import annotations

import json
from functools import lru_cache

import joblib
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import cross_val_predict, train_test_split

from .. import db
from ..config import ARTIFACTS

FEATURES = ["age_years", "km_since_maintenance", "days_since_maintenance", "condition_score",
            "failures_last_year", "wagons"]
MODEL_PATH = ARTIFACTS / "maintenance_rf.joblib"
RISK_PATH = ARTIFACTS / "rake_risk.parquet"


def _X(df: pd.DataFrame) -> pd.DataFrame:
    X = df[FEATURES].astype(float).copy()
    for t in ["BOXN", "BCN", "BLC", "BOST", "BTPN", "BCACBM"]:
        X[f"type_{t}"] = (df.wagon_type == t).astype(float)
    return X


def train(seed: int = 7) -> dict:
    df = db.query("SELECT * FROM marts.dim_rake")
    X, y = _X(df), df.failed_within_30d.astype(int)
    Xtr, Xte, ytr, yte = train_test_split(X, y, test_size=0.25, stratify=y, random_state=seed)
    rf = RandomForestClassifier(n_estimators=400, min_samples_leaf=5,
                                oob_score=True, random_state=seed, n_jobs=-1).fit(Xtr, ytr)
    p = rf.predict_proba(Xte)[:, 1]
    base = -Xte.condition_score  # naive rule: worst condition first
    metrics = {"auc": roc_auc_score(yte, p), "oob_accuracy": rf.oob_score_,
               "baseline_condition_auc": roc_auc_score(yte, base),
               "positive_rate": float(y.mean()), "rows": int(len(df)),
               "feature_importance": dict(sorted(zip(X.columns, rf.feature_importances_.round(4).tolist()),
                                                 key=lambda kv: -kv[1]))}
    metrics = json.loads(json.dumps(metrics, default=float))
    rf_full = RandomForestClassifier(n_estimators=400, min_samples_leaf=5,
                                     random_state=seed, n_jobs=-1).fit(X, y)
    joblib.dump({"rf": rf_full, "metrics": metrics}, MODEL_PATH)
    risk = df[["rake_id", "rake_code", "wagon_type", "status", "current_station_id", "age_years",
               "km_since_maintenance", "days_since_maintenance", "condition_score"]].copy()
    # out-of-fold scores, so a rake's own label never leaks into its risk score
    risk["failure_risk_30d"] = cross_val_predict(
        RandomForestClassifier(n_estimators=300, min_samples_leaf=5, random_state=seed, n_jobs=-1),
        X, y, cv=5, method="predict_proba")[:, 1]
    risk.to_parquet(RISK_PATH, index=False)
    (ARTIFACTS / "maintenance_metrics.json").write_text(json.dumps(metrics, indent=2))
    rake_risk.cache_clear()
    return metrics


@lru_cache(maxsize=1)
def rake_risk() -> pd.DataFrame:
    if not RISK_PATH.exists():
        raise FileNotFoundError("Maintenance model not trained yet. Run: python -m freightiq.pipeline")
    return pd.read_parquet(RISK_PATH)

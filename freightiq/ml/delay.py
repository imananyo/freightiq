"""Delay probability, delay magnitude and ETA models (gradient boosting).

- P(delayed): LightGBM classifier, XGBoost classifier as a challenger.
- E[delay | delayed]: LightGBM regressor on delayed legs only.
- ETA (actual transit hours): LightGBM regressor.
Validation uses a time-based split: the last 20% of days are held out.
"""
from __future__ import annotations

import json
from functools import lru_cache

import joblib
import lightgbm as lgb
import numpy as np
import pandas as pd
import xgboost as xgb
from sklearn.metrics import brier_score_loss, log_loss, mean_absolute_error, roc_auc_score

from .. import db
from ..config import ARTIFACTS

NUMERIC = ["distance_km", "base_transit_hours", "weather_severity", "congestion_index",
           "departure_hour", "departure_dow", "departure_month", "leg_seq", "tons"]
CATEGORICAL = ["commodity", "wagon_type", "corridor", "origin_region", "segment_id"]
FEATURES = NUMERIC + CATEGORICAL
MODEL_PATH = ARTIFACTS / "delay_models.joblib"
MAX_TRAIN_ROWS = 600_000


def load_frame() -> pd.DataFrame:
    cols = ", ".join(FEATURES + ["date_key", "is_delayed", "delay_minutes", "actual_transit_hours"])
    df = db.query(f"SELECT {cols} FROM marts.fct_shipment_leg")
    df["date_key"] = pd.to_datetime(df.date_key)
    for c in NUMERIC:
        df[c] = df[c].astype(float)
    return df


def _prep(df: pd.DataFrame, categories: dict[str, list]) -> pd.DataFrame:
    X = df[FEATURES].copy()
    for c in NUMERIC:
        X[c] = X[c].astype(float)
    for c in CATEGORICAL:
        v = X[c].astype(str)
        X[c] = pd.Categorical(v.where(v.isin(categories[c])), categories=categories[c])  # unseen -> NaN
    return X


def train(seed: int = 7) -> dict:
    df = load_frame()
    cutoff = df.date_key.quantile(0.8)
    train_df, test_df = df[df.date_key < cutoff], df[df.date_key >= cutoff]
    if len(train_df) > MAX_TRAIN_ROWS:
        train_df = train_df.sample(MAX_TRAIN_ROWS, random_state=seed)
    categories = {c: sorted(df[c].astype(str).unique()) for c in CATEGORICAL}
    Xtr, Xte = _prep(train_df, categories), _prep(test_df, categories)
    ytr, yte = train_df.is_delayed.astype(int), test_df.is_delayed.astype(int)

    params = dict(n_estimators=400, learning_rate=0.05, num_leaves=63, min_child_samples=50,
                  subsample=0.8, subsample_freq=1, colsample_bytree=0.8, random_state=seed, verbose=-1)
    clf = lgb.LGBMClassifier(**params).fit(Xtr, ytr)
    p = clf.predict_proba(Xte)[:, 1]

    xclf = xgb.XGBClassifier(n_estimators=300, learning_rate=0.08, max_depth=7, subsample=0.8,
                             colsample_bytree=0.8, tree_method="hist", enable_categorical=True,
                             max_cat_to_onehot=1, random_state=seed, eval_metric="logloss")
    xclf.fit(Xtr, ytr)
    px = xclf.predict_proba(Xte)[:, 1]

    delayed_tr = train_df.is_delayed.values
    mag = lgb.LGBMRegressor(**{**params, "n_estimators": 300}).fit(
        Xtr[delayed_tr], np.log1p(train_df.delay_minutes.values[delayed_tr]))
    eta = lgb.LGBMRegressor(**params).fit(Xtr, train_df.actual_transit_hours.values)
    delayed_te = test_df.is_delayed.values
    mag_sigma = float(np.std(np.log1p(test_df.delay_minutes.values[delayed_te]) - mag.predict(Xte[delayed_te])))

    # baselines: historical segment delay rate, and scaled base transit time
    seg_rate = train_df.groupby(train_df.segment_id.astype(str)).is_delayed.mean()
    p_base = test_df.segment_id.astype(str).map(seg_rate).fillna(ytr.mean()).values
    ratio = (train_df.actual_transit_hours / train_df.base_transit_hours).mean()
    eta_pred = eta.predict(Xte)
    exp_delay = p * np.expm1(mag.predict(Xte))
    seg_mean_delay = train_df.groupby(train_df.segment_id.astype(str)).delay_minutes.mean()
    exp_base = test_df.segment_id.astype(str).map(seg_mean_delay).fillna(train_df.delay_minutes.mean()).values

    metrics = {
        "split": {"cutoff_date": str(cutoff.date()), "train_rows": int(len(train_df)), "test_rows": int(len(test_df))},
        "delay_classifier": {
            "lightgbm": {"auc": roc_auc_score(yte, p), "brier": brier_score_loss(yte, p), "logloss": log_loss(yte, p)},
            "xgboost": {"auc": roc_auc_score(yte, px), "brier": brier_score_loss(yte, px), "logloss": log_loss(yte, px)},
            "baseline_segment_rate": {"auc": roc_auc_score(yte, p_base), "brier": brier_score_loss(yte, p_base)},
            "test_delay_rate": float(yte.mean()),
        },
        "expected_delay_minutes": {
            "model_mae": mean_absolute_error(test_df.delay_minutes, exp_delay),
            "baseline_mae": mean_absolute_error(test_df.delay_minutes, exp_base),
        },
        "delay_size_log_sigma": mag_sigma,
        "eta_hours": {
            "model_mae": mean_absolute_error(test_df.actual_transit_hours, eta_pred),
            "baseline_mae": mean_absolute_error(test_df.actual_transit_hours, test_df.base_transit_hours * ratio),
        },
        "feature_importance": dict(sorted(
            zip(FEATURES, (clf.booster_.feature_importance("gain") / clf.booster_.feature_importance("gain").sum()).round(4).tolist()),
            key=lambda kv: -kv[1])),
    }
    metrics = json.loads(json.dumps(metrics, default=float))
    joblib.dump({"clf": clf, "xgb": xclf, "mag": mag, "eta": eta, "categories": categories,
                 "metrics": metrics}, MODEL_PATH)
    (ARTIFACTS / "delay_metrics.json").write_text(json.dumps(metrics, indent=2))
    load_models.cache_clear()
    return metrics


@lru_cache(maxsize=1)
def load_models() -> dict:
    if not MODEL_PATH.exists():
        raise FileNotFoundError("Delay models not trained yet. Run: python -m freightiq.pipeline")
    return joblib.load(MODEL_PATH)


def predict(df: pd.DataFrame) -> pd.DataFrame:
    """Score legs. df needs FEATURES columns. Returns p_delay, expected_delay_min, eta_hours."""
    m = load_models()
    X = _prep(df, m["categories"])
    p = m["clf"].predict_proba(X)[:, 1]
    mag = np.expm1(m["mag"].predict(X))
    eta = m["eta"].predict(X)
    return pd.DataFrame({"p_delay": p, "delay_if_late_min": mag, "expected_delay_min": p * mag,
                         "eta_hours": np.maximum(eta, df.base_transit_hours.astype(float).values * 0.8)},
                        index=df.index)


# ------------------------------------------------------------ context helpers

@lru_cache(maxsize=1)
def _context_tables():
    seg = db.query("""SELECT s.segment_id, s.origin_station_id, s.destination_station_id, s.corridor,
                             CAST(s.distance_km AS DOUBLE) distance_km, CAST(s.base_transit_hours AS DOUBLE) base_transit_hours,
                             o.region origin_region
                      FROM marts.dim_route_segment s JOIN marts.dim_station o ON o.station_id = s.origin_station_id""")
    cong = db.query("""SELECT segment_id, departure_month, avg(congestion_index) c
                       FROM marts.fct_shipment_leg GROUP BY 1, 2""")
    wx = db.query("""SELECT region, dayofyear(weather_date) doy, avg(severity) s
                     FROM staging.stg_weather_daily GROUP BY 1, 2""")
    return seg, cong.set_index(["segment_id", "departure_month"]).c, wx.set_index(["region", "doy"]).s


def path_legs(segment_ids: list[int], departure: pd.Timestamp, commodity: str, tons: float,
              weather_override: float | None = None, congestion_override: float | None = None) -> pd.DataFrame:
    """Build feature rows for a sequence of segments, filling weather and congestion
    with climatology (same day-of-year / month averages) unless overridden."""
    seg, cong, wx = _context_tables()
    from ..data.reference import COMMODITIES
    wagon_type = COMMODITIES.get(commodity, ("BOXN",))[0]
    rows, t = [], pd.Timestamp(departure)
    s_idx = seg.set_index("segment_id")
    for i, sid in enumerate(segment_ids, start=1):
        s = s_idx.loc[sid]
        w = weather_override if weather_override is not None else float(wx.get((s.origin_region, min(t.day_of_year, 365)), 0.2))
        c = congestion_override if congestion_override is not None else float(cong.get((sid, t.month), 0.6))
        rows.append({"segment_id": sid, "distance_km": s.distance_km, "base_transit_hours": s.base_transit_hours,
                     "weather_severity": w, "congestion_index": c, "departure_hour": t.hour,
                     "departure_dow": (t.day_of_week + 1) % 7, "departure_month": t.month, "leg_seq": i,
                     "tons": tons, "commodity": commodity, "wagon_type": wagon_type, "corridor": s.corridor,
                     "origin_region": s.origin_region, "origin_station_id": s.origin_station_id,
                     "destination_station_id": s.destination_station_id})
        t = t + pd.Timedelta(hours=float(s.base_transit_hours) + 3)
    return pd.DataFrame(rows)


def late_arrival_probability(p_delay: np.ndarray, delay_if_late_min: np.ndarray, planned_hours: float,
                             sigma: float = 0.55, sims: int = 4000, seed: int = 0) -> tuple[float, float]:
    """Monte Carlo over legs: each leg is late with p_delay, by a log-normal amount around the model's
    delay size. Returns (P(late arrival), 90th-percentile total delay in minutes). "Late" uses the
    warehouse's on-time rule: more than 3 h + 10% of the planned door-to-door time."""
    rng = np.random.default_rng(seed)
    p, mag = np.asarray(p_delay, float), np.asarray(delay_if_late_min, float)
    hit = rng.uniform(size=(sims, len(p))) < p
    size = np.exp(np.log(np.maximum(mag, 1.0)) + rng.normal(0, sigma, size=(sims, len(p))))
    total = (hit * size).sum(axis=1)
    tolerance = 180 + 0.10 * planned_hours * 60
    return float((total > tolerance).mean()), float(np.quantile(total, 0.9))


def score_path(segment_ids: list[int], departure, commodity: str, tons: float, **kw) -> dict:
    legs = path_legs(segment_ids, departure, commodity, tons, **kw)
    pred = predict(legs)
    legs = pd.concat([legs, pred], axis=1)
    p_on_time = float(np.prod(1 - legs.p_delay))
    base = float(legs.base_transit_hours.sum() + 3 * (len(legs) - 1))
    sigma = load_models()["metrics"].get("delay_size_log_sigma", 0.55)
    p_late, p90 = late_arrival_probability(legs.p_delay.values, legs.delay_if_late_min.values, base, sigma)
    return {"legs": legs, "p_any_delay": 1 - p_on_time, "p_late_arrival": p_late, "delay_p90_min": p90,
            "expected_delay_min": float(legs.expected_delay_min.sum()),
            "eta_hours": float(legs.eta_hours.sum() + 3 * (len(legs) - 1)),
            "base_hours": base}


def segment_risk_table(month: int, weather: float | None = None) -> pd.DataFrame:
    """Expected delay minutes per segment for a typical leg in `month` (for risk-aware routing)."""
    seg, cong, wx = _context_tables()
    doy = int(pd.Timestamp(2026, month, 15).day_of_year)
    df = seg.copy()
    df["weather_severity"] = weather if weather is not None else [float(wx.get((r, doy), 0.2)) for r in df.origin_region]
    df["congestion_index"] = [float(cong.get((s, month), 0.6)) for s in df.segment_id]
    df["departure_hour"], df["departure_dow"], df["departure_month"] = 10, 3, month
    df["leg_seq"], df["tons"], df["commodity"], df["wagon_type"] = 2, 3000.0, "Coal", "BOXN"
    pred = predict(df)
    return pd.concat([df[["segment_id", "origin_station_id", "destination_station_id", "distance_km",
                          "base_transit_hours"]], pred], axis=1)


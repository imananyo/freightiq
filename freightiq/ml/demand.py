"""Daily freight demand (tons) forecasting per commodity.

Models: seasonal naive (same weekday last week), SARIMAX with weekly seasonality
plus annual Fourier terms, and a direct LightGBM model on lagged features.
Validation: walk-forward rolling-origin backtest (several 28-day folds).
"""
from __future__ import annotations

import json
import warnings

import lightgbm as lgb
import numpy as np
import pandas as pd
from statsmodels.tsa.statespace.sarimax import SARIMAX

from .. import db
from ..config import ARTIFACTS

HORIZON = 28
FOLDS = 4


def series(commodity: str | None = None) -> pd.Series:
    if commodity and commodity != "All":
        df = db.query("SELECT date_key, sum(tons) tons FROM marts.mart_commodity_daily WHERE commodity = ? GROUP BY 1",
                      [commodity])
    else:
        df = db.query("SELECT date_key, sum(tons) tons FROM marts.mart_commodity_daily GROUP BY 1")
    s = df.set_index(pd.to_datetime(df.date_key)).tons.sort_index().astype(float)
    return s.asfreq("D", fill_value=0.0)


def _fourier(idx: pd.DatetimeIndex, k: int = 2) -> pd.DataFrame:
    t = 2 * np.pi * idx.day_of_year.values / 365.25
    cols = {}
    for i in range(1, k + 1):
        cols[f"sin{i}"], cols[f"cos{i}"] = np.sin(i * t), np.cos(i * t)
    out = pd.DataFrame(cols, index=idx)
    out["trend"] = (idx - pd.Timestamp("2024-01-01")).days.values / 365.0
    return out


def fit_sarimax(y: pd.Series, h: int):
    future = pd.date_range(y.index[-1] + pd.Timedelta(days=1), periods=h, freq="D")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = SARIMAX(y, exog=_fourier(y.index), order=(1, 0, 1), seasonal_order=(1, 0, 1, 7),
                        enforce_stationarity=False, enforce_invertibility=False).fit(disp=False, maxiter=80)
        fc = model.get_forecast(h, exog=_fourier(future))
    ci = fc.conf_int(alpha=0.2)
    return pd.DataFrame({"yhat": fc.predicted_mean.values, "lo": ci.iloc[:, 0].values,
                         "hi": ci.iloc[:, 1].values}, index=future).clip(lower=0)


def _lag_frame(y: pd.Series, idx: pd.DatetimeIndex) -> pd.DataFrame:
    full = y.reindex(y.index.union(idx))
    X = pd.DataFrame(index=full.index)
    for lag in (28, 35, 42, 364):
        X[f"lag{lag}"] = full.shift(lag)
    X["roll28_7"] = full.shift(28).rolling(7).mean()
    X["roll28_28"] = full.shift(28).rolling(28).mean()
    X["dow"] = full.index.day_of_week
    X = X.join(_fourier(full.index))
    return X.loc[idx]


def fit_lgbm(y: pd.Series, h: int) -> pd.DataFrame:
    assert h <= 28, "direct model uses lags >= 28"
    future = pd.date_range(y.index[-1] + pd.Timedelta(days=1), periods=h, freq="D")
    Xtr = _lag_frame(y, y.index).dropna(subset=["lag28", "roll28_28"])
    model = lgb.LGBMRegressor(n_estimators=300, learning_rate=0.05, num_leaves=15, min_child_samples=10,
                              random_state=7, verbose=-1).fit(Xtr, y.loc[Xtr.index])
    yhat = model.predict(_lag_frame(y, future))
    return pd.DataFrame({"yhat": np.maximum(yhat, 0)}, index=future)


def fit_naive(y: pd.Series, h: int) -> pd.DataFrame:
    future = pd.date_range(y.index[-1] + pd.Timedelta(days=1), periods=h, freq="D")
    last_week = y.iloc[-7:].values
    return pd.DataFrame({"yhat": np.resize(last_week, h)}, index=future)


MODELS = {"seasonal_naive": fit_naive, "sarimax": fit_sarimax, "lightgbm": fit_lgbm}


def wape(actual, pred) -> float:
    return float(np.abs(actual - pred).sum() / max(np.abs(actual).sum(), 1e-9))


def backtest(y: pd.Series, h: int = HORIZON, folds: int = FOLDS, return_ratios: bool = False):
    """Walk-forward backtest. With return_ratios, also returns actual/predicted ratios per model
    (pooled over folds), used for empirical prediction intervals."""
    rows, ratios = [], {m: [] for m in MODELS}
    for k in range(folds, 0, -1):
        origin = len(y) - k * h
        train, test = y.iloc[:origin], y.iloc[origin:origin + h]
        for name, fn in MODELS.items():
            pred = fn(train, h)["yhat"].values[:len(test)]
            rows.append({"fold_origin": str(train.index[-1].date()), "model": name, "wape": wape(test.values, pred),
                         "bias_pct": float((pred.sum() - test.sum()) / max(test.sum(), 1e-9))})
            ok = pred > 0
            ratios[name].extend((test.values[ok] / pred[ok]).tolist())
    df = pd.DataFrame(rows)
    return (df, {m: np.asarray(v) for m, v in ratios.items()}) if return_ratios else df


def best_model(commodity: str | None) -> str:
    """The model with the lowest backtest WAPE for this commodity (saved by train_all)."""
    p = ARTIFACTS / "demand_metrics.json"
    if p.exists():
        best = json.loads(p.read_text()).get("best_model", {})
        if best.get(commodity or "All") in MODELS:
            return best[commodity or "All"]
    return "lightgbm"


def resolve_model(commodity: str | None, model: str) -> str:
    return best_model(commodity) if model in ("best", "auto", None, "") else model


def forecast(commodity: str | None, h: int = HORIZON, model: str = "best") -> pd.DataFrame:
    return MODELS[resolve_model(commodity, model)](series(commodity), h)


def train_all() -> dict:
    """Backtest all commodities; store summary metrics."""
    commodities = db.query("SELECT DISTINCT commodity FROM marts.mart_commodity_daily ORDER BY 1").commodity.tolist()
    results = {}
    for c in ["All"] + commodities:
        bt = backtest(series(c))
        results[c] = bt.groupby("model").wape.mean().round(4).to_dict()
    best = {c: min(r, key=r.get) for c, r in results.items()}
    out = {"horizon_days": HORIZON, "folds": FOLDS, "mean_wape": results, "best_model": best}
    (ARTIFACTS / "demand_metrics.json").write_text(json.dumps(out, indent=2))
    return out

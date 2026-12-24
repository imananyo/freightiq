"""End-to-end pipeline: generate -> warehouse -> tests -> train models.

Usage:  python -m freightiq.pipeline [--shipments 60000] [--days 730] [--skip-train]
"""
from __future__ import annotations

import argparse
import json
import time

from .config import ARTIFACTS, ensure_dirs


def run(shipments: int = 60_000, days: int = 730, seed: int = 7, train: bool = True, log=print) -> dict:
    from .data.generator import GenConfig, generate
    from .warehouse.build import build

    ensure_dirs()
    summary: dict = {"shipments_requested": shipments, "days": days, "seed": seed}
    t0 = time.perf_counter()
    log(f"[1/4] Generating synthetic data ({shipments:,} shipments over {days} days)...")
    tables = generate(GenConfig(shipments=shipments, days=days, seed=seed))
    summary["rows"] = {k: int(len(v)) for k, v in tables.items()}
    log(f"      {summary['rows']['shipment']:,} shipments, {summary['rows']['shipment_leg']:,} legs "
        f"({time.perf_counter() - t0:.1f}s)")

    log("[2/4] Building warehouse (staging -> intermediate -> marts)...")
    t1 = time.perf_counter()
    report = build(tables)
    del tables
    summary["models"] = [{"model": m, "rows": n, "seconds": round(s, 2)} for m, n, s in report.models]
    summary["tests"] = [{"test": t, "passed": ok, "detail": d} for t, ok, d in report.tests]
    passed = sum(ok for _, ok, _ in report.tests)
    log(f"      {len(report.models)} models built, {passed}/{len(report.tests)} schema tests passed "
        f"({time.perf_counter() - t1:.1f}s)")
    if not report.tests_passed:
        for t, ok, d in report.tests:
            if not ok:
                log(f"      FAILED {t}: {d}")

    if train:
        from .ml import delay, demand, maintenance
        log("[3/4] Training delay / ETA models (LightGBM, XGBoost)...")
        t2 = time.perf_counter()
        m = delay.train()
        c = m["delay_classifier"]
        log(f"      AUC lightgbm={c['lightgbm']['auc']:.3f} xgboost={c['xgboost']['auc']:.3f} "
            f"baseline={c['baseline_segment_rate']['auc']:.3f} ({time.perf_counter() - t2:.1f}s)")
        mm = maintenance.train()
        log(f"      Maintenance RF AUC={mm['auc']:.3f} (condition-only baseline {mm['baseline_condition_auc']:.3f})")
        log("[4/4] Backtesting demand forecasts (naive, SARIMAX, LightGBM)...")
        t3 = time.perf_counter()
        dm = demand.train_all()
        log(f"      WAPE (all freight): {dm['mean_wape']['All']} ({time.perf_counter() - t3:.1f}s)")
        from .agent import intent
        im = intent.train()
        log(f"      Copilot intent model: {im['examples']} examples, {im['cv_accuracy']:.0%} cross-validated accuracy")
        summary["ml"] = {"delay": m, "maintenance": mm, "demand": dm, "intent": im}

    summary["seconds_total"] = round(time.perf_counter() - t0, 1)
    (ARTIFACTS / "pipeline_summary.json").write_text(json.dumps(summary, indent=2, default=str))
    log(f"Done in {summary['seconds_total']}s.")
    return summary


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--shipments", type=int, default=60_000)
    ap.add_argument("--days", type=int, default=730)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--skip-train", action="store_true")
    a = ap.parse_args()
    run(a.shipments, a.days, a.seed, train=not a.skip_train)


if __name__ == "__main__":
    main()

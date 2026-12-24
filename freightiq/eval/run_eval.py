"""Evaluation protocol.

1. Optimisation quality: optimality gaps of CBC / CP-SAT / greedy at several sizes,
   and the value of predict-then-optimise (ML costs vs distance-only costs).
2. ML quality: held-out metrics plus a check that the learned model recovers the
   simulator's causal directions (more weather / congestion => more delay).
3. Agent: scripted natural-language tasks scored on tool selection, arguments,
   and whether the answer reports the tool's key number.

Usage: python -m freightiq.eval.run_eval [--llm]   (--llm also runs Claude; billed API calls)
"""
from __future__ import annotations

import argparse
import json
import re
import time

import numpy as np
import pandas as pd

from ..agent import copilot
from ..config import ARTIFACTS
from ..ml import delay
from ..optim import assignment

AGENT_TASKS = [
    {"q": "Give me a quick status of the freight network.", "tool": "network_kpis", "args": {}},
    {"q": "Will a coal rake from DHN to JNPT departing tomorrow be late?", "tool": "predict_delay",
     "args": {"origin": "DHN", "destination": "JNPT"}},
    {"q": "What's the ETA for containers from MUN to DER?", "tool": "predict_delay",
     "args": {"origin": "MUN", "destination": "DER"}},
    {"q": "Best route from KRBA to MAS for cement?", "tool": "plan_route", "args": {"origin": "KRBA", "destination": "MAS"}},
    {"q": "Find a less risky path from TLHR to DLI.", "tool": "plan_route", "args": {"origin": "TLHR", "destination": "DLI"}},
    {"q": "Allocate rakes to the 40 pending indents.", "tool": "assign_rakes", "args": {"max_indents": 40}},
    {"q": "What happens if we close the segment between ET and NGP?", "tool": "what_if_closure",
     "args": {"segments": [["ET", "NGP"]]}},
    {"q": "What if DDU station is shut for a day?", "tool": "what_if_closure", "args": {"stations": ["DDU"]}},
    {"q": "Which stations are the biggest bottlenecks?", "tool": "find_bottlenecks", "args": {}},
    {"q": "Forecast coal demand for the next 14 days.", "tool": "forecast_demand", "args": {"commodity": "Coal", "days": 14}},
    {"q": "Which rakes are most likely to fail soon?", "tool": "rake_health", "args": {}},
    {"q": "Which stations are within 150 km of HWH?", "tool": "stations_near", "args": {"station": "HWH"}},
    {"q": "Consolidate pickups from JNPT: PUNE 1200t, SUR 900t, BRC 1500t.", "tool": "consolidate_pickups",
     "args": {"depot": "JNPT"}},
]


def _key_number(tool: str, result: dict) -> float | None:
    try:
        return {
            "network_kpis": lambda r: r["latest_month"]["shipments"],
            "predict_delay": lambda r: r["expected_delay_min"],
            "plan_route": lambda r: r["recommended"]["eta_hours"],
            "assign_rakes": lambda r: r["assigned"],
            "what_if_closure": lambda r: r["flows_rerouted"],
            "find_bottlenecks": lambda r: None,
            "forecast_demand": lambda r: r["forecast_total_tons"] / 1e3,
            "rake_health": lambda r: r["high_risk_rakes_over_30pct"],
            "stations_near": lambda r: len(r["stations"]),
            "consolidate_pickups": lambda r: r["saving_pct"],
        }[tool](result)
    except (KeyError, TypeError):
        return None


def _mentions(text: str, value: float | None) -> bool:
    if value is None:
        return True
    nums = [float(n.replace(",", "")) for n in re.findall(r"-?\d[\d,]*\.?\d*", text)]
    return any(abs(n - value) <= max(0.06 * abs(value), 1.0) for n in nums)


def _args_ok(expected: dict, actual: dict) -> bool:
    for k, v in expected.items():
        a = actual.get(k)
        if isinstance(v, str):
            if str(a).upper() != v.upper():
                return False
        elif isinstance(v, list):
            if json.dumps(a).upper() != json.dumps(v).upper():
                return False
        elif a != v:
            return False
    return True


def eval_agent(backend: str) -> dict:
    rows = []
    for t in AGENT_TASKS:
        t0 = time.perf_counter()
        r = copilot.ask(t["q"], backend=backend)
        calls = [c for c in r.tool_calls if c["ok"]]
        match = next((c for c in calls if c["tool"] == t["tool"]), None)
        key = _key_number(t["tool"], match["result"]) if match else None
        rows.append({"question": t["q"], "expected_tool": t["tool"],
                     "tools_called": [c["tool"] for c in r.tool_calls],
                     "tool_ok": match is not None,
                     "args_ok": bool(match and _args_ok(t["args"], match["input"])),
                     "number_reported": bool(match and _mentions(r.text, key)),
                     "seconds": round(time.perf_counter() - t0, 2), "error": r.error})
    df = pd.DataFrame(rows)
    return {"backend": backend, "tasks": len(df), "tool_accuracy": float(df.tool_ok.mean()),
            "arg_accuracy": float(df.args_ok.mean()), "grounded_number_rate": float(df.number_reported.mean()),
            "detail": rows}


def eval_routers() -> dict:
    """Held-out routing accuracy (tool + arguments) for the keyword and ML routers. No tools run."""
    from ..agent import intent
    from .router_cases import CASES, FOLLOWUPS
    out = {}
    for name in ("keyword", "ml"):
        rows = []
        for q, tool, args in CASES:
            if name == "keyword":
                t, a = copilot.route_offline(q)
            else:
                r = intent.route(q)
                t, a = r.get("tool") or (r.get("partial") or {}).get("tool"), r.get("args") or (r.get("partial") or {}).get("args") or {}
            rows.append({"question": q, "expected_tool": tool, "tool": t, "tool_ok": t == tool,
                         "args_ok": t == tool and _args_ok(args, a), "kind": "single"})
        for ctx, q, tool, args in FOLLOWUPS:
            if name == "keyword":
                t, a = copilot.route_offline(q)  # no memory of the previous turn
            else:
                r = intent.route(q, ctx)
                t, a = r.get("tool"), r.get("args") or {}
            rows.append({"question": q, "expected_tool": tool, "tool": t, "tool_ok": t == tool,
                         "args_ok": t == tool and _args_ok(args, a), "kind": "follow-up"})
        df = pd.DataFrame(rows)
        single, fu = df[df.kind == "single"], df[df.kind == "follow-up"]
        out[name] = {"cases": len(df), "tool_accuracy": float(single.tool_ok.mean()), "arg_accuracy": float(single.args_ok.mean()),
                     "followup_accuracy": float(fu.args_ok.mean()), "detail": rows}
    out["ml_model"] = intent.load()["metrics"]
    return out


def eval_optimisation() -> dict:
    out = []
    for n in (30, 60, 120):
        r = assignment.run(max_indents=n, use_ml=True)
        s = r["summary"].set_index("solver")
        base = assignment.run(max_indents=n, use_ml=False, solvers=("cbc",))["summary"].iloc[0]
        ml_cost = s.loc["CBC (PuLP)", "expected_cost_inr (ML model)"]
        out.append({"indents": n,
                    "cbc_gap_pct": s.loc["CBC (PuLP)", "gap_pct"], "cbc_seconds": s.loc["CBC (PuLP)", "seconds"],
                    "cpsat_gap_pct": s.loc["CP-SAT (OR-Tools)", "gap_pct"], "cpsat_seconds": s.loc["CP-SAT (OR-Tools)", "seconds"],
                    "greedy_gap_pct": s.loc["Greedy heuristic", "gap_pct"],
                    "greedy_extra_cost_pct": round(100 * (s.loc["Greedy heuristic", "expected_cost_inr (ML model)"] / ml_cost - 1), 2),
                    "distance_only_plan_extra_cost_pct": round(100 * (base["expected_cost_inr (ML model)"] / ml_cost - 1), 2)})
    return {"assignment": out}


def eval_causal_recovery() -> dict:
    """Does the learned delay model move in the same direction as the simulator's true parameters?"""
    seg_ids = delay.segment_risk_table(6).segment_id.head(40).tolist()
    res = {}
    for name, lo, hi in (("weather_severity", 0.1, 0.8), ("congestion_index", 0.3, 1.5)):
        ps = []
        for v in (lo, hi):
            kw = {"weather_override": v} if name == "weather_severity" else {"congestion_override": v}
            legs = pd.concat([delay.path_legs([s], pd.Timestamp("2026-06-15 10:00"), "Coal", 3500, **kw) for s in seg_ids])
            ps.append(float(delay.predict(legs.reset_index(drop=True)).p_delay.mean()))
        res[name] = {"p_delay_low": round(ps[0], 4), "p_delay_high": round(ps[1], 4), "direction_correct": ps[1] > ps[0]}
    return res


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--llm", action="store_true", help="also evaluate the Claude backend (billed API calls)")
    a = ap.parse_args()
    report = {"generated": pd.Timestamp.now().isoformat(timespec="seconds")}
    print("Optimisation...")
    report["optimisation"] = eval_optimisation()
    print("ML...")
    report["ml"] = {k: json.loads((ARTIFACTS / f"{k}_metrics.json").read_text())
                    for k in ("delay", "maintenance", "demand") if (ARTIFACTS / f"{k}_metrics.json").exists()}
    report["ml"]["causal_recovery"] = eval_causal_recovery()
    print("Routers (held-out phrasings)...")
    report["routers"] = eval_routers()
    print("Agent tasks (keyword and ML routers)...")
    report["agent"] = [eval_agent("keyword"), eval_agent("ml")]
    if a.llm:
        if not copilot.has_claude_credentials():
            print("No Claude credentials found; skipping the LLM evaluation.")
        else:
            print("Agent (Claude)...")
            report["agent"].append(eval_agent("claude"))
    (ARTIFACTS / "eval_report.json").write_text(json.dumps(report, indent=2, default=str))
    (ARTIFACTS / "eval_report.md").write_text(to_markdown(report), encoding="utf-8")
    print(to_markdown(report))


def to_markdown(r: dict) -> str:
    lines = [f"# FreightIQ evaluation report", f"Generated {r['generated']}", "", "## Optimisation"]
    lines.append("| indents | CBC gap % | CBC s | CP-SAT gap % | CP-SAT s | greedy gap % | greedy extra cost % | distance-only plan extra cost % |")
    lines.append("|---|---|---|---|---|---|---|---|")
    for o in r["optimisation"]["assignment"]:
        lines.append(f"| {o['indents']} | {o['cbc_gap_pct']} | {o['cbc_seconds']} | {o['cpsat_gap_pct']} | {o['cpsat_seconds']} | "
                     f"{o['greedy_gap_pct']} | {o['greedy_extra_cost_pct']} | {o['distance_only_plan_extra_cost_pct']} |")
    ml = r["ml"]
    if "delay" in ml:
        c = ml["delay"]["delay_classifier"]
        lines += ["", "## Machine learning", f"- Delay AUC: LightGBM {c['lightgbm']['auc']:.3f}, XGBoost {c['xgboost']['auc']:.3f}, "
                  f"segment-rate baseline {c['baseline_segment_rate']['auc']:.3f}",
                  f"- Expected delay MAE: {ml['delay']['expected_delay_minutes']['model_mae']:.1f} min vs baseline "
                  f"{ml['delay']['expected_delay_minutes']['baseline_mae']:.1f}",
                  f"- ETA MAE: {ml['delay']['eta_hours']['model_mae']:.2f} h vs baseline {ml['delay']['eta_hours']['baseline_mae']:.2f} h"]
    if "maintenance" in ml:
        lines.append(f"- Rake failure AUC: {ml['maintenance']['auc']:.3f} (condition-only rule {ml['maintenance']['baseline_condition_auc']:.3f})")
    if "demand" in ml:
        lines.append(f"- Demand WAPE (all freight, 28-day walk-forward): {ml['demand']['mean_wape']['All']}")
    for k, v in ml["causal_recovery"].items():
        lines.append(f"- Causal direction {k}: P(delay) {v['p_delay_low']} -> {v['p_delay_high']} "
                     f"({'correct' if v['direction_correct'] else 'WRONG'})")
    if "routers" in r:
        lines += ["", "## Copilot routers on held-out phrasings"]
        for k in ("keyword", "ml"):
            x = r["routers"][k]
            lines.append(f"- {k}: right tool {x['tool_accuracy']:.0%}, right arguments {x['arg_accuracy']:.0%}, "
                         f"follow-ups {x['followup_accuracy']:.0%} ({x['cases']} cases)")
    lines += ["", "## Agent"]
    for a in r["agent"]:
        lines.append(f"- {a['backend']}: tool accuracy {a['tool_accuracy']:.0%}, argument accuracy {a['arg_accuracy']:.0%}, "
                     f"answers reporting the tool's number {a['grounded_number_rate']:.0%} ({a['tasks']} tasks)")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()

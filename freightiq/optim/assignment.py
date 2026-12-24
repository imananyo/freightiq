"""Rake-to-indent assignment.

    min  sum_ij c_ij x_ij + sum_i P_i u_i
    s.t. sum_j x_ij + u_i = 1     for every indent i   (served exactly once, or unserved)
         sum_i x_ij      <= 1     for every rake j     (a rake serves at most one indent)
         x_ij, u_i in {0, 1}

Solvers: COIN-OR CBC via PuLP, Google OR-Tools CP-SAT, and a greedy heuristic
baseline. Optimality gaps are reported against the solver bound / LP relaxation.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
import pulp
from ortools.sat.python import cp_model

from .. import config as C
from .. import db
from ..ml import maintenance
from . import costs as K


@dataclass
class AssignmentResult:
    solver: str
    status: str
    objective: float
    bound: float | None
    gap: float | None
    seconds: float
    assign: dict[int, int] = field(default_factory=dict)   # indent row -> rake row


def load_problem(max_indents: int | None = None, regions: list[str] | None = None,
                 max_failure_risk: float = 1.0) -> tuple[pd.DataFrame, pd.DataFrame]:
    ind = db.query("""SELECT i.*, o.station_code origin_code, d.station_code destination_code, o.region origin_region
                      FROM marts.fct_pending_indent i
                      JOIN marts.dim_station o ON o.station_id = i.origin_station_id
                      JOIN marts.dim_station d ON d.station_id = i.destination_station_id
                      ORDER BY indent_id""")
    if regions:
        ind = ind[ind.origin_region.isin(regions)]
    if max_indents:
        ind = ind.head(max_indents)
    rk = db.query("""SELECT r.*, s.station_code current_code FROM marts.dim_rake r
                     JOIN marts.dim_station s ON s.station_id = r.current_station_id
                     WHERE r.status = 'available' ORDER BY rake_id""")
    risk = maintenance.rake_risk().set_index("rake_id").failure_risk_30d
    rk["failure_risk_30d"] = rk.rake_id.map(risk).fillna(0.0)
    rk = rk[rk.failure_risk_30d <= max_failure_risk]
    return ind.reset_index(drop=True), rk.reset_index(drop=True)


def penalties(indents: pd.DataFrame) -> np.ndarray:
    return np.array([C.UNSERVED_PENALTY * K.PRIORITY_WEIGHT[int(p)] for p in indents.priority])


def solve_cbc(cost: np.ndarray, pen: np.ndarray, time_limit: int = 30, relax: bool = False) -> AssignmentResult:
    t0 = time.perf_counter()
    n, m = cost.shape
    prob = pulp.LpProblem("rake_assignment", pulp.LpMinimize)
    cat = "Continuous" if relax else "Binary"
    pairs = [(i, j) for i in range(n) for j in np.flatnonzero(np.isfinite(cost[i]))]
    x = {(i, j): pulp.LpVariable(f"x_{i}_{j}", lowBound=0, upBound=1, cat=cat) for i, j in pairs}
    u = [pulp.LpVariable(f"u_{i}", lowBound=0, upBound=1, cat=cat) for i in range(n)]
    prob += pulp.lpSum(float(cost[i, j]) * v for (i, j), v in x.items()) + pulp.lpSum(float(pen[i]) * u[i] for i in range(n))
    by_i, by_j = {}, {}
    for (i, j), v in x.items():
        by_i.setdefault(i, []).append(v)
        by_j.setdefault(j, []).append(v)
    for i in range(n):
        prob += pulp.lpSum(by_i.get(i, [])) + u[i] == 1
    for j, vs in by_j.items():
        prob += pulp.lpSum(vs) <= 1
    prob.solve(pulp.PULP_CBC_CMD(msg=0, timeLimit=time_limit))
    assign = {i: j for (i, j), v in x.items() if (v.value() or 0) > 0.5}
    obj = float(pulp.value(prob.objective))
    return AssignmentResult("CBC (LP relaxation)" if relax else "CBC (PuLP)", pulp.LpStatus[prob.status],
                            obj, None, None, time.perf_counter() - t0, assign)


def solve_cpsat(cost: np.ndarray, pen: np.ndarray, time_limit: float = 30.0, workers: int = 8) -> AssignmentResult:
    t0 = time.perf_counter()
    n, m = cost.shape
    model = cp_model.CpModel()
    x = {}
    for i in range(n):
        for j in np.flatnonzero(np.isfinite(cost[i])):
            x[i, j] = model.NewBoolVar(f"x_{i}_{j}")
    u = [model.NewBoolVar(f"u_{i}") for i in range(n)]
    by_i, by_j = {}, {}
    for (i, j), v in x.items():
        by_i.setdefault(i, []).append(v)
        by_j.setdefault(j, []).append(v)
    for i in range(n):
        model.AddExactlyOne(by_i.get(i, []) + [u[i]])
    for vs in by_j.values():
        model.AddAtMostOne(vs)
    model.Minimize(sum(int(round(cost[i, j])) * v for (i, j), v in x.items())
                   + sum(int(round(pen[i])) * u[i] for i in range(n)))
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = time_limit
    solver.parameters.num_search_workers = workers
    st = solver.Solve(model)
    assign = {i: j for (i, j), v in x.items() if solver.Value(v)}
    obj, bound = solver.ObjectiveValue(), solver.BestObjectiveBound()
    return AssignmentResult("CP-SAT (OR-Tools)", solver.StatusName(st), obj, bound,
                            abs(obj - bound) / max(abs(obj), 1e-9), time.perf_counter() - t0, assign)


def solve_greedy(cost: np.ndarray, pen: np.ndarray, priorities: np.ndarray) -> AssignmentResult:
    """Rule-based dispatcher baseline: highest-priority indents first, nearest cheap rake wins."""
    t0 = time.perf_counter()
    used, assign, obj = set(), {}, 0.0
    for i in np.lexsort((np.arange(len(priorities)), priorities)):
        row = cost[i].copy()
        if used:
            row[list(used)] = np.inf
        j = int(np.argmin(row))
        if np.isfinite(row[j]) and row[j] < pen[i]:
            assign[i] = j
            used.add(j)
            obj += row[j]
        else:
            obj += pen[i]
    return AssignmentResult("Greedy heuristic", "FEASIBLE", obj, None, None, time.perf_counter() - t0, assign)


def run(max_indents: int | None = 60, use_ml: bool = True, solvers: tuple[str, ...] = ("cbc", "cpsat", "greedy"),
        month: int = 12, time_limit: int = 20, regions: list[str] | None = None) -> dict:
    """Solve the assignment with each solver; evaluate every plan under the full expected-cost model."""
    indents, rakes = load_problem(max_indents, regions)
    pm_ml = K.path_matrices(month, use_ml=True)
    pm = pm_ml if use_ml else K.path_matrices(month, use_ml=False)
    cost, detail = K.assignment_costs(indents, rakes, pm, use_ml=use_ml)
    pen = penalties(indents)
    results = []
    lp = solve_cbc(cost, pen, time_limit, relax=True)
    for s in solvers:
        if s == "cbc":
            r = solve_cbc(cost, pen, time_limit)
            r.bound = lp.objective
            r.gap = max(r.objective - lp.objective, 0) / max(abs(r.objective), 1e-9)
        elif s == "cpsat":
            r = solve_cpsat(cost, pen, time_limit)
        else:
            r = solve_greedy(cost, pen, indents.priority.values)
            r.bound = lp.objective
            r.gap = max(r.objective - lp.objective, 0) / max(abs(r.objective), 1e-9)
        results.append(r)

    pm_true = pm_ml
    summary = []
    for r in results:
        tc = K.true_cost(indents, rakes, r.assign, pm_true)
        summary.append({"solver": r.solver, "status": r.status, "objective_inr": round(r.objective),
                        "bound_inr": None if r.bound is None else round(r.bound),
                        "gap_pct": None if r.gap is None else round(100 * r.gap, 3),
                        "seconds": round(r.seconds, 2), "served": len(r.assign), "indents": len(indents),
                        "expected_cost_inr (ML model)": round(tc["expected_cost_inr"])})
    best = min(results, key=lambda r: r.objective)
    plan = plan_table(indents, rakes, best.assign, detail, cost)
    return {"summary": pd.DataFrame(summary), "plan": plan, "indents": indents, "rakes": rakes,
            "best_solver": best.solver, "use_ml": use_ml, "lp_bound": lp.objective}


def plan_table(indents, rakes, assign, detail, cost) -> pd.DataFrame:
    rows = []
    for i, ind in indents.iterrows():
        j = assign.get(i)
        if j is None:
            rows.append({"indent_id": ind.indent_id, "commodity": ind.commodity, "route": f"{ind.origin_code}->{ind.destination_code}",
                         "tons": ind.tons, "priority": ind.priority, "rake": None, "rake_at": None, "deadhead_km": None,
                         "exp_delay_min": None, "failure_risk": None, "cost_inr": None, "status": "UNSERVED"})
            continue
        rk = rakes.iloc[j]
        rows.append({"indent_id": ind.indent_id, "commodity": ind.commodity,
                     "route": f"{ind.origin_code}->{ind.destination_code}", "tons": ind.tons, "priority": ind.priority,
                     "rake": rk.rake_code, "rake_at": rk.current_code,
                     "deadhead_km": round(float(detail["dead_km"][i, j]), 1),
                     "exp_delay_min": round(float(detail["dead_delay_min"][i, j] + detail["haul_delay_min"][i, j]), 1),
                     "failure_risk": round(float(rk.failure_risk_30d), 3), "cost_inr": round(float(cost[i, j])),
                     "status": "ASSIGNED"})
    return pd.DataFrame(rows)

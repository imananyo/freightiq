"""Predict-then-optimise cost construction.

The ML layer's outputs (expected delay per segment, rake failure risk) are
turned into rupee costs that the optimisation layer minimises.
"""
from __future__ import annotations

from dataclasses import dataclass

import networkx as nx
import numpy as np
import pandas as pd

from .. import config as C
from ..ml import delay
from ..network import graph as gr


@dataclass
class PathMatrices:
    node_ids: list[int]
    km: np.ndarray            # shortest-time path length in km
    hours: np.ndarray         # base transit hours on that path
    exp_delay_min: np.ndarray  # ML expected delay along that path (0 if ML off)
    paths: dict


def path_matrices(month: int, use_ml: bool = True, risk_aware: bool = False) -> PathMatrices:
    """All-pairs paths. With risk_aware, paths minimise hours + expected delay hours."""
    risk = delay.segment_risk_table(month) if use_ml else None
    extra = {}
    if risk is not None and risk_aware:
        extra = dict(zip(risk.segment_id, risk.expected_delay_min / 60.0))
    g = gr.graph(extra_weight=extra)
    exp_by_seg = dict(zip(risk.segment_id, risk.expected_delay_min)) if risk is not None else {}
    nodes = sorted(g.nodes)
    pos = {n: i for i, n in enumerate(nodes)}
    n = len(nodes)
    km, hrs, dly = (np.full((n, n), np.inf) for _ in range(3))
    paths = dict(nx.all_pairs_dijkstra_path(g, weight="cost"))
    for o, targets in paths.items():
        for d, p in targets.items():
            i, j = pos[o], pos[d]
            segs = list(zip(p, p[1:]))
            km[i, j] = sum(g[a][b]["km"] for a, b in segs)
            hrs[i, j] = sum(g[a][b]["hours"] for a, b in segs)
            dly[i, j] = sum(exp_by_seg.get(g[a][b]["segment_id"], 0.0) for a, b in segs)
    return PathMatrices(nodes, km, hrs, dly, paths)


PRIORITY_WEIGHT = {1: 2.0, 2: 1.0, 3: 0.6}


def assignment_costs(indents: pd.DataFrame, rakes: pd.DataFrame, pm: PathMatrices,
                     use_ml: bool = True) -> tuple[np.ndarray, pd.DataFrame]:
    """Cost matrix (indents x rakes), np.inf where the wagon type is incompatible.

    cost = deadhead km x rate + expected delay (deadhead + loaded run) x rake-hour rate
           + capacity shortfall penalty + failure risk x failure cost
    The non-ML variant drops the delay and failure-risk terms (distance-only).
    """
    pos = {n: i for i, n in enumerate(pm.node_ids)}
    oi = indents.origin_station_id.map(pos).values
    di = indents.destination_station_id.map(pos).values
    ri = rakes.current_station_id.map(pos).values
    dead_km = pm.km[np.ix_(ri, oi)].T                      # (indents, rakes)
    dead_dly = pm.exp_delay_min[np.ix_(ri, oi)].T
    haul_dly = pm.exp_delay_min[oi, di][:, None]
    tons = indents.tons.values[:, None]
    cap = rakes.capacity_tons.values[None, :]
    shortfall = np.maximum(tons - cap, 0)
    cost = dead_km * C.DEADHEAD_COST_PER_KM + shortfall * C.CAPACITY_SHORTFALL_PER_TON
    if use_ml:
        cost = cost + (dead_dly + haul_dly) / 60.0 * C.DELAY_COST_PER_RAKE_HOUR
        cost = cost + rakes.failure_risk_30d.values[None, :] * C.MAINT_RISK_PENALTY
    compatible = indents.wagon_type.to_numpy(dtype=object)[:, None] == rakes.wagon_type.to_numpy(dtype=object)[None, :]
    cost = np.where(compatible & np.isfinite(dead_km), cost, np.inf)
    detail = {"dead_km": dead_km, "dead_delay_min": dead_dly, "haul_delay_min": np.broadcast_to(haul_dly, cost.shape),
              "shortfall_tons": shortfall}
    return cost, detail


def true_cost(indents, rakes, assign: dict[int, int], pm_ml: PathMatrices) -> dict:
    """Evaluate any assignment under the full (ML-informed) expected cost model."""
    cost, _ = assignment_costs(indents, rakes, pm_ml, use_ml=True)
    total, served = 0.0, 0
    for i in range(len(indents)):
        j = assign.get(i)
        if j is None:
            total += C.UNSERVED_PENALTY * PRIORITY_WEIGHT[int(indents.priority.iloc[i])]
        else:
            total += cost[i, j]
            served += 1
    return {"expected_cost_inr": float(total), "served": served}

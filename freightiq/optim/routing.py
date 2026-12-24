"""Route planning: fastest vs risk-aware paths, and multi-stop consolidation (CVRP)."""
from __future__ import annotations

import time

import pandas as pd
from ortools.constraint_solver import pywrapcp, routing_enums_pb2

from ..ml import delay
from ..network import graph as gr
from . import costs as K


def plan_route(origin: str, destination: str, departure: str | pd.Timestamp, commodity: str = "Coal",
               tons: float = 3500.0, k_alternatives: int = 3) -> dict:
    """Compare the fastest path with a risk-aware path (hours + ML expected delay)."""
    dep = pd.Timestamp(departure)
    o, d = gr.code_to_id(origin), gr.code_to_id(destination)
    risk = delay.segment_risk_table(dep.month)
    extra = dict(zip(risk.segment_id, risk.expected_delay_min / 60.0))
    g_risk = gr.graph(extra_weight=extra)
    candidates = gr.k_paths(o, d, k=k_alternatives, weight="hours", g=g_risk)
    risk_best = gr.shortest(o, d, weight="cost", g=g_risk)
    if risk_best not in candidates:
        candidates.append(risk_best)
    out = []
    for p in candidates:
        summ = gr.path_summary(g_risk, p)
        sc = delay.score_path(summ["segment_ids"], dep, commodity, tons)
        out.append({**summ, "p_any_delay": round(sc["p_any_delay"], 3), "p_late_arrival": round(sc["p_late_arrival"], 3),
                    "delay_p90_min": round(sc["delay_p90_min"], 1),
                    "expected_delay_min": round(sc["expected_delay_min"], 1),
                    "eta_hours": round(sc["eta_hours"], 1), "legs": sc["legs"]})
    fastest = min(out, key=lambda r: r["base_hours"])
    safest = min(out, key=lambda r: r["eta_hours"])
    return {"origin": origin.upper(), "destination": destination.upper(), "departure": str(dep),
            "fastest": fastest, "recommended": safest, "alternatives": out}


def consolidate(depot: str, stops: dict[str, float], vehicle_capacity_tons: float = 3800.0,
                num_vehicles: int = 3, month: int = 12, risk_aware: bool = True, time_limit_s: int = 5) -> dict:
    """Capacitated VRP: rakes start and end at `depot`, collect `stops` {station: tons}."""
    t0 = time.perf_counter()
    pm = K.path_matrices(month, use_ml=True, risk_aware=risk_aware)
    pos = {n: i for i, n in enumerate(pm.node_ids)}
    nodes = [gr.code_to_id(depot)] + [gr.code_to_id(s) for s in stops]
    demands = [0] + [int(round(t)) for t in stops.values()]
    # arc cost: km, plus expected delay converted to km-equivalent at 40 km/h when risk-aware
    def arc(a, b):
        i, j = pos[a], pos[b]
        return int(round(pm.km[i, j] + (pm.exp_delay_min[i, j] / 60.0 * 40.0 if risk_aware else 0)))
    dist = [[0 if a == b else arc(a, b) for b in nodes] for a in nodes]

    manager = pywrapcp.RoutingIndexManager(len(dist), num_vehicles, 0)
    routing = pywrapcp.RoutingModel(manager)

    def distance_callback(from_index, to_index):
        return dist[manager.IndexToNode(from_index)][manager.IndexToNode(to_index)]

    transit = routing.RegisterTransitCallback(distance_callback)
    routing.SetArcCostEvaluatorOfAllVehicles(transit)

    def demand_callback(from_index):
        return demands[manager.IndexToNode(from_index)]

    dem = routing.RegisterUnaryTransitCallback(demand_callback)
    routing.AddDimensionWithVehicleCapacity(dem, 0, [int(vehicle_capacity_tons)] * num_vehicles, True, "Load")
    drop_penalty = 10 * max(max(r) for r in dist) + 1
    for node in range(1, len(dist)):
        routing.AddDisjunction([manager.NodeToIndex(node)], drop_penalty)

    params = pywrapcp.DefaultRoutingSearchParameters()
    params.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    params.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    params.time_limit.FromSeconds(time_limit_s)
    sol = routing.SolveWithParameters(params)
    if sol is None:
        raise RuntimeError("No feasible consolidation plan found.")

    routes, total = [], 0
    for v in range(num_vehicles):
        idx, seq, load, rdist = routing.Start(v), [], 0, 0
        while not routing.IsEnd(idx):
            node = manager.IndexToNode(idx)
            seq.append(node)
            load += demands[node]
            nxt = sol.Value(routing.NextVar(idx))
            rdist += routing.GetArcCostForVehicle(idx, nxt, v)
            idx = nxt
        seq.append(0)
        if len(seq) <= 2:
            continue
        stations_seq = [gr.id_to_code(nodes[n]) for n in seq]
        rail = []
        for a, b in zip(seq, seq[1:]):
            p = pm.paths[nodes[a]][nodes[b]]
            rail.extend([gr.id_to_code(s) for s in (p if not rail else p[1:])])
        routes.append({"rake": f"Rake {v + 1}", "stops": stations_seq, "rail_path": rail,
                       "load_tons": load, "utilisation": round(load / vehicle_capacity_tons, 3), "cost_km_eq": rdist})
        total += rdist
    served = {s for r in routes for s in r["stops"][1:-1]}
    dropped = [s.upper() for s in stops if s.upper() not in served]
    naive = sum(dist[0][i] + dist[i][0] for i in range(1, len(dist)))
    return {"routes": routes, "total_cost_km_eq": total, "naive_out_and_back_km_eq": naive,
            "saving_pct": round(100 * (1 - total / naive), 1) if naive else 0.0,
            "dropped_stops": dropped, "seconds": round(time.perf_counter() - t0, 2),
            "objective_note": "km + expected-delay km-equivalent" if risk_aware else "km"}

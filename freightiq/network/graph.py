"""Route-segment graph analytics (NetworkX) and spatial helpers."""
from __future__ import annotations

from functools import lru_cache
from itertools import islice

import networkx as nx
import numpy as np
import pandas as pd

from .. import db


@lru_cache(maxsize=1)
def stations() -> pd.DataFrame:
    df = db.query("SELECT * FROM marts.dim_station ORDER BY station_id")
    df["latitude"], df["longitude"] = df.latitude.astype(float), df.longitude.astype(float)
    return df


@lru_cache(maxsize=1)
def segments() -> pd.DataFrame:
    df = db.query("""SELECT s.*, p.delay_rate, p.avg_delay_minutes, p.tons AS hist_tons, p.avg_congestion
                     FROM marts.dim_route_segment s LEFT JOIN marts.mart_segment_performance p USING (segment_id)""")
    for c in ["distance_km", "base_transit_hours", "segment_capacity_tons_per_day"]:
        df[c] = df[c].astype(float)
    return df


def code_to_id(code: str) -> int:
    st = stations()
    code_u = str(code).strip().upper()
    hit = st[st.station_code == code_u]
    if hit.empty:
        hit = st[st.station_name.str.upper().str.contains(code_u, regex=False)]
    if hit.empty:
        raise KeyError(f"Unknown station '{code}'. Use a station code such as DHN, JNPT, DLI.")
    return int(hit.station_id.iloc[0])


def id_to_code(sid: int) -> str:
    st = stations().set_index("station_id")
    return str(st.loc[sid, "station_code"])


def graph(extra_weight: dict[int, float] | None = None, removed_segments: set[int] | None = None,
          removed_stations: set[int] | None = None) -> nx.DiGraph:
    """Directed graph. Edge attrs: segment_id, km, hours, cost (hours + extra risk hours)."""
    g = nx.DiGraph()
    removed_segments, removed_stations = removed_segments or set(), removed_stations or set()
    for r in segments().itertuples(index=False):
        if r.segment_id in removed_segments or r.origin_station_id in removed_stations \
                or r.destination_station_id in removed_stations:
            continue
        extra = (extra_weight or {}).get(r.segment_id, 0.0)
        g.add_edge(r.origin_station_id, r.destination_station_id, segment_id=r.segment_id,
                   km=r.distance_km, hours=r.base_transit_hours, cost=r.base_transit_hours + extra)
    return g


def path_segments(g: nx.DiGraph, path: list[int]) -> list[int]:
    return [g[a][b]["segment_id"] for a, b in zip(path, path[1:])]


def path_summary(g: nx.DiGraph, path: list[int]) -> dict:
    return {"stations": [id_to_code(s) for s in path],
            "segment_ids": path_segments(g, path),
            "km": round(sum(g[a][b]["km"] for a, b in zip(path, path[1:])), 1),
            "base_hours": round(sum(g[a][b]["hours"] for a, b in zip(path, path[1:])), 1)}


def shortest(origin: int, dest: int, weight: str = "hours", g: nx.DiGraph | None = None) -> list[int]:
    g = g or graph()
    return nx.shortest_path(g, origin, dest, weight=weight)


def k_paths(origin: int, dest: int, k: int = 3, weight: str = "hours", g: nx.DiGraph | None = None):
    g = g or graph()
    return list(islice(nx.shortest_simple_paths(g, origin, dest, weight=weight), k))


def bottlenecks(top_n: int = 10, weight: str = "hours") -> pd.DataFrame:
    """Weighted betweenness centrality, combined with historic load and delay."""
    g = graph()
    bc = nx.betweenness_centrality(g, weight=weight, normalized=True)
    st = stations().set_index("station_id")
    load = db.query("SELECT station_id, sum(tons) tons, avg(delay_rate) delay_rate, avg(avg_congestion) cong "
                    "FROM marts.mart_station_daily GROUP BY 1").set_index("station_id")
    df = pd.DataFrame({"station_id": list(bc), "betweenness": list(bc.values())})
    df["station_code"] = df.station_id.map(st.station_code)
    df["station_name"] = df.station_id.map(st.station_name)
    df["region"] = df.station_id.map(st.region)
    df["degree"] = df.station_id.map(lambda s: g.in_degree(s) + g.out_degree(s))
    df["hist_tons"] = df.station_id.map(load.tons).fillna(0)
    df["delay_rate"] = df.station_id.map(load.delay_rate).fillna(0)
    df["avg_congestion"] = df.station_id.map(load.cong).fillna(0)
    # criticality: structural centrality x share of traffic x delay pressure
    tshare = df.hist_tons / max(df.hist_tons.max(), 1)
    df["criticality"] = (0.5 * df.betweenness / max(df.betweenness.max(), 1e-9) + 0.3 * tshare
                         + 0.2 * df.delay_rate / max(df.delay_rate.max(), 1e-9)).round(4)
    return df.sort_values("criticality", ascending=False).head(top_n).reset_index(drop=True)


def od_flows(limit: int = 300) -> pd.DataFrame:
    return db.query("""SELECT origin_station_id, destination_station_id, count(*) shipments, sum(tons) tons
                       FROM marts.fct_shipment GROUP BY 1, 2 ORDER BY tons DESC LIMIT ?""", [limit])


def what_if_closure(station_codes: list[str] | None = None, segment_pairs: list[tuple[str, str]] | None = None,
                    limit_flows: int = 300) -> dict:
    """Impact of closing stations and/or segments (both directions) on the top OD flows."""
    base_g = graph()
    rm_st = {code_to_id(c) for c in (station_codes or [])}
    rm_seg = set()
    for a, b in segment_pairs or []:
        ia, ib = code_to_id(a), code_to_id(b)
        for u, v in ((ia, ib), (ib, ia)):
            if base_g.has_edge(u, v):
                rm_seg.add(base_g[u][v]["segment_id"])
    if (segment_pairs and not rm_seg):
        raise KeyError("No direct segment between those stations.")
    g2 = graph(removed_segments=rm_seg, removed_stations=rm_st)
    flows = od_flows(limit_flows)
    rows = []
    for f in flows.itertuples(index=False):
        o, d = f.origin_station_id, f.destination_station_id
        h0 = nx.shortest_path_length(base_g, o, d, weight="hours")
        if o in rm_st or d in rm_st:
            rows.append((o, d, f.tons, h0, np.nan, "endpoint closed"))
            continue
        try:
            h1 = nx.shortest_path_length(g2, o, d, weight="hours")
            rows.append((o, d, f.tons, h0, h1, "rerouted" if h1 > h0 + 1e-6 else "unaffected"))
        except nx.NetworkXNoPath:
            rows.append((o, d, f.tons, h0, np.nan, "disconnected"))
    df = pd.DataFrame(rows, columns=["origin_id", "dest_id", "tons", "base_hours", "new_hours", "status"])
    df["origin"] = df.origin_id.map(id_to_code)
    df["destination"] = df.dest_id.map(id_to_code)
    df["extra_hours"] = df.new_hours - df.base_hours
    affected = df[df.status != "unaffected"]
    return {
        "closed_stations": sorted(id_to_code(s) for s in rm_st),
        "closed_segments": sorted(rm_seg),
        "flows_checked": int(len(df)),
        "flows_rerouted": int((df.status == "rerouted").sum()),
        "flows_disconnected": int(df.status.isin(["disconnected", "endpoint closed"]).sum()),
        "tons_affected": float(affected.tons.sum()),
        "ton_weighted_extra_hours": float((affected.extra_hours.fillna(0) * affected.tons).sum()
                                          / max(affected.tons.sum(), 1)),
        "detail": df.sort_values("tons", ascending=False),
    }


def stations_within(lat: float, lon: float, radius_km: float) -> pd.DataFrame:
    """Proximity query (great-circle). PostGIS ST_DWithin equivalent for the DuckDB build."""
    return db.query("""
        SELECT * FROM (SELECT station_code, station_name, region, latitude, longitude,
               2 * 6371 * asin(sqrt(pow(sin(radians(CAST(latitude AS DOUBLE) - ?) / 2), 2)
                 + cos(radians(?)) * cos(radians(CAST(latitude AS DOUBLE)))
                 * pow(sin(radians(CAST(longitude AS DOUBLE) - ?) / 2), 2))) AS distance_km
        FROM marts.dim_station) WHERE distance_km <= ?
        ORDER BY distance_km""", [lat, lat, lon, radius_km])

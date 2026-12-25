"""Multi-pass causal simulator for synthetic freight data.

Pass 1 builds the network, demand and planned movements.
Pass 2 derives congestion from the planned load, joins weather, then draws
transit times (Weibull) and delays (logistic probability, log-normal size),
propagating actual times leg by leg along each shipment.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta

import networkx as nx
import numpy as np
import pandas as pd

from . import reference as ref

# True parameters of the delay process. The ML layer never sees these; the
# evaluation compares learned behaviour against them.
DELAY_BETA = {
    "intercept": -2.7,
    "weather": 2.6,
    "congestion": 2.0,
    "distance": 0.9,
}
WEIBULL_SHAPE = 2.2


@dataclass
class GenConfig:
    shipments: int = 60_000
    days: int = 730
    end_date: date = date(2026, 12, 24)
    rakes: int = 1_800
    pending_indents: int = 120
    seed: int = 7


def haversine_km(lat1, lon1, lat2, lon2):
    r = 6371.0
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dphi = p2 - p1
    dl = np.radians(lon2) - np.radians(lon1)
    a = np.sin(dphi / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return 2 * r * np.arcsin(np.sqrt(a))


def sigmoid(x):
    return 1.0 / (1.0 + np.exp(-x))


# ---------------------------------------------------------------- network

def build_stations() -> pd.DataFrame:
    df = pd.DataFrame(ref.STATIONS, columns=[
        "station_code", "station_name", "latitude", "longitude", "region",
        "max_daily_capacity_tons", "role"])
    df.insert(0, "station_id", np.arange(1, len(df) + 1))
    return df


def build_segments(stations: pd.DataFrame, rng: np.random.Generator) -> pd.DataFrame:
    by_code = stations.set_index("station_code")
    rows, seen = [], set()
    for corridor, chain in ref.CORRIDORS.items():
        speed = ref.CORRIDOR_SPEED_KMPH.get(corridor, ref.DEFAULT_SPEED_KMPH)
        for a, b in zip(chain, chain[1:]):
            for o, d in ((a, b), (b, a)):
                if (o, d) in seen:
                    continue
                seen.add((o, d))
                so, sd = by_code.loc[o], by_code.loc[d]
                km = float(haversine_km(so.latitude, so.longitude, sd.latitude, sd.longitude)) * 1.18
                cap = min(so.max_daily_capacity_tons, sd.max_daily_capacity_tons) * rng.uniform(0.7, 1.0)
                rows.append({
                    "origin_station_id": int(so.station_id),
                    "destination_station_id": int(sd.station_id),
                    "corridor": corridor,
                    "distance_km": round(km, 2),
                    "avg_speed_kmph": speed,
                    "base_transit_hours": round(km / speed, 2),
                    "segment_capacity_tons_per_day": round(cap, 2),
                })
    seg = pd.DataFrame(rows)
    seg.insert(0, "segment_id", np.arange(1, len(seg) + 1))
    return seg


def build_graph(segments: pd.DataFrame) -> nx.DiGraph:
    g = nx.DiGraph()
    for r in segments.itertuples(index=False):
        g.add_edge(r.origin_station_id, r.destination_station_id,
                   segment_id=r.segment_id, hours=r.base_transit_hours, km=r.distance_km)
    return g


# ---------------------------------------------------------------- demand

def seasonality(commodity: str, doy: np.ndarray) -> np.ndarray:
    t = 2 * np.pi * doy / 365.25
    base = 1 + 0.08 * np.cos(t - 2 * np.pi * 75 / 365)  # fiscal year-end push (March)
    if commodity == "Coal":
        base *= 1 + 0.18 * np.cos(t - 2 * np.pi * 15 / 365)   # winter peak
    elif commodity == "Foodgrains":
        base *= 1 + 0.25 * np.cos(2 * t - 2 * np.pi * 120 / 365)  # rabi + kharif
    elif commodity == "Fertilizer":
        base *= 1 + 0.22 * np.cos(2 * t - 2 * np.pi * 190 / 365)
    elif commodity == "Cement":
        base *= 1 - 0.2 * np.exp(-((doy - 215) / 40.0) ** 2)  # monsoon dip
    elif commodity == "Containers":
        base *= 1 + 0.1 * np.cos(t - 2 * np.pi * 300 / 365)   # festive season
    return base


def od_pairs(stations: pd.DataFrame, g: nx.DiGraph, rng: np.random.Generator):
    """Candidate origin-destination pairs per commodity with weights and paths."""
    paths = dict(nx.all_pairs_dijkstra_path(g, weight="hours"))
    out = {}
    for name, (_wt, _tons, _val, src_tags, sink_tags, _share) in ref.COMMODITIES.items():
        src = stations[stations.role.isin(src_tags)]
        dst = stations[stations.role.isin(sink_tags)]
        pairs, weights = [], []
        for s in src.itertuples():
            for d in dst.itertuples():
                if s.station_id == d.station_id or d.station_id not in paths[s.station_id]:
                    continue
                path = paths[s.station_id][d.station_id]
                if len(path) < 2:
                    continue
                pairs.append((s.station_id, d.station_id, path))
                weights.append(s.max_daily_capacity_tons * d.max_daily_capacity_tons
                               * rng.gamma(0.8) / (len(path) ** 0.5))
        w = np.array(weights)
        out[name] = (pairs, w / w.sum())
    return out


# ---------------------------------------------------------------- weather

def build_weather(regions, start: date, days: int, rng: np.random.Generator) -> pd.DataFrame:
    dates = pd.date_range(start, periods=days, freq="D")
    doy = dates.day_of_year.values
    frames = []
    for region in regions:
        monsoon = ref.MONSOON[region] * np.exp(-((doy - 205) / 38.0) ** 2)
        winter_fog = (0.35 if region in ("North", "East") else 0.08) * np.exp(-((np.minimum(doy, 365 - doy + 1) - 10) / 22.0) ** 2)
        noise = np.zeros(days)
        e = rng.normal(0, 0.12, days)
        for i in range(1, days):
            noise[i] = 0.7 * noise[i - 1] + e[i]
        sev = np.clip(0.08 + 0.75 * monsoon + winter_fog + noise, 0, 1)
        rain = np.clip(sev * 60 * monsoon / max(ref.MONSOON[region], 0.1) + rng.gamma(0.5, 2, days), 0, None)
        frames.append(pd.DataFrame({"weather_date": dates.date, "region": region,
                                    "severity": sev.round(3), "rainfall_mm": rain.round(1)}))
    return pd.concat(frames, ignore_index=True)


# ---------------------------------------------------------------- main

def generate(cfg: GenConfig | None = None) -> dict[str, pd.DataFrame]:
    cfg = cfg or GenConfig()
    rng = np.random.default_rng(cfg.seed)
    start = cfg.end_date - timedelta(days=cfg.days - 1)

    stations = build_stations()
    segments = build_segments(stations, rng)
    g = build_graph(segments)
    pairs = od_pairs(stations, g, rng)
    weather = build_weather(sorted(stations.region.unique()), start, cfg.days, rng)

    customers = pd.DataFrame({
        "customer_id": np.arange(1, 241),
        "customer_name": [f"Shipper {i:03d}" for i in range(1, 241)],
        "customer_segment": rng.choice(["PSU", "Private", "3PL", "Port Operator"], 240, p=[.3, .4, .2, .1]),
        "home_region": rng.choice(sorted(stations.region.unique()), 240),
    })

    # ---- pass 1: shipments
    dates = pd.date_range(start, periods=cfg.days, freq="D")
    doy = dates.day_of_year.values
    trend = 1 + 0.09 * np.arange(cfg.days) / cfg.days
    weekday = np.where(dates.day_of_week.values == 6, 0.78, np.where(dates.day_of_week.values == 5, 0.92, 1.03))
    ship_parts = []
    for name, (wt, mean_tons, value, _s, _d, share) in ref.COMMODITIES.items():
        lam = seasonality(name, doy) * trend * weekday
        lam = lam / lam.sum() * cfg.shipments * share
        counts = rng.poisson(lam)
        n = int(counts.sum())
        pair_list, w = pairs[name]
        idx = rng.choice(len(pair_list), n, p=w)
        day_idx = np.repeat(np.arange(cfg.days), counts)
        tons = np.clip(rng.normal(mean_tons, mean_tons * 0.12, n), mean_tons * 0.4, None)
        per_rake, payload = ref.WAGON_TYPES[wt]
        ship_parts.append(pd.DataFrame({
            "commodity": name, "wagon_type": wt, "pair_idx": idx, "day_idx": day_idx,
            "tons": tons.round(1),
            "wagons": np.minimum(np.ceil(tons / payload), per_rake).astype(int),
            "value_inr_per_ton": value,
            "origin_station_id": [pair_list[i][0] for i in idx],
            "destination_station_id": [pair_list[i][1] for i in idx],
            "path": [pair_list[i][2] for i in idx],
        }))
    ship = pd.concat(ship_parts, ignore_index=True)
    ship = ship.sample(frac=1, random_state=cfg.seed).sort_values("day_idx", kind="stable").reset_index(drop=True)
    ship.insert(0, "shipment_id", np.arange(1, len(ship) + 1))
    ship["customer_id"] = rng.integers(1, 241, len(ship))
    ship["booked_ts"] = (pd.Timestamp(start) + pd.to_timedelta(ship.day_idx, "D")
                         + pd.to_timedelta(rng.uniform(0, 24, len(ship)), "h"))

    # ---- explode to legs
    legs = ship[["shipment_id", "path", "booked_ts", "tons", "wagons", "commodity", "wagon_type"]].copy()
    legs["pairs"] = legs.path.apply(lambda p: list(zip(p[:-1], p[1:])))
    legs = legs.explode("pairs", ignore_index=True)
    legs["leg_seq"] = legs.groupby("shipment_id").cumcount() + 1
    legs["from_id"] = legs.pairs.str[0].astype(int)
    legs["to_id"] = legs.pairs.str[1].astype(int)
    seg_key = segments.set_index(["origin_station_id", "destination_station_id"])
    m = seg_key.loc[list(zip(legs.from_id, legs.to_id))].reset_index(drop=True)
    legs = pd.concat([legs.drop(columns=["path", "pairs"]), m[["segment_id", "distance_km", "base_transit_hours",
                                                            "segment_capacity_tons_per_day"]]], axis=1)

    # planned schedule (3h dwell at each intermediate station, 6h loading at origin)
    legs["planned_offset_h"] = legs.groupby("shipment_id")["base_transit_hours"].cumsum() \
        - legs.base_transit_hours + legs.groupby("shipment_id").cumcount() * 3.0 + 6.0
    legs["planned_departure_ts"] = legs.booked_ts + pd.to_timedelta(legs.planned_offset_h, "h")
    legs["planned_arrival_ts"] = legs.planned_departure_ts + pd.to_timedelta(legs.base_transit_hours, "h")

    # ---- pass 2: congestion from planned load
    legs["dep_date"] = legs.planned_departure_ts.dt.date
    st_cap = stations.set_index("station_id").max_daily_capacity_tons
    st_load = legs.groupby(["from_id", "dep_date"]).tons.transform("sum")
    seg_load = legs.groupby(["segment_id", "dep_date"]).tons.transform("sum")
    # utilisation relative to capacity, normalised so the median leg sits at ~0.55
    # (keeps congestion realistic at any generation scale)
    st_ratio = st_load / legs.from_id.map(st_cap)
    seg_ratio = seg_load / legs.segment_capacity_tons_per_day
    station_util = 0.55 * st_ratio / st_ratio.median()
    seg_util = 0.55 * seg_ratio / seg_ratio.median()
    legs["congestion_index"] = np.clip(0.5 * station_util + 0.5 * seg_util + rng.normal(0, 0.05, len(legs)), 0, 2.5).round(3)

    # weather at departure station's region
    region_of = stations.set_index("station_id").region
    legs["region"] = legs.from_id.map(region_of)
    wkey = weather.set_index(["weather_date", "region"]).severity
    legs["weather_severity"] = wkey.reindex(list(zip(legs.dep_date, legs.region))).values

    # delay process
    dist_norm = legs.distance_km / 500.0
    priority = legs.commodity.map({"Containers": -0.45, "Automobiles": -0.35, "Petroleum": -0.2}).fillna(0.0)
    logit = (DELAY_BETA["intercept"] + DELAY_BETA["weather"] * legs.weather_severity
             + DELAY_BETA["congestion"] * (legs.congestion_index - 0.6)
             + DELAY_BETA["distance"] * dist_norm + priority + rng.normal(0, 0.35, len(legs)))
    p_delay = sigmoid(logit)
    delayed = rng.uniform(size=len(legs)) < p_delay
    mag = np.exp(np.log(75) + 0.9 * legs.weather_severity + 0.6 * legs.congestion_index
                 + 0.25 * dist_norm + rng.normal(0, 0.55, len(legs)))
    legs["delay_minutes"] = np.where(delayed, np.clip(mag, 15, 2880), 0.0).round(1)
    legs["is_delayed"] = delayed

    weib = rng.weibull(WEIBULL_SHAPE, len(legs))
    legs["actual_transit_hours"] = (legs.base_transit_hours * (0.82 + 0.26 * weib)
                                    + legs.delay_minutes / 60.0).round(3)
    dwell = np.where(legs.leg_seq == 1, 6.0, rng.lognormal(np.log(3.0), 0.35, len(legs)))
    cum = legs.groupby("shipment_id")["actual_transit_hours"].cumsum() - legs.actual_transit_hours
    cum_dwell = pd.Series(dwell).groupby(legs.shipment_id).cumsum()
    legs["actual_departure_ts"] = legs.booked_ts + pd.to_timedelta(cum + cum_dwell, "h")
    legs["actual_arrival_ts"] = legs.actual_departure_ts + pd.to_timedelta(legs.actual_transit_hours, "h")
    legs["freight_cost_inr"] = (legs.tons * legs.distance_km * 1.15
                                + legs.delay_minutes / 60 * 4200).round(0)

    legs = legs.rename(columns={"from_id": "origin_station_id", "to_id": "destination_station_id"})
    legs.insert(0, "leg_id", np.arange(1, len(legs) + 1))
    leg_cols = ["leg_id", "shipment_id", "leg_seq", "segment_id", "origin_station_id", "destination_station_id",
                "commodity", "wagon_type", "tons", "wagons", "distance_km", "base_transit_hours",
                "planned_departure_ts", "planned_arrival_ts", "actual_departure_ts", "actual_arrival_ts",
                "actual_transit_hours", "weather_severity", "congestion_index", "delay_minutes", "is_delayed",
                "freight_cost_inr"]
    legs = legs[leg_cols]

    shipments = ship.drop(columns=["path", "pair_idx", "day_idx"])
    shipments["n_legs"] = shipments.shipment_id.map(legs.groupby("shipment_id").size())

    rakes = build_rakes(cfg, stations, rng)
    pending = build_pending(cfg, stations, pairs, rng)
    return {"station": stations, "route_segment": segments, "customer": customers,
            "weather_daily": weather, "shipment": shipments, "shipment_leg": legs,
            "rake": rakes, "pending_indent": pending}


def build_rakes(cfg: GenConfig, stations: pd.DataFrame, rng: np.random.Generator) -> pd.DataFrame:
    share = {}
    for _n, (wt, *_rest, s) in ref.COMMODITIES.items():
        share[wt] = share.get(wt, 0) + s
    types = list(share)
    p = np.array([share[t] for t in types]); p /= p.sum()
    wt = rng.choice(types, cfg.rakes, p=p)
    per_rake = np.array([ref.WAGON_TYPES[t][0] for t in wt])
    payload = np.array([ref.WAGON_TYPES[t][1] for t in wt])
    wagons = np.maximum(per_rake - rng.integers(0, 6, cfg.rakes), 10)
    age = rng.uniform(0.5, 34, cfg.rakes)
    km = rng.uniform(0, 65000, cfg.rakes)
    days_maint = rng.integers(1, 420, cfg.rakes)
    condition = np.clip(100 - age * 1.3 - km / 2500 + rng.normal(0, 15, cfg.rakes), 5, 100)
    fail_logit = -5.6 + 0.05 * age + 0.00003 * km + 0.008 * days_maint - 0.025 * (condition - 60)
    failed = rng.uniform(size=cfg.rakes) < sigmoid(fail_logit)
    st = stations.station_id.values
    status = rng.choice(["available", "in_transit", "maintenance"], cfg.rakes, p=[.22, .7, .08])
    return pd.DataFrame({
        "rake_id": np.arange(1, cfg.rakes + 1),
        "rake_code": [f"RK{i:05d}" for i in range(1, cfg.rakes + 1)],
        "wagon_type": wt, "wagons": wagons, "capacity_tons": wagons * payload,
        "home_station_id": rng.choice(st, cfg.rakes),
        "current_station_id": rng.choice(st, cfg.rakes),
        "status": status, "age_years": age.round(1), "km_since_maintenance": km.round(0),
        "days_since_maintenance": days_maint, "condition_score": condition.round(1),
        "failures_last_year": rng.poisson(sigmoid(fail_logit) * 3),
        "failed_within_30d": failed,
    })


def build_pending(cfg: GenConfig, stations: pd.DataFrame, pairs, rng: np.random.Generator) -> pd.DataFrame:
    names = list(ref.COMMODITIES)
    p = np.array([ref.COMMODITIES[n][5] for n in names]); p /= p.sum()
    rows = []
    for i in range(cfg.pending_indents):
        c = rng.choice(names, p=p)
        wt, mean_tons, *_ = ref.COMMODITIES[c]
        pair_list, w = pairs[c]
        o, d, _path = pair_list[rng.choice(len(pair_list), p=w)]
        rows.append({"indent_id": i + 1, "commodity": c, "wagon_type": wt,
                     "origin_station_id": o, "destination_station_id": d,
                     "tons": round(float(np.clip(rng.normal(mean_tons, mean_tons * .15), mean_tons * .4, None)), 1),
                     "priority": int(rng.choice([1, 2, 3], p=[.2, .5, .3])),
                     "required_by_ts": pd.Timestamp(cfg.end_date) + pd.Timedelta(hours=float(rng.uniform(12, 96)))})
    return pd.DataFrame(rows)

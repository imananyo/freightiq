"""Load raw tables into DuckDB and run the layered SQL models (dbt-style).

Each SQL file under models/<layer>/<name>.sql becomes table <layer>.<name>.
Layers run in order staging -> intermediate -> marts, files alphabetically.
After building, schema tests run (unique, not_null, relationships, ranges).
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

import duckdb
import pandas as pd

from ..config import DB_PATH, MODELS_SQL, ensure_dirs

LAYERS = ["staging", "intermediate", "marts"]

# (table, test, column, extra)
SCHEMA_TESTS = [
    ("marts.dim_station", "unique", "station_id", None),
    ("marts.dim_station", "unique", "station_code", None),
    ("marts.dim_station", "not_null", "latitude", None),
    ("marts.dim_route_segment", "unique", "segment_id", None),
    ("marts.dim_route_segment", "relationship", "origin_station_id", ("marts.dim_station", "station_id")),
    ("marts.dim_route_segment", "relationship", "destination_station_id", ("marts.dim_station", "station_id")),
    ("marts.fct_shipment_leg", "unique", "leg_id", None),
    ("marts.fct_shipment_leg", "not_null", "segment_id", None),
    ("marts.fct_shipment_leg", "relationship", "segment_id", ("marts.dim_route_segment", "segment_id")),
    ("marts.fct_shipment_leg", "range", "weather_severity", (0, 1)),
    ("marts.fct_shipment_leg", "range", "delay_minutes", (0, 2880)),
    ("marts.fct_shipment_leg", "range", "congestion_index", (0, 2.5)),
    ("marts.fct_shipment", "unique", "shipment_id", None),
    ("marts.fct_shipment", "relationship", "customer_id", ("marts.dim_customer", "customer_id")),
    ("marts.dim_rake", "unique", "rake_id", None),
    ("marts.fct_pending_indent", "unique", "indent_id", None),
]


@dataclass
class BuildReport:
    models: list[tuple[str, int, float]] = field(default_factory=list)
    tests: list[tuple[str, bool, str]] = field(default_factory=list)

    @property
    def tests_passed(self) -> bool:
        return all(ok for _, ok, _ in self.tests)


def load_raw(con: duckdb.DuckDBPyConnection, tables: dict[str, pd.DataFrame]) -> None:
    con.execute("CREATE SCHEMA IF NOT EXISTS raw")
    for name, df in tables.items():
        con.register("_tmp", df)
        con.execute(f"CREATE OR REPLACE TABLE raw.{name} AS SELECT * FROM _tmp")
        con.unregister("_tmp")


def run_models(con: duckdb.DuckDBPyConnection, report: BuildReport) -> None:
    for layer in LAYERS:
        con.execute(f"CREATE SCHEMA IF NOT EXISTS {layer}")
        for path in sorted((MODELS_SQL / layer).glob("*.sql")):
            t0 = time.perf_counter()
            sql = path.read_text(encoding="utf-8")
            con.execute(f"CREATE OR REPLACE TABLE {layer}.{path.stem} AS {sql}")
            n = con.execute(f"SELECT count(*) FROM {layer}.{path.stem}").fetchone()[0]
            report.models.append((f"{layer}.{path.stem}", n, time.perf_counter() - t0))


def run_tests(con: duckdb.DuckDBPyConnection, report: BuildReport) -> None:
    for table, test, col, extra in SCHEMA_TESTS:
        name = f"{test}({table}.{col})"
        if test == "unique":
            bad = con.execute(f"SELECT count(*) - count(DISTINCT {col}) FROM {table}").fetchone()[0]
        elif test == "not_null":
            bad = con.execute(f"SELECT count(*) FROM {table} WHERE {col} IS NULL").fetchone()[0]
        elif test == "relationship":
            ref_table, ref_col = extra
            bad = con.execute(f"SELECT count(*) FROM {table} t LEFT JOIN {ref_table} r ON t.{col} = r.{ref_col} "
                              f"WHERE r.{ref_col} IS NULL").fetchone()[0]
        elif test == "range":
            lo, hi = extra
            bad = con.execute(f"SELECT count(*) FROM {table} WHERE {col} < {lo} OR {col} > {hi}").fetchone()[0]
        else:
            raise ValueError(test)
        report.tests.append((name, bad == 0, f"{bad} failing rows"))


def build(tables: dict[str, pd.DataFrame], db_path=DB_PATH) -> BuildReport:
    ensure_dirs()
    report = BuildReport()
    tmp = db_path.with_suffix(".building.duckdb")
    tmp.unlink(missing_ok=True)
    con = duckdb.connect(str(tmp))
    try:
        load_raw(con, tables)
        run_models(con, report)
        run_tests(con, report)
    finally:
        con.close()
    # swap in atomically so readers never see a half-built warehouse
    from ..db import swap_in
    swap_in(tmp, db_path)
    return report

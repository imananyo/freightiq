"""Clear in-process caches after the warehouse or models are rebuilt."""
from __future__ import annotations


def clear_all() -> None:
    from .agent import intent
    from .ml import delay, maintenance
    from .network import graph

    for fn in (graph.stations, graph.segments, delay.load_models, delay._context_tables, maintenance.rake_risk,
               intent.load):
        fn.cache_clear()

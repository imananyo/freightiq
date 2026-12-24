"""Background job queue for heavy work (stands in for Celery + Redis on a single machine).

Jobs run in a small thread pool. Every job is also written to a SQLite file
(data/jobs.sqlite), so results survive a server restart; jobs that were still running
when the server stopped are marked "interrupted".
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

from ..config import DATA_DIR

_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="freightiq-job")
_jobs: dict[str, dict[str, Any]] = {}
_lock = threading.Lock()
_db_lock = threading.Lock()
KEEP = 200


def _db() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DATA_DIR / "jobs.sqlite", timeout=10)
    con.execute("""CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, kind TEXT, status TEXT, submitted REAL,
                   started REAL, finished REAL, result TEXT, error TEXT, log TEXT)""")
    return con


def _persist(job: dict) -> None:
    try:
        with _db_lock, _db() as con:
            con.execute("INSERT OR REPLACE INTO jobs VALUES (?,?,?,?,?,?,?,?,?)",
                        (job["id"], job["kind"], job["status"], job["submitted"], job["started"], job["finished"],
                         json.dumps(job["result"], default=str), job["error"], json.dumps(job["log"])))
            con.execute("DELETE FROM jobs WHERE id NOT IN (SELECT id FROM jobs ORDER BY submitted DESC LIMIT ?)", (KEEP,))
    except sqlite3.Error:
        pass  # persistence is best-effort; the in-memory job still works


def _row(r) -> dict:
    return {"id": r[0], "kind": r[1], "status": r[2], "submitted": r[3], "started": r[4], "finished": r[5],
            "result": json.loads(r[6]) if r[6] else None, "error": r[7], "log": json.loads(r[8]) if r[8] else []}


def recover() -> int:
    """Mark jobs that were queued or running when the server stopped as interrupted."""
    try:
        with _db_lock, _db() as con:
            n = con.execute("""UPDATE jobs SET status='interrupted', finished=?,
                               error='The server stopped before this job finished. Run it again.'
                               WHERE status IN ('queued','running')""", (time.time(),)).rowcount
        return n
    except sqlite3.Error:
        return 0


def _update(job_id: str, persist: bool = True, **kw) -> None:
    with _lock:
        _jobs[job_id].update(**kw)
        snap = dict(_jobs[job_id], log=list(_jobs[job_id]["log"]))
    if persist:
        _persist(snap)


def submit(kind: str, fn: Callable, *args, with_log: bool = False, **kwargs) -> str:
    """Run fn in the background. With with_log, fn receives log=callable for progress lines."""
    job_id = uuid.uuid4().hex[:12]
    job = {"id": job_id, "kind": kind, "status": "queued", "submitted": time.time(),
           "started": None, "finished": None, "result": None, "error": None, "log": []}
    with _lock:
        _jobs[job_id] = job
    _persist(job)

    def log(msg: str) -> None:
        with _lock:
            _jobs[job_id]["log"].append(str(msg))

    def run():
        _update(job_id, status="running", started=time.time())
        try:
            res = fn(*args, log=log, **kwargs) if with_log else fn(*args, **kwargs)
            _update(job_id, status="done", result=res, finished=time.time())
        except Exception as e:  # noqa: BLE001
            _update(job_id, status="failed", error=f"{e}\n{traceback.format_exc(limit=4)}", finished=time.time())

    _pool.submit(run)
    return job_id


def get(job_id: str) -> dict | None:
    with _lock:
        j = _jobs.get(job_id)
        if j:
            return {**j, "log": list(j["log"])}
    try:
        with _db_lock, _db() as con:
            r = con.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return _row(r) if r else None
    except sqlite3.Error:
        return None


def running(kind: str) -> bool:
    with _lock:
        return any(j["kind"] == kind and j["status"] in ("queued", "running") for j in _jobs.values())


def list_jobs(limit: int = 50) -> list[dict]:
    """Most recent jobs first (without results), from this run and earlier ones."""
    try:
        with _db_lock, _db() as con:
            rows = [_row(r) for r in con.execute("SELECT * FROM jobs ORDER BY submitted DESC LIMIT ?", (limit,))]
    except sqlite3.Error:
        rows = []
    with _lock:
        live = {k: dict(v) for k, v in _jobs.items()}
    by_id = {r["id"]: r for r in rows} | live
    out = sorted(by_id.values(), key=lambda j: -j["submitted"])[:limit]
    return [{k: v for k, v in j.items() if k not in ("result", "log")} for j in out]

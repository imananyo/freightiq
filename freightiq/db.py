"""Read-only access to the warehouse."""
from __future__ import annotations

import contextlib
import os
import re
import threading
import time

import duckdb
import pandas as pd

from .config import DB_PATH


class _RWLock:
    """Many readers or one writer. Queries are readers; swapping in a rebuilt warehouse is the writer,
    so the file is never replaced while a query in this process has it open (Windows forbids that)."""

    def __init__(self):
        self._cond = threading.Condition()
        self._readers = 0
        self._writer = False

    @contextlib.contextmanager
    def read(self):
        with self._cond:
            while self._writer:
                self._cond.wait()
            self._readers += 1
        try:
            yield
        finally:
            with self._cond:
                self._readers -= 1
                self._cond.notify_all()

    @contextlib.contextmanager
    def write(self):
        with self._cond:
            while self._writer:
                self._cond.wait()
            self._writer = True
            while self._readers:
                self._cond.wait()
        try:
            yield
        finally:
            with self._cond:
                self._writer = False
                self._cond.notify_all()


LOCK = _RWLock()


def connect(read_only: bool = True) -> duckdb.DuckDBPyConnection:
    if not DB_PATH.exists():
        raise FileNotFoundError("Warehouse not built yet. Run: python -m freightiq.pipeline")
    return duckdb.connect(str(DB_PATH), read_only=read_only)


def query(sql: str, params: list | None = None) -> pd.DataFrame:
    with LOCK.read():
        con = connect()
        try:
            return con.execute(sql, params or []).df()
        finally:
            con.close()


def swap_in(new_path, db_path=DB_PATH, attempts: int = 40, wait_s: float = 0.25) -> None:
    """Replace the warehouse file with a freshly built one. Waits for in-process readers, and retries
    while another process (e.g. the Streamlit app mid-query) briefly holds the file open."""
    with LOCK.write():
        for i in range(attempts):
            try:
                os.replace(new_path, db_path)
                return
            except PermissionError:
                if i == attempts - 1:
                    raise PermissionError(f"Could not replace {db_path}: another program has it open. "
                                          "Close it (or stop the other app) and rebuild again.")
                time.sleep(wait_s)


def warehouse_ready() -> bool:
    return DB_PATH.exists()


_FORBIDDEN = re.compile(r"\b(insert|update|delete|drop|create|alter|attach|copy|export|install|load|pragma|call|set)\b", re.I)


def safe_select(sql: str, limit: int = 200) -> pd.DataFrame:
    """Run an analyst SELECT from the copilot. Read-only connection + keyword guard."""
    s = sql.strip().rstrip(";")
    if ";" in s or not re.match(r"^\s*(select|with)\b", s, re.I) or _FORBIDDEN.search(s):
        raise ValueError("Only a single read-only SELECT statement is allowed.")
    if re.search(r"read_(csv|parquet|json)|glob\(|'\w:[/\\]|'/", s, re.I):
        raise ValueError("File access is not allowed from queries.")
    return query(f"SELECT * FROM ({s}) LIMIT {int(limit)}")

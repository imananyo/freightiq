"""Optional password login.

Set FREIGHTIQ_PASSWORD to require a login for the API and every action in the web app.
Sessions are HMAC-signed cookies (12 hours). The signing key comes from FREIGHTIQ_SECRET,
or is generated once and kept in data/.session_key. Without FREIGHTIQ_PASSWORD the app is open,
which is only safe on 127.0.0.1 (the default bind address).
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import time

from ..config import DATA_DIR

COOKIE = "fiq_session"
TTL_S = 12 * 3600
OPEN_PATHS = {"/api/health", "/api/session", "/api/login", "/api/logout"}


def password() -> str | None:
    return os.environ.get("FREIGHTIQ_PASSWORD") or None


def required() -> bool:
    return password() is not None


def _key() -> bytes:
    if env := os.environ.get("FREIGHTIQ_SECRET"):
        return env.encode()
    p = DATA_DIR / ".session_key"
    if not p.exists():
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        p.write_text(secrets.token_hex(32))
    return p.read_text().strip().encode()


def make_token(now: float | None = None) -> str:
    exp = int((now or time.time()) + TTL_S)
    sig = hmac.new(_key(), f"v1|{exp}".encode(), hashlib.sha256).hexdigest()
    return f"{exp}.{sig}"


def valid(token: str | None, now: float | None = None) -> bool:
    if not token or "." not in token:
        return False
    exp, sig = token.split(".", 1)
    if not exp.isdigit() or int(exp) < (now or time.time()):
        return False
    good = hmac.new(_key(), f"v1|{exp}".encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(sig, good)


def check_password(given: str) -> bool:
    pw = password()
    return pw is not None and hmac.compare_digest(given.encode(), pw.encode())

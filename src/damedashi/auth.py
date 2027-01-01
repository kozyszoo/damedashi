"""Sign-in without secrets in URLs.

The CLI prints a link with a one-time code (`?code=`) that expires after 10 minutes. The server swaps it for a random
session id kept in an HttpOnly, SameSite=Strict cookie, and stores only hashes of both on disk:
  <home>/auth/codes/<sha256>.json      {"v": 1, "expires": ..., "path": "/r/<id>/"}
  <home>/auth/sessions/<sha256>.json   {"v": 1, "expires": ...}
`damedashi logout --all` deletes every session.
"""
import hashlib
import os
import secrets
import time
from pathlib import Path

from . import config, store

CODE_TTL = 600
SESSION_TTL = 30 * 24 * 3600


def _dir(kind) -> Path:
    d = config.current().home / "auth" / kind
    store.private_dir(d)
    os.chmod(d.parent, 0o700)
    os.chmod(d, 0o700)
    return d


def _h(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _write_private(path: Path, obj):
    store.write_json(path, obj)
    os.chmod(path, 0o600)


def new_code(path="/") -> str:
    code = secrets.token_urlsafe(24)
    _write_private(_dir("codes") / f"{_h(code)}.json", {"expires": time.time() + CODE_TTL, "path": path})
    return code


def link(path="/") -> str:
    """A sign-in link for the person running the CLI."""
    return f"{config.current().base_url}{path}?code={new_code(path)}"


def redeem_and_sign_in(code: str):
    """Use a code once and start a session, under the same lock as logout_all. Returns (path, session id) or None."""
    with store.locked(_dir("sessions")):
        path = redeem(code)
        return (path, new_session()) if path is not None else None


def redeem(code: str):
    """Use a code once. Returns the path it was issued for, or None."""
    if not code or len(code) > 100:
        return None
    f = _dir("codes") / f"{_h(code)}.json"
    claimed = f.with_suffix(f".used-{secrets.token_hex(4)}")
    try:
        store.steady(lambda: f.rename(claimed))      # only one request can win the rename
    except FileNotFoundError:
        return None
    try:
        rec = store.read_json(claimed) or {}
    finally:
        store.steady(lambda: claimed.unlink(missing_ok=True))
    return rec.get("path", "/") if rec.get("expires", 0) > time.time() else None


def new_session() -> str:
    sid = secrets.token_urlsafe(32)
    _write_private(_dir("sessions") / f"{_h(sid)}.json", {"expires": time.time() + SESSION_TTL})
    return sid


def valid(sid: str) -> bool:
    if not sid or len(sid) > 100:
        return False
    rec = store.read_json(_dir("sessions") / f"{_h(sid)}.json")
    return bool(rec) and rec.get("expires", 0) > time.time()


def logout_all() -> int:
    """Delete every session and every unused sign-in code."""
    with store.locked(_dir("sessions")):
        for f in _dir("codes").glob("*"):
            store.steady(lambda: f.unlink(missing_ok=True))
        n = 0
        for f in _dir("sessions").glob("*.json"):
            store.steady(lambda: f.unlink(missing_ok=True))
            n += 1
    return n


def sweep():
    now = time.time()
    for kind in ("codes", "sessions"):
        for f in _dir(kind).glob("*.json"):
            rec = store.read_json(f) or {}
            if rec.get("expires", 0) <= now:
                store.steady(lambda: f.unlink(missing_ok=True))


def cookie_name(secure: bool) -> str:
    """The port is part of the name: cookies are not separated by port, so two servers on 127.0.0.1 must not share one."""
    port = config.current().port
    return f"__Host-dd_s_{port}" if secure else f"dd_s_{port}"


def cookie_header(sid: str, secure: bool) -> str:
    parts = [f"{cookie_name(secure)}={sid}", "Path=/", "HttpOnly", "SameSite=Strict", f"Max-Age={SESSION_TTL}"]
    if secure:
        parts.append("Secure")
    return "; ".join(parts)

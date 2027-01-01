"""On-disk state: requests, rounds and JSON helpers. The lowest layer; imports nothing else from the package but config.

Layout under the data home (compatible with the files the original visual-review tool wrote):
  requests/<id>.json     one review request: id, rdir, title, kind, round, pages, project, created[, cancelled]
  <round dir>/           meta.json, elements.json, pages/pNNN.png, draft.json, submitted.json, out/, resolution.json
"""
import contextlib
import errno
import json
import os
import re
import threading
import time
from pathlib import Path

from . import SCHEMA, config

WINDOWS = os.name == "nt"
if WINDOWS:
    import msvcrt
else:
    import fcntl

STATUSES = ("waiting", "submitted", "resolved", "cancelled", "missing")
RID = re.compile(r"[a-z0-9]{1,32}")


def home() -> Path:
    return config.current().home


def keep_private():
    """Captures and notes are for the person who runs damedashi: create every file and folder readable by that user only.
    Folders that already exist keep their permissions. Called once per process, by the CLI (which also starts the server)."""
    os.umask(0o077)


def private_dir(path) -> Path:
    """Create a folder and its missing parents for this user only. Windows has no umask: there, mkdir with exactly this mode
    gives each new folder an access list with the user, SYSTEM and Administrators, and what is made inside inherits it."""
    path = Path(path)
    for d in [*reversed(path.parents), path]:
        if not d.exists():
            d.mkdir(mode=0o700, exist_ok=True)
    return path


def steady(action, seconds=3.0):
    """Run a file operation. Windows refuses to replace, move or delete a file that another thread, process or virus scanner
    has open at that moment, so try again for a short while there."""
    end = time.monotonic() + (seconds if WINDOWS else 0)
    while True:
        try:
            return action()
        except PermissionError:
            if time.monotonic() >= end:
                raise
            time.sleep(0.02)


def _lock(f):
    if not WINDOWS:
        return fcntl.flock(f, fcntl.LOCK_EX)
    while True:                            # msvcrt's own waiting mode gives up after ten tries
        try:
            f.seek(0)
            return msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as e:
            if e.errno not in (errno.EACCES, errno.EDEADLK):
                raise
            time.sleep(0.05)


def _unlock(f):
    if WINDOWS:                            # elsewhere closing the file releases the lock
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)


@contextlib.contextmanager
def locked(directory):
    """Exclusive lock on a folder, shared by the server and the CLI."""
    with open(Path(directory) / ".lock", "ab") as f:      # never truncated: Windows refuses that while another process holds it
        _lock(f)
        try:
            yield
        finally:
            _unlock(f)


def write_json(path, obj, version=True):
    """Write atomically. New files carry "v" (schema version) unless version=False."""
    if version and isinstance(obj, dict) and "v" not in obj:
        obj = {"v": SCHEMA, **obj}
    tmp = Path(f"{path}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    steady(lambda: tmp.replace(path))


def read_json(path, default=None):
    p = Path(path)
    try:
        return json.loads(steady(lambda: p.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return default


def schema_of(obj) -> int:
    """Files written before versioning have no "v": read them as version 1."""
    return int(obj.get("v", 1)) if isinstance(obj, dict) else 1


def status(item) -> str:
    rdir = Path(item["rdir"])
    if item.get("cancelled"):
        return "cancelled"
    if not rdir.exists():
        return "missing"
    if (rdir / "resolution.json").exists():
        return "resolved"
    if (rdir / "submitted.json").exists():
        return "submitted"
    return "waiting"


def request_path(rid) -> Path:
    if not RID.fullmatch(str(rid)):
        raise LookupError(f"bad request id: {rid}")
    return home() / "requests" / f"{rid}.json"


def item_of(rid):
    """(path, item) for a request id. Raises LookupError when it does not exist."""
    path = request_path(rid)
    item = read_json(path)
    if not item:
        raise LookupError(f"no such request: {rid}")
    return path, item


def requests():
    items = [read_json(f) for f in sorted((home() / "requests").glob("*.json"))]
    return sorted((dict(i, status=status(i)) for i in items if i), key=lambda i: i["created"], reverse=True)


def rounds_of(base) -> list[int]:
    return sorted(int(p.name[1:]) for p in Path(base).glob("r*") if p.is_dir() and re.fullmatch(r"r\d+", p.name))


def previous(rdir):
    """The latest earlier round of the same target that was submitted, with how each note was resolved."""
    rdir = Path(rdir)
    for n in range(int(rdir.name[1:]) - 1, 0, -1):
        p = rdir.parent / f"r{n:02d}"
        res = read_json(p / "out/review.json")
        if res and (p / "submitted.json").exists() and res.get("origin") in (None, "self"):
            break
    else:
        return None
    fix = read_json(p / "resolution.json", {"items": []})
    done = {i["id"]: i for i in fix.get("items", [])}
    return {"dir": p, "pages": res["pages"], "annotations": [dict(a, resolution=done.get(a["id"])) for a in res["annotations"]]}

"""damedashi: ask for a visual review, receive it, and learn from it.

  damedashi request <file|folder|URL ...> [--kind slide|doc|web|app] [--title T] [--out DIR]
                    [--mac APP [--window PART]] [--android] [--ios-sim]
                    [--viewport desktop|mobile|both] [--steps steps.json] [--profile NAME]
  damedashi shot --into DIR (same capture options)   collect screenshots now, request DIR later
  damedashi receive <id> [--wait]                    get the review (out/review.md)
  damedashi done <id>                                record that you handled it without learning rules
  damedashi status | cancel <id> | open [<id>]       list, cancel, print a sign-in link
  damedashi serve                                    run the server in the foreground
  damedashi logout --all                             sign out every browser
  damedashi windows | login <URL> --profile NAME | doctor
  damedashi learn template|record|list|retire|merge|build ...
"""
import argparse
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from . import auth, config, store


def die(msg):
    sys.exit(f"damedashi: {msg}")


DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))      # the system proxy is not for our own server


def ping():
    cfg = config.current()
    req = urllib.request.Request(f"http://127.0.0.1:{cfg.port}/ping", headers={"Host": f"127.0.0.1:{cfg.port}"})
    try:
        with DIRECT.open(req, timeout=2) as r:
            return r.read().decode(errors="replace")
    except Exception:
        return None


def elsewhere():
    """On Windows a running program's current folder cannot be renamed or deleted, so the server must not stay in the user's project.
    Relative settings are passed on as absolute ones, because they would mean something else from another folder."""
    if not store.WINDOWS:
        return {}
    cfg, env = config.current(), dict(os.environ)
    env["DAMEDASHI_HOME"], env["DAMEDASHI_RULES_DIR"] = str(cfg.home), str(cfg.rules)
    if env.get("PYTHONPATH"):
        env["PYTHONPATH"] = os.pathsep.join(os.path.abspath(p) for p in env["PYTHONPATH"].split(os.pathsep) if p)
    return {"cwd": cfg.home, "env": env}


def ensure_server():
    """Make sure our server (same data folder) answers on the port; start one in the background if nothing does."""
    from .server import home_id
    want = f"damedashi {home_id()}"
    got = ping()
    if got == want:
        return
    if got is not None:
        die(f"port {config.current().port} is used by another server ({got[:40]!r}). Set DAMEDASHI_PORT to a free port")
    log = store.home() / "server.log"
    store.private_dir(store.home())
    # the server outlives this command: on Windows, without a window and not stopped by Ctrl+C in this one
    apart = ({"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP} if store.WINDOWS
             else {"start_new_session": True})
    with open(log, "a", encoding="utf-8") as f:
        subprocess.Popen([sys.executable, "-m", "damedashi", "serve"], stdout=f, stderr=f, stdin=subprocess.DEVNULL, **apart, **elsewhere())
    for _ in range(30):
        time.sleep(0.3)
        if ping() == want:
            return
    die(f"the server did not start. See {log}")


# ---------- request ----------

def take(pages, a, sources):
    from . import capture
    viewports = ("desktop", "mobile") if a.viewport == "both" else (a.viewport,)
    kinds = []
    if a.steps:
        steps = json.loads(Path(a.steps).read_text(encoding="utf-8"))
        capture.web(pages, sources[:1], viewports, steps=steps, profile=a.profile, named_local=a.allow_local)
        kinds.append("web")
    else:
        kinds += [capture.add_source(pages, s, viewports, a.profile, named_local=a.allow_local) for s in sources]
    for flag, fn in ((a.mac, lambda: capture.mac(pages, a.mac, a.window, a.window_id)), (a.android, lambda: capture.android(pages, a.serial)),
                     (a.ios_sim, lambda: capture.ios_sim(pages))):
        if flag:
            fn()
            kinds.append("app")
    if not kinds:
        die("nothing to capture")
    return a.kind or kinds[0]


def target_of(a, sources):
    """(name, round folder base, shown source). The same target keeps the same folder even if the title changes."""
    from .capture import safe_url
    first = sources[0] if sources else (a.mac or ("android" if a.android else "ios-sim" if a.ios_sim else "steps"))
    is_url = first.startswith(("http://", "https://"))
    is_file = bool(sources) and not is_url
    shown = safe_url(first) if is_url else first
    name = a.title or (Path(first).stem if is_file else re.sub(r"^https?://", "", shown))
    slug = lambda s: re.sub(r"[^\w\-.]+", "-", s).strip("-.")[:60] or "review"
    if a.out:
        return name, Path(a.out).resolve(), shown
    if is_file:
        return name, Path(first).parent / "reviews" / slug(Path(first).name), shown
    key = [sources, a.mac, a.window, a.android and (a.serial or "default"), a.ios_sim, a.steps and str(Path(a.steps).resolve()),
           None if is_url else [str(Path.cwd()), a.title]]
    digest = hashlib.sha256(json.dumps(key, ensure_ascii=False).encode()).hexdigest()[:8]
    return name, store.home() / "rounds" / f"{slug(name)}-{digest}", shown


def request(a):
    for s in a.sources:
        if not s.startswith(("http://", "https://")) and Path(s).is_symlink():
            die(f"symbolic links are not accepted; pass the real file: {s}")
    sources = [s if s.startswith(("http://", "https://")) else str(Path(s).resolve()) for s in a.sources]
    name, base, shown = target_of(a, sources)
    store.private_dir(base)
    with store.locked(base):
        create(a, sources, name, base, shown)


def create(a, sources, name, base, shown):
    from . import capture
    done = store.rounds_of(base)
    if done:
        last = base / f"r{done[-1]:02d}"
        if (last / "submitted.json").exists() and not (last / "resolution.json").exists():
            die(f"the previous round has not been recorded. Run `damedashi learn record {last} <resolution.json>` or `damedashi done <id>` first")
        if not (last / "submitted.json").exists() and not a.new:
            waiting = next((i["id"] for i in store.requests() if i["rdir"] == str(last) and not i.get("cancelled")), None)
            if waiting:
                die(f"a request for the same target is still open (id {waiting}). Wait with `damedashi receive {waiting} --wait`, or add --new")
    n = (done[-1] + 1) if done else 1
    rdir = base / f"r{n:02d}"
    rdir.mkdir(mode=0o700)
    ignore = base / ".gitignore"
    if not ignore.exists():
        ignore.write_text("*\n", encoding="utf-8")          # keep captures out of git
    try:
        pages = capture.Pages(rdir / "pages")
        kind = take(pages, a, sources)
        if pages.n == 0:
            raise capture.CaptureError("no page was captured (a steps file needs at least one shot)")
    except capture.CaptureError as e:
        shutil.rmtree(rdir, ignore_errors=True)
        die(str(e))
    except BaseException:
        shutil.rmtree(rdir, ignore_errors=True)
        raise
    store.write_json(rdir / "elements.json", {"text": [pages.text[i] for i in range(1, pages.n + 1)],
                                              "shapes": [pages.shapes[i] for i in range(1, pages.n + 1)]})
    store.write_json(rdir / "meta.json", {"source": " ".join(capture.safe_url(s) for s in sources) or shown, "name": name,
                                          "deck": str(base), "round": n, "pages": pages.n, "kind": kind})
    for item in store.requests():         # a new round closes older open requests for the same target
        if Path(item["rdir"]).parent == base and item["status"] == "waiting":
            cancel(item["id"])
    rid = secrets.token_hex(6)
    store.private_dir(store.home() / "requests")
    store.write_json(store.request_path(rid), {"id": rid, "rdir": str(rdir), "title": name, "kind": kind, "round": n, "pages": pages.n,
                                               "project": Path.cwd().name, "created": time.strftime("%Y-%m-%dT%H:%M:%S")})
    ensure_server()
    print(json.dumps({"id": rid, "round_dir": str(rdir), "kind": kind, "pages": pages.n, "url": auth.link(f"/r/{rid}/"),
                      "note": "the link works once and for 10 minutes; `damedashi open` makes a new one"}, ensure_ascii=False, indent=1))


def cancel(rid):
    try:
        path, item = store.item_of(rid)
    except LookupError as e:
        die(str(e))
    if Path(item["rdir"]).exists():
        with store.locked(item["rdir"]):  # never at the same moment as a submission is being saved
            item["cancelled"] = True
            store.write_json(path, item)
    else:
        item["cancelled"] = True
        store.write_json(path, item)


def receive(a):
    try:
        _, item = store.item_of(a.id)
    except LookupError as e:
        die(str(e))
    rdir, end = Path(item["rdir"]), time.time() + a.hours * 3600
    while True:
        _, item = store.item_of(a.id)
        if item.get("cancelled"):
            die("this request was cancelled")
        if (rdir / "submitted.json").exists():
            break
        if not a.wait or time.time() > end:
            die(f"not submitted yet (id {a.id})")
        ensure_server()
        time.sleep(3)
    print(json.dumps({"id": a.id, "review": str(rdir / "out/review.md"), "round_dir": str(rdir), "kind": item["kind"],
                      "recorded": (rdir / "resolution.json").exists()}, ensure_ascii=False, indent=1))


def done(rid):
    """Close a submitted round without learning: writes resolution.json with every note marked as handled."""
    try:
        _, item = store.item_of(rid)
    except LookupError as e:
        die(str(e))
    rdir = Path(item["rdir"])
    res = store.read_json(rdir / "out/review.json")
    if not res or not (rdir / "submitted.json").exists():
        die("not submitted yet")
    if (rdir / "resolution.json").exists():
        die("already recorded")
    store.write_json(rdir / "resolution.json", {"learn": False, "items": [{"id": a["id"], "action": "unrecorded"} for a in res["annotations"]]})
    print(f"recorded without learning: {rdir}/resolution.json")


def doctor():
    import importlib.util
    from .capture import soffice
    checks = [("Pillow (images)", importlib.util.find_spec("PIL") is not None),
              ("playwright (web pages, Markdown; the browser itself: playwright install chromium)", importlib.util.find_spec("playwright") is not None),
              ("Markdown (Markdown files)", importlib.util.find_spec("markdown") is not None),
              ("pdftoppm (PDF pages; Poppler)", bool(shutil.which("pdftoppm"))),
              ("pdftotext (PDF text; Poppler)", bool(shutil.which("pdftotext"))),
              ("soffice (Office files; LibreOffice)", bool(soffice())),
              ("adb (Android)", bool(shutil.which("adb"))),
              ("xcrun (iOS simulator)", bool(shutil.which("xcrun"))),
              ("Quartz (Mac windows; pyobjc)", importlib.util.find_spec("Quartz") is not None)]
    for name, ok in checks:
        print(f"{'ok ' if ok else '-- '} {name}")
    cfg = config.current()
    print(f"data: {cfg.home}\nport: {cfg.port}\npublic_url: {cfg.public_url or '(none)'}\nlang: {cfg.lang}\nserver: {ping() or 'not running'}")


def use_utf8():
    """Windows writes redirected output in an old code page, which cannot hold every character. Agents read UTF-8."""
    if store.WINDOWS:
        for s in (sys.stdout, sys.stderr):
            if hasattr(s, "reconfigure"):
                s.reconfigure(encoding="utf-8", errors="backslashreplace")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="damedashi", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("request", "shot"):
        p = sub.add_parser(name)
        p.add_argument("sources", nargs="*")
        p.add_argument("--kind", choices=["slide", "doc", "web", "app"])
        p.add_argument("--mac")
        p.add_argument("--window")
        p.add_argument("--window-id", type=int)
        p.add_argument("--android", action="store_true")
        p.add_argument("--serial")
        p.add_argument("--ios-sim", action="store_true")
        p.add_argument("--viewport", choices=["desktop", "mobile", "both"], default="desktop")
        p.add_argument("--steps")
        p.add_argument("--profile", help="use the signed-in browser profile made by `damedashi login`")
        p.add_argument("--allow-local", action="store_true",
                       help="allow a local or private URL you named (your dev server): only its exact host and port")
        if name == "request":
            p.add_argument("--title")
            p.add_argument("--out")
            p.add_argument("--new", action="store_true")
        else:
            p.add_argument("--into", required=True)
    p = sub.add_parser("receive")
    p.add_argument("id")
    p.add_argument("--wait", action="store_true")
    p.add_argument("--hours", type=float, default=24)
    sub.add_parser("done").add_argument("id")
    sub.add_parser("status")
    sub.add_parser("cancel").add_argument("id")
    sub.add_parser("open").add_argument("id", nargs="?")
    sub.add_parser("serve")
    sub.add_parser("logout").add_argument("--all", action="store_true", required=True)
    sub.add_parser("windows")
    p = sub.add_parser("login")
    p.add_argument("url")
    p.add_argument("--profile", required=True)
    p.add_argument("--allow-local", action="store_true", help="the sign-in page is on a local or private address")
    sub.add_parser("doctor")
    p = sub.add_parser("learn", add_help=False)
    p.add_argument("rest", nargs=argparse.REMAINDER)
    use_utf8()
    a = ap.parse_args(argv)
    store.keep_private()
    if a.cmd == "learn":
        from . import learn
        return learn.main(a.rest)
    if a.cmd == "serve":
        from . import server
        return server.serve()
    if a.cmd == "request":
        return request(a)
    if a.cmd == "shot":
        from . import capture
        into = Path(a.into)
        if into.exists() and any(into.iterdir()):
            die(f"{into} is not empty")
        tmp = into.parent / f".{into.name}.tmp-{secrets.token_hex(4)}"
        try:
            pages = capture.Pages(store.private_dir(tmp))
            kind = take(pages, a, a.sources)
            store.write_json(tmp / "kind.json", kind, version=False)
            if into.exists():
                into.rmdir()
            store.steady(lambda: tmp.rename(into))
        except capture.CaptureError as e:
            die(str(e))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        return print(f"{pages.n} pages in {a.into}")
    if a.cmd == "receive":
        return receive(a)
    if a.cmd == "done":
        return done(a.id)
    if a.cmd == "cancel":
        return cancel(a.id)
    if a.cmd == "status":
        from .i18n import t
        for i in store.requests():
            if i["status"] not in ("cancelled", "missing"):
                print(f"{i['id']}  {t('status.' + i['status'])}  {i['kind']}  r{i['round']:02d}  {i['title']}  ({i.get('project', '')})")
        return
    if a.cmd == "open":
        ensure_server()
        if a.id:
            try:
                store.item_of(a.id)
            except LookupError as e:
                die(str(e))
        return print(auth.link(f"/r/{a.id}/" if a.id else "/"))
    if a.cmd == "logout":
        return print(f"signed out {auth.logout_all()} session(s)")
    if a.cmd == "windows":
        from . import capture
        try:
            for w in capture.mac_windows():
                print(f"{w['app']}\t{w['w']}x{w['h']}\t{w['title']}")
        except capture.CaptureError as e:
            die(str(e))
        return
    if a.cmd == "login":
        from . import capture
        try:
            return capture.login(a.url, a.profile, named_local=a.allow_local)
        except capture.CaptureError as e:
            die(str(e))
    if a.cmd == "doctor":
        return doctor()

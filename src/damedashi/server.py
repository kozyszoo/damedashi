"""The review server. Listens on 127.0.0.1 only; put your own reverse proxy in front and set public_url to reach it from elsewhere.

  /?code=...          sign in with a one-time code, then the request list
  /r/<id>/            the annotation screen
  /r/<id>/api/data    request data (GET);  /r/<id>/api/draft, /r/<id>/api/submit (POST)
  /static/<file>      the screen's CSS and JS
  /ping               "damedashi <home id>" so the CLI does not talk to a server that uses another data folder
"""
import hashlib
import html
import json
import re
import sys
import threading
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import auth, config, review, store
from .i18n import t

STATIC = {"app.js": "text/javascript; charset=utf-8", "app.css": "text/css; charset=utf-8", "list.css": "text/css; charset=utf-8"}
LIMIT = {"api/draft": 5 * 1024 * 1024, "api/submit": 5 * 1024 * 1024}
CSP = ("default-src 'self'; img-src 'self' data: blob:; style-src 'self'; script-src 'self'; connect-src 'self'; "
       "frame-ancestors 'none'; base-uri 'none'; form-action 'self'; object-src 'none'")
SUBMITTING = threading.BoundedSemaphore(1)


def home_id() -> str:
    return hashlib.sha256(str(config.current().home.resolve()).encode()).hexdigest()[:12]


def asset(name) -> bytes:
    return resources.files("damedashi").joinpath("web", name).read_bytes()


def list_page() -> str:
    E = html.escape
    rows = []
    for i in store.requests():
        st = i["status"]
        if st in ("cancelled", "missing"):
            continue
        link = f'/r/{i["id"]}/' if st == "waiting" else None
        title = f'<a href="{E(link)}">{E(i["title"])}</a>' if link else E(i["title"])
        state = t("list.draft") if link and Path(i["rdir"], "draft.json").exists() else t(f"status.{st}")
        kind = t(f"kind.{i['kind']}") if i["kind"] in ("slide", "doc", "web", "app") else E(i["kind"])
        rows.append(f'<li class="{"wait" if link else ""}"><b>{title}</b><div>{E(kind)}・r{i["round"]:02d}・{i["pages"]}・{E(state)}・'
                    f'{E(i["created"][5:16].replace("T", " "))}・{E(i.get("project", ""))}</div></li>')
    lang = config.current().lang
    return (f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{t("list.title")}</title><link rel="stylesheet" href="/static/list.css"></head><body><h1>{t("list.title")}</h1>'
            f'<ul>{"".join(rows) or "<li>" + t("list.empty") + "</li>"}</ul></body></html>')


def bounce(path) -> bytes:
    """After sign-in, move to the clean URL with a same-origin navigation so the SameSite=Strict cookie is sent."""
    p = html.escape(path, quote=True)
    return f'<!doctype html><meta charset="utf-8"><meta http-equiv="refresh" content="0;url={p}"><a href="{p}">{p}</a>'.encode()


class H(BaseHTTPRequestHandler):
    timeout = 60                      # seconds per socket read: slow uploads are dropped
    server_version = "damedashi"
    sys_version = ""

    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json", extra=()):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (("Cache-Control", "no-store"), ("Referrer-Policy", "no-referrer"), ("X-Robots-Tag", "noindex, nofollow"),
                     ("X-Content-Type-Options", "nosniff"), ("X-Frame-Options", "DENY"), ("Content-Security-Policy", CSP),
                     ("Cross-Origin-Opener-Policy", "same-origin"), ("Cross-Origin-Resource-Policy", "same-origin"), *extra):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def error(self, code, text):
        self.send(code, json.dumps({"error": text}, ensure_ascii=False).encode())

    def secure(self) -> bool:
        """True when the request came through the https public URL (decided by the exact Host, not by forwarded headers)."""
        cfg = config.current()
        return cfg.secure_cookie and (self.headers.get("Host") or "").lower() in cfg.hosts - {f"127.0.0.1:{cfg.port}", f"localhost:{cfg.port}"}

    def expected_origin(self) -> str:
        """The one Origin that belongs to the Host of this request."""
        cfg = config.current()
        host = (self.headers.get("Host") or "").lower()
        if host in (f"127.0.0.1:{cfg.port}", f"localhost:{cfg.port}"):
            return f"http://{host}"
        return cfg.public_origin

    def guard(self, post=False) -> bool:
        """Refuse DNS rebinding (exact Host) and cross-site writes (Origin must match the Host, required on POST)."""
        cfg = config.current()
        ok = (self.headers.get("Host") or "").lower() in cfg.hosts
        if ok and post:
            ok = (self.headers.get("Origin") or "").lower() == self.expected_origin() and self.headers.get("Sec-Fetch-Site") in (None, "same-origin")
        if not ok:
            self.send(403, t("err.forbidden").encode(), "text/plain; charset=utf-8")
        return ok

    def signed_in(self) -> bool:
        jar = cookies.SimpleCookie()
        try:
            jar.load(self.headers.get("Cookie") or "")
        except cookies.CookieError:
            return False
        c = jar.get(auth.cookie_name(self.secure()))
        return bool(c) and auth.valid(c.value)

    def target(self, path):
        """(rest of path, request item) for /r/<id>/..., or (path, None)."""
        m = re.fullmatch(r"/r/([a-z0-9]{1,32})/(.*)", path)
        if not m:
            return path, None
        try:
            _, item = store.item_of(m[1])
        except LookupError:
            item = None
        if not item or item.get("cancelled") or not Path(item["rdir"], "meta.json").exists():
            self.send(404, t("err.notfound").encode(), "text/plain; charset=utf-8")
            return None, None
        return m[2], item

    def do_GET(self):
        if not self.guard():
            return
        u = urlsplit(self.path)
        if u.path == "/favicon.ico":
            return self.send(204, b"", "text/plain")
        if u.path == "/ping":
            return self.send(200, f"damedashi {home_id()}".encode(), "text/plain")
        code = parse_qs(u.query).get("code", [""])[0]
        if code:
            got = auth.redeem_and_sign_in(code)
            if got is None or got[0] != u.path:
                return self.send(403, t("code.expired").encode(), "text/plain; charset=utf-8")
            sid = got[1]
            return self.send(200, bounce(u.path), "text/html; charset=utf-8", extra=[("Set-Cookie", auth.cookie_header(sid, self.secure()))])
        if not self.signed_in():
            return self.send(403, t("code.expired").encode(), "text/plain; charset=utf-8")
        m = re.fullmatch(r"/static/([a-z.]+)", u.path)
        if m:
            return self.send(200, asset(m[1]), STATIC[m[1]]) if m[1] in STATIC else self.send(404, b"not found", "text/plain")
        if u.path == "/":
            return self.send(200, list_page().encode(), "text/html; charset=utf-8")
        path, item = self.target(u.path)
        if path is None:
            return
        if not item:
            return self.send(404, b"not found", "text/plain")
        rdir = Path(item["rdir"])
        meta = store.read_json(rdir / "meta.json")
        if path == "":
            return self.send(200, asset("app.html"), "text/html; charset=utf-8")
        if path == "api/data":
            prev = store.previous(rdir)
            data = {"name": item["title"], "round": meta["round"], "pages": meta["pages"], "kind": meta["kind"],
                    "submitted": (rdir / "submitted.json").exists(), "draft": store.read_json(rdir / "draft.json"),
                    "prev": {k: prev[k] for k in ("pages", "annotations")} if prev else None}
            return self.send(200, json.dumps(data, ensure_ascii=False).encode())
        m = re.fullmatch(r"(img|prev)/(\d{1,4})", path)
        if m:
            base = rdir if m[1] == "img" else (store.previous(rdir) or {}).get("dir")
            f = base and base / "pages" / f"p{int(m[2]):03d}.png"
            if f and f.is_file() and not f.is_symlink():
                return self.send(200, f.read_bytes(), "image/png")
        self.send(404, b"not found", "text/plain")

    def do_POST(self):
        if not self.guard(post=True):
            return
        if not self.signed_in():
            return self.send(403, t("err.forbidden").encode(), "text/plain; charset=utf-8")
        path, item = self.target(urlsplit(self.path).path)
        if path is None:
            return
        if not item or path not in LIMIT:
            return self.send(404, b"not found", "text/plain")
        try:
            length = int(self.headers.get("Content-Length") or "")
        except ValueError:
            return self.error(411, "Content-Length required")
        if not 0 < length <= LIMIT[path]:
            self.close_connection = True
            return self.error(413, t("err.too_large", limit=LIMIT[path] // (1024 * 1024)))
        if path == "api/submit" and not SUBMITTING.acquire(blocking=False):
            self.close_connection = True
            return self.error(429, t("err.busy"))
        try:
            return self._post(path, item, length)
        finally:
            if path == "api/submit":
                SUBMITTING.release()

    def _post(self, path, item, length):
        rdir = Path(item["rdir"])
        try:
            body = json.loads(read_body(self.connection, self.rfile, length))
            if not isinstance(body, dict):
                raise ValueError("body must be an object")
            review.check_draft(body if path == "api/draft" else body.get("draft", {}), need_client=path == "api/draft")
            with store.locked(rdir):
                # the request may have been cancelled while the body was arriving
                if (store.read_json(store.request_path(item["id"]), {}) or {}).get("cancelled"):
                    return self.error(409, t("err.cancelled"))
                if (rdir / "submitted.json").exists():
                    return self.error(409, t("err.submitted"))
                if review.stale(rdir, body):
                    return self.error(409, t("err.stale"))
                if path == "api/draft":
                    store.write_json(rdir / "draft.json", body)
                else:
                    review.submit(rdir, body)
        except TimeoutError:
            self.close_connection = True
            return self.error(408, "request body took too long")
        except (ValueError, KeyError, TypeError) as e:
            return self.error(400, str(e))
        except Exception as e:                       # keep the server up; the CLI log shows the cause
            print(f"receive error: {e!r}", file=sys.stderr, flush=True)
            return self.error(500, "internal error")
        self.send(200, b'{"ok":true}')


def read_body(sock, stream, length, deadline=60):
    """Read exactly length bytes within deadline seconds in total: each read may only wait for the time that is left."""
    import socket
    import time
    end, parts, got = time.monotonic() + deadline, [], 0
    try:
        while got < length:
            left = end - time.monotonic()
            if left <= 0:
                raise TimeoutError
            sock.settimeout(left)
            try:
                chunk = stream.read1(min(65536, length - got))
            except socket.timeout:
                raise TimeoutError from None
            if not chunk:
                raise ValueError("body ended early")
            parts.append(chunk)
            got += len(chunk)
    finally:
        sock.settimeout(H.timeout)
    if time.monotonic() > end:
        raise TimeoutError
    return b"".join(parts)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = not store.WINDOWS      # on Windows this option would let a second program take the same port

    def server_bind(self):
        if store.WINDOWS:
            import socket
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def serve():
    import os
    cfg = config.current()
    store.private_dir(store.home())
    srv = Server(("127.0.0.1", cfg.port), H)      # fails here when the port is taken, and the running server keeps its pid file
    (store.home() / "server.pid").write_text(str(os.getpid()), encoding="utf-8")
    auth.sweep()
    print(f"damedashi: http://127.0.0.1:{cfg.port}/ (data: {cfg.home})", file=sys.stderr, flush=True)
    srv.serve_forever()

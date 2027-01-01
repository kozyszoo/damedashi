"""Capture isolation. Browser tests need Playwright and a browser; set DAMEDASHI_BROWSER_CHANNEL=chrome to use Chrome."""
import http.server
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from damedashi import capture, review


def browser_ok():
    """True when a browser starts. With DAMEDASHI_REQUIRE_BROWSER=1 (CI), a browser that fails to start is an error, not a skip."""
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            p.chromium.launch(channel=capture.CHANNEL).close()
        return True
    except Exception:
        if os.environ.get("DAMEDASHI_REQUIRE_BROWSER") == "1":
            raise
        return False


class FolderServer(unittest.TestCase):
    def test_only_regular_files_inside(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "site").mkdir()
            (d / "site/a.html").write_text("ok", encoding="utf-8")
            (d / "site/.env").write_text("SECRET", encoding="utf-8")
            (d / "outside.txt").write_text("outside", encoding="utf-8")
            try:
                (d / "site/link.html").symlink_to(d / "outside.txt")
            except OSError:                              # Windows without the right to make links: the path is then just missing
                pass
            (d / "site/app.js").write_text("1", encoding="utf-8")
            with capture.folder_server(d / "site") as base:
                get = lambda p: urllib.request.urlopen(base + p, timeout=5).read()
                self.assertEqual(get("/a.html"), b"ok")
                self.assertEqual(urllib.request.urlopen(base + "/app.js", timeout=5).headers.get_content_type(), "text/javascript")
                for p in ("/.env", "/link.html", "/../outside.txt", "/..%5coutside.txt", "/.env::$DATA", "/ENV~1", "/"):
                    with self.assertRaises(urllib.error.HTTPError, msg=p):
                        get(p)


class Reason(unittest.TestCase):
    def test_only_the_cause_is_shown(self):
        self.assertEqual(capture.reason(Exception("Page.goto: net::ERR_FAILED at http://a.test/x?token=SECRET")), "net::ERR_FAILED")
        self.assertEqual(capture.reason(Exception('Page.fill: Timeout 15000ms exceeded.\n - fill("SECRET")')), "Timeout 15000ms exceeded")
        self.assertEqual(capture.reason(Exception('Page.fill: Error\n - fill("net::SECRET")')), "Exception")
        self.assertEqual(capture.reason(ValueError("http://a.test/?token=SECRET")), "ValueError")

    def test_recorded_urls(self):
        for url, kept in (("wss://u:pw@a.test/s?token=SECRET#x", "wss://a.test/s"), ("https://u:pw@a.test/p?q=1", "https://a.test/p"),
                          ("ftp://u:pw@a.test/f", "ftp://a.test/f"), ("file:///d/a.html?x#y", "file:///d/a.html"), ("/d/a#1.md", "/d/a#1.md")):
            self.assertEqual(capture.safe_url(url), kept)


class NoBrowser(unittest.TestCase):
    """A missing browser is explained with the command that installs it; other failures are left as they are."""
    def error_of(self, message, channel=None, **opts):
        try:
            from playwright.sync_api import Error
        except ImportError:
            self.skipTest("needs Playwright")
        p = mock.Mock()
        p.chromium.launch.side_effect = p.chromium.launch_persistent_context.side_effect = Error(message)
        with mock.patch.object(capture, "CHANNEL", channel), self.assertRaises(Exception) as e:
            capture.launch(p, **opts)
        return e.exception

    def test_missing_browser(self):
        for opts in ({}, {"profile_path": "/d/profile"}):
            e = self.error_of("BrowserType.launch: Executable doesn't exist at /c/chrome\n╔═══╗", **opts)
            self.assertIsInstance(e, capture.CaptureError)
            self.assertIn("-m playwright install chromium", str(e))
            self.assertNotIn("╔", str(e))

    def test_missing_channel(self):
        e = self.error_of("BrowserType.launch: Chromium distribution 'chrome' is not found at /Applications/x", channel="chrome")
        self.assertIsInstance(e, capture.CaptureError)
        self.assertIn("chrome", str(e))
        self.assertNotIn("playwright install", str(e))

    def test_other_failures_are_kept(self):
        self.assertNotIsInstance(self.error_of("BrowserType.launch: Target page, context or browser has been closed"), capture.CaptureError)


@unittest.skipUnless(browser_ok(), "needs Playwright and a browser")
class Browser(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def serve(self, handler):
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        return srv.server_address[1]

    def test_redirect_to_other_local_port_is_discarded(self):
        hits = []
        secret = self.serve(type("S", (http.server.BaseHTTPRequestHandler,), {
            "do_GET": lambda h: (hits.append(h.path), h.send_response(200), h.end_headers(), h.wfile.write(b"secret")),
            "log_message": lambda *a: None}))
        start = self.serve(type("R", (http.server.BaseHTTPRequestHandler,), {
            "do_GET": lambda h: (h.send_response(302), h.send_header("Location", f"http://127.0.0.1:{secret}/"), h.end_headers()),
            "log_message": lambda *a: None}))
        pages = capture.Pages(self.dir / "p")
        with self.assertRaises(capture.CaptureError):
            capture.add_source(pages, f"http://127.0.0.1:{start}/", ("desktop",), None, named_local=True)
        self.assertEqual(list((self.dir / "p").glob("*.png")), [])
        self.assertEqual(hits, [], "the redirect target is never contacted")

    def test_errors_do_not_show_the_query_or_typed_values(self):
        class Page(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path.startswith("/drop"):
                    return self.connection.close()
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(b"<p id=p>not a field</p>")

            def log_message(self, *a):
                pass
        base = f"http://127.0.0.1:{self.serve(Page)}"
        for url, steps, shown in ((f"{base}/drop?token=SECRET", None, f"{base}/drop"),
                                  (f"{base}/", [{"fill": ["#p", "SECRET"]}], "steps")):
            with self.assertRaises(capture.CaptureError) as e:
                capture.web(capture.Pages(self.dir / "p"), [url], steps=steps, named_local=True)
            self.assertIn(shown, str(e.exception))
            self.assertNotIn("SECRET", str(e.exception))

    def test_local_url_needs_allow_local(self):
        hits = []
        port = self.serve(type("S", (http.server.BaseHTTPRequestHandler,), {
            "do_GET": lambda h: (hits.append(h.path), h.send_response(200), h.end_headers(), h.wfile.write(b"x")),
            "log_message": lambda *a: None}))
        with self.assertRaisesRegex(capture.CaptureError, "allow-local"):
            capture.add_source(capture.Pages(self.dir / "p"), f"http://127.0.0.1:{port}/", ("desktop",), None)
        self.assertEqual(hits, [])

    def test_local_html_cannot_read_files_outside(self):
        (self.dir / "site").mkdir()
        (self.dir / "secret.txt").write_text("SECRET", encoding="utf-8")
        (self.dir / "site/page.html").write_text('<h1 id="t">x</h1><img src="file:///etc/hosts"><iframe src="../secret.txt"></iframe>', encoding="utf-8")
        pages = capture.Pages(self.dir / "p")
        self.assertEqual(capture.add_source(pages, str(self.dir / "site/page.html"), ("desktop",), None), "web")
        texts = " ".join(s["text"] for s in pages.shapes[1])
        self.assertNotIn("SECRET", texts)
        self.assertTrue(all(s["part"].startswith("file://") for s in pages.shapes[1]), "elements are recorded under the file path")

    def page(self, body, script="", viewport=(1200, 600)):
        """Open a page with this body and return it (closed at the end of the test)."""
        from playwright.sync_api import sync_playwright
        p = sync_playwright().start()
        self.addCleanup(p.stop)
        browser = p.chromium.launch(channel=capture.CHANNEL)
        self.addCleanup(browser.close)
        pg = browser.new_page(viewport={"width": viewport[0], "height": viewport[1]})
        pg.set_content(f"<!doctype html><body>{body}</body>")
        if script:
            pg.evaluate(script)
        return pg

    def assert_each_found(self, pg, els, expected):
        """Every expected element is recorded, and its selector leads back to that very element and nothing else."""
        wrong = pg.evaluate("""([sels, expected]) => {
            const hit = sels.map(s => [...document.querySelectorAll(s)]);
            const bad = sels.filter((s, i) => hit[i].length !== 1);
            const got = hit.flat(), want = [...document.querySelectorAll(expected)];
            return [bad, got.length - new Set(got).size, want.filter(e => !got.includes(e)).map(e => e.outerHTML),
                    got.filter(e => !want.includes(e)).map(e => e.outerHTML)]; }""", [[e["sel"] for e in els], expected])
        self.assertEqual(wrong, [[], 0, [], []])

    def test_form_fields_named_like_properties(self):
        names = ("id", "children", "parentElement", "getAttribute", "localName", "classList", "matches")
        fields = "".join(f'<input name="{n}">' for n in names)
        pg = self.page(f'<form style="background:#eee;padding:9px">{fields}<p>x</p></form><form id="empty">{fields}</form>')
        els = pg.evaluate(capture.ELEMENTS_JS)
        self.assert_each_found(pg, els, "input, p, form")

    def test_same_tag_in_two_namespaces(self):
        pg = self.page("<div></div>", """() => { const d = document.querySelector('div');
            for (const ns of ['http://www.w3.org/2000/svg', 'http://www.w3.org/1999/xhtml', 'http://www.w3.org/1999/xhtml']) {
              const a = document.createElementNS(ns, 'a'); a.textContent = 'text'; a.setAttribute('style', 'display:block'); d.append(a); } }""")
        self.assert_each_found(pg, pg.evaluate(capture.ELEMENTS_JS), "a:nth-child(n+2)")      # an SVG <a> outside <svg> has no box

    def test_each_selector_matches_only_its_element(self):
        card = '<section data-testid="card" style="padding:9px"><h3>Name</h3><button>Buy</button></section>'
        deep = "<div><div><div><div><div><p>deep</p></div></div></div></div></div>"
        pg = self.page(
            f'<div class="list">{card * 3}</div><div>{deep}{deep}</div>'
            '<p id="same">one</p><div><p id="same">two</p></div><p id="only">three</p>'
            '<p id="q">quoted</p><p data-testid="buy">four</p><svg width="20" height="20"><linearGradient></linearGradient></svg>',
            r"""() => document.querySelector('#q').setAttribute('data-testid', 'a"b\\c\nd')""")
        els = pg.evaluate(capture.ELEMENTS_JS)
        self.assert_each_found(pg, els, "h3, button, p, section, svg")
        sels = [e["sel"] for e in els]
        self.assertEqual(len(set(sels)), len(sels))
        self.assertIn("#only", sels)
        self.assertIn('[data-testid="buy"]', sels)
        self.assertIn('section[data-testid="card"]:nth-of-type(2)', sels, "a repeated data-testid is kept as a hint")

    def test_odd_testid_without_id(self):
        pg = self.page("<p>x</p>", r"""() => document.querySelector('p').setAttribute('data-testid', 'a"b\\c\nd')""")
        sel = pg.evaluate(capture.ELEMENTS_JS)[0]["sel"]
        self.assertIn("data-testid", sel)
        self.assertEqual(pg.evaluate("s => document.querySelectorAll(s).length", sel), 1)

    def test_note_on_card_padding_finds_the_card(self):
        card = '<div class="card"><h3>Name</h3><button>Buy</button></div>'
        (self.dir / "shop.html").write_text(
            "<!doctype html><style>body{margin:0}.menu{display:flex;gap:20px;padding:40px}"
            ".card{width:300px;height:260px;border:1px solid #ccc;padding:20px;box-sizing:border-box}"
            "h3{margin:0;height:30px}button{display:block;width:120px;height:40px}</style>"
            f'<div class="menu">{card * 3}</div>', encoding="utf-8")
        pages = capture.Pages(self.dir / "p")
        capture.add_source(pages, str(self.dir / "shop.html"), ("desktop",), None)
        shapes, (w, h) = pages.shapes[1], (1440, 900)
        first = lambda x1, y1, x2, y2: review.hits(shapes, [x1 / w, y1 / h, x2 / w, y2 / h], 3)[0]["shape_id"]
        middle = "div.card:nth-of-type(2)"
        self.assertEqual(first(370, 150, 650, 290), middle, "the empty lower half of the middle card")
        self.assertEqual(first(375, 85, 510, 135), middle + " > button")
        self.assertEqual(first(375, 55, 645, 95), middle + " > h3")
        self.assertNotIn("div.menu", [s["shape_id"] for s in shapes], "a wrapper with nothing painted is not recorded")

    def test_painted_boxes(self):
        styles = {"bg": "background:#eee", "yellow": "background:#ff0", "image": "background-image:linear-gradient(red,blue)", "shadow": "box-shadow:0 0 4px #000",
                  "line": "border-bottom:1px solid #000", "none": "", "clear": "background:transparent",
                  "clear2": "background:color(srgb 1 0 0 / 0)", "ghost": "border:1px solid transparent",
                  "noshadow": "box-shadow:0 0 0 0 transparent, 0 0 4px rgb(0 0 0 / 0)"}
        pg = self.page("".join(f'<div class="{k}" style="height:20px;{v}"></div>' for k, v in styles.items()))
        self.assertEqual([e["sel"].split(":")[0] for e in pg.evaluate(capture.ELEMENTS_JS)], ["div.bg", "div.yellow", "div.image", "div.shadow", "div.line"])

    def test_painted_boxes_do_not_push_out_text(self):
        pg = self.page('<div style="background:#eee;height:5px"></div>' * 1600 + "<p>text</p>" * 1450)
        els = pg.evaluate(capture.ELEMENTS_JS)
        self.assertEqual(len(els), 1500)
        self.assertEqual(sum(e["tag"] == "p" for e in els), 1450)


if __name__ == "__main__":
    unittest.main()

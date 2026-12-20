"""Capture isolation. Browser tests need Playwright and a browser; set DAMEDASHI_BROWSER_CHANNEL=chrome to use Chrome."""
import http.server
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from damedashi import capture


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
            (d / "site/a.html").write_text("ok")
            (d / "site/.env").write_text("SECRET")
            (d / "outside.txt").write_text("outside")
            (d / "site/link.txt").symlink_to(d / "outside.txt")
            with capture.folder_server(d / "site") as base:
                get = lambda p: urllib.request.urlopen(base + p, timeout=5).read()
                self.assertEqual(get("/a.html"), b"ok")
                for p in ("/.env", "/link.txt", "/../outside.txt", "/"):
                    with self.assertRaises(urllib.error.HTTPError, msg=p):
                        get(p)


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
        (self.dir / "secret.txt").write_text("SECRET")
        (self.dir / "site/page.html").write_text('<h1 id="t">x</h1><img src="file:///etc/hosts"><iframe src="../secret.txt"></iframe>')
        pages = capture.Pages(self.dir / "p")
        self.assertEqual(capture.add_source(pages, str(self.dir / "site/page.html"), ("desktop",), None), "web")
        texts = " ".join(s["text"] for s in pages.shapes[1])
        self.assertNotIn("SECRET", texts)
        self.assertTrue(all(s["part"].startswith("file://") for s in pages.shapes[1]), "elements are recorded under the file path")


if __name__ == "__main__":
    unittest.main()

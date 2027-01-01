"""End to end, without a browser except for the keyboard test: capture an image, sign in, save a draft, submit, receive, learn, and compare in round 2.

Runs a real server in a temporary data folder on a free port. Run with: python -m unittest discover -s tests
"""
import http.cookiejar
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from damedashi import capture, review, store
from test_capture import browser_ok

ROOT = Path(__file__).resolve().parents[1]


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def others_allowed(paths):
    """Windows: {path: accounts on its access list} for paths open to anyone but the owner, this user, SYSTEM and Administrators.
    Accounts are compared by SID, so the language of Windows does not matter. Get-Acl is avoided: it fails to load when PowerShell 7 is the parent."""
    script = """$ErrorActionPreference = 'Stop'
      'me ' + [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
      $n = 0
      foreach ($p in $env:DD_PATHS.Split('|')) {
        $item = if ([IO.Directory]::Exists($p)) { New-Object IO.DirectoryInfo $p } else { New-Object IO.FileInfo $p }
        foreach ($r in $item.GetAccessControl().GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier])) { "$n " + $r.IdentityReference.Value }
        $n++
      }"""
    r = subprocess.run(["powershell", "-NoProfile", "-Command", script], env={**os.environ, "DD_PATHS": "|".join(map(str, paths))},
                       capture_output=True, encoding="utf-8", errors="replace")
    if r.returncode:
        raise AssertionError(r.stderr)
    rows = [x.split() for x in r.stdout.splitlines() if x.strip()]
    fine = {rows[0][1], "S-1-3-4", "S-1-5-18", "S-1-5-32-544"}
    found = {str(p): {sid for n, sid in rows[1:] if n == str(i)} for i, p in enumerate(paths)}
    return {p: sids - fine or "no access list" for p, sids in found.items() if not sids or sids - fine}


DRAFT = {"anns": [], "ok": [], "verdicts": {}, "nextId": 1, "overall": "", "client": "c", "seq": 1, "base": ""}


class Flow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PIL import Image
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        cls.port = free_port()
        clean = {k: v for k, v in os.environ.items() if not k.startswith("DAMEDASHI_")}      # never touch the real data or rules
        cls.env = {**clean, "DAMEDASHI_HOME": str(cls.dir / "home"), "DAMEDASHI_PORT": str(cls.port),
                   "PYTHONPATH": str(ROOT / "src"), "DAMEDASHI_LANG": "ja"}
        (cls.dir / "home").mkdir()
        (cls.dir / "home").chmod(0o755)          # an existing folder keeps its permissions; what is written in it is private
        cls.img = cls.dir / "screen.png"
        Image.new("RGB", (800, 600), "white").save(cls.img)
        cls.base = f"http://127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls):
        pidfile = cls.dir / "home" / "server.pid"      # stop only the server this test started
        if pidfile.exists():
            try:
                os.kill(int(pidfile.read_text(encoding="utf-8")), 15)
            except OSError:                              # already gone (Windows raises a plain OSError)
                pass
            for _ in range(100):                         # Windows cannot delete server.log while the server still runs
                with socket.socket() as s:
                    if s.connect_ex(("127.0.0.1", cls.port)):
                        break
                time.sleep(0.05)
        store.steady(cls.tmp.cleanup, 10)

    def cli(self, *args, ok=True):
        r = subprocess.run([sys.executable, "-m", "damedashi", *args], env=self.env, cwd=self.dir, capture_output=True, encoding="utf-8", timeout=120)
        if ok:
            self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def call(self, opener, path, data=None, headers=None):
        h = {"Content-Type": "application/json", **(headers or {})}
        req = urllib.request.Request(self.base + path, data=None if data is None else json.dumps(data).encode(), headers=h)
        try:
            with opener.open(req, timeout=20) as x:
                return x.status, x.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_flow(self):
        req = json.loads(self.cli("request", str(self.img), "--title", "画面").stdout)
        rid, rdir = req["id"], Path(req["round_dir"])
        op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        anon = urllib.request.build_opener()
        path = req["url"][len(self.base):]
        self.assertEqual(self.call(anon, f"/r/{rid}/api/data")[0], 403)
        self.assertEqual(self.call(op, path)[0], 200)
        self.assertEqual(self.call(anon, path)[0], 403, "a code works only once")
        o = {"Origin": self.base}
        self.assertEqual(self.call(op, f"/r/{rid}/api/draft", {"x": 1})[0], 403, "POST without Origin")
        self.assertEqual(self.call(op, f"/r/{rid}/api/draft", {"x": 1}, {"Origin": "http://127.0.0.1:1"})[0], 403)
        self.assertEqual(self.call(op, f"/r/{rid}/api/draft", DRAFT, o)[0], 200)
        self.assertEqual(self.call(op, f"/r/{rid}/api/draft", {"client": "c", "seq": 2, "base": ""}, o)[0], 400, "a draft without anns")
        bad = {"annotations": [{"id": 1, "page": 1, "type": "rect", "x1": 1e9, "y1": 1, "x2": 2, "y2": 2}], "client": "c", "seq": 2}
        self.assertEqual(self.call(op, f"/r/{rid}/api/submit", bad, o)[0], 400)
        self.assertEqual(json.loads((rdir / "draft.json").read_text(encoding="utf-8"))["seq"], 1, "a failed submit keeps the draft")
        good = {"annotations": [{"id": 1, "page": 1, "type": "rect", "x1": 10, "y1": 10, "x2": 200, "y2": 100, "comment": "余白を広く"}],
                "ok_pages": [], "overall": "", "client": "c", "seq": 3, "draft": {"client": "c", "seq": 3}}
        self.assertEqual(self.call(op, f"/r/{rid}/api/submit", good, o)[0], 200)
        self.assertEqual(self.call(op, f"/r/{rid}/api/submit", good, o)[0], 409)
        self.assertTrue((rdir / "out/annotated/p001.png").exists() and (rdir / "out/crops/a001.png").exists())
        made = [p for top in (rdir.parent, self.dir / "home") for p in top.rglob("*")]
        self.assertIn(rdir / "out/review.md", made)
        if store.WINDOWS:
            self.assertEqual(others_allowed(made), {}, "only the user and administrators can read what damedashi writes")
        else:
            self.assertEqual((self.dir / "home").stat().st_mode & 0o777, 0o755)
            self.assertEqual([str(p) for p in made if p.stat().st_mode & 0o077], [], "only the user can read what damedashi writes")
        md = (rdir / "out/review.md").read_text(encoding="utf-8")
        self.assertIn("余白を広く", md)
        self.assertIn("## #1（1ページ・四角・必須）", md)      # the screen has no category, so none is printed
        old = json.loads((rdir / "out/review.json").read_text(encoding="utf-8"))
        old["annotations"][0]["category"] = "配色"              # a record written while the screen still had categories
        self.assertIn("## #1（1ページ・四角・配色・必須）", review.report(rdir, old, "ja"))
        self.assertEqual(json.loads(self.cli("receive", rid).stdout)["recorded"], False)
        # a new round is refused until the previous one is recorded
        self.assertNotEqual(self.cli("request", str(self.img), "--title", "画面", ok=False).returncode, 0)
        res = {"items": [{"id": 1, "action": "fixed", "done": "余白を 24px に", "rule": {"new": "見出しの上下に余白を取る", "category": "レイアウト"}}],
               "overall_rules": []}
        (self.dir / "res.json").write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
        self.cli("learn", "record", str(rdir), str(self.dir / "res.json"))
        self.assertIn("R001", self.cli("learn", "list", "--kind", "app").stdout)
        skill = self.dir / "home/rules/ui-fix-rules/SKILL.md"
        self.assertIn("damedashi:generated", skill.read_text(encoding="utf-8"))
        req2 = json.loads(self.cli("request", str(self.img), "--title", "画面").stdout)
        op2 = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.call(op2, req2["url"][len(self.base):])
        data = json.loads(self.call(op2, f"/r/{req2['id']}/api/data")[1])
        self.assertEqual(data["prev"]["annotations"][0]["resolution"]["done"], "余白を 24px に")
        self.assertEqual(self.call(op2, "/", headers={"Host": f"evil.test:{self.port}"})[0], 403)
        # Origin must belong to the Host of the same request
        self.assertEqual(self.call(op2, f"/r/{req2['id']}/api/draft", DRAFT, {"Origin": f"http://localhost:{self.port}"})[0], 403)
        self.assertEqual(self.call(op2, f"/r/{req2['id']}/api/draft", {"seq": 1}, {"Origin": self.base})[0], 400, "draft needs a client")
        # an unused code dies with logout --all
        link = self.cli("open").stdout.strip()
        self.cli("logout", "--all")
        self.assertEqual(self.call(urllib.request.build_opener(), link[len(self.base):])[0], 403)
        self.assertEqual(self.call(op2, "/")[0], 403, "sessions are gone")

    @unittest.skipUnless(browser_ok(), "needs Playwright and a browser")
    def test_send_from_the_keyboard(self):
        from playwright.sync_api import sync_playwright
        img = self.dir / "keys.png"
        img.write_bytes(self.img.read_bytes())
        req = json.loads(self.cli("request", str(img)).stdout)
        out = Path(req["round_dir"]) / "out/review.json"
        with sync_playwright() as p:
            browser = p.chromium.launch(channel=capture.CHANNEL)
            pg = browser.new_page(viewport={"width": 1200, "height": 800})
            pg.goto(req["url"])
            pg.wait_for_selector("#thumbs .th")
            focused = "document.activeElement.id"
            pg.keyboard.press("r")
            box = pg.locator("#cv").bounding_box()
            pg.mouse.move(box["x"] + 50, box["y"] + 50)
            pg.mouse.down()
            pg.mouse.move(box["x"] + 200, box["y"] + 150)
            pg.mouse.up()
            self.assertEqual(pg.evaluate(focused), "sh-text")
            pg.keyboard.type("余白を広く")
            pg.keyboard.press("Control+Enter")            # closes the note, and does not send
            self.assertFalse(pg.is_visible("#sheet") or pg.is_visible("#send"))
            pg.click("#submit")
            self.assertEqual(pg.evaluate(focused), "overall")
            pg.keyboard.type("1行目")
            pg.keyboard.press("Enter")                    # a plain Enter is a new line
            pg.keyboard.type("2行目")
            for held in ("repeat", "isComposing"):        # a held key and an unfinished IME conversion do not send
                pg.evaluate("k => document.activeElement.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', ctrlKey: true, bubbles: true, [k]: true}))", held)
            self.assertTrue(pg.is_enabled("#send-go"))
            self.assertFalse(out.exists())
            pg.keyboard.press("Control+Enter")
            pg.wait_for_selector("text=送信しました")
            browser.close()
        sent = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual((sent["overall"], [x["comment"] for x in sent["annotations"]]), ("1行目\n2行目", ["余白を広く"]))

    def test_template_file(self):
        """--output writes UTF-8 itself, and record also reads what PowerShell's > makes of the printed one (UTF-16)."""
        req = json.loads(self.cli("request", str(self.img), "--title", "型", "--out", str(self.dir / "tpl")).stdout)
        rdir = Path(req["round_dir"])
        op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.call(op, req["url"][len(self.base):])
        body = {"annotations": [{"id": 1, "page": 1, "type": "rect", "x1": 1, "y1": 1, "x2": 90, "y2": 90, "comment": "濃く"}],
                "ok_pages": [], "overall": "", "client": "c", "seq": 1, "draft": {"client": "c", "seq": 1}}
        self.assertEqual(self.call(op, f"/r/{req['id']}/api/submit", body, {"Origin": self.base})[0], 200)
        out = self.dir / "tpl.json"
        self.cli("learn", "template", str(rdir), "--output", str(out))
        self.assertNotEqual(self.cli("learn", "template", str(rdir), "--output", str(out), ok=False).returncode, 0, "never overwrites")
        data = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(data["items"][0]["comment"], "濃く")
        data["items"][0].update(done="濃くした", oneoff="今回だけ")
        out.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-16")
        self.cli("learn", "record", str(rdir), str(out))
        self.assertEqual(json.loads((rdir / "resolution.json").read_text(encoding="utf-8"))["items"][0]["done"], "濃くした")

    @unittest.skipUnless(store.WINDOWS, "a Windows rule about open folders")
    def test_server_does_not_hold_the_project_folder(self):
        work = self.dir / "work"
        work.mkdir()
        home, port = self.dir / "home2", free_port()          # a server of its own, started from work
        env = {**self.env, "DAMEDASHI_HOME": str(home), "DAMEDASHI_PORT": str(port)}
        r = subprocess.run([sys.executable, "-m", "damedashi", "open"], env=env, cwd=work, capture_output=True, encoding="utf-8", timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/ping", timeout=10) as x:
                self.assertEqual(x.status, 200)
            work.rmdir()
        finally:
            os.kill(int((home / "server.pid").read_text(encoding="utf-8")), 15)

    def test_second_server_leaves_the_pid_file(self):
        self.cli("open")
        pidfile = self.dir / "home" / "server.pid"
        before = pidfile.read_text(encoding="utf-8")
        self.assertNotEqual(self.cli("serve", ok=False).returncode, 0)
        self.assertEqual(pidfile.read_text(encoding="utf-8"), before)

    def test_relative_home(self):
        r = subprocess.run([sys.executable, "-c", "from damedashi import config; print(config.load({'DAMEDASHI_HOME': 'data'}).home.is_absolute())"],
                           env=self.env, capture_output=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.stdout.strip(), "True", r.stderr)

    def test_interrupted_output_is_not_final(self):
        req = json.loads(self.cli("request", str(self.img), "--title", "中断", "--out", str(self.dir / "cut")).stdout)
        rdir = Path(req["round_dir"])
        (rdir / "out").mkdir()
        (rdir / "out/review.json").write_text(json.dumps({"origin": "self", "annotations": [], "pages": 1, "round": 1}), encoding="utf-8")
        self.assertNotEqual(self.cli("learn", "template", str(rdir), ok=False).returncode, 0)
        self.assertNotEqual(self.cli("done", req["id"], ok=False).returncode, 0)


if __name__ == "__main__":
    unittest.main()

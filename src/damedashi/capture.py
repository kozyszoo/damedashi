"""Capture: turn any input into pages/pNNN.png (at most 1568 px wide) plus the elements on each page.

Two modes are kept apart:
- web capture (URLs, local HTML): a browser with a network policy on every request (netpolicy.py). Local HTML is served
  from a temporary HTTP server that exposes only its folder; file: URLs are never opened.
- document capture (PDF, Office, Markdown, images): converted offline, regular files only, no symbolic links.
"""
import contextlib, functools, html, http.server, io, json, os, posixpath, re, shlex, shutil, subprocess, sys, tempfile, threading, zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit

LONG = 1568              # 横幅の上限。長いページは送信時に指摘の周りを切り出して Claude に渡す
TALL = 2.2               # 高さが幅のこの倍を超える画像は分割する（スマホ1画面のスクショは分けない）
GOOGLE = re.compile(r"https://docs\.google\.com/(presentation|document|spreadsheets)/")
GOOGLE_MSG = "Google のスライド・ドキュメントは直接撮りません（編集画面やログイン画面が写るため）。PDF でダウンロードして、そのファイルを渡してください"
MAX_PIXELS = 60_000_000
CHANNEL = os.environ.get("DAMEDASHI_BROWSER_CHANNEL") or None     # e.g. "chrome"; default is Playwright's bundled Chromium


class CaptureError(Exception):
    """A capture could not be made. The message is meant for the person running the command."""


def fail(msg):
    raise CaptureError(msg)


def state():
    from . import config
    return config.current().home
NS = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main",
      "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships"}
VIEWPORTS = {"desktop": (1440, 900, 1, False), "mobile": (390, 844, 2, True)}
IMAGES = (".png", ".jpg", ".jpeg", ".webp")
SLIDES = (".pptx", ".ppt", ".odp")
OFFICE = (".docx", ".doc", ".odt", ".rtf", ".txt", ".xlsx", ".xls", ".ods", ".csv")


def run(cmd, **kw):
    r = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace", **kw)
    if r.returncode != 0:
        fail(f"失敗: {' '.join(map(str, cmd))}\n{r.stderr[-2000:]}")
    return r.stdout


def read_json(path, default=None):
    p = Path(path)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


def pdf_text(pdf):
    """ページごとの文字の行と位置（0〜1）を返す。"""
    if not shutil.which("pdftotext"):
        return []
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / "t.html"
        run(["pdftotext", "-bbox-layout", str(pdf), str(out)])
        raw = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", out.read_text(encoding="utf-8", errors="ignore"))
    pages = []
    for pm in re.finditer(r'<page width="([\d.]+)" height="([\d.]+)">(.*?)</page>', raw, re.S):
        w, h, body = float(pm[1]), float(pm[2]), pm[3]
        lines = []
        for lm in re.finditer(r'<line xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">(.*?)</line>', body, re.S):
            words = [html.unescape(x) for x in re.findall(r"<word [^>]*>(.*?)</word>", lm[5])]
            lines.append({"text": " ".join(words),
                          "box": [float(lm[1]) / w, float(lm[2]) / h, float(lm[3]) / w, float(lm[4]) / h]})
        pages.append(lines)
    return pages


def rels(z, part):
    name = posixpath.join(posixpath.dirname(part), "_rels", posixpath.basename(part) + ".rels")
    if name not in z.namelist():
        return {}
    out = {}
    for r in ET.fromstring(z.read(name)):
        if r.get("TargetMode") == "External":
            continue
        t = r.get("Target")
        t = t.lstrip("/") if t.startswith("/") else posixpath.normpath(posixpath.join(posixpath.dirname(part), t))
        out[r.get("Id")] = (r.get("Type", "").rsplit("/", 1)[-1], t)
    return out


def xfrm_of(el):
    for path in ("p:spPr/a:xfrm", "p:xfrm", "p:grpSpPr/a:xfrm"):
        x = el.find(path, NS)
        if x is not None:
            off, ext = x.find("a:off", NS), x.find("a:ext", NS)
            if off is not None and ext is not None:
                return x, [int(off.get("x")), int(off.get("y")), int(ext.get("cx")), int(ext.get("cy"))]
    return None, None


def placeholder_boxes(z, part):
    """レイアウトとマスターから、位置を持つプレースホルダーを集める。"""
    boxes, seen = {}, part
    for kind in ("slideLayout", "slideMaster"):
        nxt = next((t for k, t in rels(z, seen).values() if k == kind), None)
        if not nxt:
            break
        for sp in ET.fromstring(z.read(nxt)).iter(f"{{{NS['p']}}}sp"):
            ph, (_, box) = sp.find("p:nvSpPr/p:nvPr/p:ph", NS), xfrm_of(sp)
            if ph is not None and box:
                for key in (("idx", ph.get("idx")), ("type", ph.get("type", "body"))):
                    if key[1] is not None:
                        boxes.setdefault(key, box)
        seen = nxt
    return boxes


def pptx_shapes(path):
    """表示されるページ順に、図形の名前・文字・位置（0〜1）を返す。"""
    with zipfile.ZipFile(path) as z:
        pres = ET.fromstring(z.read("ppt/presentation.xml"))
        size = pres.find("p:sldSz", NS)
        W, H = int(size.get("cx")), int(size.get("cy"))
        prels = rels(z, "ppt/presentation.xml")
        pages = []
        for sid in pres.findall("p:sldIdLst/p:sldId", NS):
            part = prels[sid.get(f"{{{NS['r']}}}id")][1]
            root = ET.fromstring(z.read(part))
            if root.get("show") == "0":
                continue  # 非表示ページは PDF にも出ない
            ph_boxes, shapes = placeholder_boxes(z, part), []

            def walk(tree, fx):
                for el in tree:
                    tag = el.tag.rsplit("}", 1)[-1]
                    if tag not in ("sp", "pic", "graphicFrame", "cxnSp", "grpSp"):
                        continue
                    x, box = xfrm_of(el)
                    if box is None:
                        ph = el.find("p:nvSpPr/p:nvPr/p:ph", NS)
                        if ph is not None:
                            box = ph_boxes.get(("idx", ph.get("idx"))) or ph_boxes.get(("type", ph.get("type", "body")))
                    if tag == "grpSp":
                        cfx = fx
                        if x is not None:
                            co, ce = x.find("a:chOff", NS), x.find("a:chExt", NS)
                            if co is not None and ce is not None and int(ce.get("cx")) and int(ce.get("cy")):
                                g = fx(box)
                                sx, sy = g[2] / int(ce.get("cx")), g[3] / int(ce.get("cy"))
                                ox, oy = int(co.get("x")), int(co.get("y"))
                                cfx = lambda b, g=g, sx=sx, sy=sy, ox=ox, oy=oy: [g[0] + (b[0] - ox) * sx, g[1] + (b[1] - oy) * sy, b[2] * sx, b[3] * sy]
                        walk(el, cfx)
                        continue
                    if box is None:
                        continue
                    b = fx(box)
                    nv = next(iter(el), None)
                    cnv = nv.find("p:cNvPr", NS) if nv is not None else None
                    text = "".join(t.text or "" for t in el.iter(f"{{{NS['a']}}}t"))
                    shapes.append({"shape_id": cnv.get("id") if cnv is not None else None,
                                   "name": cnv.get("name") if cnv is not None else tag,
                                   "kind": tag, "text": text[:200], "part": part,
                                   "box": [b[0] / W, b[1] / H, (b[0] + b[2]) / W, (b[1] + b[3]) / H]})

            walk(root.find("p:cSld/p:spTree", NS), lambda b: b)
            pages.append(shapes)
        return pages


# ---------- ページの追加 ----------

def safe_url(url):
    """記録と画面に残す URL。認証情報・クエリ・# より後ろを落とす。"""
    u = urlsplit(url)
    if not u.netloc and u.scheme != "file":      # a path, data:, blob: and so on
        return url
    return urlunsplit((u.scheme, u.netloc.rsplit("@", 1)[-1], u.path, "", ""))


def reason(e):
    """Why the browser failed, without the rest of its message: that repeats the full URL (with its query) and typed values."""
    m = re.match(r"(?:[\w.]+: )?(net::\w+|Timeout \d+ms exceeded)", str(e))
    return m[1] if m else type(e).__name__


def shown(path):
    """A program's path the way a person types it in the shell (PowerShell on Windows, where a quoted path needs &)."""
    if os.name != "nt":
        return shlex.quote(path)
    return path if re.fullmatch(r"[\w:\\.\-]+", path) else "& '" + path.replace("'", "''") + "'"


def launch(p, profile_path=None, **opts):
    """Start the browser (with a saved profile when profile_path is given). A browser that is missing is explained in one line."""
    from playwright.sync_api import Error as PlaywrightError
    try:
        if profile_path:
            return p.chromium.launch_persistent_context(str(profile_path), channel=CHANNEL, **opts)
        return p.chromium.launch(channel=CHANNEL, **opts)
    except PlaywrightError as e:
        # Playwright's words for a missing browser: its own Chromium, then the one named by DAMEDASHI_BROWSER_CHANNEL
        if "Executable doesn't exist" not in str(e) and "is not found at" not in str(e):
            raise
        from .i18n import t
        if CHANNEL:
            fail(t("err.no_channel", channel=CHANNEL))
        fail(t("err.no_browser", command=f"{shown(sys.executable)} -m playwright install chromium"))


class Pages:
    """撮ったページと、その中の要素を順に積む。"""

    def __init__(self, directory):
        self.dir = Path(directory)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.n = len(list(self.dir.glob("p*.png")))
        self.text, self.shapes = {}, {}

    def add(self, image, text=None, shapes=None):
        from PIL import Image
        if not isinstance(image, Image.Image):
            image = Image.open(image)
        image = image.convert("RGB")
        if image.width > LONG:
            image = image.resize((LONG, max(1, round(image.height * LONG / image.width))), Image.LANCZOS)
        cuts = split_points(image)
        for top, bottom in zip(cuts, cuts[1:]):
            whole = len(cuts) == 2
            self._save(image if whole else image.crop((0, top, image.width, bottom)),
                       *((items or []) if whole else part_of(items, top / image.height, bottom / image.height)
                         for items in (text, shapes)))

    def _save(self, image, text, shapes):
        self.n += 1
        path = self.dir / f"p{self.n:03d}.png"
        image.save(path)
        self.text[self.n], self.shapes[self.n] = list(text), list(shapes)
        # フォルダを後で依頼に使えるよう、要素はページごとにも置く
        path.with_suffix(".json").write_text(json.dumps({"v": 1, "text": list(text), "shapes": list(shapes)}, ensure_ascii=False), encoding="utf-8")


def split_points(image):
    """縦長の画像を分ける位置。文字の途中で切らないように、単色の行を選ぶ。"""
    if image.height <= max(LONG, image.width * TALL):
        return [0, image.height]
    size, cuts = min(LONG, image.width * 2), [0]
    while image.height - cuts[-1] > size:
        goal = cuts[-1] + size
        blank = next((y for y in range(goal, goal - size // 4, -1)
                      if all(hi - lo < 8 for lo, hi in image.crop((0, y - 1, image.width, y)).getextrema())), goal)
        cuts.append(blank)
    return cuts + [image.height]


def part_of(items, top, bottom):
    """分けた1枚に入る要素を、その1枚の中の位置に直す。"""
    out, h = [], bottom - top
    for it in items or []:
        x1, y1, x2, y2 = it["box"]
        if y2 > top and y1 < bottom:
            out.append(dict(it, box=[x1, max(y1 - top, 0) / h, x2, min(y2 - top, h) / h]))
    return out


def add_pdf(pages, pdf, shapes=None):
    with tempfile.TemporaryDirectory() as d:
        run(["pdftoppm", "-png", "-scale-to", str(LONG), str(pdf), str(Path(d) / "pg")], timeout=600)
        imgs = sorted(Path(d).glob("pg-*.png"), key=lambda p: int(p.stem.rsplit("-", 1)[1]))
        texts = pdf_text(pdf)
        if shapes and len(shapes) != len(imgs):
            print(f"注意: 図形の対応づけは省略（図形 {len(shapes)} / 画像 {len(imgs)} ページ）", file=sys.stderr)
            shapes = None
        for i, p in enumerate(imgs):
            pages.add(p, texts[i] if i < len(texts) else [], shapes[i] if shapes else [])


def soffice():
    """The LibreOffice command, or None. Its Windows installer does not add it to PATH."""
    places = [Path(os.environ[k]) / "LibreOffice/program/soffice.com" for k in ("ProgramFiles", "ProgramFiles(x86)") if os.environ.get(k)]
    return shutil.which("soffice") or next((str(p) for p in places if p.is_file()), None)


def office_pdf(source, d):
    command = soffice() or fail("LibreOffice（soffice）がありません")
    run([command, "--headless", f"-env:UserInstallation={(Path(d) / 'lo').as_uri()}", "--convert-to", "pdf", "--outdir", str(d), str(source)], timeout=300)
    pdf = Path(d) / (Path(source).stem + ".pdf")
    if not pdf.exists():
        fail("PDF への変換に失敗しました")
    return pdf


def markdown_pdf(source, d):
    """Render Markdown to PDF with scripts off. Images are read from the Markdown file's folder through folder_server;
    no other address (and no file: URL) can be reached."""
    import markdown
    from playwright.sync_api import sync_playwright
    body = markdown.markdown(Path(source).read_text(encoding="utf-8"), extensions=["tables", "fenced_code", "toc", "sane_lists"])
    css = ("body{font:11pt/1.75 'Hiragino Sans','Noto Sans CJK JP','Yu Gothic','Meiryo',sans-serif;color:#1d2330}table{border-collapse:collapse}td,th{border:1px solid #bbb;padding:4px 8px}"
           "img{max-width:100%}pre{background:#f4f5f7;padding:8px;white-space:pre-wrap}code{font-size:.92em}")
    pdf = Path(d) / "doc.pdf"
    with folder_server(Path(source).parent) as base, sync_playwright() as p:
        browser = launch(p)
        ctx = browser.new_context(java_script_enabled=False, service_workers="block", accept_downloads=False)
        ctx.route("**/*", lambda r: r.continue_() if r.request.url.startswith(base + "/") else r.abort("blockedbyclient"))
        ctx.route_web_socket("**/*", lambda ws: ws.close())
        page = ctx.new_page()
        page.route(base + "/__doc.html", lambda r: r.fulfill(status=200, content_type="text/html; charset=utf-8",
                   body=f'<!doctype html><meta charset="utf-8"><style>{css}</style>{body}'))
        page.goto(base + "/__doc.html", wait_until="load")
        page.pdf(path=str(pdf), format="A4", margin={"top": "16mm", "bottom": "16mm", "left": "15mm", "right": "15mm"}, print_background=True)
        browser.close()
    return pdf


# ---------- Web ページ・Web アプリ ----------

FONTS = ("/System/Library/Fonts/ヒラギノ角ゴシック W6.ttc", "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
         "/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc", "C:/Windows/Fonts/YuGothB.ttc", "C:/Windows/Fonts/meiryob.ttc")


def label_font(size):
    from PIL import ImageFont
    for f in FONTS:
        if os.path.exists(f):
            return ImageFont.truetype(f, size)
    return ImageFont.load_default(size=size)

ELEMENTS_JS = r"""() => {
  // a form field named "id" or "children" hides that property of its form, so read through the prototypes
  const read = (proto, key) => { const get = Object.getOwnPropertyDescriptor(proto, key).get; return e => get.call(e); };
  const parentOf = read(Node.prototype, 'parentElement'), childrenOf = read(Element.prototype, 'children');
  const nameOf = read(Element.prototype, 'localName'), spaceOf = read(Element.prototype, 'namespaceURI');
  const classesOf = read(Element.prototype, 'classList');
  const attr = (e, key) => Element.prototype.getAttribute.call(e, key) || '';
  const found = new Map();      // selector -> the only element it matches, or null
  const only = (s, e) => {
    if (!found.has(s)) { const all = document.querySelectorAll(s); found.set(s, all.length === 1 ? all[0] : null); }
    return found.get(s) === e;
  };
  const places = new Map();     // element -> its position among its siblings, worked out once per parent
  const place = n => {
    if (!places.has(n)) {
      const all = [...childrenOf(parentOf(n))], groups = new Map();
      for (const c of all) {
        if (!groups.has(nameOf(c))) groups.set(nameOf(c), []);
        groups.get(nameOf(c)).push(c);
      }
      const order = new Map(all.map((c, i) => [c, i + 1]));
      for (const g of groups.values()) {
        const mixed = g.some(c => spaceOf(c) !== spaceOf(g[0]));      // :nth-of-type() counts SVG and HTML elements apart
        g.forEach((c, i) => places.set(c, g.length === 1 ? '' : mixed ? `:nth-child(${order.get(c)})` : `:nth-of-type(${i + 1})`));
      }
    }
    return places.get(n);
  };
  // climb from the element and stop as soon as the selector matches that element and nothing else
  const sel = e => {
    const parts = [];
    for (let n = e; n && n !== document.documentElement; n = parentOf(n)) {
      const id = attr(n, 'id') && '#' + CSS.escape(attr(n, 'id'));
      const testid = attr(n, 'data-testid') && `[data-testid="${CSS.escape(attr(n, 'data-testid'))}"]`;
      const own = [id, testid].find(s => s && only(s, n));
      // a repeated id or data-testid stays as a hint, but does not end the climb
      parts.unshift(own || CSS.escape(nameOf(n)) +
        (id || testid || [...classesOf(n)].slice(0, 2).map(c => '.' + CSS.escape(c)).join('')) + place(n));
      if (only(parts.join(' > '), e)) break;
    }
    return parts.join(' > ');
  };
  const visible = color => !/^rgba\(.*, 0\)$|\/ 0\)$/.test(color);
  // a box a person can see (a card, a banner) even though it has no text of its own
  const painted = st => visible(st.backgroundColor) || st.backgroundImage !== 'none' || (st.boxShadow.match(/[a-z]+\([^)]*\)/g) || []).some(visible) ||
    ['Top', 'Right', 'Bottom', 'Left'].some(k => parseFloat(st[`border${k}Width`]) > 0 && visible(st[`border${k}Color`]));
  const LIMIT = 1500, main = [], boxes = [];
  for (const e of document.body.querySelectorAll('*')) {
    const r = e.getBoundingClientRect(), st = getComputedStyle(e);
    if (r.width < 4 || r.height < 4 || st.visibility === 'hidden' || st.display === 'none' || st.opacity === '0') continue;
    const own = [...e.childNodes].some(c => c.nodeType === 3 && c.textContent.trim());
    const control = Element.prototype.matches.call(e, 'a,button,input,select,textarea,img,svg,video,canvas,table,[role=button],h1,h2,h3');
    const known = own || control || attr(e, 'id') || attr(e, 'data-testid');
    if (!known && (boxes.length >= LIMIT || !painted(st))) continue;
    if (r.width * r.height > innerWidth * innerHeight * 0.4) continue;
    (known ? main : boxes).push([e, r]);
    if (main.length >= LIMIT) break;
  }
  // painted boxes only use the room that is left, so they never push out text and controls
  return [...main, ...boxes].slice(0, LIMIT).map(([e, r]) => {
    const text = (e.innerText || attr(e, 'aria-label') || attr(e, 'alt') || attr(e, 'placeholder')).trim().slice(0, 120);
    return {sel: sel(e), tag: nameOf(e).toLowerCase(), text, x: r.left + scrollX, y: r.top + scrollY, w: r.width, h: r.height};
  });
}"""


def shoot(pg, pages, viewport, full=True, alias=None):
    """今の画面を撮る。縦に長いページは、Pages.add が何枚かに分ける。"""
    from PIL import Image
    scale = VIEWPORTS[viewport][2]
    if getattr(pages, "policy", None):
        no_leak(pages.policy)
    if full:      # 遅れて読み込む画像を出し切る
        pg.evaluate("async () => { for (let y = 0; y < Math.min(document.body.scrollHeight, 40000); y += innerHeight) { scrollTo(0, y); await new Promise(r => setTimeout(r, 60)); } scrollTo(0, 0); }")
    pg.wait_for_timeout(300)
    els = pg.evaluate(ELEMENTS_JS)
    offset = 0 if full else pg.evaluate("scrollY")
    cut = False
    if full:
        width, height = pg.evaluate("[document.documentElement.scrollWidth, document.documentElement.scrollHeight]")
        if width > 4000:
            fail(f"ページの幅が広すぎます（{width}px。上限 4000px）")
        height = min(height, MAX_PIXELS // (width * scale * scale))       # also bound the pixels after device scaling
        if height > 30000:
            cut = True
            print(f"注意: 高さ {height}px のうち、上から 30000px だけ撮りました", file=sys.stderr)
            height = 30000
        img = Image.new("RGB", (width * scale, height * scale), "white")
        for top in range(0, height, 4000):      # 一度に撮ると長いページは絵が崩れるので、分けて撮って貼る
            clip = {"x": 0, "y": top, "width": width, "height": min(4000, height - top)}
            part = Image.open(io.BytesIO(pg.screenshot(full_page=True, clip=clip, animations="disabled")))
            img.paste(part, (0, top * scale))
    else:
        img = Image.open(io.BytesIO(pg.screenshot(animations="disabled")))
        width, height = img.width / scale, img.height / scale
    url, shapes = safe_url(pg.url), []
    if alias:                       # pages served from a temporary local server are recorded under their file path
        url = url.replace(alias[0], alias[1], 1)
    for e in els:
        y = e["y"] - offset
        if y + e["h"] <= 0 or y >= height or e["x"] >= width:
            continue
        shapes.append({"shape_id": e["sel"], "name": e["tag"], "text": e["text"], "part": f"{url} [{viewport}]",
                       "box": [max(e["x"], 0) / width, max(y, 0) / height, min(e["x"] + e["w"], width) / width, min(y + e["h"], height) / height]})
    if cut:      # 撮れていない範囲があることを、赤入れする人にも見えるようにする
        from PIL import ImageDraw, ImageFont
        d = ImageDraw.Draw(img)
        d.rectangle([0, img.height - 90 * scale, img.width, img.height], fill="#e5342b")
        d.text((20 * scale, img.height - 62 * scale), "ここから下は撮れていません / not captured below", fill="white", font=label_font(32 * scale))
    pages.add(img, [], shapes)


def profile_dir(profile):
    if not re.fullmatch(r"[\w-]{1,40}", profile or ""):
        fail("プロファイル名は英数字とハイフンにしてください")
    return state() / "profiles" / profile


def guard(ctx, policy):
    """Apply the network policy to every request of the context, and record redirects that slipped past routing."""
    def route(r):
        url = r.request.url
        if r.request.is_navigation_request() and GOOGLE.match(url):
            policy.leaked.append((url, "Google document"))
            return r.abort("blockedbyclient")
        if not policy.note(url):
            return r.abort("blockedbyclient")
        if not url.startswith(("http://", "https://")):
            return r.continue_()
        # The browser follows a redirect without asking this route again. So walk the redirect chain here first, checking
        # each hop before connecting to it, and give the browser the first answer only when every hop is allowed.
        # (If a server answers differently the second time, the request observer below still discards the capture.)
        try:
            resp = r.fetch(max_redirects=0)
            hop, nxt = url, resp
            for _ in range(10):
                loc = nxt.headers.get("location")
                if not (300 <= nxt.status < 400 and loc):
                    break
                hop = urljoin(hop, loc)
                ok, why = policy.check(hop)
                if not ok:
                    policy.leaked.append((hop, why))       # refused before connecting; the capture is still discarded
                    return r.abort("blockedbyclient")
                # a plain GET with the context's cookies only: the first request's headers (Authorization) and body stay behind
                nxt = ctx.request.get(hop, max_redirects=0)
            else:
                return r.abort("failed")
        except Exception:
            return r.abort("failed")
        r.fulfill(response=resp)

    def redirected(req):
        # Playwright routes only the first URL of a redirect chain, so a redirect hop is checked after the fact
        if req.redirected_from:
            ok, why = policy.check(req.url)
            if not ok:
                policy.leaked.append((req.url, why))

    def socket(ws):
        if policy.note(ws.url):
            ws.connect_to_server()
        else:
            ws.close()
    ctx.route("**/*", route)
    ctx.route_web_socket("**/*", socket)
    ctx.on("request", redirected)


def no_leak(policy):
    if policy.leaked:
        url, why = policy.leaked[0]
        fail(f"許可していない宛先へリダイレクトされたので撮影をやめました: {safe_url(url)}（{why}）")


def browser_context(p, viewport, profile, policy):
    """A browser context. The signed-in profile is used only when the user asked for it with --profile."""
    vw, vh, scale, mobile = VIEWPORTS[viewport]
    opts = {"viewport": {"width": vw, "height": vh}, "device_scale_factor": scale, "is_mobile": mobile, "has_touch": mobile,
            "service_workers": "block", "accept_downloads": False}
    if profile:
        ctx = launch(p, profile_dir(profile), **opts)
        close = ctx.close
    else:
        browser = launch(p)
        ctx, close = browser.new_context(**opts), browser.close
    guard(ctx, policy)
    return ctx, close


@contextlib.contextmanager
def folder_server(folder):
    """Serve one folder on 127.0.0.1 at a random port, for capturing local HTML without file: URLs.
    Only regular files whose real path stays inside the folder are served; hidden files and folders (.git, .env) are not."""
    handler = functools.partial(Quiet, directory=str(Path(folder).resolve()))
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}"
    finally:
        srv.shutdown()
        srv.server_close()


# What a local page may load from its folder. Documents and data files (.md, .txt, .pdf, .csv, .json, .env ...) are not served.
WEB_ASSETS = {".html", ".htm", ".css", ".js", ".mjs", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".svg", ".ico",
              ".woff", ".woff2", ".ttf", ".otf", ".mp4", ".webm"}


class Quiet(http.server.SimpleHTTPRequestHandler):
    # Windows takes other types from its registry, where .js can be plain text, and a browser does not run that as a module
    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map, ".html": "text/html", ".htm": "text/html", ".css": "text/css",
                      ".js": "text/javascript", ".mjs": "text/javascript", ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg",
                      ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp", ".avif": "image/avif", ".ico": "image/x-icon",
                      ".woff": "font/woff", ".woff2": "font/woff2", ".ttf": "font/ttf", ".otf": "font/otf", ".mp4": "video/mp4", ".webm": "video/webm"}

    def log_message(self, *a):
        pass

    def allowed(self):
        root = Path(self.directory)
        p = Path(self.translate_path(self.path))
        if not p.is_relative_to(root) or any(x.startswith(".") for x in p.relative_to(root).parts):
            return None
        real = p.resolve()
        if not real.is_relative_to(root) or any(x.startswith(".") for x in real.relative_to(root).parts):
            return None
        if not real.is_file() or real.suffix.lower() not in WEB_ASSETS:
            return None
        return real

    def send_head(self):
        if self.allowed() is None:
            self.send_error(404)
            return None
        return super().send_head()

    def list_directory(self, path):
        self.send_error(404)


LOCAL_MSG = "手元か社内のアドレスです（{}）。自分の dev サーバーを撮るなら --allow-local を付けてください"


def web(pages, urls, viewports=("desktop",), steps=None, profile=None, allow_local=(), alias=None, named_local=False):
    """URL を順に撮る。steps があれば、その操作の途中の画面を撮る。
    named_local: the user passed --allow-local, so a local URL they named is allowed (its exact host:port only)."""
    from playwright.sync_api import Error as PlaywrightError, sync_playwright
    from .netpolicy import Policy
    policy = Policy(allow_local)
    for u in urls:
        if named_local:
            policy.allow_target(u)
        elif not alias and policy.is_local_url(u):
            fail(LOCAL_MSG.format(safe_url(u)))
    pages.policy = policy

    def goto(pg, url):
        if GOOGLE.match(url):
            fail(GOOGLE_MSG)
        if not policy.check(url)[0]:
            fail(f"この URL は撮れません（{policy.check(url)[1]}）: {safe_url(url)}")
        try:
            pg.goto(url, wait_until="load", timeout=60000)
        except Exception as e:
            if policy.refused:
                fail(f"許可していない宛先へ移動しようとしたので撮影をやめました: {safe_url(policy.refused[-1][0])}（{policy.refused[-1][1]}）")
            fail(f"ページを開けません: {safe_url(url)}（{reason(e)}）")
        try:
            pg.wait_for_load_state("networkidle", timeout=5000)
        except Exception:
            pass
        no_leak(policy)

    with sync_playwright() as p:
        for viewport in viewports:
            ctx, close = browser_context(p, viewport, profile, policy)
            try:
                pg = ctx.new_page()
                for url in urls:
                    goto(pg, url)
                    if not steps:
                        shoot(pg, pages, viewport, alias=alias)
                for n, s in enumerate(steps or [], 1):
                    (op, v), = ((k, v) for k, v in s.items() if k != "full")
                    try:
                        if op == "goto":
                            goto(pg, v)
                        elif op == "click":
                            pg.click(v, timeout=15000)
                        elif op == "fill":
                            pg.fill(v[0], v[1], timeout=15000)
                        elif op == "press":
                            pg.keyboard.press(v)
                        elif op == "wait":
                            pg.wait_for_timeout(v) if isinstance(v, int) else pg.wait_for_selector(v, timeout=30000)
                        elif op == "shot":
                            shoot(pg, pages, viewport, full=s.get("full", False), alias=alias)
                        else:
                            fail(f"steps の操作が分かりません: {op}")
                    except PlaywrightError as e:
                        fail(f"steps の {n} 番目（{op}）が失敗しました（{reason(e)}）")
                    no_leak(policy)
                no_leak(policy)
            finally:
                close()
    if policy.refused:
        print(f"注意: 許可していない宛先への読み込みを {len(policy.refused)} 件止めました（例: {safe_url(policy.refused[0][0])}）", file=sys.stderr)


def login(url, profile, named_local=False):
    """画面を出してログインしてもらう。ウィンドウを閉じるとログイン状態が保存される。"""
    from playwright.sync_api import Error as PlaywrightError, sync_playwright
    from .netpolicy import Policy
    policy = Policy()
    if named_local:
        policy.allow_target(url)
    elif policy.is_local_url(url):
        fail(LOCAL_MSG.format(safe_url(url)))
    with sync_playwright() as p:
        ctx = launch(p, profile_dir(profile), headless=False, no_viewport=True, service_workers="block", accept_downloads=False)
        guard(ctx, policy)
        pg = ctx.pages[0] if ctx.pages else ctx.new_page()
        try:
            pg.goto(url)
        except PlaywrightError as e:
            fail(f"ページを開けません: {safe_url(url)}（{reason(e)}）")
        ctx.wait_for_event("close", timeout=0)


# ---------- ネイティブアプリ ----------

def mac_only(what):
    if sys.platform != "darwin":
        fail(f"{what} は macOS だけで使えます")


def mac_windows():
    mac_only("ウィンドウの撮影")
    import Quartz
    infos = Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements, Quartz.kCGNullWindowID)
    out = []
    for w in infos:
        b = w.get("kCGWindowBounds", {})
        if w.get("kCGWindowLayer", 1) == 0 and b.get("Width", 0) > 100 and b.get("Height", 0) > 100:
            out.append({"id": int(w["kCGWindowNumber"]), "app": str(w.get("kCGWindowOwnerName", "")), "title": str(w.get("kCGWindowName", "")),
                        "w": int(b["Width"]), "h": int(b["Height"])})
    return out


def mac(pages, app, title=None, window_id=None):
    """指定したアプリのウィンドウ1枚だけを撮る（画面全体は撮らない）。"""
    mac_only("--mac")
    import Quartz
    if (Quartz.CGSessionCopyCurrentDictionary() or {}).get("CGSSessionScreenIsLocked"):
        fail("Mac の画面がロックされているので撮れません。ロックを解除してから撮ってください")
    wins = [w for w in mac_windows() if app.lower() in w["app"].lower() and (not title or title.lower() in w["title"].lower())
            and (not window_id or w["id"] == window_id)]
    if not wins:
        fail(f"ウィンドウがありません: {app}（damedashi windows で確認。最小化や別の操作スペースにあると撮れません）")
    if len(wins) > 1:      # 別の私的な画面を撮らないように、勝手に選ばない
        listed = "\n".join(f"  --window-id {w['id']}  {w['w']}x{w['h']}  {w['title']}" for w in wins)
        fail(f"ウィンドウが複数あります。1つ指定してください\n{listed}")
    win = wins[0]
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "w.png"
        run(["screencapture", "-x", "-o", f"-l{win['id']}", str(f)])
        if not f.exists():
            fail("撮れませんでした。画面収録の許可を確認してください")
        pages.add(f)
    print(f"撮影: {win['app']}「{win['title']}」", file=sys.stderr)


def android(pages, serial=None):
    adb = ["adb"] + (["-s", serial] if serial else [])
    r = subprocess.run(adb + ["exec-out", "screencap", "-p"], capture_output=True, timeout=60)
    if r.returncode or not r.stdout.startswith(b"\x89PNG"):
        fail(f"Android の画面を撮れません: {r.stderr.decode(errors='ignore')[-300:]}")
    from PIL import Image
    img, shapes = Image.open(io.BytesIO(r.stdout)), []
    dump = "/sdcard/damedashi-ui.xml"
    if subprocess.run(adb + ["shell", "uiautomator", "dump", dump], capture_output=True, timeout=60).returncode == 0:
        xml = subprocess.run(adb + ["exec-out", "cat", dump], capture_output=True, timeout=60).stdout
        subprocess.run(adb + ["shell", "rm", "-f", dump], capture_output=True, timeout=30)
        try:
            for n in ET.fromstring(xml).iter("node"):
                m = re.fullmatch(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", n.get("bounds", ""))
                label = n.get("text") or n.get("content-desc") or ""
                if m and (label or n.get("resource-id")):
                    x1, y1, x2, y2 = map(int, m.groups())
                    shapes.append({"shape_id": n.get("resource-id") or "", "name": n.get("class", ""), "text": label[:120], "part": n.get("package", ""),
                                   "box": [x1 / img.width, y1 / img.height, x2 / img.width, y2 / img.height]})
        except ET.ParseError:
            print("注意: 画面の部品は取得できませんでした", file=sys.stderr)
    pages.add(img, [], shapes)


def ios_sim(pages):
    mac_only("--ios-sim")
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "s.png"
        run(["xcrun", "simctl", "io", "booted", "screenshot", str(f)], timeout=60)
        pages.add(f)


# ---------- ファイル・URL の振り分け ----------

def natural(p):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", p.name)]


def add_source(pages, source, viewports, profile, forced_kind=None, named_local=False):
    """1つの入力を撮って、種類（slide/doc/web/app）を返す。"""
    if source.startswith(("http://", "https://")):
        if GOOGLE.match(source):
            fail(GOOGLE_MSG)
        web(pages, [source], viewports, profile=profile, named_local=named_local)
        return "web"
    if Path(source).is_symlink():
        fail(f"シンボリックリンクは受け付けません。実体のファイルを渡してください: {source}")
    path = Path(source).resolve()
    if not path.exists():
        fail(f"ファイルがありません: {source}")
    ext = path.suffix.lower()
    if path.is_dir():
        imgs = sorted((p for p in path.iterdir() if p.suffix.lower() in IMAGES), key=natural)
        if not imgs:
            fail(f"画像がありません: {path}")
        for p in imgs:
            if p.is_symlink():
                fail(f"シンボリックリンクは受け付けません: {p}")
            side = read_json(p.with_suffix(".json"), {})
            pages.add(p, side.get("text"), side.get("shapes"))
        kind = read_json(path / "kind.json", "app")       # written by `damedashi shot`: a plain string, or {"v": 1, "kind": ...}
        return kind.get("kind", "app") if isinstance(kind, dict) else kind
    if ext in IMAGES:
        pages.add(path)
        return "app"
    if ext in (".html", ".htm"):
        if not path.is_file():
            fail(f"通常のファイルではありません: {path}")
        with folder_server(path.parent) as base:
            url = f"{base}/{path.name}"
            web(pages, [url], viewports, profile=profile, allow_local=[("127.0.0.1", int(base.rsplit(":", 1)[1]))], alias=(base, path.parent.as_uri()))
        return "web"
    if not path.is_file():
        fail(f"通常のファイルではありません: {path}")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:      # LibreOffice may still hold its profile on Windows
        if ext == ".pdf":
            add_pdf(pages, path)
            from PIL import Image
            with Image.open(pages.dir / "p001.png") as first:
                return "slide" if first.width > first.height else "doc"
        if ext in SLIDES:
            add_pdf(pages, office_pdf(path, d), pptx_shapes(path) if ext == ".pptx" else None)
            return "slide"
        if ext in OFFICE:
            add_pdf(pages, office_pdf(path, d))
            return "doc"
        if ext in (".md", ".markdown"):
            add_pdf(pages, markdown_pdf(path, d))
            return "doc"
    fail(f"対応していない形式です: {ext}")

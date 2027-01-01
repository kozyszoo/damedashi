"""Turn a submitted review into out/review.json, out/review.md and images for the agent.

The browser sends only coordinates and text. Every image the agent sees (annotated pages, crops) is drawn here from the
original capture, so nothing the browser uploads ends up as a file.

Order of writes for a submission:
  1. validate the whole body (nothing is written if it fails; the saved draft stays as it was)
  2. build the new output in a temporary folder next to out/
  3. move the old out/ aside, move the new one into place, delete the old one
  4. write submitted.json last
An out/ without submitted.json is a leftover from an interrupted submission and is replaced. If any step fails, the
previous out/ is put back and submitted.json is not left behind. The saved draft is never changed by a submission.
"""
import math
import re
import secrets
import shutil
import time
from pathlib import Path

from . import store
from .i18n import t

LONG = 1568
TYPES = ("rect", "arrow", "text", "page")
MAX_NOTES = 500
MAX_TEXT = 4000
VIEW = re.compile(r"p\d{3}_y\d+\.png")


def png_size(path):
    b = Path(path).read_bytes()[:24]
    if b[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    return int.from_bytes(b[16:20], "big"), int.from_bytes(b[20:24], "big")


def hits(items, box, limit):
    """Elements that overlap the note's area, largest overlap first."""
    found = []
    for it in items:
        b = it["box"]
        ix = max(0, min(b[2], box[2]) - max(b[0], box[0]))
        iy = max(0, min(b[3], box[3]) - max(b[1], box[1]))
        area = (b[2] - b[0]) * (b[3] - b[1])
        if ix * iy > 0 and area > 0:
            found.append((ix * iy / area + ix * iy / max((box[2] - box[0]) * (box[3] - box[1]), 1e-9), it))
    return [it for _, it in sorted(found, key=lambda f: -f[0])[:limit]]


def _text(v, limit, name):
    if v is None:
        return ""
    if not isinstance(v, str):
        raise ValueError(f"{name} must be text")
    if len(v) > limit:
        raise ValueError(f"{name} is too long")
    return v


def _num(v, name, lo, hi):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not lo <= v <= hi:
        raise ValueError(f"{name} is out of range")
    return float(v)


def validate(rdir, body):
    """Check and normalise a submission. Returns (notes, ok_pages, verdicts, overall, sizes). Raises ValueError."""
    meta = store.read_json(rdir / "meta.json")
    pages = int(meta["pages"])
    if not isinstance(body, dict):
        raise ValueError("body must be an object")
    raw = body.get("annotations")
    if not isinstance(raw, list) or len(raw) > MAX_NOTES:
        raise ValueError("annotations must be a list of at most 500 notes")
    sizes, notes, seen, reopened = {}, [], set(), set()
    prev = store.previous(rdir)
    prev_ids = {a["id"] for a in prev["annotations"]} if prev else set()
    for a in raw:
        if not isinstance(a, dict):
            raise ValueError("each note must be an object")
        nid, page = a.get("id"), a.get("page")
        if isinstance(nid, bool) or not isinstance(nid, int) or not 0 < nid < 100000 or nid in seen:
            raise ValueError("note ids must be unique positive integers")
        if isinstance(page, bool) or not isinstance(page, int) or not 1 <= page <= pages:
            raise ValueError("page is out of range")
        if a.get("type") not in TYPES:
            raise ValueError("unknown note type")
        seen.add(nid)
        n = {"id": nid, "page": page, "type": a["type"], "comment": _text(a.get("comment"), MAX_TEXT, "comment"),
             "category": _text(a.get("category"), 80, "category"), "priority": "nice" if a.get("priority") == "nice" else "must"}
        if a.get("always") is True:
            n["always"] = True
        if a.get("reopen_of") is not None:
            r = a["reopen_of"]
            if isinstance(r, bool) or not isinstance(r, int) or r not in prev_ids or r in reopened:
                raise ValueError("reopen_of must name one note of the previous round, once")
            reopened.add(r)
            n["reopen_of"] = r
        if a["type"] != "page":
            if page not in sizes:
                sizes[page] = png_size(rdir / "pages" / f"p{page:03d}.png")
            w, h = sizes[page]
            for k, lim in (("x1", w), ("x2", w), ("y1", h), ("y2", h)):
                n[k] = _num(a.get(k), k, -lim, 2 * lim)
        notes.append(n)
    ok_pages = body.get("ok_pages") or []
    if not isinstance(ok_pages, list) or any(isinstance(p, bool) or not isinstance(p, int) or not 1 <= p <= pages for p in ok_pages):
        raise ValueError("ok_pages is out of range")
    verdicts = body.get("verdicts") or {}
    if not isinstance(verdicts, dict) or any(str(k) not in {str(i) for i in prev_ids} or v not in ("ok", "ng") for k, v in verdicts.items()):
        raise ValueError("verdicts must name notes of the previous round with ok or ng")
    if {str(r) for r in reopened} != {k for k, v in verdicts.items() if v == "ng"}:
        raise ValueError("every note marked not fixed must be reopened once, and only those")
    overall = _text(body.get("overall"), MAX_TEXT, "overall")
    return notes, sorted(set(ok_pages)), {str(k): v for k, v in verdicts.items()}, overall, sizes


def label_font(size):
    from PIL import ImageFont
    return ImageFont.load_default(size=size)


def render(rdir, notes, out):
    """Draw numbers and marks on the original pages (no comment text), and crop around each note."""
    from PIL import Image, ImageDraw
    (out / "annotated").mkdir(parents=True)
    (out / "crops").mkdir()

    def shrink(img):
        k = min(1, LONG / max(img.size))
        return img if k == 1 else img.resize((max(1, round(img.width * k)), max(1, round(img.height * k))), Image.LANCZOS)

    red = (229, 52, 43)
    for n in sorted({a["page"] for a in notes if a["type"] != "page"}):
        with Image.open(rdir / "pages" / f"p{n:03d}.png") as im:
            src = im.convert("RGB")
        w, h = src.size
        s = max(w / LONG, .75)
        c = src.copy()
        d = ImageDraw.Draw(c)
        font = label_font(int(18 * s))
        mine = [a for a in notes if a["page"] == n and a["type"] != "page"]
        for a in mine:
            x1, y1, x2, y2 = a["x1"], a["y1"], a["x2"], a["y2"]
            if a["type"] == "rect":
                d.rectangle([min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)], outline=red, width=max(1, int(4 * s)))
            elif a["type"] == "arrow":
                g, hl = math.atan2(y2 - y1, x2 - x1), 22 * s
                d.line([x1, y1, x2, y2], fill=red, width=max(1, int(4 * s)))
                d.polygon([(x2, y2), (x2 - hl * math.cos(g - .45), y2 - hl * math.sin(g - .45)),
                           (x2 - hl * math.cos(g + .45), y2 - hl * math.sin(g + .45))], fill=red)
            elif a["type"] == "text":
                d.rectangle([x1, y1, x1 + 60 * s, y1 + 36 * s], fill=(255, 255, 255), outline=red, width=max(1, int(2 * s)))
            x, y, r = (min(x1, x2), min(y1, y2), 16 * s) if a["type"] == "rect" else (x1, y1, 16 * s)
            cx, cy = max(x, r), max(y - (r if a["type"] == "text" else 0), r)
            d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=red)
            d.text((cx, cy), str(a["id"]), fill=(255, 255, 255), font=font, anchor="mm")
        shrink(c).save(out / "annotated" / f"p{n:03d}.png")
        bands = []
        for a in sorted(mine, key=lambda a: min(a["y1"], a["y2"])):
            pad = 80 * s
            bx = ([a["x2"], a["y2"], a["x2"], a["y2"]] if a["type"] == "arrow" else
                  [min(a["x1"], a["x2"]), min(a["y1"], a["y2"]), max(a["x1"], a["x2"]) + (300 * s if a["type"] == "text" else 0),
                   max(a["y1"], a["y2"]) + (80 * s if a["type"] == "text" else 0)])
            left, top_ = min(max(bx[0] - pad, 0), w - 1), min(max(bx[1] - pad, 0), h - 1)
            right, bottom = max(min(bx[2] + pad, w), left + 1), max(min(bx[3] + pad, h), top_ + 1)
            shrink(src.crop((int(left), int(top_), int(right), int(bottom)))).save(out / "crops" / f"a{a['id']:03d}.png")
            if h > LONG:
                clamp = lambda y: int(round(max(0, min(y, h - LONG))))
                hh, starts = bottom - top_, []
                if hh <= LONG:
                    hit = next((y0 for y0 in bands if top_ >= y0 and top_ + hh <= y0 + LONG), None)
                    starts.append(hit if hit is not None else clamp(min(top_, max(top_ - 200, top_ + hh - LONG))))
                else:
                    y = top_
                    while y < top_ + hh:
                        starts.append(clamp(y))
                        y += LONG - 100
                a["views"] = []
                for y0 in dict.fromkeys(starts):
                    if y0 not in bands:
                        bands.append(y0)
                        shrink(c.crop((0, y0, w, y0 + LONG))).save(out / "annotated" / f"p{n:03d}_y{y0}.png")
                    a["views"].append(f"p{n:03d}_y{y0}.png")


def locate(rdir, notes, sizes):
    """Attach the text and elements found under each note."""
    el = store.read_json(rdir / "elements.json", {"text": [], "shapes": []})
    for a in notes:
        if a["type"] == "page":
            continue
        w, h = sizes[a["page"]]
        x1, y1, x2, y2 = a["x1"], a["y1"], a["x2"], a["y2"]
        if a["type"] == "arrow":
            box = [(x2 - 30) / w, (y2 - 30) / h, (x2 + 30) / w, (y2 + 30) / h]
        elif a["type"] == "text":
            box = [(x1 - 30) / w, (y1 - 30) / h, (x1 + 200) / w, (y1 + 60) / h]
        else:
            box = [min(x1, x2) / w, min(y1, y2) / h, max(x1, x2) / w, max(y1, y2) / h]
        i = a["page"] - 1
        a["near_text"] = [x["text"] for x in hits(el["text"][i], box, 6)] if i < len(el["text"]) else []
        a["near_shapes"] = [{k: x.get(k, "") for k in ("shape_id", "name", "text", "part")} for x in hits(el["shapes"][i], box, 3)] if i < len(el["shapes"]) else []


def submit(rdir, body):
    rdir = Path(rdir)
    notes, ok_pages, verdicts, overall, sizes = validate(rdir, body)
    meta = store.read_json(rdir / "meta.json")
    tmp = rdir / f".out.new-{secrets.token_hex(4)}"
    out, old = rdir / "out", rdir / f".out.old-{secrets.token_hex(4)}"
    placed = False
    try:
        render(rdir, notes, tmp)
        locate(rdir, notes, sizes)
        prev = store.previous(rdir)
        result = {"v": 1, "origin": "self", "prev_round": int(prev["dir"].name[1:]) if prev else None, "source": meta["source"],
                  "kind": meta["kind"], "round": meta["round"], "pages": meta["pages"], "submitted_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                  "annotations": notes, "ok_pages": ok_pages, "previous_verdicts": verdicts, "overall": overall}
        store.write_json(tmp / "review.json", result)
        (tmp / "review.md").write_text(report(rdir, result), encoding="utf-8")
        if out.is_symlink():
            raise ValueError("out is a symbolic link")
        if out.exists():
            store.steady(lambda: out.rename(old))            # an out/ without submitted.json is a leftover of an interrupted submission
        store.steady(lambda: tmp.rename(out))
        placed = True
        # the saved draft is kept as it was; submitted.json is the last write and makes the round final
        store.write_json(rdir / "submitted.json", {"at": result["submitted_at"], "annotations": len(notes)})
    except BaseException:
        (rdir / "submitted.json").unlink(missing_ok=True)
        if placed:
            store.steady(lambda: out.rename(tmp))      # moved away first: a file that is open cannot be deleted on Windows
        if old.exists():
            store.steady(lambda: old.rename(out))
        raise
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    for leftover in rdir.glob(".out.old-*"):          # only after the submission is final
        shutil.rmtree(leftover, ignore_errors=True)
    return result


def _line(value):
    """Captured text on one line, so that it cannot start a heading or a list item of its own in review.md."""
    return " ".join(str(value).splitlines())


def report(rdir, r, lang=None):
    tr = lambda k, **kw: t(k, lang, **kw)
    none = tr("md.none")
    reviewed = set(r["ok_pages"]) | {a["page"] for a in r["annotations"]}
    unseen = [p for p in range(1, r["pages"] + 1) if p not in reviewed]
    lines = [f"# {tr('md.title', round=r['round'])}", "", tr("md.guard"), "", tr("md.captured"), "", f"- {tr('md.source')}: {_line(r['source'])}", f"- {tr('md.count', n=len(r['annotations']))}",
             f"- {tr('md.ok_pages')}: {r['ok_pages'] or none}", f"- {tr('md.unseen')}: {unseen or none}",
             f"- {tr('md.overall')}: {r['overall'] or none}", ""]
    for a in sorted(r["annotations"], key=lambda a: (a["page"], a["id"])):
        tags = [tr("md.page", page=a["page"]), tr(f"md.type.{a['type']}"), *([a["category"]] if a.get("category") else []),
                tr("md.nice") if a.get("priority") == "nice" else tr("md.must")]
        tags += [tr("md.always")] if a.get("always") else []
        tags += [tr("md.reopen")] if a.get("reopen_of") else []
        lines.append(f"## #{a['id']}（{'・'.join(tags)}）")
        lines.append(f"- {tr('md.comment')}: {a.get('comment') or tr('md.nocomment')}")
        if a["type"] != "page":
            lines.append(f"- {tr('md.pos')}: ({a['x1']:.0f}, {a['y1']:.0f}) → ({a['x2']:.0f}, {a['y2']:.0f})")
            if a.get("near_text"):
                lines.append(f"- {tr('md.near_text')}: {_line(' / '.join(a['near_text']))}")
            for s in a.get("near_shapes", []):
                lines.append(f"- {tr('md.element')}: id={_line(s['shape_id'])} name={_line(s['name'])} ({_line(s['part'])}) {' '.join(str(s['text']).split())[:60]}")
            views = [v for v in a.get("views") or [] if VIEW.fullmatch(str(v))]
            if views:
                lines.append(f"- {tr('md.long')}: {' , '.join(f'{rdir}/out/annotated/{v}' for v in views)}（{tr('md.long_whole', page=a['page'])}）")
                lines.append(f"- {tr('md.long_y')}")
                lines.append(f"- {tr('md.crop')}: {rdir}/out/crops/a{a['id']:03d}.png")
            else:
                lines.append(f"- {tr('md.images')}: {rdir}/out/annotated/p{a['page']:03d}.png , {rdir}/out/crops/a{a['id']:03d}.png")
        lines.append("")
    if r["previous_verdicts"]:
        v = r["previous_verdicts"]
        lines += [f"## {tr('md.prev')}", f"- {tr('md.fixed')}: {[k for k, x in v.items() if x == 'ok']}",
                  f"- {tr('md.still')}: {[k for k, x in v.items() if x == 'ng']}", ""]
    return "\n".join(lines)


def check_draft(d, need_client=True):
    """A draft is the screen's own state; check only what the server relies on."""
    if not isinstance(d, dict):
        raise ValueError("draft must be an object")
    if not d and not need_client:
        return
    if not isinstance(d.get("client"), str) or not 0 < len(d["client"]) <= 40:
        raise ValueError("draft.client must be a short text")
    if isinstance(d.get("seq"), bool) or not isinstance(d.get("seq"), int) or not 0 <= d["seq"] < 10**9:
        raise ValueError("draft.seq must be a non-negative integer")
    if not isinstance(d.get("base", ""), str) or len(d.get("base", "")) > 100:
        raise ValueError("draft.base must be a short text")
    if not need_client:
        return                         # the draft sent with a submission only marks the client and its counter
    if not isinstance(d.get("anns"), list) or len(d["anns"]) > MAX_NOTES or not all(isinstance(a, dict) for a in d["anns"]):
        raise ValueError("draft.anns must be a list of at most 500 notes")
    if not isinstance(d.get("ok"), list) or not isinstance(d.get("verdicts"), dict) or not isinstance(d.get("overall", ""), str):
        raise ValueError("draft.ok, draft.verdicts and draft.overall are required")
    if isinstance(d.get("nextId"), bool) or not isinstance(d.get("nextId"), int) or not 0 < d["nextId"] < 100000:
        raise ValueError("draft.nextId must be a positive integer")


def stale(rdir, body):
    """Do not let another device or an old request overwrite a newer draft."""
    cur = store.read_json(Path(rdir) / "draft.json")
    if not cur:
        return False
    if cur.get("client") == body.get("client"):
        return (body.get("seq") or 0) <= (cur.get("seq") or 0)
    return body.get("base") != f"{cur.get('client')}:{cur.get('seq')}"

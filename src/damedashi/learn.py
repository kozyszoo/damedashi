"""Record how each note was handled, and rebuild the fix rules learned from the notes. Standard library only.

  damedashi learn template <round dir> [--output F]   write a resolution.json skeleton (printed without --output)
  damedashi learn record <round dir> <json>     record and learn (page_kinds.json splits a request that mixes documents and screens)
  damedashi learn list [--kind K]               rules and counts
  damedashi learn retire <R id> --reason "..."  stop a rule that was learned by mistake
  damedashi learn merge <keep R> <drop R>       merge two rules with the same meaning
  damedashi learn build [--kind K] [--force]    rebuild SKILL.md

Rules live in <rules_dir>/<slide|doc|ui>-fix-rules/ (rules_dir defaults to <data home>/rules). SKILL.md there is generated;
an existing SKILL.md that damedashi did not generate is not overwritten without --force.
"""
import argparse
import contextlib, json, re, sys, time
from pathlib import Path

from . import config, store

MARK = "<!-- damedashi:generated -->"
FORCE = False


def die(msg):
    sys.exit(f"damedashi learn: {msg}")


GROUPS = {"slide": ("slide-fix-rules", "スライド", "スライド・パワポ（pptx、Google スライド、Slidev、Marp、HTML スライド）を新しく作る・直す前に必ず読む", "「スライドを作って」「パワポを作って」「資料を直して」"),
          "doc": ("doc-fix-rules", "文書", "文書（レポート、提案書、手順書、Markdown、Word、Google ドキュメント、A4 資料）を新しく作る・直す前に必ず読む", "「レポートを書いて」「提案書を作って」「文書を直して」"),
          "ui": ("ui-fix-rules", "画面", "Web ページ・Web アプリ・スマホや Mac のアプリの画面を新しく作る・直す前に必ず読む", "「画面を作って」「Web ページを作って」「アプリの UI を直して」")}
KIND = {"slide": "slide", "doc": "doc", "web": "ui", "app": "ui", "ui": "ui"}
ROOT = RULES = LOG = None
GROUP = "slide"


def use(kind):
    global ROOT, RULES, LOG, GROUP
    GROUP = KIND[kind]
    ROOT = config.current().rules / GROUPS[GROUP][0]
    RULES, LOG = ROOT / "data/rules.json", ROOT / "data/feedback-log.jsonl"
ACTIONS = ("fixed", "declined", "asked", "keep")


def read(path, default):
    return json.loads(Path(path).read_text(encoding="utf-8")) if Path(path).exists() else default


def read_filled(path):
    """The resolution file a person or an agent filled in. Windows editors and PowerShell's > may save it as UTF-16 or with a byte order mark."""
    p = Path(path)
    if not p.exists():
        return None
    raw = p.read_bytes()
    return json.loads(raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"))


def write(path, text):
    tmp = Path(str(path) + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    store.steady(lambda: tmp.replace(path))


def log_rows():
    if not LOG.exists():
        return []
    return [json.loads(l) for l in LOG.read_text(encoding="utf-8").splitlines() if l.strip()]


def stats(rule_id, rows):
    """同じ指摘の直し残し（reopen）は回数に入れない。"""
    rows = [r for r in rows if r.get("origin") in (None, "self")]      # only the owner's own reviews count
    mine = [r for r in rows if r.get("rule") == rule_id and not r.get("reopen")]
    return {"count": len(mine), "decks": len({r["deck"] for r in mine}),
            "reviews": len({(r["deck"], r["round"]) for r in mine}),
            "always": any(r.get("always") for r in mine),
            "misses": sum(1 for r in rows if r.get("rule") == rule_id and r.get("reopen")),
            "last": max((r["date"] for r in mine), default="")}


def level(rule, s):
    if rule.get("retired") or rule.get("merged_into"):
        return "停止"
    return "確定" if s["always"] or s["reviews"] >= 2 else "候補"


def build(rules, rows):
    groups = {"確定": [], "候補": []}
    for r in rules:
        s = stats(r["id"], rows)
        lv = level(r, s)
        if lv in groups and s["count"]:
            groups[lv].append((r, s))
    name, label, when, say = GROUPS[GROUP]
    out = ["---", f"name: {name}",
           f"description: {when}、本人の過去のレビュー指摘から作った直し方の決まり。{say}で使う。damedashi のレビュー後に自動で更新される。",
           "---", "", f"# {label}の直し方の決まり（指摘から学習）", "",
           MARK, "<!-- このファイルは damedashi learn が作り直す。手で直すなら manual.md か damedashi learn retire / merge を使う -->", "",
           f"最終更新 {time.strftime('%Y-%m-%d')}。レビュー記録 {len(rows)} 件。", "",
           "## 使い方", "",
           "1. 作る前に「確定」を読み、最初から守る。",
           "2. 作った後、画像にして「確定」の項目を1つずつ照らし合わせる。違反は直してから見せる。",
           "3. 「候補」は1回だけ言われたこと。同じ場面なら気を付ける。",
           "4. ほかのスキルの決まりと食い違うときは、本人の指摘であるこちらを優先する。今回の依頼文はさらに優先。",
           "5. 同じフォルダに `manual.md` があれば、それも読む（手で書いた決まり）。",
           "6. `core.md` があれば、確定の決まりを一般化した要点。作業の始めに読む。確定が増えたら core.md へ一般化して足し、先頭の covers に番号を足す。", ""]
    for name in ("確定", "候補"):
        out += [f"## {name}", ""]
        if not groups[name]:
            out += ["まだ無し。", ""]
            continue
        cats = {}
        for r, s in groups[name]:
            cats.setdefault(r["category"], []).append((r, s))
        for cat in sorted(cats):
            out += [f"### {cat}", ""]
            for r, s in sorted(cats[cat], key=lambda t: -t[1]["count"]):
                note = f"{s['count']}回・{s['decks']}資料・最後 {s['last']}"
                if s["misses"]:
                    note += f"・直し残し {s['misses']}回"
                if name == "確定" and s["reviews"] >= 3:
                    note += "・繰り返し（機械で検査できるなら lint へ足す）"
                out.append(f"- **{r['id']}** {r['text']}（{note}）")
            out.append("")
    check_skill()
    write(ROOT / "SKILL.md", "\n".join(out))
    res = {k: len(v) for k, v in groups.items()}
    res["要点に未反映"] = [r["id"] for r, s in groups["確定"] if r["id"] not in core_covers()]
    return res


def core_covers():
    """core.md の先頭 <!-- covers: R001 R002 --> にある、要点へ一般化済みの決まりの番号"""
    m = re.search(r"<!--\s*covers:([^>]*)-->", (ROOT / "core.md").read_text(encoding="utf-8") if (ROOT / "core.md").exists() else "")
    return set(m.group(1).split()) if m else set()


def check_skill():
    """Refuse before anything is written when SKILL.md of the current group was not generated by damedashi."""
    skill = ROOT / "SKILL.md"
    if skill.exists() and not FORCE and MARK not in skill.read_text(encoding="utf-8")[:2000]:
        die(f"{skill} was not generated by damedashi. Add --force to overwrite it")


def own_review(rdir):
    if not (rdir / "submitted.json").exists():
        die("この回は送信が確定していません（submitted.json がありません）")
    res = read(rdir / "out/review.json", None) or die("review.json がありません（未送信）")
    if res.get("origin") not in (None, "self"):
        die("この回は本人以外のレビュー（共有・会議）です。damedashi v0.1 では学習に使えません")
    return res


def template(rdir, output=None):
    res = own_review(rdir)
    meta = read(rdir / "meta.json", {})
    pk = page_kinds(rdir, meta)
    items = [{"id": a["id"], "comment": a.get("comment", ""), "action": "fixed", "done": "", "rule": None, "oneoff": ""}
             | ({"kind": pk.get(a["page"], meta.get("kind", "slide"))} if pk else {})
             for a in res["annotations"]]
    text = json.dumps({"items": items, "overall_rules": []}, ensure_ascii=False, indent=1)
    if not output:
        return print(text)
    if Path(output).exists():
        die(f"{output} はもうあります。別の名前にするか、先に消してください")
    Path(output).write_text(text + "\n", encoding="utf-8")
    print(f"wrote {output}")


def write_group(grp, rules, rows, new):
    use(grp)
    write(RULES, json.dumps(rules, ensure_ascii=False, indent=1))
    with LOG.open("a", encoding="utf-8") as f:
        f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in new)
    return build(rules, rows + new)


def check_spec(spec, where):
    """A new rule must be one short line of text; its category, when given, a short text."""
    if not isinstance(spec.get("new"), str) or not spec["new"].strip() or "\n" in spec["new"].strip() or len(spec["new"].strip()) > 200:
        die(f"{where}: 新しい決まり（new）は1行・200字以内の文字で書いてください")
    if spec.get("category") is not None and (not isinstance(spec["category"], str) or len(spec["category"]) > 40):
        die(f"{where}: category は40字以内の文字で書いてください")


def new_rule(rules, spec):
    text = (spec.get("new") or "").strip()
    if not text or "\n" in text or len(text) > 200:
        die("新しい決まりは1行・200字以内で書いてください")
    same = next((r for r in rules if r["text"] == text), None)
    if same:
        return same["id"]
    rid = f"R{max([int(r['id'][1:]) for r in rules], default=0) + 1:03d}"
    rules.append({"id": rid, "text": text, "category": spec.get("category") or "その他", "created": time.strftime("%Y-%m-%d")})
    return rid


def rule_ref(rules, ref):
    if isinstance(ref, dict):
        return new_rule(rules, ref)
    by_id = {r["id"]: r for r in rules}
    if ref not in by_id:
        die(f"決まり {ref} はありません")
    while by_id[ref].get("merged_into"):      # まとめた番号は、まとめ先へ読み替える
        ref = by_id[ref]["merged_into"]
    return ref


def page_kinds(rdir, meta):
    """ページごとの種類。1つの依頼に資料と画面を混ぜたとき（例: 企画書＋モック）、画面のページは ui の決まりへ記録する。
    置き場所: 依頼の元フォルダの page_kinds.json（{"21": "app", "22-40": "app"} の形。範囲も書ける）か、meta.json の page_kinds。"""
    raw = dict(meta.get("page_kinds") or {})
    src = meta.get("source")
    if src and Path(src, "page_kinds.json").exists():
        raw.update(read(Path(src, "page_kinds.json"), {}))
    out = {}
    for k, v in raw.items():
        if v not in KIND:
            die(f"page_kinds の種類 {v} は使えません（{'/'.join(KIND)}）")
        a, _, b = str(k).partition("-")
        for n in range(int(a), int(b or a) + 1):
            out[n] = v
    return out


def record(rdir, path):
    res = own_review(rdir)
    if (rdir / "resolution.json").exists():
        die("この回は記録済みです")
    data = read_filled(path) or die(f"読めません: {path}")
    meta = read(rdir / "meta.json", {})
    base_kind = meta.get("kind", "slide")
    pk = page_kinds(rdir, meta)
    items = {i["id"]: i for i in data.get("items", [])}
    anns = {a["id"]: a for a in res["annotations"]}
    if set(items) != set(anns):
        die(f"指摘と対応が一致しません。不足 {sorted(set(anns) - set(items))} / 余分 {sorted(set(items) - set(anns))}")
    if res.get("overall") and "overall_rules" not in data:
        die("全体コメントがあります。overall_rules に決まりを書くか、空の配列を置いてください")
    prev = read(rdir.parent / f"r{res.get('prev_round') or 0:02d}/resolution.json", {"items": []})
    prev_rule = {i["id"]: i.get("rule") for i in prev["items"]}
    prev_kind = {i["id"]: i.get("kind") for i in prev["items"]}
    # 先に全部を確かめる（途中の種類だけ書いて止まらないように）
    for aid, a in sorted(anns.items()):
        it = items[aid]
        if isinstance(it.get("rule"), dict):
            check_spec(it["rule"], f"#{aid}")
        elif it.get("rule") is not None and (not isinstance(it["rule"], str) or not re.fullmatch(r"R\d{3,}", it["rule"])):
            die(f"#{aid}: rule は R001 のような番号か {{\"new\": ...}} で書いてください")
        if it.get("action") not in ACTIONS or not (it.get("done") or "").strip():
            die(f"#{aid}: action（{'/'.join(ACTIONS)}）と done（何をしたか）が必要です")
        if it.get("rule") is None and not (a.get("reopen_of") and prev_rule.get(a["reopen_of"])):
            if a.get("always"):
                die(f"#{aid}: 「今後も守る」が付いているので rule が必要です")
            if not a.get("reopen_of") and not (it.get("oneoff") or "").strip():
                die(f"#{aid}: rule が無いときは oneoff に一度きりの理由を書いてください")
    # 種類（slide / doc / ui）ごとに分けて記録する。指摘の kind ＞ page_kinds ＞ 依頼の種類
    parts = {}
    for aid, a in sorted(anns.items()):
        k = items[aid].get("kind") or pk.get(a["page"]) or base_kind
        if k not in KIND:
            die(f"#{aid}: kind は {'/'.join(KIND)} のどれかです")
        parts.setdefault(KIND[k], {"anns": [], "overall": []})["anns"].append(aid)
    if not isinstance(data.get("overall_rules", []), list):
        die("overall_rules は配列にしてください")
    for spec in data.get("overall_rules", []):
        if not isinstance(spec, dict):
            die("overall_rules の各要素は {\"new\": ...} にしてください")
        check_spec(spec, "overall_rules")
        k = spec.get("kind") or base_kind
        if k not in KIND:
            die(f"overall_rules: kind は {'/'.join(KIND)} のどれかです")
        parts.setdefault(KIND[k], {"anns": [], "overall": []})["overall"].append(spec)
    # 決まりの番号は種類ごとに別（slide の R019 と ui の R019 は別物）。書く前に、指した番号がその種類にあるか確かめる
    for grp, part in parts.items():
        use(grp)
        check_skill()
        rules = read(RULES, [])
        for aid in part["anns"]:
            ref = items[aid].get("rule")
            if ref is None and anns[aid].get("reopen_of"):
                ref = prev_rule.get(anns[aid]["reopen_of"])
                if ref is not None and prev_kind.get(anns[aid]["reopen_of"]) not in (None, grp):
                    die(f"#{aid}: 前の回の決まり {ref} は別の種類（{prev_kind[anns[aid]['reopen_of']]}）の番号です。rule を書いてください")
            if ref is not None and not isinstance(ref, dict) and ref not in {r["id"] for r in rules}:
                die(f"#{aid}（{anns[aid]['page']}枚目・{GROUPS[grp][0]}）: 決まり {ref} は {GROUPS[grp][0]} にありません。"
                         "この種類の番号を指すか、{\"new\": ...} で新しく書いてください")
    # 1) every group is locked and computed in memory first (rule_ref may still refuse); 2) only then is anything written
    msgs, plans = [], []
    with contextlib.ExitStack() as stack:
        for grp, part in sorted(parts.items()):          # always lock in the same order
            use(grp)
            stack.enter_context(store.locked(store.private_dir(ROOT / "data")))      # 別のセッションと同時に書かない
            rules, rows, new = read(RULES, []), log_rows(), []
            for aid in part["anns"]:
                a, it = anns[aid], items[aid]
                ref = it.get("rule")
                if a.get("reopen_of") and ref is None:
                    ref = prev_rule.get(a["reopen_of"])
                rid = None if ref is None else rule_ref(rules, ref)
                if rid:
                    it["rule"] = rid
                it["kind"] = grp
                new.append({"date": res["submitted_at"][:10], "deck": meta.get("deck"), "round": res["round"], "page": a["page"], "id": aid,
                            "type": a["type"], "category": a.get("category", ""), "comment": a.get("comment", ""), "priority": a.get("priority"),
                            "always": bool(a.get("always")), "reopen": bool(a.get("reopen_of")), "action": it["action"], "done": it["done"], "rule": rid})
            for spec in part["overall"]:
                rid = rule_ref(rules, spec)
                new.append({"date": res["submitted_at"][:10], "deck": meta.get("deck"), "round": res["round"], "page": 0, "id": 0, "type": "overall",
                            "comment": res.get("overall", ""), "always": False, "reopen": False, "action": "fixed", "rule": rid})
            # 途中で止まって再実行しても二重に数えない。resolution.json は最後に書く
            key = lambda r: (r["deck"], r["round"], r["id"], r["type"], r.get("rule") if r["type"] == "overall" else None)
            seen = {key(r) for r in rows}
            plans.append((grp, rules, rows, [r for r in new if key(r) not in seen]))
        backup = {}          # if any write fails, every file of every group goes back to what it was
        for grp, *_ in plans:
            use(grp)
            for f in (RULES, LOG, ROOT / "SKILL.md"):
                backup[f] = f.read_bytes() if f.exists() else None
        try:
            done_plans = [(grp, rules, rows, new, write_group(grp, rules, rows, new)) for grp, rules, rows, new in plans]
        except BaseException:
            for f, old in backup.items():
                if old is None:
                    f.unlink(missing_ok=True)
                else:
                    f.write_bytes(old)
            raise
        for grp, rules, rows, new, counts in done_plans:
            msgs.append(f"{GROUPS[grp][0]}: 記録 {len(new)} 件 / 決まり 確定 {counts['確定']}・候補 {counts['候補']}")
            if counts["要点に未反映"]:
                msgs.append(f"  要点（{GROUPS[grp][0]}/core.md）に未反映の確定: {' '.join(counts['要点に未反映'])}。一般化して core.md に足し、covers に番号を足す")
    write(rdir / "resolution.json", json.dumps({"v": 1, **data}, ensure_ascii=False, indent=1))
    print("\n".join(msgs))


def main(argv=None):
    global FORCE
    ap = argparse.ArgumentParser(prog="damedashi learn", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["template", "record", "list", "retire", "merge", "build"])
    ap.add_argument("args", nargs="*")
    ap.add_argument("--reason")
    ap.add_argument("--output", help="template: write a UTF-8 file instead of printing (the same in every shell)")
    ap.add_argument("--kind", choices=list(KIND), default="slide")
    ap.add_argument("--force", action="store_true", help="overwrite a SKILL.md that damedashi did not generate")
    a = ap.parse_args(argv)
    FORCE = a.force
    if a.cmd in ("template", "record") and len(a.args) != (1 if a.cmd == "template" else 2):
        die(f"usage: damedashi learn {a.cmd} <round dir>{' <resolution.json>' if a.cmd == 'record' else ''}")
    if a.cmd == "template":
        return template(Path(a.args[0]).resolve(), a.output)
    if a.cmd == "record":      # 種類ごとの置き場所の選び方とロックは record の中（ページごとに分けるため）
        return record(Path(a.args[0]).resolve(), a.args[1])
    use(a.kind)
    check_skill()
    with store.locked(store.private_dir(ROOT / "data")):      # 別のセッションと同時に書かない
        rules, rows = read(RULES, []), log_rows()
        if a.cmd == "list":
            for r in rules:
                s = stats(r["id"], rows)
                print(f"{r['id']} [{level(r, s)}] {s['count']}回/{s['decks']}資料 {r['category']}: {r['text']}")
            return
        backup = {f: (f.read_bytes() if f.exists() else None) for f in (RULES, LOG, ROOT / "SKILL.md")}
        try:
            change(a, rules, rows)
        except BaseException:
            for f, old in backup.items():
                if old is None:
                    f.unlink(missing_ok=True)
                else:
                    f.write_bytes(old)
            raise


def change(a, rules, rows):
    """retire, merge or build. The caller holds the lock and puts every file back if this fails."""
    if a.cmd == "retire":
        r = next((r for r in rules if r["id"] == a.args[0]), None) or die("その決まりはありません")
        if not a.reason:
            die("--reason が必要です")
        r["retired"] = a.reason
    if a.cmd == "merge":
        keep, drop = a.args
        ids = {r["id"] for r in rules}
        if keep == drop or not {keep, drop} <= ids:
            die("番号を確認してください")
        by_id = {r["id"]: r for r in rules}
        if by_id[keep].get("merged_into") or by_id[drop].get("merged_into"):
            die("まとめ済みの番号です")
        for row in rows:
            if row.get("rule") == drop:
                row["rule"] = keep
        write(LOG, "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
        by_id[drop]["merged_into"] = keep      # 番号は欠番にせず残し、再利用しない
    write(RULES, json.dumps(rules, ensure_ascii=False, indent=1))
    print(build(rules, rows))


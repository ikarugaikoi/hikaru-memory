#!/usr/bin/env python3


import argparse
import hashlib
import importlib.util
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import unicodedata
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
OUT = HERE / "index" / "dedokoro"
REAL = HERE.parent
TOOLS = HERE
sys.path.insert(0, str(TOOLS))
import _hk                          # noqa: E402  entry_datetime / ts
import omoide                       # noqa: E402  chunks / name_of / SPEAKER
import _misekechi as ms             # noqa: E402  chain / tip / norm_name / named / trace_hits（読み方は核。ここは口）
import _taguri_revision as tr       # noqa: E402  index / correction（今の訂正の確かめ方そのもの）
import _taguri_guard as guard       # noqa: E402  eligible（時刻と除外の決まり）
import _tomonari_koe as voice       # noqa: E402  day_excluded
from _tool_data import read_protected_text  # noqa: E402

SCHEMA = 3
OFFICIAL = ("omoide.py", "_misekechi.py", "_taguri_revision.py", "_taguri_guard.py", "_tomonari_koe.py",
            "_hk.py", "_tool_data.py", "_koyori.py")
CORE = "bin/hikaru-misekechi"       # 直しの読み方そのもの（_misekechi.py は、その口）。版の印に、この程序の中身も入れる
QUOTE_MIN = 8
QUOTE = re.compile(r"「([^「」]{2,})」")
KEEP = re.compile(r"[（(](ねゆき|いけび)[）)]\s*$")
SID = r"[0-9a-f]{3,}(?:-[0-9a-f]+)*-?"
HEAD = re.compile(r"^\*\*(ふ|Claude)：\*\*\s*（(\d{1,2}):(\d{2})(?::(\d{2}))?(?:・(" + SID + r"))?）")
FIELD = re.compile(r"^- ([^:：「｜|]+?)[:：]\s*(.*)")
STATED = re.compile(r"(\d{4}-\d{2}-\d{2})(?:[ T](\d{1,2}):(\d{2})(?::(\d{2}))?)?(?:・(" + SID + r"))?")
DIRS = (".タイムマシン/", ".Rabbit_Deer_and_You/")
TM = ".タイムマシン/"


SAY = {
    "empty": "何も選んでいないので、何も開かない。",
    "snapshot_stale": "記録が書き換わったので、この索引はもう古い。作り直してから引く。",
    "snapshot_missing": "この版の索引が見つからない。作り直してから引く。",
    "not_indexed": "この項目は、索引に入っていない。",
    "key_unbound": "どの版の鍵か分からないので、引かない。",
    "changed": "読んでいるあいだに記録が変わったので、今回の分は捨てた。",
    "no_match": "この言葉の出どころは、見つかっていない。なかったとは限らない。",
    "only_assistant": "見つかったのは、わたしが言い直したところだけ。ユーザーの言葉の出どころにはしない。",
    "short_quote": "短すぎて、字面だけではつながない。",
    "no_quote": "引いている言葉がないので、日付だけではつながない。",
    "entry_only": "もとの会話は記録に入っていない。ストロボメモリーの項目だけがある。",
    "ambiguous": "同じ言葉が、記録の中に何か所もある。どれのことかは決めない。",
    "ambiguous_window": "前の日や次の日にも同じ言葉がある。どれのことかは決めない。",
    "stated_conflict": "書き添えてある日や時刻と、見つかった場所が合わない。",
    "scope_incomplete": "確かめきれない範囲があるので、一か所だとは言い切れない。",
    "manual_target_broken": "手でつないだ先が、もう合っていない。ほかの場所に替えずに、ここで止める。",
    "manual_conflict": "手でつないだ先と、字面で見つかった場所が食い違っている。どちらとも決めない。",
    "unsupported_source": "この記録には、直しを確かめるしくみがまだない。確かめないままでは出さない。",
    "unsupported_trace": "この「残っているところ」は、原文の発言ではない記録を指している。ここでは扱わない。",
    "invalid_revision": "夕顔の直しの書き方に、読み切れないところがある。直しを確かめられないので、出さない。",
    "unresolved_trace": "直しの「残っているところ」が、一か所に決まらない。",
    "ambiguous_revision": "直しの鎖が枝分かれしていて、どれがいまのものか決められない。",
    "private_revision": "ここは、いまは開けない。",
    "ambiguous_source": "ここは、いまは開けない。",
    "revision_too_long": "直しの注が長すぎて、途中で切らないと添えられない。切ってまでは出さない。",
    "unavailable": "ここは、いまは開けない。",
    "identity_changed": "指している断片が、索引を作ったときと違う。探し直さずに、ここで止める。",
    "anchor_changed": "引いている言葉が、もうこの断片に入っていない。ここで止める。",
    "text_occurs": "この言葉が、ここにそのまま出てくる、というだけ。だれの言葉として書き留めたのかまでは分からない。",
    "manual_mapping": "手でつないだ場面。訳したり言い換えたりしていることがある。",
    "verbatim_user": "ユーザーが、このときそのまま言った言葉。いつもそうだ、ということまでは言えない。",
    "old_wording": "前の言い方が残っているところ。いまの受け取りは、添えた直しのほう。",
    "revision_basis": "直したときのよりどころになった言葉。",
}


class Stop(Exception):
    pass


def nfc(s):
    return unicodedata.normalize("NFC", s or "")


def sha1(text):
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def sha256_file(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


_core_seen = {}


def core_stamp():
    """Include the installed helper in the index fingerprint, once per image."""
    key = ms.image()
    if key not in _core_seen:
        _core_seen.clear()
        _core_seen[key] = sha256_file(ms.CORE)
    return _core_seen[key]


class World:
    def __init__(self, root, check_code=None):
        self.root = Path(root)
        self.yuugao = self.root / ".夕顔.md.b64"
        self.strobe = self.root / ".ストロボメモリー.md.b64"
        self.koyori = self.root / ".tools/index/koyori"
        self.links = self.koyori / "links.json.b64"
        self.catalog = self.koyori / "catalog.json.b64"
        self.exclude = self.root / ".タイムマシン/.exclude"
        self.real = self.root.resolve() == REAL.resolve()
        self.check_code = self.real if check_code is None else check_code

    def sealed(self, p):
        p = Path(p)
        if p.resolve() != p or not p.is_relative_to(self.root):
            raise Stop("unrecognized_source")
        return read_protected_text(p)


def signature(w):

    R = w.root
    ps = [p for d in (".タイムマシン", ".Rabbit_Deer_and_You") for p in (R / d).rglob("*.b64")
          if not p.name.endswith(".mark.json.b64")]
    ps += [p for ext in ("*.mark.json.b64", "*.read.md.b64") for p in (R / ".ありあけ").glob(ext)]
    ps += list((R / ".みちくさ").glob("*.md.b64"))
    ps += [p for p in (w.strobe, w.links, w.yuugao, w.koyori / "yonotsune.json.b64") if p.exists()]
    return [[str(p.relative_to(R)), p.stat().st_size, p.stat().st_mtime_ns] for p in sorted(ps)]


def stamps(w):
    inputs = {}
    for name, p in (("yuugao", w.yuugao), ("strobe", w.strobe), ("links", w.links),
                    ("catalog", w.catalog), ("exclude", w.exclude)):
        if p.is_symlink():
            raise Stop("unrecognized_source")
        inputs[name] = [p.stat().st_size, p.stat().st_mtime_ns, sha256_file(p)] if p.exists() else None
    code = {"_dedokoro.py": sha256_file(HERE / "_dedokoro.py")}
    code.update({n: sha256_file(TOOLS / n) for n in OFFICIAL})
    code[CORE] = core_stamp()
    return {"schema": SCHEMA, "root": "real" if w.real else "synthetic", "inputs": inputs,
            "sources": signature(w), "code": code}


def snapshot_of(st):
    return hashlib.sha256(json.dumps(st, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def ranges(w):

    p = w.exclude
    if p.is_symlink():
        raise Stop("unrecognized_source")
    try:
        data = p.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ()
    try:
        return _hk.parse_exclude(data)
    except ValueError:
        raise Stop("exclude_invalid") from None


def day_safe(day, rg):
    return not voice.day_excluded(day if isinstance(day, date) else date.fromisoformat(day), rg)


def load_catalog(w):
    cat = json.loads(w.sealed(w.catalog))
    ok = cat.get("version") == 4 and cat.get("scale") == "imp-v2" and cat.get("sources") == signature(w)
    if w.check_code:
        ok = ok and cat.get("code") == hashlib.sha1((TOOLS / "_koyori.py").read_bytes()).hexdigest()[:12]
    if not ok:
        raise Stop("catalog_stale")
    return cat


def body_of(chunk):
    first, _, rest = chunk.partition("\n")
    h = HEAD.match(first)
    if h:
        first = first[h.end():]
    else:
        m = omoide.SPEAKER.match(first)
        first = first[m.end():] if m else first
    return nfc((first + "\n" + rest).strip())


class Corpus:


    def __init__(self, w, cat, rg):
        self.positions, self.by_pos, self.by_day = [], {}, defaultdict(list)
        self.visible, self.entry_at = {}, {}
        view = [e for e in cat["entries"] if e["kind"] == "utterance" and guard.eligible(e, rg)]
        by_file = defaultdict(list)
        for e in view:
            by_file[e["file"]].append(e)
        for rel in sorted(by_file):
            path = w.root / rel
            if (not rel.startswith(DIRS) or not rel.endswith(".b64") or ".." in Path(rel).parts
                    or path.resolve() != path):
                raise Stop("unrecognized_source")
            cs = omoide.chunks(w.sealed(path))
            vis = [""] * len(cs)
            for e in sorted(by_file[rel], key=lambda e: e["i"]):
                i = e["i"]
                if type(i) is not int or not 0 <= i < len(cs) or sha1(cs[i]) != e["sha"]:
                    raise Stop("catalog_location_changed")
                if rel.startswith(TM):
                    h = HEAD.match(cs[i])
                    day = date.fromisoformat(omoide.DATE_IN_NAME.search(rel)[1])
                    if (not h or h[1] != e["who"] or h[5] != e.get("sid") or day.isoformat() != e["day"]
                            or _hk.entry_datetime(day, int(h[2]), int(h[3]), int(h[4] or 0)) != _hk.ts(e["at"])):
                        raise Stop("catalog_location_changed")
                vis[i] = cs[i]
                self.entry_at[(rel, i)] = e
                if e.get("scene") == "with_user" and e.get("who") in ("ふ", "Claude"):
                    k = len(self.positions)
                    p = dict(k=k, file=rel, i=i, who=e["who"], day=e["day"], at=e.get("at"),
                             sid=e.get("sid"), hitotoki=e.get("hitotoki"), body=body_of(cs[i]),
                             things=e.get("things") or [])
                    self.positions.append(p)
                    self.by_pos[(rel, i)] = k
                    self.by_day[e["day"]].append(k)
            self.visible[rel] = vis

    def find(self, q, who=None, days=None):
        pool = self.positions if days is None else [self.positions[k] for d in days for k in self.by_day.get(d, ())]
        return [p["k"] for p in pool if (who is None or p["who"] == who) and q in p["body"]]


GAP = timedelta(minutes=20)


def continuous(a, b, rg):

    if a["file"] != b["file"] or b["i"] != a["i"] + 1:
        return "gap"
    if not a["file"].startswith(TM):
        return ""
    if not a.get("hitotoki") or not b.get("hitotoki") or not a.get("sid") or not b.get("sid"):
        return "unknown_session"
    if a["hitotoki"] != b["hitotoki"] or a["sid"] != b["sid"]:
        return "other_session"
    if not a.get("at") or not b.get("at"):
        return "order_unclear"
    ta, tb = _hk.ts(a["at"]), _hk.ts(b["at"])
    if tb < ta:
        return "order_unclear"
    if tb - ta > GAP:
        return "time_gap"
    if voice.excluded(ta, rg, tb - ta):
        return "gap"
    return ""


def segments(corpus, rg):

    order = sorted(corpus.positions, key=lambda p: (p["file"], p["i"]))
    utt, segs = [], []
    prev = None
    for u, p in enumerate(order):
        why = "file_start" if prev is None or prev["file"] != p["file"] else continuous(prev, p, rg)
        if why:
            if segs:
                segs[-1]["after"] = why
            segs.append(dict(seg=len(segs), file=p["file"], first=p["i"], last=p["i"], n=0, n_user=0, n_claude=0,
                             before=why, after="file_end"))
            pos, turn = 0, 0
        else:
            pos += 1
            turn += prev["who"] != p["who"]
        sg = segs[-1]
        sg["last"] = p["i"]
        sg["n"] += 1
        sg["n_user" if p["who"] == "ふ" else "n_claude"] += 1
        utt.append(dict(u=u, file=p["file"], chunk=p["i"], speaker=p["who"], day=p["day"], at=p["at"], sid=p["sid"],
                        hitotoki=p["hitotoki"], seg=sg["seg"], pos=pos, turn=turn))
        prev = p
    for a, b in zip(segs, segs[1:]):
        if a["file"] != b["file"]:
            a["after"] = "file_end"
    return utt, segs


def parse_yuugao(text):
    items, cur, field = [], None, None
    for n, line in enumerate(text.splitlines(), 1):
        if line.startswith("### "):
            cur = {"ordinal": len(items), "title": line[4:].strip(), "start": n, "end": n, "fields": defaultdict(list)}
            items.append(cur)
            field = None
        elif line.startswith(("# ", "## ")):
            cur = field = None
        elif cur is not None:
            cur["end"] = n
            m = FIELD.match(line)
            if m:
                field = m[1].strip()
                cur["fields"][field].append(m[2].strip())
            elif line.startswith((" ", "\t")) and field:
                cur["fields"][field][-1] += ("\n" + line.strip()) if field == "みせけち" else line.strip()
            elif line.strip():
                field = None
    return items


def stated_after(v, pos):

    j = pos
    while True:
        s = v[j:].lstrip(" 　、,")
        j = len(v) - len(s)
        if s.startswith("「"):
            k = v.find("」", j)
            if k < 0:
                return None
            j = k + 1
            continue
        break
    if v[j:j + 1] in ("（", "("):
        m = STATED.match(v[j + 1:].strip())
        if m:
            return {"day": m[1], "hh": m[2], "mm": m[3], "ss": m[4], "sid": m[5]}
    return None


def quotes_in(values):
    out, occ = [], 0
    for v in values:
        for m in QUOTE.finditer(v):
            occ += 1
            out.append({"occ": occ, "q": nfc(m[1].strip()), "raw": m[1].strip(), "stated": stated_after(v, m.end())})
    return out


def parse_strobe(text):
    rows, day, section, unreadable = [], None, False, False
    for n, line in enumerate(text.splitlines(), 1):
        if line.startswith("# "):
            day, section = None, False
        if line.startswith("## "):
            section = True
            d = _hk.strobe_day(line)
            if d is None:
                day = None
            else:     # 読めない日の見出し：次に日の読める見出しが来るまで、日を決めない（前の日を引き継がない）
                day, unreadable = (None, True) if d == _hk.UNREADABLE else (d, False)
        elif line.lstrip().startswith("- "):
            k = KEEP.search(line)
            rows.append({"line": n, "day": day, "mark": k[1] if k else None, "section": section, "unreadable": unreadable,
                         "quotes": [{"occ": o, "q": nfc(m[1].strip()), "raw": m[1].strip()}
                                    for o, m in enumerate(QUOTE.finditer(line), 1)]})
    return rows


def yuugao_key(ordinal):
    return f"Y{ordinal}"


def strobe_key(line):
    return f"S{line}"


def rev_index(ytext):
    try:
        return tr.index(ytext), None
    except tr.Withhold as e:
        return None, e.args[0]


def rev_state(ix, ix_err, corpus, rel, i, thing, rg, cache):
    key = (rel, i, thing)
    if key in cache:
        return cache[key]
    if ix is None:
        out = ("withhold", ix_err, ())
    else:
        try:
            note, refs = tr.correction(ix, corpus.entry_at[(rel, i)], corpus.visible, thing, rg)
            out = ("attached" if note else "clear", "", tuple(refs))
        except tr.Withhold as e:
            out = ("withhold", e.args[0], ())
    cache[key] = out
    return out


def chunk_of_line(vis, line):
    at = 0
    for j, c in enumerate(vis):
        n = c.count("\n") + 1
        if at <= line < at + n:
            return j
        at += n + 1
    return None


def stated_ok(p, st):
    if p["day"] != st["day"]:
        return False
    if st["hh"]:
        if not p["at"]:
            return False
        t = _hk.ts(p["at"])
        if (t.hour, t.minute) != (int(st["hh"]), int(st["mm"])) or (st["ss"] and t.second != int(st["ss"])):
            return False
    if st["sid"] and not ((p["sid"] or "").startswith(st["sid"]) or st["sid"].startswith(p["sid"] or "\0")):
        return False
    return True


def link(entry, anchor, relation, role, *, k=None, corpus=None, resolution="", status="none", reason="",
         claim="", day_offset=None, scope="", old_rule=None):
    p = corpus.positions[k] if k is not None else None
    return dict(entry=entry, anchor=anchor, relation=relation, role=role,
                file=p["file"] if p else None, chunk=p["i"] if p else None, speaker=p["who"] if p else None,
                resolution=resolution, status=status, reason=reason, claim=claim, day_offset=day_offset,
                scope=scope, old_rule=old_rule, k=k)


def compute(w, fail_at=None):

    rg = ranges(w)
    cat = load_catalog(w)
    corpus = Corpus(w, cat, rg)
    ytext, stext = w.sealed(w.yuugao), w.sealed(w.strobe)
    try:
        manual_raw = json.loads(w.sealed(w.links))["links"]
    except FileNotFoundError:
        manual_raw = []
    items = parse_yuugao(ytext)
    ix, ix_err = rev_index(ytext)
    if ix is not None:
        names = [e["name"].strip() for e in ix["entries"]]
        if names != [it["title"] for it in items]:
            raise Stop("yuugao_layout")
    cache = {}
    entries, anchors, links, revisions = [], [], [], []
    stats = Counter()

    def finish(lk, thing):

        if lk["k"] is not None:
            state, why, refs = rev_state(ix, ix_err, corpus, lk["file"], lk["chunk"], thing, rg, cache)
            if state == "withhold" and why == "unsupported_source":
                state = "unsupported"
            lk.update(rev_state=state, rev_reason=why, rev_refs=list(refs))
            if lk["status"] == "usable" and state not in ("clear", "attached"):
                lk.update(status="pending", reason=why or state)
        else:
            lk.update(rev_state="", rev_reason="", rev_refs=[])
        links.append(lk)


    for it in items:
        key = yuugao_key(it["ordinal"])
        entries.append(dict(entry=key, kind="yuugao", ordinal=it["ordinal"], line_start=it["start"],
                            line_end=it["end"], day=None, mark=None))
        seen = {}
        for q in quotes_in(it["fields"].get("ユーザーの言葉", [])):
            anchor = f"words:{q['occ']}"
            ok = len(q["q"]) >= QUOTE_MIN

            same = seen.get((q["q"], json.dumps(q["stated"]))) if ok else None
            anchors.append(dict(entry=key, anchor=anchor, field="words", occ=q["occ"], qlen=len(q["q"]),
                                eligible=int(ok), same_as=same,
                                stated=json.dumps(q["stated"]) if q["stated"] else None))
            if not ok:
                stats["yq_short"] += 1
                continue
            if same:
                stats["yq_duplicate_anchor"] += 1
            seen.setdefault((q["q"], json.dumps(q["stated"])), anchor)
            hu, hc = corpus.find(q["q"], "ふ"), corpus.find(q["q"], "Claude")
            st = q["stated"]
            if not hu:
                finish(link(key, anchor, "yuugao_quote", "quote", corpus=corpus, status="none",
                            reason="only_assistant" if hc else "no_match"), it["title"])
                continue
            # 書き添えた日が暦の日として読めないとき（全角の数字、無い日）は、外した日かどうかを確かめられない。
            # どの発話の日とも合わないので、下で「合わない」か「決めない」になり、使える行にはならない。
            if st and tr.outside(st["day"], rg) is False:
                for k in hu:
                    finish(link(key, anchor, "yuugao_quote", "quote", k=k, corpus=corpus, resolution="candidate",
                                status="pending", reason="scope_incomplete", claim="verbatim_user"), it["title"])
                continue
            agree = [k for k in hu if st and stated_ok(corpus.positions[k], st)]
            if len(hu) == 1 and (not st or agree):
                res, kk = ("unique_in_scope", hu)
            elif len(hu) > 1 and st and len(agree) == 1:
                res, kk = ("unique_by_stated_source", agree)
            else:
                reason = "stated_conflict" if (st and len(hu) == 1) else "ambiguous"
                for k in hu:
                    finish(link(key, anchor, "yuugao_quote", "quote", k=k, corpus=corpus, resolution="candidate",
                                status="pending", reason=reason, claim="verbatim_user"), it["title"])
                continue
            finish(link(key, anchor, "yuugao_quote", "quote", k=kk[0], corpus=corpus, resolution=res,
                        status="usable", claim="verbatim_user", scope="all_visible_user_turns"), it["title"])


    hand = defaultdict(list)
    for lk in manual_raw:
        hand[(lk.get("day"), lk.get("mark"), lk.get("quote_sha"))].append(lk)
    keeps = {k["line"]: k for k in cat.get("keeps", [])}
    for row in parse_strobe(stext):
        if not row["section"] or row["day"] is None:
            stats["strobe_unreadable_day" if row["unreadable"] else "strobe_undated"] += 1
            continue
        if not day_safe(row["day"], rg):
            stats["strobe_out_of_scope"] += 1
            continue
        key = strobe_key(row["line"])
        d0 = row["day"]
        entries.append(dict(entry=key, kind="strobe", ordinal=None, line_start=row["line"], line_end=row["line"],
                            day=d0.isoformat(), mark=row["mark"]))
        hand_n = exact_n = 0
        any_hit = False
        seen = {}
        if not row["quotes"] and not row["mark"]:
            finish(link(key, "entry", "strobe_quote", "quote", corpus=corpus, status="none", reason="no_quote"), None)
        for q in row["quotes"]:
            anchor = f"line:{q['occ']}"
            ok = len(q["q"]) >= QUOTE_MIN
            same = seen.get(q["q"])
            anchors.append(dict(entry=key, anchor=anchor, field="line", occ=q["occ"], qlen=len(q["q"]),
                                eligible=int(ok), same_as=same, stated=None))
            seen.setdefault(q["q"], anchor)
            manual_ok = []
            if row["mark"]:
                for ml in hand.get((d0.isoformat(), row["mark"], sha1(q["raw"])), ()):
                    k = corpus.by_pos.get((ml.get("file"), ml.get("i")))
                    if k is None:
                        finish(link(key, anchor, "manual", "quote", corpus=corpus, status="pending",
                                    reason="manual_target_broken", claim="manual_mapping"), None)
                        stats["manual_broken"] += 1
                        continue
                    text = corpus.visible[ml["file"]][ml["i"]]
                    if sha1(text) != ml.get("sha"):
                        finish(link(key, anchor, "manual", "quote", k=k, corpus=corpus, resolution="explicit_link",
                                    status="pending", reason="manual_target_broken", claim="manual_mapping"), None)
                        stats["manual_broken"] += 1
                        continue
                    manual_ok.append(k)
                    finish(link(key, anchor, "manual", "quote", k=k, corpus=corpus, resolution="explicit_link",
                                status="usable", claim="manual_mapping",
                                day_offset=(date.fromisoformat(corpus.positions[k]["day"]) - d0).days), None)
            if manual_ok:
                hand_n += 1
                any_hit = True
            if not ok:
                if not manual_ok:
                    finish(link(key, anchor, "strobe_quote", "quote", corpus=corpus, status="none",
                                reason="short_quote"), None)
                continue
            window, first, first_day = [], None, None
            for dd in (0, -1, 1):
                d = (d0 + timedelta(days=dd)).isoformat()
                hits = corpus.find(q["q"], days=[d])
                window += [(k, dd) for k in hits]
                if hits and first is None:
                    first, first_day = set(hits), dd
            if not manual_ok and first:
                exact_n += 1
                any_hit = True
            if not window:
                finish(link(key, anchor, "strobe_quote", "quote", corpus=corpus, status="none",
                            reason="no_match"), None)
                continue
            incomplete = not all(day_safe(d0 + timedelta(days=dd), rg) for dd in (-1, 1))
            for k, dd in window:
                if incomplete:
                    status, reason, res = "pending", "scope_incomplete", "candidate"
                elif len(window) == 1:
                    status, reason, res = "usable", "", "unique_in_scope"
                else:
                    status, res = "pending", "candidate"
                    reason = "ambiguous_window" if len({e for _, e in window}) > 1 else "ambiguous"
                if manual_ok and k not in manual_ok and status == "usable":
                    status, reason = "pending", "manual_conflict"
                finish(link(key, anchor, "strobe_quote", "quote", k=k, corpus=corpus, resolution=res, status=status,
                            reason=reason, claim="text_occurs", day_offset=dd, scope="day_window_3",
                            old_rule=int(first is not None and k in first and not manual_ok)), None)
        if row["mark"]:
            kp = keeps.get(row["line"])
            if not kp or (kp["hand"], kp["exact"], kp["as_strobe"]) != (hand_n, exact_n, not any_hit) \
                    or kp["mark"] != row["mark"] or kp["day"] != d0.isoformat():
                stats["keep_mismatch"] += 1
            if not any_hit:
                finish(link(key, "entry", "entry_only", "entry", corpus=corpus, status="entry_only",
                            reason="entry_only"), None)


    if ix is not None:
        for r in ix["revs"]:
            ch = ms.chain(ix, r)
            tip = ms.tip(ix, r)
            revisions.append(dict(rev=r["id"], entry=yuugao_key(r["ent"]["no"]), kind=r["kind"], prev=r["prev"],
                                  tip=tip["id"], chain=json.dumps([c["id"] for c in ch]),
                                  branched=int(any(c["id"] in ix["branches"] for c in ch)),
                                  uncertain=int(r["ent"]["no"] in ix["uncertain"]),
                                  unanchored=int(r["ent"]["no"] in ix["unanchored"])))
            key = yuugao_key(r["ent"]["no"])
            thing = r["entry"]
            for t_n, t in enumerate(r["traces"], 1):
                anchor = f"trace:{r['id']}:{t_n}"
                name = ms.norm_name(t["name"])
                stats["trace_" + (name.split(":")[0] or "unknown")] += 1
                if not name.startswith("tm:") or not ms.named(t) or not t["clue"]:
                    finish(link(key, anchor, "revision_trace", "old_wording", corpus=corpus, status="none",
                                reason="unsupported_trace"), thing)
                    continue
                rel = f"{TM}{name[3:]}.md.b64"
                vis = corpus.visible.get(rel)
                if vis is None:
                    finish(link(key, anchor, "revision_trace", "old_wording", corpus=corpus, status="none",
                                reason="no_match"), thing)
                    continue
                hits = ms.trace_hits(t, name, vis)
                cks = sorted({c for c in (chunk_of_line(vis, h) for h in hits) if c is not None})
                ks = [corpus.by_pos[(rel, c)] for c in cks if (rel, c) in corpus.by_pos]
                if not ks:
                    finish(link(key, anchor, "revision_trace", "old_wording", corpus=corpus, status="none",
                                reason="no_match"), thing)
                    continue
                unique = len(hits) == 1 and len(ks) == 1
                for k in ks:
                    finish(link(key, anchor, "revision_trace", "old_wording", k=k, corpus=corpus,
                                resolution="unique_in_scope" if unique else "candidate",
                                status="usable" if unique else "pending", reason="" if unique else "ambiguous",
                                claim="old_wording", scope="trace_record"), thing)
            basis = r["f"].get("よりどころ", "")
            if basis.startswith("ユーザーの言葉"):
                for q in quotes_in([basis]):
                    if len(q["q"]) < QUOTE_MIN or not q["stated"]:
                        continue
                    anchor = f"basis:{r['id']}:{q['occ']}"
                    hu = [k for k in corpus.find(q["q"], "ふ") if stated_ok(corpus.positions[k], q["stated"])]
                    if len(hu) == 1:
                        finish(link(key, anchor, "revision_basis", "revision_basis", k=hu[0], corpus=corpus,
                                    resolution="unique_by_stated_source", status="usable", claim="revision_basis",
                                    scope="stated_turn"), thing)
                    else:
                        finish(link(key, anchor, "revision_basis", "revision_basis", corpus=corpus,
                                    status="none" if not hu else "pending",
                                    reason="no_match" if not hu else "ambiguous"), thing)
    if fail_at == "compute":
        raise Stop("injected_failure")
    stats["ix_ok"] = int(ix is not None)
    utt, segs = segments(corpus, rg)
    return dict(rg=rg, corpus=corpus, items=items, entries=entries, anchors=anchors, links=links,
                revisions=revisions, stats=stats, ix_err=ix_err or "", utt=utt, segs=segs)


DDL = """
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE docs(doc INTEGER PRIMARY KEY, path TEXT UNIQUE NOT NULL);
CREATE TABLE entries(entry TEXT PRIMARY KEY, kind TEXT NOT NULL, ordinal INT, line_start INT, line_end INT,
                     day TEXT, mark TEXT);
CREATE TABLE anchors(entry TEXT NOT NULL, anchor TEXT NOT NULL, field TEXT, occ INT, qlen INT, eligible INT,
                     same_as TEXT, stated TEXT, PRIMARY KEY(entry, anchor));
CREATE TABLE links(id INTEGER PRIMARY KEY, entry TEXT NOT NULL, anchor TEXT NOT NULL, relation TEXT NOT NULL,
                   role TEXT NOT NULL, doc INT, chunk INT, speaker TEXT, day_offset INT, resolution TEXT,
                   status TEXT NOT NULL, reason TEXT, claim TEXT, rev_state TEXT, rev_reason TEXT, rev_refs TEXT,
                   scope TEXT, old_rule INT,
                   UNIQUE(entry, anchor, relation, role, doc, chunk));
CREATE TABLE revisions(rev TEXT PRIMARY KEY, entry TEXT, kind TEXT, prev TEXT, tip TEXT, chain TEXT,
                       branched INT, uncertain INT, unanchored INT);
CREATE INDEX links_entry ON links(entry, anchor);
CREATE TABLE utt(u INTEGER PRIMARY KEY, doc INT NOT NULL, chunk INT NOT NULL, speaker TEXT NOT NULL, day TEXT,
                 at TEXT, sid TEXT, hitotoki TEXT, seg INT NOT NULL, pos INT NOT NULL, turn INT NOT NULL,
                 UNIQUE(doc, chunk), UNIQUE(seg, pos));
CREATE TABLE segs(seg INTEGER PRIMARY KEY, doc INT NOT NULL, first INT, last INT, n INT, n_user INT, n_claude INT,
                  before TEXT, after TEXT);
CREATE INDEX links_pos ON links(doc, chunk);
"""


def runs_dir(out):
    return Path(out) / "runs"


def current_file(out):
    return Path(out) / "CURRENT.json"


def write_atomic(path, data):
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    with os.fdopen(fd, "w") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def build(w, out, fail_at=None):
    os.umask(0o077)
    st0 = stamps(w)
    snap = snapshot_of(st0)
    run = runs_dir(out) / snap
    final = run / "index.sqlite"
    if final.exists():
        if check_db(final, snap):
            write_atomic(current_file(out), json.dumps({"snapshot": snap}))
            return {"state": "unchanged", "snapshot": snap}
        raise Stop("existing_version_damaged")
    data = compute(w, fail_at)
    run.mkdir(parents=True, exist_ok=True)
    os.chmod(run, 0o700)
    tmp = run / f".index.sqlite.tmp-{os.getpid()}"
    try:
        db = sqlite3.connect(tmp)
        db.execute("PRAGMA journal_mode=OFF")
        db.execute("PRAGMA temp_store=MEMORY")
        db.executescript(DDL)
        files = sorted({lk["file"] for lk in data["links"] if lk["file"]} | {x["file"] for x in data["utt"]})
        doc = {f: n for n, f in enumerate(files, 1)}
        db.executemany("INSERT INTO docs VALUES(?,?)", [(n, f) for f, n in doc.items()])
        db.executemany("INSERT INTO entries VALUES(:entry,:kind,:ordinal,:line_start,:line_end,:day,:mark)",
                       data["entries"])
        db.executemany("INSERT INTO anchors VALUES(:entry,:anchor,:field,:occ,:qlen,:eligible,:same_as,:stated)",
                       data["anchors"])
        db.executemany("INSERT OR IGNORE INTO links(entry,anchor,relation,role,doc,chunk,speaker,day_offset,resolution,"
                       "status,reason,claim,rev_state,rev_reason,rev_refs,scope,old_rule) VALUES"
                       "(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       [(lk["entry"], lk["anchor"], lk["relation"], lk["role"], doc.get(lk["file"]), lk["chunk"],
                         lk["speaker"], lk["day_offset"], lk["resolution"], lk["status"], lk["reason"], lk["claim"],
                         lk["rev_state"], lk["rev_reason"], json.dumps(lk["rev_refs"]), lk["scope"], lk["old_rule"])
                        for lk in data["links"]])
        db.executemany("INSERT INTO revisions VALUES(:rev,:entry,:kind,:prev,:tip,:chain,:branched,:uncertain,"
                       ":unanchored)", data["revisions"])
        db.executemany("INSERT INTO utt VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                       [(x["u"], doc[x["file"]], x["chunk"], x["speaker"], x["day"], x["at"], x["sid"], x["hitotoki"],
                         x["seg"], x["pos"], x["turn"]) for x in data["utt"]])
        db.executemany("INSERT INTO segs VALUES(?,?,?,?,?,?,?,?,?)",
                       [(g["seg"], doc[g["file"]], g["first"], g["last"], g["n"], g["n_user"], g["n_claude"],
                         g["before"], g["after"]) for g in data["segs"]])
        meta = {"snapshot": snap, "schema": str(SCHEMA), "stamps": json.dumps(st0, ensure_ascii=False),
                "stats": json.dumps(dict(data["stats"]), sort_keys=True), "ix_err": data["ix_err"],
                "built_at": datetime.now(_hk.JST).isoformat(timespec="seconds"),
                "valid_only_in_snapshot": "1"}
        db.executemany("INSERT INTO meta VALUES(?,?)", list(meta.items()))
        db.commit()
        db.close()
        os.chmod(tmp, 0o600)
        if fail_at == "before_publish":
            raise Stop("injected_failure")
        if stamps(w) != st0:
            raise Stop("inputs_changed_during_build")
        if not check_db(tmp, snap):
            raise Stop("build_check_failed")
        os.replace(tmp, final)
    finally:
        if tmp.exists():
            tmp.unlink()
        if not final.exists() and run.exists() and not any(run.iterdir()):
            run.rmdir()
    write_atomic(current_file(out), json.dumps({"snapshot": snap}))
    return {"state": "built", "snapshot": snap, "links": len(data["links"])}


def check_db(path, snap):
    try:
        db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        ok = db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        ok = ok and db.execute("SELECT value FROM meta WHERE key='snapshot'").fetchone()[0] == snap
        dup = db.execute("SELECT COUNT(*) FROM (SELECT entry,anchor,relation,role,doc,chunk,COUNT(*) c FROM links "
                         "GROUP BY 1,2,3,4,5,6 HAVING c>1)").fetchone()[0]
        bad = db.execute("SELECT COUNT(*) FROM links WHERE (doc IS NULL) != (chunk IS NULL) OR "
                         "(status='usable' AND (doc IS NULL OR rev_state NOT IN ('clear','attached')))").fetchone()[0]
        db.close()
        return ok and dup == 0 and bad == 0
    except (sqlite3.Error, TypeError):
        return False


def current_snapshot(out):
    try:
        return json.loads(current_file(out).read_text())["snapshot"]
    except (FileNotFoundError, KeyError, json.JSONDecodeError):
        return None


def open_db(out, snap):
    p = runs_dir(out) / snap / "index.sqlite"
    if not p.exists():
        return None
    db = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    return db


def key_for_title(w, title):
    items = [it for it in parse_yuugao(w.sealed(w.yuugao)) if it["title"] == title.strip()]
    return yuugao_key(items[0]["ordinal"]) if len(items) == 1 else None


def resolve(w, out, snap, entry, anchor=None):
    if entry is None:
        return {"state": "empty"}
    if snap != snapshot_of(stamps(w)):
        return {"state": "snapshot_stale"}
    db = open_db(out, snap)
    if db is None:
        return {"state": "snapshot_missing"}
    with db:
        if not db.execute("SELECT 1 FROM entries WHERE entry=?", (entry,)).fetchone():
            return {"state": "not_indexed"}
        anchors = {a["anchor"]: dict(a) for a in db.execute("SELECT * FROM anchors WHERE entry=?", (entry,))}
        want = None
        if anchor is not None:
            if anchor != "entry" and anchor not in anchors and not anchor.startswith(("trace:", "basis:")):
                return {"state": "no_such_anchor"}
            want = anchor
        rows = db.execute("SELECT l.*, d.path FROM links l LEFT JOIN docs d ON d.doc=l.doc WHERE l.entry=? "
                          "ORDER BY l.id", (entry,)).fetchall()
    rows = [dict(r) for r in rows if want is None or r["anchor"] == want]
    groups = defaultdict(list)
    for r in rows:
        r["rev_refs"] = json.loads(r["rev_refs"] or "[]")
        r["say"] = SAY.get(r["claim"] if r["status"] == "usable" else (r["reason"] or r["status"]), "")
        groups[r["status"]].append(r)
    if anchor is not None and not rows:
        a = anchors.get(anchor)
        if a and not a["eligible"]:
            return {"state": "ok", "groups": {"none": [{"anchor": anchor, "status": "none", "reason": "short_quote"}]}}
    return {"state": "ok", "groups": dict(groups),
            "by_relation": {rel: Counter(r["status"] for r in rows if r["relation"] == rel)
                            for rel in sorted({r["relation"] for r in rows})}}


def recheck(r, entry, items, strobe_rows, manual_now, ix, e, body, path, chunk, vis):

    here = {"day": e["day"], "at": e.get("at"), "sid": e.get("sid")}
    rel, anchor = r["relation"], r["anchor"]
    yitem = items[int(entry[1:])] if entry.startswith("Y") and int(entry[1:]) < len(items) else None
    if rel == "yuugao_quote":
        if yitem is None:
            return False
        q = next((q for q in quotes_in(yitem["fields"].get("ユーザーの言葉", [])) if f"words:{q['occ']}" == anchor), None)
        return bool(q) and q["q"] in body and e["who"] == "ふ" and (not q["stated"] or stated_ok(here, q["stated"]))
    if rel == "strobe_quote":
        row = strobe_rows.get(entry)
        q = next((q for q in (row or {}).get("quotes", []) if f"line:{q['occ']}" == anchor), None)
        if not q or q["q"] not in body:
            return False
        off = (date.fromisoformat(e["day"]) - row["day"]).days
        return abs(off) <= 1 and off == r["day_offset"]
    if rel == "manual":
        row = strobe_rows.get(entry)
        q = next((q for q in (row or {}).get("quotes", []) if f"line:{q['occ']}" == anchor), None)
        return bool(q) and bool(row["mark"]) and any(
            m.get("file") == path and m.get("i") == chunk and m.get("sha") == e["sha"]
            and m.get("day") == row["day"].isoformat() and m.get("mark") == row["mark"]
            and m.get("quote_sha") == sha1(q["raw"]) for m in manual_now)
    if rel in ("revision_trace", "revision_basis"):
        if ix is None or yitem is None:
            return False
        _, rid, n = anchor.split(":")
        rev = ix["by_id"].get(rid)
        if not rev or rev["ent"]["no"] != yitem["ordinal"]:
            return False
        if rel == "revision_trace":
            t = rev["traces"][int(n) - 1] if len(rev["traces"]) >= int(n) else None
            name = ms.norm_name(t["name"]) if t else ""
            if not t or name != f"tm:{path[len(TM):-len('.md.b64')]}" or not path.startswith(TM):
                return False
            hits = ms.trace_hits(t, name, vis)
            return len(hits) == 1 and chunk_of_line(vis, hits[0]) == chunk
        basis = rev["f"].get("よりどころ", "")
        q = next((q for q in quotes_in([basis]) if str(q["occ"]) == n), None) if basis.startswith("ユーザーの言葉") else None
        return bool(q) and bool(q["stated"]) and q["q"] in body and e["who"] == "ふ" and stated_ok(here, q["stated"])
    return False


def expand(w, out, snap, entry, anchor=None, limit=5):
    if entry is None:
        return {"state": "empty", "items": [], "read": 0, "say": SAY["empty"]}
    res = resolve(w, out, snap, entry, anchor)
    if res["state"] != "ok":
        return {"state": res["state"], "items": [], "read": 0, "say": SAY.get(res["state"], "")}
    st0, rg0 = stamps(w), ranges(w)
    if snapshot_of(st0) != snap:
        return {"state": "changed", "items": [], "read": 0, "say": SAY["changed"]}
    usable = res["groups"].get("usable", [])
    by_pos = defaultdict(list)
    for r in usable:
        by_pos[(r["path"], r["chunk"])].append(r)
    order = sorted(by_pos)
    cat = load_catalog(w)
    cat_at = {(e["file"], e["i"]): e for e in cat["entries"] if e["kind"] == "utterance"}
    ytext = w.sealed(w.yuugao)
    items = parse_yuugao(ytext)
    ix, ix_err = rev_index(ytext)
    strobe_rows = {strobe_key(r["line"]): r for r in parse_strobe(w.sealed(w.strobe))}
    try:
        manual_now = json.loads(w.sealed(w.links))["links"]
    except FileNotFoundError:
        manual_now = []
    thing = items[int(entry[1:])]["title"] if entry.startswith("Y") and int(entry[1:]) < len(items) else None
    vis_cache, out_items, withheld = {}, [], Counter()
    read = 0
    for path, chunk in order[:limit]:
        rows = by_pos[(path, chunk)]
        e = cat_at.get((path, chunk))
        if not e or e.get("scene") != "with_user" or not guard.eligible(e, rg0):
            withheld["unavailable"] += 1
            continue
        if path not in vis_cache:
            cs = omoide.chunks(w.sealed(w.root / path))
            vis = [""] * len(cs)
            for (f, i), ce in cat_at.items():
                if f == path and guard.eligible(ce, rg0) and 0 <= i < len(cs):
                    vis[i] = cs[i]
            vis_cache[path] = (cs, vis)
        cs, vis = vis_cache[path]
        if not 0 <= chunk < len(cs) or sha1(cs[chunk]) != e["sha"] or e["who"] != rows[0]["speaker"]:
            withheld["identity_changed"] += 1
            continue
        read += 1
        body = body_of(cs[chunk])
        bad = None
        for r in rows:
            if not recheck(r, entry, items, strobe_rows, manual_now, ix, e, body, path, chunk, vis):
                bad = "anchor_changed"
        if bad:
            withheld[bad] += 1
            continue
        try:
            if ix is None:
                raise tr.Withhold(ix_err)
            note, refs = tr.correction(ix, e, {path: vis}, thing, rg0)
        except tr.Withhold as x:
            withheld["revision" if x.args[0] != "unsupported_source" else "unsupported_source"] += 1
            continue
        out_items.append({"path": path, "chunk": chunk, "speaker": e["who"], "text": cs[chunk],
                          "revision_note": note, "revision_refs": list(refs),
                          "relations": sorted({r["relation"] for r in rows}),
                          "anchors": sorted({r["anchor"] for r in rows}),
                          "claims": sorted({r["claim"] for r in rows}),
                          "say": [SAY[c] for c in sorted({r["claim"] for r in rows}) if c in SAY]})
    st1 = stamps(w)
    if st1 != st0 or ranges(w) != rg0 or snapshot_of(st1) != snap:
        return {"state": "changed", "items": [], "read": 0, "say": SAY["changed"]}
    return {"state": "ok", "items": out_items, "read": read, "withheld": dict(withheld),
            "remaining": max(0, len(order) - limit), "positions": len(order)}


def public(x):
    def guard_(v):
        if isinstance(v, dict):
            assert all(re.fullmatch(r"[A-Za-z0-9_:.]+", str(k)) for k in v), "key"
            for y in v.values():
                guard_(y)
        elif isinstance(v, (list, tuple)):
            for y in v:
                guard_(y)
        elif isinstance(v, str):
            assert re.fullmatch(r"[A-Za-z0-9_:.\-]*", v), "string"
        else:
            assert v is None or type(v) in (int, float, bool), "value"
    guard_(x)
    print(json.dumps(x, indent=2, sort_keys=True, ensure_ascii=True))


def summarize_resolve(res):
    if res["state"] != "ok":
        return {"state": res["state"]}
    return {"state": "ok", "status": {k: len(v) for k, v in res["groups"].items()},
            "by_relation": {k: dict(v) for k, v in res["by_relation"].items()},
            "positions": len({(r["path"], r["chunk"]) for g in res["groups"].values() for r in g if r.get("path")})}


def summarize_expand(res):
    return {k: res[k] for k in ("state", "read", "withheld", "remaining", "positions") if k in res} | \
        {"returned": len(res.get("items", []))}


def bound_key(a):

    if a.key:
        snap, sep, entry = a.key.partition(":")
        if not sep or not snap or not entry or (a.snapshot and a.snapshot != snap) or (a.entry and a.entry != entry):
            raise Stop("key_unbound")
        return snap, entry
    if a.entry and not a.snapshot:
        raise Stop("key_unbound")
    return a.snapshot, a.entry


def main():


    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["build", "key", "resolve", "expand", "status",
                                    "find", "dialogue", "more"])
    ap.add_argument("--root", default=str(REAL))
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--snapshot")
    ap.add_argument("--entry")
    ap.add_argument("--key", help="key が出した「版:項目」。--entry を使うなら --snapshot も要る")
    ap.add_argument("--anchor")
    ap.add_argument("--limit", type=int, default=5)
    ap.add_argument("--title-stdin", action="store_true")
    ap.add_argument("--side", default="both", choices=["both", "claude", "user"])
    ap.add_argument("--keys", action="append", default=[], help="「版:U番号」。いくつでも")
    ap.add_argument("--direction", choices=["before", "after"])
    ap.add_argument("--budget", type=int)
    a = ap.parse_args()
    w = World(a.root)
    try:
        if a.cmd == "build":
            return public(build(w, a.out))
        if a.cmd in ("find", "dialogue", "more"):
            import _kaiwa as D
            budget = a.budget if a.budget is not None else D.DEFAULT_BUDGET
            if a.cmd == "find":
                snap = a.snapshot or current_snapshot(a.out)
                res = D.candidates(w, a.out, snap, sys.stdin.read(), a.side)
                shown = {"state": res["state"], "total": res.get("total", 0), "snapshot": snap}
                if not w.real:
                    shown["keys"] = [f"{snap}:{k}" for k in res.get("keys", [])]
                return public(shown)
            pairs = [k.partition(":") for k in (a.keys or ([a.key] if a.key else []))]
            if any(not sep or not sn or not e for sn, sep, e in pairs) or len({sn for sn, _, _ in pairs}) > 1:
                raise Stop("key_unbound")
            snap = pairs[0][0] if pairs else None
            if a.cmd == "dialogue":
                res = D.dialogue(w, a.out, snap, [e for _, _, e in pairs], budget)
                return public(D.summarize(res) if w.real else {"state": res["state"], "read": res.get("read", 0)})
            if len(pairs) != 1 or not a.direction:
                raise Stop("key_unbound")
            res = D.more(w, a.out, snap, pairs[0][2], a.direction, budget)
            return public({"state": res["state"], "read": len(res.get("items", [])), "stop": res.get("stop")})
        if a.cmd == "status":
            snap, live = current_snapshot(a.out), snapshot_of(stamps(w))
            return public({"current": snap, "live": live, "fresh": snap == live})
        if a.cmd == "key":

            snap, live = current_snapshot(a.out), snapshot_of(stamps(w))
            if snap != live:
                return public({"state": "snapshot_stale"})
            entry = key_for_title(w, sys.stdin.read()) if a.title_stdin else None
            return public({"state": "ok", "entry": entry, "snapshot": snap,
                           "key": f"{snap}:{entry}" if entry else None})
        snap, entry = bound_key(a)
        if a.cmd == "resolve":
            return public(summarize_resolve(resolve(w, a.out, snap, entry, a.anchor)))
        if a.cmd == "expand":
            return public(summarize_expand(expand(w, a.out, snap, entry, a.anchor, a.limit)))
    except (Stop, ms.Unavailable) as s:     # 核の口が使えないときも、決まった名前だけを出して止まる
        public({"state": "stopped", "reason": s.args[0]})
        sys.exit(1)


if __name__ == "__main__":
    main()

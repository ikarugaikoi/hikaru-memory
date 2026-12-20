#!/usr/bin/env python3


import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import numpy as np                                    # noqa: E402
import _hk                                            # noqa: E402
import _yuugao_rank as R                              # noqa: E402
from _tool_data import read_protected_text, read_rebuildable_json   # noqa: E402

GEOM = HERE / "index" / "yuugao-geom"
PAIRS = GEOM / "pairs.json.b64"
CURRENT = GEOM / "CURRENT.json"
RUNS = GEOM / "runs"
CACHE = GEOM / "keycache.npz"
DELIVER = GEOM / "deliver.on"
MODE_FILE = GEOM / "mode"
BUILD_STAMP = GEOM / ".build.stamp"
SCHEMA = "yuugao-find-v1"
K = 4
BUDGET = 1600
LABEL = 40
KEEP_RUNS = 3
BUILD_EVERY = 120
WIDTH = 1024


def code_stamp():
    return {n: hashlib.sha256((HERE / n).read_bytes()).hexdigest()[:16] for n in ("_yuugao_find.py", "_yuugao_rank.py")}


def mode_now(override=None):
    if override:
        if override not in R.MODES:
            raise SystemExit("mode は soft か cosine")
        return override
    try:
        m = MODE_FILE.read_text().strip()
    except FileNotFoundError:
        return "soft"
    return m if m in R.MODES else "soft"


def label_of(item):

    vals = item["fields"].get("説明") or []
    s = re.sub(r"（くわしくは[^）]*）", "", " ".join(vals)).strip()
    s = s.split("。")[0]
    cut = s.find("（")
    if cut >= 8:
        s = s[:cut]
    return s if len(s) <= LABEL else s[:LABEL - 1] + "…"


def entries_now(cat, ytext):

    import _dedokoro as S
    items = S.parse_yuugao(ytext)
    count = Counter(it["title"] for it in items)
    things = cat.get("things") or {}
    out = []
    for it in items:
        t = it["title"]
        if count[t] != 1 or t not in things:
            continue
        aliases = list(dict.fromkeys(a for a in things[t].get("aliases", ()) if a.lower() != t.lower()))
        out.append((t, aliases, label_of(it)))
    return out


def load_pairs():
    try:
        doc = json.loads(read_protected_text(PAIRS))
    except FileNotFoundError:
        return []
    assert doc.get("protocol") == "yuugao-geom-pairs-v1"
    return doc["entries"]


def seed_status(cat, pairs, ranges):

    import _taguri_guard as guard
    at = {(e["file"], e["sha"]): e for e in cat.get("entries", ()) if e.get("kind") == "utterance"}
    out = []
    for p in pairs:
        s = p["seed"]
        e = at.get((s["file"], s["sha"]))
        out.append(bool(e and e.get("who") == "ふ" and e.get("scene") == "with_user" and e.get("day") == s["day"]
                        and guard.eligible(e, ranges)))
    return out


def live_inputs(cat, ytext, ranges):
    ents = entries_now(cat, ytext)
    pairs = load_pairs()
    ok = seed_status(cat, pairs, ranges)
    raw = PAIRS.read_bytes() if PAIRS.exists() else b""
    import _embed
    body = {"schema": SCHEMA, "rank": R.VERSION, "model": _embed.DEFAULT_MODEL, "code": code_stamp(),
            "entries": ents, "pairs": hashlib.sha256(raw).hexdigest(), "seeds": ok}
    digest = hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    return digest, ents, pairs, ok


def _write_atomic(path, data, mode=0o600):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _save_npy(path, arr):
    import io
    b = io.BytesIO()
    np.save(b, arr, allow_pickle=False)
    _write_atomic(path, b.getvalue())


def encode_texts(texts):

    import _embed
    cache = {}
    if CACHE.exists():
        with np.load(CACHE, allow_pickle=False) as z:
            if str(z["model"]) == _embed.DEFAULT_MODEL:
                cache = dict(zip(z["shas"].tolist(), z["vecs"]))
    shas = [_embed.sha(t) for t in texts]
    need = sorted({t for t, s in zip(texts, shas) if s not in cache})
    if need:
        vecs = _embed.Embedder().passages(need)
        for t, v in zip(need, vecs):
            cache[_embed.sha(t)] = np.asarray(v, dtype=np.float32)
        keys = sorted(cache)
        import io
        b = io.BytesIO()
        np.savez(b, model=np.array(_embed.DEFAULT_MODEL), shas=np.array(keys), vecs=np.stack([cache[k] for k in keys]))
        _write_atomic(CACHE, b.getvalue())
    return np.stack([cache[s] for s in shas]).astype(np.float64), len(need)


def build(force=False, rebuild_catalog=True):
    import _koyori
    import _taguri_guard as guard
    import _embed
    GEOM.mkdir(mode=0o700, parents=True, exist_ok=True)
    with _hk.lock(GEOM):
        cat = _koyori.load() if rebuild_catalog else read_rebuildable_json(_koyori.CATALOG)
        if not (isinstance(cat, dict) and _koyori._fresh(cat, _koyori.signature())):
            return {"state": "catalog_stale"}
        ytext = read_protected_text(_koyori.YUUGAO)
        ranges = guard.ranges_now()
        digest, ents, pairs, ok = live_inputs(cat, ytext, ranges)
        cur = current()
        title_ix = {t: i for i, (t, _, _) in enumerate(ents)}
        ix = None

        def usable():

            return [p for p, good in zip(pairs, ok) if good and p["title"] in title_ix and ix.rows.get(p["seed"]["sha"])]

        def content():

            return hashlib.sha256(json.dumps([digest, sorted({p["seed"]["sha"] for p in usable()})]).encode()).hexdigest()
        if cur and cur.get("digest") == digest:
            try:
                old = Run(cur["version"])
            except (OSError, ValueError, KeyError, json.JSONDecodeError):
                old = None
            if old and not force and not old.meta.get("skipped_seed_unembedded"):
                return {"state": "unchanged", "version": old.ver}
            if old:
                ix = _embed.Index()
                if not force and content() == cur.get("content"):
                    return {"state": "unchanged", "version": old.ver}

                if sum(len(p["cues"]) for p in usable()) < old.meta.get("pairs", 0):
                    return {"state": "vectors_missing", "version": old.ver}
        ix = ix or _embed.Index()

        ver = hashlib.sha256(f"{content()} {time.time_ns()}".encode()).hexdigest()[:12]
        stats = Counter()
        cue_keys = defaultdict(list)
        seeds, cues = [], []
        for p, good in zip(pairs, ok):
            n = len(p["cues"])
            i = title_ix.get(p["title"])
            if i is None:
                stats["skipped_no_entry"] += n
                continue
            if not good:
                stats["skipped_seed_unavailable"] += n
                continue
            rows = ix.rows.get(p["seed"]["sha"])
            if not rows:
                stats["skipped_seed_unembedded"] += n
                continue
            sv = R.normalize(ix.vectors[rows].astype(np.float64).sum(0))
            for c in p["cues"]:
                seeds.append(sv)
                cues.append(c)
                cue_keys[i].append(c)
            stats["pairs"] += n
        with_cues = len(cue_keys)
        keys, owners = [], []
        for i, (t, aliases, _) in enumerate(ents):
            ks = [t, *aliases]
            ks += [c for c in dict.fromkeys(cue_keys[i]) if c not in ks]
            keys += ks
            owners += [i] * len(ks)
        texts = sorted(set(keys) | set(cues))
        vecs, encoded = encode_texts(texts)
        vec = dict(zip(texts, R.normalize(vecs)))
        W = np.stack([vec[k] for k in keys])
        D = (np.stack(seeds) - np.stack([vec[c] for c in cues])) if seeds else np.zeros((0, W.shape[1]))
        axes, shrink = R.geometry(D, W.shape[1])
        run = RUNS / ver
        tmpdir = RUNS / f".{ver}.tmp-{os.getpid()}"
        if tmpdir.exists():
            shutil.rmtree(tmpdir)
        tmpdir.mkdir(mode=0o700, parents=True)
        _hk.write_sealed(tmpdir / "keys.json.b64", json.dumps(
            {"entries": [{"title": t, "label": lb} for t, _, lb in ents], "keys": keys, "owners": owners},
            ensure_ascii=False, separators=(",", ":")))
        _save_npy(tmpdir / "keyvecs.npy", W.astype(np.float32))
        _save_npy(tmpdir / "axes.npy", axes)
        _save_npy(tmpdir / "shrink.npy", shrink)
        meta = {"version": ver, "digest": digest, "schema": SCHEMA, "rank": R.VERSION, "model": _embed.DEFAULT_MODEL,
                "entries": len(ents), "keys": len(keys), "pair_rows": len(D), "rank_axes": int(axes.shape[1]),
                "entries_with_cues": with_cues, "encoded_now": encoded, **stats,
                "built_at": datetime.now(_hk.JST).isoformat(timespec="seconds")}
        _write_atomic(tmpdir / "meta.json", json.dumps(meta, sort_keys=True).encode())

        cat2 = read_rebuildable_json(_koyori.CATALOG)
        if not isinstance(cat2, dict) or live_inputs(cat2, read_protected_text(_koyori.YUUGAO), guard.ranges_now())[0] != digest:
            shutil.rmtree(tmpdir)
            return {"state": "inputs_changed", "version": ver}
        os.replace(tmpdir, run)
        _write_atomic(CURRENT, json.dumps({"version": ver, "digest": digest, "content": content()}).encode())
        for old in sorted((p for p in RUNS.iterdir() if p.is_dir() and not p.name.startswith(".") and p.name != ver),
                          key=lambda p: p.stat().st_mtime)[:-(KEEP_RUNS - 1) or None]:
            shutil.rmtree(old, ignore_errors=True)
        return {"state": "built", **{k: v for k, v in meta.items() if k not in ("digest",)}}


def current():
    try:
        c = json.loads(CURRENT.read_text())
        return c if isinstance(c, dict) and re.fullmatch(r"[0-9a-f]{12}", str(c.get("version", ""))) else None
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def load_array(path):

    try:
        return np.load(path, allow_pickle=False)
    except EOFError as error:
        raise ValueError("damaged run") from error


class Run:


    def __init__(self, ver):
        d = RUNS / ver
        self.ver = ver
        self.meta = json.loads((d / "meta.json").read_text())
        k = json.loads(read_protected_text(d / "keys.json.b64"))
        self.entries, self.keys, self.owners = k["entries"], k["keys"], np.array(k["owners"], dtype=int)
        self.W = load_array(d / "keyvecs.npy").astype(np.float64)
        self.axes = load_array(d / "axes.npy")
        self.shrink = load_array(d / "shrink.npy")
        if not (self.meta.get("version") == ver and len(self.W) == len(self.keys) == len(self.owners)
                and self.axes.shape[1] == len(self.shrink)):
            raise ValueError("damaged run")
        self.digest = self.meta["digest"]

    def order(self, qvec, mode):
        return R.rank(np.atleast_2d(qvec), self.W, self.owners, len(self.entries), self.axes, self.shrink, mode)[0]

    def item(self, n):
        e = self.entries[n]
        return {"key": f"{self.ver}:{n}", "title": e["title"], "label": e["label"]}


def ready(cat, ytext, ranges):

    cur = current()
    if cur is None:
        return "no_index", None
    if live_inputs(cat, ytext, ranges)[0] != cur["digest"]:
        return "stale", None
    try:
        return "ok", Run(cur["version"])
    except (OSError, ValueError, KeyError, json.JSONDecodeError):
        return "damaged", None


def build_later():

    GEOM.mkdir(mode=0o700, parents=True, exist_ok=True)
    if _hk.lock_held(GEOM):
        return False
    try:
        if time.time() - BUILD_STAMP.stat().st_mtime < BUILD_EVERY:
            return False
    except FileNotFoundError:
        pass
    BUILD_STAMP.touch()
    subprocess.Popen([sys.executable, "-B", str(HERE / "_yuugao_find.py"), "build", "--background"],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True, close_fds=True)
    return True


_MARKS = r"""\s　、。，．,.!！?？…~〜「」『』（）()【】\[\]・:：;；\"'“”‘’\-_*＊♪☆★♡❤️💤"""
_STRIP = re.compile(r"[ー" + _MARKS + r"]+")
_STRIP_KEEP = re.compile(r"[" + _MARKS + r"]+")
_NAME = r"(?:claude|hikaru|クロード|ひかる|克劳德)?"

_ERRAND = ("买|洗|吃|做|拿|取|倒|接|喝|换|收|晾|热|煮|烧|充|冲|刷|擦|扔|丢|打|晒|出门|办事|上班|"
           "开会|工作|学习|购物|超市|便利店|郵便局|邮局|拿快递|取快递|睡")
_CLOSING = [re.compile(p) for p in (

    r"(?:嗯|恩|哦|噢|喔|欸|诶|唔|好|行|对|是|啊|呀|哈|嘻|嘿|ok|okay|un|うん|ええ|はい|そう|へえ|ふーん|ふふ|ほう|なるほど)+(?:的|吧|啊|呀|哒|嘞|啦|滴|呢|ね|よ|な)*" + _NAME,
    r"(?:好的|好吧|好呀|好嘞|好哒|可以|没事|没关系|收到|知道了|明白了?|了解|懂了|对的|是的|确实|也是|そうだね|そうか|そっか|わかった|分かった|りょうかい|了解です|ありがと(?:う)?|谢谢你?|多谢)+" + _NAME,

    r"(?:那我?)?(?:先|就)?(?:去)?(?:睡了|睡觉了?|睡啦|去睡了?|睡吧)(?:哦|啦|了)?" + _NAME,
    r"(?:晚安|おやすみ(?:なさい)?|おやすみー*|寝る(?:ね|よ)?|寝ます|ねる|じゃあね|またね|また明日|拜拜|bye|byebye|再见|回头见|明天见)+" + _NAME + r"(?:晚安|おやすみ(?:なさい)?)?",

    r"(?:那|じゃあ)?我?(?:先|就)?去(?:" + _ERRAND + r")[^吗呢嘛か了啦咯年]{0,4}(?:了|啦|一下|一下下|咯)?" + _NAME,
    r"(?:行ってきます|いってきます|行ってくる|いってくる|出门了|出发了|走了|我走了|我出门了|我回来了|回来了|ただいま|おかえり)" + _NAME,
)]


def quiet(prompt):

    import _taguri
    s = unicodedata.normalize("NFKC", prompt or "").casefold()
    if len(_taguri.PUNCT.sub("", s)) < _taguri.MIN_QUERY:
        return "short"
    if any(p.fullmatch(bare) for bare in {_STRIP.sub("", s), _STRIP_KEEP.sub("", s)} for p in _CLOSING):
        return "closing"
    return None


def offer(run, qvec, mode, drop=()):

    top = run.order(qvec, mode)[:K]
    return [run.item(int(n)) for n in top if run.entries[int(n)]["title"] not in drop]


def offer_block(items):
    lines = ["（夕顔の候補。必要なら開ける：.tools/bin/yuugao show 鍵）"]
    for it in items:
        lines.append(f"- {it['title']}［{it['key']}］" + (f"　{it['label']}" if it["label"] else ""))
    lines.append("（手もとに置くだけ。開かなくてもいい。どこから来たかは話に出さない）")
    return "\n".join(lines)


def search(text, mode=None, k=K):
    import _koyori
    import _taguri_guard as guard
    import _embed
    mode = mode_now(mode)
    cat = _koyori.load()
    ytext = read_protected_text(_koyori.YUUGAO)
    ranges = guard.ranges_now()
    state, run = ready(cat, ytext, ranges)
    if state != "ok":
        r = build(rebuild_catalog=False)
        if r["state"] not in ("built", "unchanged", "vectors_missing"):
            return {"state": r["state"]}
        state, run = ready(cat, ytext, ranges)
        if state != "ok":
            return {"state": state}
    q = _embed.Embedder().queries([text])[0]
    order = run.order(q, mode)
    return {"state": "ok", "mode": mode, "version": run.ver, "items": [run.item(int(n)) for n in order[:k]]}


def _dedokoro_view(rebuild=True):

    import _koyori
    import _dedokoro as S
    import _kaiwa as D
    _koyori.load()
    w = S.World(S.REAL)
    live = S.snapshot_of(S.stamps(w))
    if S.current_snapshot(S.OUT) != live and rebuild:
        S.build(w, S.OUT)
        for old in sorted((p for p in S.runs_dir(S.OUT).iterdir() if p.is_dir() and p.name != live),
                          key=lambda p: p.stat().st_mtime)[:-(KEEP_RUNS - 1) or None]:
            shutil.rmtree(old, ignore_errors=True)
    snap = S.current_snapshot(S.OUT)
    return w, snap, D.View(w, S.OUT, snap)


SAY = {
    "old_key": "この鍵は古い版のもの。開かずに止めた。もう一度探してから開く。",
    "stale": "夕顔か記録が変わったので、候補の版が古くなっている。もう一度探してから開く。",
    "no_source": "この項目には、確かめられた出どころがない。項目のことは夕顔で読める（fuutou komoku）。",
    "not_found": "この鍵の項目は、いまの夕顔にない。",
    "bad_key": "鍵の形が違う。「版:番号」か「版:U番号」。",
}


def parse_keys(keys):
    ent, utt = [], []
    for k in keys:
        ver, sep, rest = k.partition(":")
        if not sep or not ver or not rest:
            return None, None
        if rest[:1] == "U" and rest[1:].isdigit():
            utt.append((ver, rest))
        elif rest.isdigit():
            ent.append((ver, int(rest)))
        else:
            return None, None
    return ent, utt


def open_keys(keys, budget=BUDGET):
    import _koyori
    import _taguri_guard as guard
    import _dedokoro as S
    import _kaiwa as D
    ent, utt = parse_keys(keys)
    if ent is None:
        return {"state": "bad_key", "say": SAY["bad_key"]}
    notes = []
    titles = []
    if ent:
        cur = current()
        if cur is None or any(v != cur["version"] for v, _ in ent):
            return {"state": "old_key", "say": SAY["old_key"]}
        cat = _koyori.load()
        if live_inputs(cat, read_protected_text(_koyori.YUUGAO), guard.ranges_now())[0] != cur["digest"]:
            return {"state": "stale", "say": SAY["stale"]}
        run = Run(cur["version"])
        for _, n in ent:
            if not 0 <= n < len(run.entries):
                return {"state": "old_key", "say": SAY["old_key"]}
            titles.append(run.entries[n]["title"])
    w, snap, v = _dedokoro_view(rebuild=not utt)
    if v.state != "ok":
        return {"state": v.state, "say": S.SAY.get(v.state, "")}
    if utt and any(sn != snap for sn, _ in utt):
        return {"state": "old_key", "say": SAY["old_key"]}
    us, extra, marks, per, names = [], {}, defaultdict(set), {}, {}
    for title in titles:
        ords = [it["ordinal"] for it in v.items if it["title"] == title]
        if len(ords) != 1:
            per[title] = "not_found"
            continue
        entry = f"Y{ords[0]}"
        names[entry] = title
        res = S.resolve(w, S.OUT, snap, entry)
        if res["state"] != "ok":
            per[title] = res["state"]
            continue
        found = 0
        for r in res["groups"].get("usable", []):
            u = v.by_pos.get((r["path"], r["chunk"]))
            if u is None:
                continue
            us.append(f"U{u}")
            extra.setdefault(u, set()).add(title)
            marks[u].add(f"source:{entry}:{r['anchor']}")
            found += 1
        per[title] = "ok" if found else "no_source"
    for _, k in utt:
        us.append(k)
    us = list(dict.fromkeys(us))
    if not us:
        return {"state": "ok", "snapshot": snap, "per": per, "groups": [], "read": 0, "used": 0}
    res = D.dialogue(w, S.OUT, snap, us, budget, view=v, extra=extra, marks=marks)
    res["snapshot"], res["per"], res["names"] = snap, per, names
    return res


def more(key, direction, budget=BUDGET):
    import _dedokoro as S
    import _kaiwa as D
    sn, sep, u = key.partition(":")
    if not sep or direction not in ("before", "after"):
        return {"state": "bad_key", "say": SAY["bad_key"]}
    w, snap, v = _dedokoro_view(rebuild=False)
    if sn != snap:
        return {"state": "old_key", "say": SAY["old_key"]}
    res = D.more(w, S.OUT, snap, u, direction, budget, view=v)
    res["snapshot"] = snap
    return res


def phrase(text, side="both", limit=10):
    import _dedokoro as S
    import _kaiwa as D
    w, snap, v = _dedokoro_view()
    if v.state != "ok":
        return {"state": v.state}
    side = {"user": "user", "assistant": "claude"}.get(side, side)
    res = D.Finder(v).find(text, side, limit=10 ** 9)
    rows, seen = [], 0
    for k in sorted(res.get("keys", []), key=D.bare, reverse=True):
        if len(rows) == limit:
            break
        seen += 1
        r = v.utt[D.bare(k)]
        ok, body, note, _ = v.check(D.bare(k))
        if not ok:
            continue
        b = S.body_of(body)
        pos = b.find(S.nfc(text).strip())
        lo = max(0, pos - 15)
        snip = ("…" if lo else "") + b[lo:lo + 50].replace("\n", " ") + ("…" if lo + 50 < len(b) else "")
        rows.append({"key": f"{snap}:{k}", "day": r["day"], "at": (r["at"] or "")[11:16],
                     "who": "わたし" if r["speaker"] == "Claude" else "ユーザー", "snip": snip, "revision": note})
    return {"state": res["state"], "unchecked": res.get("total", 0) - seen, "rows": rows}


def show_dialogue(res):
    out = []
    if res.get("say"):
        out.append(res["say"])
    for title, st in (res.get("per") or {}).items():
        if st != "ok":
            out.append(f"「{title}」：" + (SAY.get(st) or st))
    for g in res.get("groups", []):
        for bl in g["blocks"]:
            out.append("")
            out.append(f"―― {bl[0]['at'][:10] if bl[0].get('at') else ''} の場面 ――")
            for x in bl:
                out.append(x["text"].rstrip())
                src = sorted({(res.get("names") or {}).get(m.split(":")[1], "") for m in x["marks"] if m.startswith("source:")} - {""})
                if src:
                    out.append("　↑ 夕顔「" + "」「".join(src) + "」が引いている言葉")
                elif "entry" in x["marks"]:
                    out.append("　↑ 開いた発言")
                if x["later_revision"]:
                    out.append(f"　⤷ {x['later_revision_label']}：{x['later_revision']}")
            out.append(f"（前を読む：yuugao turn {res['snapshot']}:{bl[0]['key']} mae ／ "
                       f"後を読む：yuugao turn {res['snapshot']}:{bl[-1]['key']} ato）")
    for k, c in (res.get("centers") or {}).items():
        says = c.get("say") or []
        says = [says] if isinstance(says, str) else says
        for s in says:
            if s:
                out.append(f"（{k}：{s}）")
    if res.get("state") == "ok":
        out.append(f"（{res.get('used', 0)} / {res.get('budget', BUDGET)} 字）")
    return "\n".join(out).strip() or "（開けるものはなかった）"


def show_more(res):
    if res.get("state") != "ok":
        return res.get("say") or {"withheld": "この発言は、いまは開けない。"}.get(res["state"], res["state"])
    out = []
    for x in res["items"]:
        out.append(x["text"].rstrip())
        if x["later_revision"]:
            out.append(f"　⤷ {x['later_revision_label']}：{x['later_revision']}")
    import _kaiwa as D
    if res.get("stop"):
        out.append("（" + D.SAY.get(res["stop"], res["stop"]) + "）")
    out.append(f"（次：yuugao turn {res['snapshot']}:{res['cursor']} …）")
    return "\n".join(out)


def status():
    cur = current()
    out = {"version": cur and cur["version"], "deliver": DELIVER.exists(), "mode": mode_now()}
    if cur:
        try:
            m = json.loads((RUNS / cur["version"] / "meta.json").read_text())
            out.update({k: m[k] for k in ("entries", "keys", "pair_rows", "rank_axes", "built_at") if k in m})
            out.update({k: v for k, v in m.items() if k.startswith("skipped_")})
        except (OSError, json.JSONDecodeError):
            out["damaged"] = True
        try:
            import _koyori
            import _taguri_guard as guard
            cat = read_rebuildable_json(_koyori.CATALOG)
            out["fresh"] = bool(isinstance(cat, dict)) and live_inputs(
                cat, read_protected_text(_koyori.YUUGAO), guard.ranges_now())[0] == cur["digest"]
        except Exception:
            out["fresh"] = None
    return out


def import_pairs(path):
    doc = json.loads(Path(path).read_text())
    assert doc.get("protocol") == "yuugao-geom-pairs-v1" and isinstance(doc.get("entries"), list)
    for p in doc["entries"]:
        assert set(p) == {"title", "seed", "cues"} and isinstance(p["cues"], list)
        assert all(isinstance(c, str) and c.strip() for c in p["cues"])
        assert {"file", "sha", "day", "who"} <= set(p["seed"]) and p["seed"]["who"] == "ふ"
    GEOM.mkdir(mode=0o700, parents=True, exist_ok=True)
    _hk.write_sealed(PAIRS, json.dumps(doc, ensure_ascii=False, separators=(",", ":")))
    os.chmod(PAIRS, 0o600)
    return {"entries": len(doc["entries"]), "rows": sum(len(p["cues"]) for p in doc["entries"])}


def main(argv=None):
    ap = argparse.ArgumentParser(prog="yuugao")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("find", help="言葉から夕顔の項目を探す（上位 4）")
    s.add_argument("text")
    s.add_argument("--mode", choices=R.MODES)
    s.add_argument("-k", type=int, default=K)
    o = sub.add_parser("show", help="項目の鍵か発言の鍵から、当時の会話を読み戻す（まとめて一つの予算）")
    o.add_argument("keys", nargs="+")
    o.add_argument("--budget", type=int, default=BUDGET)
    m = sub.add_parser("turn", help="続きを読む（端の発言の鍵と、mae か ato）")
    m.add_argument("key")
    m.add_argument("direction", choices=["mae", "ato"])
    m.add_argument("--budget", type=int, default=BUDGET)
    p = sub.add_parser("quote", help="言葉をそのまま含む発言を探す（話し手を選べる）")
    p.add_argument("text")
    p.add_argument("--side", choices=["both", "user", "assistant"], default="both")
    b = sub.add_parser("build")
    b.add_argument("--force", action="store_true")
    b.add_argument("--background", action="store_true")
    sub.add_parser("status")
    ip = sub.add_parser("import-pairs")
    ip.add_argument("path")
    a = ap.parse_args(argv)
    if a.cmd == "build":
        r = build(a.force, rebuild_catalog=not a.background)
        if not a.background:
            print(json.dumps(r, ensure_ascii=False, sort_keys=True))
        return 0
    if a.cmd == "status":
        print(json.dumps(status(), ensure_ascii=False, sort_keys=True))
        return 0
    if a.cmd == "import-pairs":
        print(json.dumps(import_pairs(a.path)))
        return 0
    if a.cmd == "find":
        r = search(a.text, a.mode, a.k)
        if r["state"] != "ok":
            print(f"いまは探せない（{r['state']}）。")
            return 1
        print(f"（並べ方：{r['mode']}）")
        for it in r["items"]:
            print(f"- {it['title']}［{it['key']}］" + (f"　{it['label']}" if it["label"] else ""))
        print("開くなら：.tools/bin/yuugao show 鍵（いくつでも。まとめて一つの予算）")
        return 0
    if a.cmd == "show":
        print(show_dialogue(open_keys(a.keys, a.budget)))
        return 0
    if a.cmd == "turn":
        print(show_more(more(a.key, "before" if a.direction == "mae" else "after", a.budget)))
        return 0
    if a.cmd == "quote":
        r = phrase(a.text, a.side)
        if r["state"] != "ok":
            print(f"いまは探せない（{r['state']}）。")
            return 1
        if not r["rows"]:
            print("その言葉をそのまま含む発言は、見えるところにはなかった。")
            return 0
        import _kaiwa as D
        for x in r["rows"]:
            print(f"- {x['day']} {x['at']} {x['who']}［{x['key']}］　{x['snip']}")
            if x["revision"]:
                print(f"　⤷ {D.SAY['later_revision']}：{x['revision']}")
        if r["unchecked"]:
            print(f"（これより前に、見せられるかまだ確かめていない当たりが {r['unchecked']} 件）")
        print("開くなら：.tools/bin/yuugao show 鍵")
        return 0


if __name__ == "__main__":
    sys.exit(main())

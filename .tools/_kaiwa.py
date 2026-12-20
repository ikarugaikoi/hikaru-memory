import json
from collections import Counter, defaultdict
from pathlib import Path

import _dedokoro as S

DEFAULT_BUDGET = 1600
MAX_BUDGET = 6000
SIDES = {"claude": ("Claude",), "user": ("ふ",), "both": ("ふ", "Claude")}

SAY = {
    "budget_insufficient": "真ん中の発言と、添えるべき直しだけで、もう予算に入らない。広げずに止める。",
    "context_limited": "前後は、ここまでしか確かめられなかった。",
    "segment_edge": "ここで場面が切れている。その先は、続きだと確かめられない。",
    "unsafe_neighbor": "隣の発言が確かめを通らなかったので、そちら側はここで止めた。",
    "budget": "予算に入るのはここまで。続きは、続けて読めば出てくる。",
    "later_revision": "のちの直し（このときには、まだなかったこと）",
    "view_mismatch": "鍵の版と、開いている索引の版が違う。ほかの版で読み替えずに、ここで止める。",
    "accounting_error": "出す文字の数え方が合わなかったので、何も出さない。",
}


def bare(key):
    return int(key[1:]) if isinstance(key, str) and key[:1] == "U" and key[1:].isdigit() else None


class View:


    def __init__(self, w, out, snap):
        self.w, self.out, self.snap, self.state = w, out, snap, "ok"
        if snap is None:
            self.state = "empty"
            return
        st = S.stamps(w)
        if S.snapshot_of(st) != snap:
            self.state = "snapshot_stale"
            return
        db = S.open_db(out, snap)
        if db is None:
            self.state = "snapshot_missing"
            return
        with db:
            self.utt = {r["u"]: dict(r) for r in db.execute(
                "SELECT u.*, d.path FROM utt u JOIN docs d ON d.doc=u.doc")}
            self.segs = {r["seg"]: dict(r) for r in db.execute("SELECT * FROM segs")}
            self.links_at = defaultdict(list)
            for r in db.execute("SELECT l.entry, l.anchor, l.relation, l.status, d.path, l.chunk FROM links l "
                                "JOIN docs d ON d.doc=l.doc"):
                self.links_at[(r["path"], r["chunk"])].append(dict(r))
        self.st0, self.rg0 = st, S.ranges(w)
        self.cat = S.load_catalog(w)
        self.cat_at = {(e["file"], e["i"]): e for e in self.cat["entries"] if e["kind"] == "utterance"}
        ytext = w.sealed(w.yuugao)
        self.items = S.parse_yuugao(ytext)
        self.ix, self.ix_err = S.rev_index(ytext)
        self.by_pos = {(r["path"], r["chunk"]): u for u, r in self.utt.items()}
        self.members = defaultdict(list)
        for u, r in sorted(self.utt.items(), key=lambda x: (x[1]["seg"], x[1]["pos"])):
            self.members[r["seg"]].append(u)
        self.files, self.cache = {}, {}

    def fresh(self):
        st = S.stamps(self.w)
        return st == self.st0 and S.ranges(self.w) == self.rg0 and S.snapshot_of(st) == self.snap

    def file(self, rel):
        if rel not in self.files:
            cs = S.omoide.chunks(self.w.sealed(self.w.root / rel))
            vis = [""] * len(cs)
            for (f, i), e in self.cat_at.items():
                if f == rel and 0 <= i < len(cs) and S.guard.eligible(e, self.rg0):
                    vis[i] = cs[i]
            self.files[rel] = (cs, vis)
        return self.files[rel]

    def now(self, u):

        r = self.utt[u]
        e = self.cat_at.get((r["path"], r["chunk"]))
        if not e:
            return None
        return dict(file=e["file"], i=e["i"], who=e["who"], day=e["day"], at=e.get("at"), sid=e.get("sid"),
                    hitotoki=e.get("hitotoki"))

    def linked_things(self, path, chunk):
        out = set()
        for lk in self.links_at.get((path, chunk), ()):
            if lk["entry"].startswith("Y"):
                k = int(lk["entry"][1:])
                if k < len(self.items):
                    out.add(self.items[k]["title"])
        return out

    def check(self, u, extra=()):

        r = self.utt.get(u)
        if r is None:
            return False, None, "", "unavailable"
        e = self.cat_at.get((r["path"], r["chunk"]))
        if not e or e.get("scene") != "with_user" or not S.guard.eligible(e, self.rg0):
            return False, None, "", "unavailable"
        if (e["who"], e["day"], e.get("at"), e.get("sid"), e.get("hitotoki")) != \
                (r["speaker"], r["day"], r["at"], r["sid"], r["hitotoki"]):
            return False, None, "", "identity_changed"
        cs, vis = self.file(r["path"])
        if not 0 <= r["chunk"] < len(cs) or S.sha1(cs[r["chunk"]]) != e["sha"]:
            return False, None, "", "identity_changed"
        notes, refs = [], set()
        for t in sorted({None} | self.linked_things(r["path"], r["chunk"]) | set(extra), key=lambda x: x or ""):
            key = (r["path"], r["chunk"], t)
            if key not in self.cache:
                try:
                    if self.ix is None:
                        raise S.tr.Withhold(self.ix_err)
                    note, rr = S.tr.correction(self.ix, e, {r["path"]: vis}, t, self.rg0)
                    self.cache[key] = (True, note, tuple(rr))
                except S.tr.Withhold as x:
                    self.cache[key] = (False, x.args[0], ())
            ok, note, rr = self.cache[key]
            if not ok:
                return False, None, "", note
            if note and note not in notes:
                notes.append(note)
                refs |= set(rr)
        return True, cs[r["chunk"]], "\n".join(notes), ""

    def joined(self, a, b):

        x, y = self.now(a), self.now(b)
        return bool(x and y) and S.continuous(x, y, self.rg0) == ""

    def citations(self, u):
        r = self.utt[u]
        return [{k: lk[k] for k in ("entry", "anchor", "relation", "status")}
                for lk in self.links_at.get((r["path"], r["chunk"]), ())]


def cost_of(text, note, marks=()):

    return len(text) + ((len(SAY["later_revision"]) + len(note)) if note else 0) + sum(len(m) for m in marks)


def own_view(v, w, out, snap):

    return (v.snap == snap and Path(v.w.root).resolve() == Path(w.root).resolve()
            and Path(v.out).resolve() == Path(out).resolve())


def deliver(v, us, budget, extra, marks):


    got, wins, used = {}, {}, 0
    for u in us:
        ok, text, note, why = v.check(u, extra.get(u, ()))
        if not ok:
            wins[u] = {"state": "withheld", "reason": why}
            continue
        c = cost_of(text, note, marks.get(u, ()))
        if used + c > budget:
            wins[u] = {"state": "budget_insufficient"}
            continue
        r = v.utt[u]
        used += c
        got[(r["seg"], r["pos"])] = (text, note, u)
        wins[u] = {"state": "ok", "seg": r["seg"], "lo": r["pos"], "hi": r["pos"], "center": r["pos"],
                   "stop": {"before": None, "after": None}}
    live = [u for u in us if wins[u]["state"] == "ok"]
    while any(not all(wins[u]["stop"].values()) for u in live):
        for u in live:
            win = wins[u]
            mem = v.members[win["seg"]]
            for side in ("before", "after"):
                if win["stop"][side]:
                    continue
                q = win["lo"] - 1 if side == "before" else win["hi"] + 1
                if q < 0 or q >= len(mem):
                    win["stop"][side] = "segment_edge"
                    continue
                a, b = (mem[q], mem[q + 1]) if side == "before" else (mem[q - 1], mem[q])
                if not v.joined(a, b):
                    win["stop"][side] = "segment_edge"
                    continue
                ok, t, n, _ = v.check(mem[q], extra.get(u, ()))
                if not ok:
                    win["stop"][side] = "unsafe_neighbor"
                    continue
                if (win["seg"], q) not in got:
                    c = cost_of(t, n)
                    if used + c > budget:
                        win["stop"][side] = "budget"
                        continue
                    used += c
                    got[(win["seg"], q)] = (t, n, mem[q])
                if side == "before":
                    win["lo"] = q
                else:
                    win["hi"] = q
    return wins, got, used


def summarize_window(v, u, win):
    r = v.utt[u]
    mem = v.members[r["seg"]]
    me = r["speaker"]
    before = [v.utt[mem[q]]["speaker"] for q in range(win["lo"], win["center"])]
    after = [v.utt[mem[q]]["speaker"] for q in range(win["center"] + 1, win["hi"] + 1)]
    seg = v.segs[r["seg"]]
    other_in_seg = (seg["n_claude"] if me == "ふ" else seg["n_user"]) > 0
    return {"other_before": any(s != me for s in before), "other_after": any(s != me for s in after),
            "only_center": not before and not after, "limited": [s for s, x in win["stop"].items() if x != "segment_edge"],
            "stops": dict(win["stop"]), "say": sorted({SAY[x] for x in win["stop"].values() if x and x != "segment_edge"}),
            "other_in_segment": other_in_seg, "n": win["hi"] - win["lo"] + 1}


def render(v, got, marks):

    by_seg = defaultdict(dict)
    for (seg, q), tn in got.items():
        by_seg[seg][q] = tn
    groups = []
    for seg in sorted(by_seg, key=lambda s: (v.segs[s]["doc"], v.segs[s]["first"])):
        qs = sorted(by_seg[seg])
        blocks, cur = [], []
        for q in qs:
            if cur and q != cur[-1] + 1:
                blocks.append(cur)
                cur = []
            cur.append(q)
        if cur:
            blocks.append(cur)
        out = []
        for bl in blocks:
            row = []
            for q in bl:
                t, n, u = by_seg[seg][q]
                row.append({"key": f"U{u}", "speaker": v.utt[u]["speaker"], "at": v.utt[u]["at"],
                            "turn": v.utt[u]["turn"], "text": t, "later_revision": n,
                            "later_revision_label": SAY["later_revision"] if n else "",
                            "marks": sorted(marks.get(u, ()))})
            out.append(row)
        groups.append({"seg": seg, "blocks": out})
    return groups


def refuse(state):
    return {"state": state, "groups": [], "read": 0, "used": 0,
            "say": SAY.get(state) or S.SAY.get(state, "")}


def dialogue(w, out, snap, keys, budget=DEFAULT_BUDGET, view=None, extra=None, marks=None, _hook=None):

    if not keys:
        return {"state": "empty", "groups": [], "read": 0, "used": 0}
    budget = max(0, min(int(budget), MAX_BUDGET))
    if view is not None and not own_view(view, w, out, snap):
        return refuse("view_mismatch")
    v = view or View(w, out, snap)
    if v.state != "ok":
        return refuse(v.state)
    if not v.fresh():
        return refuse("changed")
    us = []
    for k in keys:
        u = bare(k)
        if u is None or u not in v.utt:
            return refuse("not_indexed")
        us.append(u)
    us = sorted(set(us), key=lambda u: (v.utt[u]["path"], v.utt[u]["chunk"]))
    extra = extra or {}
    marks = {u: set(m) for u, m in (marks or {}).items()}
    for u in us:
        marks.setdefault(u, set()).add("entry")
    wins, got, used = deliver(v, us, budget, extra, marks)

    shown = {u: m for u, m in marks.items() if wins.get(u, {}).get("state") == "ok"}
    centers = {}
    for u in us:
        win = wins[u]
        if win["state"] == "ok":
            centers[f"U{u}"] = dict(summarize_window(v, u, win), state="ok")
        else:
            centers[f"U{u}"] = {"state": win["state"], "reason": win.get("reason", ""),
                                "say": SAY.get(win["state"]) or S.SAY.get(win.get("reason", ""), "")}
    if _hook:
        _hook()
    if not v.fresh():
        return refuse("changed")
    groups = render(v, got, shown)
    items = [x for g in groups for b in g["blocks"] for x in b]
    charged = sum(cost_of(x["text"], x["later_revision"], x["marks"]) for x in items)
    if charged != used or used > budget:
        return refuse("accounting_error")
    return {"state": "ok", "groups": groups, "centers": centers, "read": len(items), "budget": budget, "used": used}


def more(w, out, snap, key, direction, budget=DEFAULT_BUDGET, view=None):

    budget = max(0, min(int(budget), MAX_BUDGET))
    if view is not None and not own_view(view, w, out, snap):
        return {"state": "view_mismatch", "items": [], "used": 0}
    v = view or View(w, out, snap)
    if v.state != "ok":
        return {"state": v.state, "items": [], "used": 0}
    u = bare(key)
    if u is None or u not in v.utt or direction not in ("before", "after"):
        return {"state": "not_indexed", "items": [], "used": 0}
    if not v.fresh():
        return {"state": "changed", "items": [], "used": 0}
    ok, _, _, why = v.check(u)
    if not ok:
        return {"state": "withheld", "reason": why, "items": [], "used": 0}
    r = v.utt[u]
    mem = v.members[r["seg"]]
    q, used, items, stop = r["pos"], 0, [], None
    step = -1 if direction == "before" else 1
    while stop is None:
        nq = q + step
        if nq < 0 or nq >= len(mem) or not v.joined(*((mem[nq], mem[q]) if step < 0 else (mem[q], mem[nq]))):
            stop = "segment_edge"
            break
        ok, t, n, _ = v.check(mem[nq])
        if not ok:
            stop = "unsafe_neighbor"
            break
        if used + cost_of(t, n) > budget:
            stop = "budget"
            break
        used += cost_of(t, n)
        items.append({"key": f"U{mem[nq]}", "speaker": v.utt[mem[nq]]["speaker"], "at": v.utt[mem[nq]]["at"],
                      "turn": v.utt[mem[nq]]["turn"], "text": t, "later_revision": n,
                      "later_revision_label": SAY["later_revision"] if n else "", "marks": []})
        q = nq
    if not v.fresh():
        return {"state": "changed", "items": [], "used": 0}
    if step < 0:
        items.reverse()
    return {"state": "ok", "items": items, "stop": stop, "used": used,
            "cursor": items[0]["key"] if (items and step < 0) else (items[-1]["key"] if items else key)}


def from_source(w, out, snap, entry, anchor=None, budget=DEFAULT_BUDGET, view=None):

    if view is not None and not own_view(view, w, out, snap):
        return refuse("view_mismatch")
    res = S.resolve(w, out, snap, entry, anchor)
    if res["state"] != "ok":
        return refuse(res["state"])
    v = view or View(w, out, snap)
    if v.state != "ok":
        return refuse(v.state)
    thing = None
    if entry.startswith("Y") and int(entry[1:]) < len(v.items):
        thing = v.items[int(entry[1:])]["title"]
    keys, extra, marks = [], {}, defaultdict(set)
    for r in res["groups"].get("usable", []):
        u = v.by_pos.get((r["path"], r["chunk"]))
        if u is None:
            continue
        keys.append(f"U{u}")
        if thing:
            extra.setdefault(u, set()).add(thing)
        marks[u].add(f"source:{entry}:{r['anchor']}")
    if not keys:
        return {"state": "ok", "groups": [], "read": 0, "used": 0, "centers": {}}
    return dialogue(w, out, snap, keys, budget, view=v, extra=extra, marks=marks)


class Finder:


    def __init__(self, v):
        self.v = v
        self.corpus = S.Corpus(v.w, v.cat, v.rg0) if v.state == "ok" else None

    def find(self, phrase, side="both", limit=50, snap=None):
        v = self.v
        if snap is not None and snap != v.snap:
            return {"state": "view_mismatch", "keys": []}
        if v.state != "ok":
            return {"state": v.state, "keys": []}
        if side not in SIDES:
            return {"state": "bad_side", "keys": []}
        if not v.fresh():
            return {"state": "changed", "keys": []}
        q = S.nfc(phrase or "").strip()
        if not q:
            return {"state": "empty", "keys": []}
        ks = [p["k"] for p in self.corpus.positions if p["who"] in SIDES[side] and q in p["body"]]
        keys = sorted(f"U{v.by_pos[(self.corpus.positions[k]['file'], self.corpus.positions[k]['i'])]}" for k in ks
                      if (self.corpus.positions[k]["file"], self.corpus.positions[k]["i"]) in v.by_pos)
        if not v.fresh():
            return {"state": "changed", "keys": []}
        return {"state": "ok", "keys": keys[:limit], "total": len(keys)}


def candidates(w, out, snap, phrase, side="both", limit=50):
    return Finder(View(w, out, snap)).find(phrase, side, limit)


def key_for_position(v, path, chunk):

    u = v.by_pos.get((path, chunk))
    return f"U{u}" if u is not None else None


def summarize(res):

    c = Counter(x["state"] for x in res.get("centers", {}).values())
    return {"state": res["state"], "read": res.get("read", 0), "groups": len(res.get("groups", [])),
            "centers": dict(c), "used": res.get("used", 0)}

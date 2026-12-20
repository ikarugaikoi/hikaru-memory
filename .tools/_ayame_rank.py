import hashlib
import json
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta, timezone

import numpy as np

JST = timezone(timedelta(hours=9))
VERSION = "ayame-recall-rank-v1"
K = 4
HEAD = 2
PAIR_GAP = 1800
SECOND = timedelta(seconds=1)
CERTAIN = ("asserted", "reread")


def instant(s):
    t = datetime.fromisoformat(s)
    if t.tzinfo is None:
        raise ValueError("naive time")
    return t


def bounds(e):
    a = instant(e["at"])
    b = instant(e.get("at_end") or e["at"])
    if b < a:
        raise ValueError("reversed bounds")
    return a, b


def visible(e, spans):

    a, b = bounds(e)
    return not any(x <= b + SECOND and (y is None or a <= y) for x, y in spans)


def day_visible(day, spans):

    start = datetime.combine(date.fromisoformat(day), time(), JST)
    return not any(lo <= start + timedelta(hours=29) and (hi is None or hi >= start) for lo, hi in spans)


def between_clear(a, b, spans):
    return not any(x <= b and (y is None or y >= a) for x, y in spans)


def loc(e):
    return (e.get("sid"), e["day"], e.get("at"))


def unit(v):
    v = np.asarray(v, dtype=np.float64)
    n = np.linalg.norm(v, axis=-1, keepdims=True)
    if not (np.isfinite(n).all() and np.all(n > 1e-10)):
        raise ValueError("zero or invalid vector")
    return v / n


def order(a):
    a = np.asarray(a, dtype=np.float64)
    return [int(i) for i in np.argsort(-np.round(a, 10), kind="stable") if np.isfinite(a[i])]


def pick(D, H, k=K, head=HEAD):

    base, hist = order(D), order(H)
    out, seen = [], set()
    for src, seq in (("text", base[:head]), ("history", hist), ("fill", base)):
        for i in seq:
            if len(out) == k:
                return out
            if i not in seen:
                seen.add(i)
                out.append((i, src))
    return out


def allowed(q, s, user, other_days=False):

    if q["day"] == s["day"] or (not other_days and q["day"] < s["day"]):
        return False
    if q.get("seg") is not None and q["seg"] == s["seg"]:
        return False
    if user and not s.get("reply"):
        return False
    if q.get("key") is not None and q["key"] in (s["key"], s.get("reply")):
        return False
    return True


def best(scores, recs, mask, n):

    out = np.full(n, -np.inf)
    for s, rec, ok in zip(scores, recs, mask):
        if not ok:
            continue
        for k in rec["truth"]:
            if s > out[k]:
                out[k] = s
    return out


def score(q, qvec, view, other_days=False):


    qvec = np.asarray(qvec, dtype=np.float64).reshape(-1)
    n = view["n"]
    D = view["R"] @ qvec if n else np.zeros(0)
    J = np.full(n, -np.inf)
    P = np.full(n, -np.inf)
    for name in ("judge", "foot"):
        recs = view.get(name) or []
        if recs:
            sims = np.stack([r["v"] for r in recs]) @ qvec
            J = np.maximum(J, best(sims, recs, [allowed(q, r, False, other_days) for r in recs], n))
    recs = view.get("user") or []
    if recs:
        U = np.stack([r["u"] for r in recs]) @ qvec
        A = np.stack([r["r"] for r in recs]) @ qvec
        P = best((U + A) / 2, recs, [allowed(q, r, True, other_days) for r in recs], n)
    return D, np.maximum(P, J), J, P


def row_key(x):
    return (x.get("ev"), tuple(x.get("roots") or ()))


def supports(r):



    rows = list(r.get("basis", ())) + [x for x in r.get("evidence", ())
                                       if x.get("stance") == "support" and not x.get("derived")]
    out, seen = [], set()
    for x in rows:
        if not isinstance(x.get("origin"), dict):
            continue
        k = (tuple(x.get("roots") or ()), json.dumps(x["origin"], sort_keys=True, ensure_ascii=False))
        if k not in seen:
            seen.add(k)
            out.append(x)
    return out


def reflection_digest(r):

    body = {"id": r.get("id"), "about": r.get("about"), "text": r.get("text"), "status": r.get("status"),
            "supports": sorted(json.dumps([x.get("ev"), x.get("roots"), x.get("origin")], sort_keys=True, ensure_ascii=False)
                               for x in supports(r)),
            "deps": sorted({json.dumps(x["origin"], sort_keys=True, ensure_ascii=False) for x in dep_rows(r)})}
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def dep_rows(r):

    rows = (list(r.get("basis", ())) + list(r.get("withdrawn", ())) + list(r.get("counter_at_birth", ()))
            + [x for x in r.get("evidence", ()) if x.get("stance") == "support" and not x.get("derived")])
    return [x for x in rows if isinstance(x.get("origin"), dict)]


def deps_of(r):



    out, seen = [], set()
    for x in dep_rows(r):
        o = x["origin"]
        if o.get("day"):
            k = json.dumps(o, sort_keys=True, ensure_ascii=False)
            if k not in seen:
                seen.add(k)
                out.append({"day": o["day"], "at": o.get("at"), "sid": o.get("sid"), "foot": "koma" in o, "at_end": None})
    return out


def fill_ends(deps, js):


    for d in deps:
        if d["foot"] or not d.get("at"):
            continue
        hits = js.get((d["sid"], d["day"], d["at"]), []) if d.get("sid") else []
        if hits:
            d["at_end"] = max((instant(h.get("at_end") or h["at"]) for h in hits)).isoformat()
        else:
            d["at"] = None
    return deps


def judgments_at(entries):

    js = defaultdict(list)
    for e in entries:
        if e["kind"] == "judgment" and e.get("day"):
            js[loc(e)].append(e)
    return js


def deps_visible(deps, spans):

    for d in deps:
        if d["foot"] or not d.get("at"):
            if not day_visible(d["day"], spans):
                return False
            continue
        if not visible({"at": d["at"], "at_end": d.get("at_end")}, spans):
            return False
    return True


def tables(entries, until=None):
    js, us, fp = defaultdict(list), defaultdict(list), defaultdict(list)
    for e in entries:
        if not e.get("day") or (until and e["day"] > until):
            continue
        if e["kind"] == "judgment":
            js[loc(e)].append(e)
        elif e["kind"] == "footprint":
            fp[(e["day"], e.get("koma"), e.get("at"), e["file"])].append(e)
        elif e["kind"] == "utterance" and e.get("sid") and e.get("at") and e.get("scene") == "with_user":
            us[e["sid"], e["day"], e.get("hitotoki")].append((instant(e["at"]), e))
    return js, us, fp


def pairs(us, rows, spans, stats):

    paired, twice = {}, set()
    for seg, items in us.items():
        if not seg[-1]:
            continue
        times = Counter(t for t, _ in items)
        seq = sorted(items, key=lambda p: p[0])
        for (a, l), (b, r) in zip(seq, seq[1:]):
            if times[a] != 1 or times[b] != 1 or not 0 < (b - a).total_seconds() <= PAIR_GAP:
                continue
            if l.get("who") != "ふ" or r.get("who") != "Claude":
                continue
            if not rows.get(r["sha"]) or not visible(r, spans):
                continue
            if not between_clear(a, b, spans):
                continue
            if l["sha"] in paired:
                twice.add(l["sha"])
            paired[l["sha"]] = (r["sha"], r)
    for k in twice:
        stats["pair_twice"] += 1
        paired.pop(k, None)
    return paired


def attach(o, sha, js, us, rows, spans, stats):

    if not o.get("at") or not o.get("sid"):
        stats["no_anchor"] += 1
        return None
    hits = js.get(loc(o), [])
    if len(hits) != 1:
        stats["missing_or_nonunique"] += 1
        return None
    j = hits[0]
    if not visible(j, spans):
        stats["excluded"] += 1
        return None
    if j["sha"] != sha:
        stats["changed_key"] += 1
        return None
    if j.get("scene") != "with_user" or j.get("certainty") not in CERTAIN or not j.get("hitotoki"):
        stats["ineligible"] += 1
        return None
    if ("at_end" in o and j.get("at_end") != o["at_end"]) or o.get("hitotoki") != j.get("hitotoki"):
        stats["changed_bounds_or_segment"] += 1
        return None
    a, b = bounds(j)
    turns = [(t, u) for t, u in us.get((j["sid"], j["day"], j["hitotoki"]), ()) if a <= t <= b]
    users = [(t, u) for t, u in turns if u.get("who") == "ふ"]
    if not users:
        stats["no_user"] += 1
        return None
    t, u = min(users, key=lambda p: p[0])
    if sum(ut == t for ut, _ in turns) != 1:
        stats["ambiguous_time"] += 1
        return None
    if not visible(u, spans) or not rows.get(u["sha"]):
        stats["missing_vector_or_excluded"] += 1
        return None
    return u, t == a


def judge_of(o, h, js, rows, spans):

    if o.get("at") and o.get("sid"):
        hits = js.get(loc(o), [])
    else:
        hits = [e for e in js.get(loc(o), []) if (o.get("file"), o.get("line")) == (e["file"], e.get("line"))]
    if len(hits) != 1:
        return None, hits
    e = hits[0]
    if not (e["sha"] == h and rows.get(h) and e.get("scene") == "with_user" and e.get("certainty") in CERTAIN
            and e.get("hitotoki") == o.get("hitotoki")):
        return None, hits
    ok = visible(e, spans) if e.get("at") else day_visible(e["day"], spans)
    return (e if ok else None), hits


def foot_of(o, ev, fp, rows, spans):
    hits = fp.get((o.get("day"), o.get("koma"), o.get("at"), o.get("file")), [])
    if not o.get("at") or len(hits) != 1:
        return None
    e = hits[0]
    if ev != f'f:{e["day"]}#{e["koma"]}@{e["at"][11:16]}':
        return None
    if not rows.get(e["sha"]) or not visible(e, spans):
        return None
    return e


def describe(e):

    return {"kind": e["kind"], "sha": e["sha"], "sid": e.get("sid"), "day": e["day"], "at": e.get("at"),
            "at_end": e.get("at_end"), "file": e.get("file"), "line": e.get("line"), "koma": e.get("koma")}


def entrances(reflections, entries, rows, spans, until=None):


    js, us, fp = tables(entries, until)
    stats = Counter()
    paired = pairs(us, rows, spans, stats)
    out = {"judge": {}, "user": {}, "foot": {}}

    def add(kind, key, e, i, extra=None, deps=()):
        seg = (e.get("sid"), e.get("hitotoki")) if e.get("sid") and e.get("hitotoki") else None
        rec = out[kind].setdefault(key, {"key": key, "day": e["day"], "seg": seg, "truth": set(),
                                         "deps": [describe(x) for x in deps], **(extra or {})})
        if rec["day"] != e["day"] or rec["seg"] != seg:
            stats["conflict_" + kind] += 1
            return
        rec["truth"].add(i)

    for i, r in enumerate(reflections):
        for z in supports(r):
            o = z["origin"]
            ev = z.get("ev") or ""
            if ev.startswith("f:"):
                e = foot_of(o, ev, fp, rows, spans)
                if e is None:
                    stats["foot_unaligned"] += 1
                else:
                    add("foot", e["sha"], e, i, deps=[e])
                continue
            if not ev.startswith("j:"):
                stats["unknown_kind"] += 1
                continue
            h = ev[2:]
            e, hits = judge_of(o, h, js, rows, spans)
            if e is None:
                stats["judge_unaligned"] += 1
            else:
                add("judge", h, e, i, deps=[e])
            a = attach(o, h, js, us, rows, spans, stats)
            if not a or not a[1]:
                stats["no_dialogue"] += 1
                continue
            u = a[0]
            got = paired.get(u["sha"])
            if got is None:
                stats["no_reply"] += 1
                continue
            add("user", u["sha"], hits[0], i, {"reply": got[0]}, deps=[hits[0], u, got[1]])
    for kind in out:
        stats[kind] = len(out[kind])
    return {**{k: list(v.values()) for k, v in out.items()}, "stats": stats}


def entrance_alive(rec, live, spans):

    found = []
    for d in rec["deps"]:
        e = live.get((d["kind"], d["sha"]))
        if e is None or (e.get("sid"), e["day"], e.get("at"), e.get("at_end")) != (d["sid"], d["day"], d["at"], d["at_end"]):
            return False
        if e.get("at"):
            if not visible(e, spans):
                return False
        elif not day_visible(e["day"], spans):
            return False
        found.append(e)
    if "reply" in rec and len(found) == 3:
        if not between_clear(instant(found[1]["at"]), instant(found[2]["at"]), spans):
            return False
    return True

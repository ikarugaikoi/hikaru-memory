#!/usr/bin/env python3


import argparse
import fcntl
import hashlib
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import numpy as np                                              # noqa: E402
import _ayame_rank as R                                         # noqa: E402

SCHEMA = "ayame-recall-v1"
DIR = HERE / "index" / "ayame-recall"
STATUS_OK = ("candidate",)
ABOUTS = ("us", "me")
KEEP_RUNS = 3
BUILD_EVERY = 120
CODE = hashlib.sha1(Path(__file__).read_bytes() + Path(R.__file__).read_bytes()).hexdigest()[:12]


class Place:


    def __init__(self, folder=None):
        self.dir = Path(folder).expanduser().resolve() if folder else DIR
        self.formal = folder is None
        if not self.formal:
            import _hk
            if self.dir.is_relative_to(_hk.ROOT.resolve()):
                raise ValueError("試しの置き場所は、ひかるの外にする")
        self.current = self.dir / "CURRENT.json"
        self.runs = self.dir / "runs"
        self.cache = self.dir / "textcache.npz"
        self.mode_file = self.dir / "mode"
        self.threshold_file = self.dir / "threshold"
        self.stamp = self.dir / ".build.stamp"

    @contextmanager
    def lock(self):
        if self.formal:
            import _hk
            with _hk.lock(self.dir):
                yield
            return
        self.dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        with os.fdopen(os.open(self.dir / ".lock", os.O_WRONLY | os.O_CREAT, 0o600), "w") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            yield


FORMAL = Place()


def mode_now(place=None):
    place = place or FORMAL
    try:
        m = place.mode_file.read_text().strip()
    except FileNotFoundError:
        return "off"
    return m if m in ("observe", "deliver") else "off"


def threshold_now(place=None):
    place = place or FORMAL
    try:
        v = float(place.threshold_file.read_text().strip())
    except (FileNotFoundError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _write_atomic(path, data, mode=0o600):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def set_mode(m, place=None):
    place = place or FORMAL
    if m not in ("off", "observe", "deliver"):
        raise ValueError(m)
    if m == "off":
        place.mode_file.unlink(missing_ok=True)
    else:
        _write_atomic(place.mode_file, (m + "\n").encode())


def set_threshold(v, place=None):
    place = place or FORMAL
    if v in (None, "none"):
        place.threshold_file.unlink(missing_ok=True)
        return
    x = float(v)
    if not math.isfinite(x):
        raise ValueError(v)
    _write_atomic(place.threshold_file, f"{x}\n".encode())


def read_store(path=None):

    from _tool_data import read_protected_json
    import _ayame
    try:
        return read_protected_json(path or _ayame.STORE)
    except FileNotFoundError:
        return {"version": 1, "reflections": []}


def eligible(store, about):

    return [r for r in store.get("reflections", ())
            if r.get("about") == about and r.get("status") in STATUS_OK and isinstance(r.get("id"), str)
            and isinstance(r.get("text"), str) and r["text"].strip()]


def catalog_for(place):
    import _koyori
    from _tool_data import read_rebuildable_json
    if place.formal:
        return _koyori.load()
    sig = _koyori.signature()
    cat = read_rebuildable_json(_koyori.CATALOG)
    return cat if _koyori._fresh(cat, sig) else _koyori.build(sig)


def default_encoder(texts):
    import _embed
    return _embed.Embedder().passages(texts)


def encode_texts(texts, place, encoder=None):
    import _embed
    cache = {}
    if place.cache.exists():
        with np.load(place.cache, allow_pickle=False) as z:
            if str(z["model"]) == _embed.DEFAULT_MODEL:
                cache = dict(zip(z["shas"].tolist(), z["vecs"]))
    shas = [_embed.sha(t) for t in texts]
    need = sorted({t for t, s in zip(texts, shas) if s not in cache})
    if need:
        vecs = (encoder or default_encoder)(need)
        for t, v in zip(need, vecs):
            cache[_embed.sha(t)] = R.unit(np.asarray(v, dtype=np.float64))
        live = set(shas)
        keys = sorted(k for k in cache if k in live)
        b = io.BytesIO()
        np.savez(b, model=np.array(_embed.DEFAULT_MODEL), shas=np.array(keys),
                 vecs=np.stack([cache[k] for k in keys]))
        _write_atomic(place.cache, b.getvalue())
    return [R.unit(cache[s]) for s in shas], len(need)


def plan_for(store, cat, rows, vec_of, spans, place, encoder=None, abouts=ABOUTS):

    js = R.judgments_at(cat["entries"])
    plan, vecs, counts = {}, [], {}

    def row(v):
        vecs.append(np.asarray(v, dtype=np.float64))
        return len(vecs) - 1
    for about in abouts:
        refs, skipped = [], 0
        for r in eligible(store, about):
            deps = R.fill_ends(R.deps_of(r), js)
            if not R.deps_visible(deps, spans):
                skipped += 1
                continue
            refs.append((r, deps))
        ent = R.entrances([r for r, _ in refs], cat["entries"], rows, spans)
        tv, encoded = encode_texts([r["text"] for r, _ in refs], place, encoder) if refs else ([], 0)
        out = {"ids": [r["id"] for r, _ in refs], "digests": [R.reflection_digest(r) for r, _ in refs],
               "made": [(r.get("made") or {}).get("at") for r, _ in refs], "deps": [d for _, d in refs],
               "text_rows": [row(v) for v in tv]}
        for kind in ("judge", "foot"):
            out[kind] = [{**{k: rec[k] for k in ("key", "day", "deps")}, "seg": rec["seg"], "truth": sorted(rec["truth"]),
                          "row": row(vec_of(rec["key"]))} for rec in ent[kind]]
        out["user"] = [{**{k: rec[k] for k in ("key", "day", "deps", "reply")}, "seg": rec["seg"],
                        "truth": sorted(rec["truth"]), "row_u": row(vec_of(rec["key"])), "row_r": row(vec_of(rec["reply"]))}
                       for rec in ent["user"]]
        plan[about] = out
        counts[about] = {"reflections": len(refs), "excluded_reflections": skipped, "encoded_now": encoded,
                         **{k: int(v) for k, v in sorted(ent["stats"].items())}}
    return plan, vecs, counts


def plan_digest(plan, model):
    body = {"schema": SCHEMA, "rank": R.VERSION, "code": CODE, "model": model,
            "plan": {a: {k: v for k, v in p.items() if k != "text_rows"} for a, p in plan.items()}}
    strip = json.loads(json.dumps(body, ensure_ascii=False, default=list))
    for p in strip["plan"].values():
        for kind in ("judge", "foot", "user"):
            for rec in p.get(kind, ()):
                for k in ("row", "row_u", "row_r"):
                    rec.pop(k, None)
    return hashlib.sha256(json.dumps(strip, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def build(force=False, folder=None, store_path=None, encoder=None, catalog=None, index=None, ranges=None):

    import _hk
    import _embed
    import _taguri_guard as guard
    place = Place(folder)
    if not place.formal and store_path is None:
        raise ValueError("試しには --store が要る")
    if place.formal and store_path is not None:
        raise ValueError("正式の索引は、正式の振り返りからだけ作る")
    store = read_store(store_path)
    if not any(eligible(store, a) for a in ABOUTS):
        return {"state": "no_store"}
    place.dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    with place.lock():
        cat = catalog if catalog is not None else catalog_for(place)
        spans = list(ranges if ranges is not None else guard.ranges_now())
        ix = index if index is not None else _embed.Index()
        if ix.vectors is None:
            return {"state": "no_vectors"}

        def vec_of(sha):
            return R.unit(ix.vectors[ix.rows[sha]].astype(np.float64).sum(0))
        plan, vecs, counts = plan_for(store, cat, ix.rows, vec_of, spans, place, encoder)
        digest = plan_digest(plan, _embed.DEFAULT_MODEL)
        cur = current(place)
        if not force and cur and cur.get("digest") == digest:
            try:
                return {"state": "unchanged", "version": Run(place, cur["version"]).ver}
            except (OSError, ValueError, KeyError, json.JSONDecodeError):
                pass

        ver = hashlib.sha256(f"{digest} {time.time_ns()}".encode()).hexdigest()[:12]
        place.runs.mkdir(mode=0o700, parents=True, exist_ok=True)
        tmp = place.runs / f".{ver}.tmp-{os.getpid()}"
        if tmp.exists():
            shutil.rmtree(tmp)
        tmp.mkdir(mode=0o700)
        _hk.write_sealed(tmp / "plan.json.b64", json.dumps(plan, ensure_ascii=False, separators=(",", ":"), default=list))
        os.chmod(tmp / "plan.json.b64", 0o600)
        b = io.BytesIO()
        np.save(b, np.stack(vecs) if vecs else np.zeros((0, 1024)), allow_pickle=False)
        _write_atomic(tmp / "vectors.npy", b.getvalue())
        meta = {"version": ver, "digest": digest, "schema": SCHEMA, "rank": R.VERSION, "model": _embed.DEFAULT_MODEL,
                "code": CODE, "rows": len(vecs), "counts": counts,
                "built_at": datetime.now(R.JST).isoformat(timespec="seconds")}
        _write_atomic(tmp / "meta.json", json.dumps(meta, sort_keys=True, ensure_ascii=False).encode())
        os.replace(tmp, place.runs / ver)
        if store_digests(read_store(store_path)) != store_digests(store) or (
                ranges is None and list(guard.ranges_now()) != spans):
            return {"state": "inputs_changed", "version": ver}
        _write_atomic(place.current, json.dumps({"version": ver, "digest": digest}).encode())
        for old in sorted((p for p in place.runs.iterdir() if p.is_dir() and not p.name.startswith(".") and p.name != ver),
                          key=lambda p: p.stat().st_mtime)[:-(KEEP_RUNS - 1) or None]:
            shutil.rmtree(old, ignore_errors=True)
        return {"state": "built", **{k: v for k, v in meta.items() if k != "digest"}}


def store_digests(store):
    return {r["id"]: R.reflection_digest(r) for a in ABOUTS for r in eligible(store, a)}


def build_later(place=None):

    place = place or FORMAL
    place.dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    if place.formal:
        import _hk
        if _hk.lock_held(place.dir):
            return False
    try:
        if time.time() - place.stamp.stat().st_mtime < BUILD_EVERY:
            return False
    except FileNotFoundError:
        pass
    place.stamp.touch()
    subprocess.Popen([sys.executable, "-B", str(Path(__file__).resolve()), "build"],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True, close_fds=True)
    return True


def current(place=None):
    place = place or FORMAL
    try:
        c = json.loads(place.current.read_text())
        return c if isinstance(c, dict) and re.fullmatch(r"[0-9a-f]{12}", str(c.get("version", ""))) else None
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def load_array(path):

    try:
        return np.load(path, allow_pickle=False)
    except EOFError as error:
        raise ValueError("damaged run") from error


class Run:
    def __init__(self, place, ver):
        from _tool_data import read_protected_text
        d = place.runs / ver
        self.ver = ver
        self.meta = json.loads((d / "meta.json").read_text())
        self.plan = json.loads(read_protected_text(d / "plan.json.b64"))
        self.V = load_array(d / "vectors.npy")
        if self.meta.get("version") != ver or self.meta.get("rows") != len(self.V) or self.meta.get("code") != CODE:
            raise ValueError("damaged run")
        import _embed
        if self.meta.get("model") != _embed.DEFAULT_MODEL:
            raise ValueError("built with another embedding model")
        for p in self.plan.values():
            rows = p["text_rows"] + [rec[k] for kind in ("judge", "foot", "user") for rec in p.get(kind, ())
                                     for k in ("row", "row_u", "row_r") if k in rec]
            if any(type(x) is not int or not 0 <= x < len(self.V) for x in rows):
                raise ValueError("damaged run")


class View:



    def __init__(self, run, about, store, cat, spans, raw, as_of=None):
        p = run.plan.get(about) or {"ids": []}
        now = {r["id"]: r for r in eligible(store, about)}
        js = R.judgments_at(raw["entries"])
        open_ = {rid for rid, r in now.items() if R.deps_visible(R.fill_ends(R.deps_of(r), js), spans)}
        self.stale = sum(1 for i in open_ if i not in p["ids"])
        keep, self.refs = {}, []
        for n, (rid, dig, made) in enumerate(zip(p["ids"], p["digests"], p["made"])):
            if rid not in open_:
                continue
            r = now[rid]
            if R.reflection_digest(r) != dig:
                self.stale += 1
                continue
            if as_of is not None and made and R.instant(made) > as_of:
                continue
            keep[n] = len(self.refs)
            self.refs.append(r)
        self.dropped = 0
        live = {}
        if cat is not None:
            for e in cat["entries"]:
                if e["kind"] in ("judgment", "utterance", "footprint"):
                    k = (e["kind"], e["sha"])
                    live[k] = None if k in live else e
        alive = _Live(live)
        self.view = {"n": len(self.refs),
                     "R": np.stack([run.V[p["text_rows"][n]] for n in keep]) if keep else np.zeros((0, run.V.shape[1]))}
        for kind in ("judge", "foot", "user"):
            recs = []
            for rec in p.get(kind, ()):
                truth = {keep[t] for t in rec["truth"] if t in keep}
                if not truth:
                    continue
                if cat is not None and not R.entrance_alive(rec, alive, spans):
                    self.dropped += 1
                    continue
                x = {"key": rec["key"], "day": rec["day"], "seg": tuple(rec["seg"]) if rec["seg"] else None,
                     "truth": truth}
                if kind == "user":
                    x |= {"reply": rec["reply"], "u": run.V[rec["row_u"]], "r": run.V[rec["row_r"]]}
                else:
                    x["v"] = run.V[rec["row"]]
                recs.append(x)
            self.view[kind] = recs

    def rank(self, qvec, q, other_days=False):

        if not self.refs:
            return [], (None, None)
        D, H, _, _ = R.score(q, R.unit(np.asarray(qvec, dtype=np.float64).reshape(-1)), self.view, other_days)
        picks = R.pick(D, H)
        out = [{"r": self.refs[i], "src": src, "d": float(D[i]), "h": float(H[i]) if np.isfinite(H[i]) else None,
                "gate": float(max(D[i], H[i]))} for i, src in picks]
        top_h = float(np.max(H)) if np.isfinite(H).any() else None
        return out, (float(np.max(D)), top_h)


class _Live(dict):


    def __init__(self, live):
        super().__init__((k, v) for k, v in live.items() if v is not None)


def ready(about, cat, spans, store, as_of=None, place=None, *, raw):


    place = place or FORMAL
    if not eligible(store, about):
        return "no_store", None
    cur = current(place)
    if cur is None:
        return "no_index", None
    try:
        run = Run(place, cur["version"])
    except (OSError, ValueError, KeyError, json.JSONDecodeError):
        return "damaged", None
    v = View(run, about, store, cat, spans, raw, as_of)
    if not v.refs:
        return ("stale" if v.stale else "empty"), v
    return ("partial" if v.stale or v.dropped else "ok"), v


def bucket(x):
    if x is None or not math.isfinite(x):
        return "none"
    v = math.floor(x * 20 + 1e-9) / 20
    if v < 0.30:
        return "lt30"
    if v >= 0.85:
        return "ge85"
    return f"{int(round(v * 100)):02d}"


def observe_events(picks, tops, quiet):

    tail = "q" if quiet else ""
    ev = [("ayame_d" + tail, bucket(tops[0])), ("ayame_h" + tail, bucket(tops[1]))]
    ev += [("ayame_pick", p["src"]) for p in picks]
    ev.append(("ayame_n", str(len(picks))))
    return ev


def gate(picks, threshold, recent=()):

    if threshold is None:
        return []
    return [p for p in picks if math.isfinite(p["gate"]) and p["gate"] >= threshold and p["r"]["id"] not in recent]


def block(items):
    import _ayame
    lines = ["（あやめ。前に似たことがあったとき、わたしが思ったこと。いまの話に合うときだけ。決まりではないし、使わなくていい）"]
    for p in items:
        r = p["r"]
        s = _ayame.standing(r)
        notes = [s["steady"]]
        counter = s["counter_at_birth"] + s["new_counter"]
        if counter:
            notes.append(f"反例 {counter}")
        if s["revise"]:
            notes.append(f"直し {s['revise']}")
        rel = [f"{x['id']}（{x['how']}）" for x in r.get("related", ()) if x.get("how") in ("revise", "conflict", "narrower")]
        if rel:
            notes.append("つながり " + "、".join(rel))
        lines.append(f"- {r['text']}（{'、'.join(notes)}。{r['id']}）")
    lines.append("（いまのユーザーの言葉のほうが先。どこから来たかは話に出さない。"
                 "もとを見るなら：python3 -B .tools/_ayame_recall.py source 鍵）")
    return "\n".join(lines)


def note_surfaced(ids, where="recall"):


    import _ayame
    from _tool_data import now_jst
    if not ids:
        return 0
    with _ayame.locked(_ayame.STORE):
        store = _ayame.load_store()
        by = {r["id"]: r for r in store.get("reflections", ())}
        hit = [by[i] for i in dict.fromkeys(ids) if i in by]
        if not hit:
            return 0
        when = now_jst()
        for r in hit:
            _ayame.record(r, None, None, "", when, where, {"route": "recall"})
        _ayame._write(_ayame.STORE, store)
    return len(hit)


def query(text):
    import _embed
    return _embed.Embedder().queries([text])[0]


def cmd_preview(a):
    import _hk
    import _taguri_guard as guard
    place = Place(a.place)
    spans = guard.ranges_now()
    now = datetime.now(_hk.JST)
    if place.formal and guard.voice.excluded(now, spans):
        print("いまは .exclude の中なので、見ない")
        return 1
    if not place.formal and a.store is None:
        print("試しには --store が要る")
        return 2
    store = read_store(a.store)
    cat = catalog_for(place)
    st, v = ready(a.about, guard.catalog_view(cat, spans), list(spans), store, place=place, raw=cat)
    print(f"状態：{st}")
    if v is None or not v.refs:
        return 0
    day = _hk.hikaru_day(now).isoformat()
    picks, tops = v.rank(query(a.text), {"day": day, "key": None, "seg": None})
    print(f"いちばん高い点：本文 {tops[0]:.3f}、記録 {tops[1] if tops[1] is None else round(tops[1], 3)}"
          f"（使った振り返り {len(v.refs)}、古い {v.stale}、外した入口 {v.dropped}）")
    for p in picks:
        h = "なし" if p["h"] is None else f"{p['h']:.3f}"
        print(f"- [{p['src']}] {p['r']['id']} 本文 {p['d']:.3f} 記録 {h}\n    {p['r']['text']}")
    return 0


def cmd_source(a):
    import _ayame
    store = read_store(a.store)
    r = next((x for x in store.get("reflections", ()) if x.get("id") == a.key), None)
    if r is None:
        print("その鍵の振り返りはない")
        return 1
    import _taguri_guard as guard
    if not _ayame.text_visible(catalog_for(FORMAL), guard.ranges_now())(r):
        print("その振り返りは、いまは見せられない（拠りどころのどれかが .exclude にかかっている）")
        return 1
    print(_ayame.describe(r))
    return 0


def cmd_status(a):
    place = Place(a.place)
    cur = current(place)
    print(f"切り替え：{mode_now(place)}　下限：{threshold_now(place)}")
    store = read_store(a.store) if (a.store or place.formal) else {"reflections": []}
    print("振り返り：" + "、".join(f"{x} {len(eligible(store, x))}" for x in ABOUTS))
    if cur is None:
        print("索引：まだない")
    else:
        try:
            run = Run(place, cur["version"])
            print(f"索引：{run.ver}（{run.meta['built_at']}）")
            print(json.dumps(run.meta["counts"], ensure_ascii=False, sort_keys=True))
        except (OSError, ValueError, KeyError, json.JSONDecodeError):
            print(f"索引：{cur['version']}（読めない）")
    if place.formal:
        import _taguri_state as state
        tot = {k: v for k, v in state.totals().items() if k.startswith("ayame")}
        print("数：" + (json.dumps(tot, ensure_ascii=False, sort_keys=True) if tot else "まだない"))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="_ayame_recall.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--force", action="store_true")
    for p in (b,):
        p.add_argument("--place")
        p.add_argument("--store")
    pv = sub.add_parser("preview")
    pv.add_argument("text")
    pv.add_argument("--about", choices=ABOUTS, default="us")
    pv.add_argument("--place")
    pv.add_argument("--store")
    sc = sub.add_parser("source")
    sc.add_argument("key")
    sc.add_argument("--store")
    st = sub.add_parser("status")
    st.add_argument("--place")
    st.add_argument("--store")
    md = sub.add_parser("mode")
    md.add_argument("value", choices=("off", "observe", "deliver"))
    th = sub.add_parser("threshold")
    th.add_argument("value")
    a = ap.parse_args(argv)
    if a.cmd == "build":
        print(json.dumps(build(a.force, a.place, a.store), ensure_ascii=False, sort_keys=True))
        return 0
    if a.cmd == "preview":
        return cmd_preview(a)
    if a.cmd == "source":
        return cmd_source(a)
    if a.cmd == "status":
        return cmd_status(a)
    if a.cmd == "mode":
        set_mode(a.value)
        print(f"切り替え：{mode_now()}")
        return 0
    if a.cmd == "threshold":
        set_threshold(a.value)
        print(f"下限：{threshold_now()}")
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Synchronous adapter for Hikaru.Memory.Correction.

The helper communicates over private pipes. Missing, outdated or interrupted
helpers raise Unavailable so callers cannot mistake a failure for an empty
correction list. Keep PROTOCOL in sync with Wire.hs.
"""
import atexit
import json
import operator
import os
import select
import struct
import subprocess
import threading
import time
from datetime import date
from pathlib import Path

PROTOCOL = 2
CORE = Path(__file__).resolve().parent / "bin" / "hikaru-misekechi"
LIMIT = 256 * 1024 * 1024      # 一つの頼みの上限（核の側と同じ）
KEEP = 64                      # 核が覚えている記録の数（Wire.hs の keepRecords と同じ）
PATIENCE = 20.0                # 一つの頼みを書きはじめてから、答えを読み終えるまでに待つ秒数（こよりが核を待つのと同じ）
REASONS = frozenset(("invalid_revision", "unresolved_trace", "ambiguous_revision", "revision_too_long"))
RAISES = {"ValueError": ValueError, "OverflowError": OverflowError}   # もとの読み方が、同じところで上げていた例外


class Unavailable(RuntimeError):
    """核の口が使えない。持つのは決まった名前だけ（夕顔や記録の中身は持たない）。"""


class Refused(Exception):
    """自分からは届けない、という核の答え。決まった理由の名前だけ。"""


# ---------- 核の口 ----------

def image():
    """いま置いてある核の口の程序が、どれか（中身は読まない）。置き換えられれば、どれかが変わる。
    出どころの索引の版の印（_dedokoro.core_stamp）も、これで見分ける。"""
    try:
        st = os.stat(CORE)
    except OSError:
        raise Unavailable("core_missing") from None
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def _encode(request):
    try:
        return json.dumps(request, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    except UnicodeEncodeError:     # 対にならない代用符号。\u で書けば、厳密な UTF-8 のまま渡せる
        return json.dumps(request, ensure_ascii=True, separators=(",", ":")).encode("ascii")


class _Core:
    """核の口を一つ。頼みを一つ書いて、その答えを一つ読む（call）。出したまま受け取らない頼みは、作らない。
    書きはじめてから答えを受け取り終えるまでに何か起きたら（切れた、待ちきれない、Ctrl-C）、その核は止めて、もう使わない。
    だから、管の中に、どの頼みのものか分からない答えが残ることはない。答えには頼みの番号（seq）が返ってくるので、それも見る。
    核は、いま置いてある程序（image）と同じものだけを使う。置き換えられていたら、起こし直す。"""

    def __init__(self):
        self.lock = threading.RLock()
        self.proc = None
        self.pid = None
        self.image = None          # 起こしたときの程序
        self.gen = 0               # 起こし直すたびに変わる。前の核に渡した番号は、もう使えない
        self.keys = 0
        self.seq = 0
        self.records = {}          # (名前, 断片の列) → いまの核に渡してある番号（古いものから忘れる）

    def key(self):
        self.keys += 1
        return self.keys

    def ready(self):
        now = image()
        if self.proc is not None and self.pid != os.getpid():
            self._leave()          # fork した先。親の核には触らない
        if self.proc is not None and (self.image != now or self.proc.poll() is not None):
            self._drop()
        if self.proc is None:
            self._start(now)

    def _start(self, now):
        try:
            proc = subprocess.Popen([str(CORE)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, env={}, close_fds=True, bufsize=0)
        except OSError:
            raise Unavailable("core_missing") from None
        self.proc = proc
        try:
            self.pid, self.image = os.getpid(), now
            self.gen += 1
            self.records = {}
            for stream in (proc.stdin, proc.stdout):
                os.set_blocking(stream.fileno(), False)
            if image() != now:     # 起こしているあいだに置き換えられた。どちらが動いているか分からない
                raise Unavailable("core_changed")
            deadline = time.monotonic() + PATIENCE
            self._send({"op": "hello", "protocol": PROTOCOL}, deadline)
            if self._receive(deadline) != {"ok": {"protocol": PROTOCOL}}:
                raise Unavailable("core_protocol")
        except BaseException:
            self._drop()
            raise

    def _send(self, request, deadline):
        body = _encode(request)
        if len(body) > LIMIT:
            raise Unavailable("core_limit")
        data = memoryview(struct.pack(">I", len(body)) + body)
        fd = self.proc.stdin.fileno()
        while data:
            if not select.select([], [fd], [], max(0.0, deadline - time.monotonic()))[1]:
                raise Unavailable("core_timeout")
            try:
                data = data[os.write(fd, data):]
            except BlockingIOError:
                pass
            except OSError:
                raise Unavailable("core_broken") from None

    def _read(self, size, deadline):
        fd = self.proc.stdout.fileno()
        parts = []
        while size:
            if not select.select([fd], [], [], max(0.0, deadline - time.monotonic()))[0]:
                raise Unavailable("core_timeout")
            try:
                more = os.read(fd, min(size, 1 << 20))
            except BlockingIOError:
                continue
            except OSError:
                raise Unavailable("core_broken") from None
            if not more:
                raise Unavailable("core_broken")
            parts.append(more)
            size -= len(more)
        return b"".join(parts)

    def _receive(self, deadline):
        size = struct.unpack(">I", self._read(4, deadline))[0]
        if size > LIMIT:
            raise Unavailable("core_broken")
        try:
            reply = json.loads(self._read(size, deadline).decode("utf-8"))
        except ValueError:
            raise Unavailable("core_broken") from None
        if not isinstance(reply, dict):
            raise Unavailable("core_broken")
        return reply

    def call(self, request):
        """頼みを一つ。答えは、ok・raise・error のどれか一つだけを持つ dict。"""
        with self.lock:
            self.ready()
            try:
                self.seq += 1
                deadline = time.monotonic() + PATIENCE
                self._send({**request, "seq": self.seq}, deadline)
                reply = self._receive(deadline)
                if reply.pop("seq", None) != self.seq or len(reply) != 1:
                    raise Unavailable("core_broken")
            except BaseException:
                self._drop()
                raise
            return reply

    def _leave(self):
        proc, self.proc = self.proc, None
        for stream in (proc.stdin, proc.stdout):
            try:
                stream.close()
            except OSError:
                pass

    def _drop(self):
        proc, self.proc = self.proc, None
        if proc is None:
            return
        for stream in (proc.stdin, proc.stdout):
            try:
                stream.close()
            except OSError:
                pass
        try:
            proc.kill()
            proc.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            pass

    def close(self):
        """入力を閉じれば、核は自分で終わる。少し待って、終わらなければ止める。"""
        with self.lock:
            proc = self.proc
            if proc is None:
                return
            if self.pid != os.getpid():
                self._leave()
                return
            try:
                proc.stdin.close()
                proc.wait(timeout=2)
            except (OSError, subprocess.TimeoutExpired):
                pass
            self._drop()

    def part(self):
        """この進程が終わるとき。管を閉じるだけで、核が片づけ終わるのは待たない（閉じられた核は、自分で終わる）。"""
        with self.lock:
            if self.proc is not None:
                self._leave()


_core = _Core()
atexit.register(_core.part)


def _value(reply):
    if "ok" in reply:
        return reply["ok"]
    if "raise" in reply:
        _raise(reply["raise"])
    raise Unavailable("core_refused")


def _raise(pair):
    if not (isinstance(pair, list) and len(pair) == 2 and all(isinstance(x, str) for x in pair) and pair[0] in RAISES):
        raise Unavailable("core_refused")
    raise RAISES[pair[0]](pair[1])


def _reason(code):
    if not isinstance(code, str) or code not in REASONS:
        raise Unavailable("core_refused")
    return code


class _Doc:
    """核に渡してある夕顔の一つ。"""
    __slots__ = ("text", "key", "gen", "image", "screened", "tips", "chains", "hits")

    def __init__(self, text):
        self.text, self.key, self.gen, self.image, self.screened = text, None, None, None, None
        self.tips, self.chains, self.hits = [], [], {}


def _open(doc, screened):
    with _core.lock:
        doc.key = _core.key()
        body = _value(_core.call({"op": "open", "doc": doc.key, "text": doc.text, "index": bool(screened)}))
        doc.gen = _core.gen
        if doc.image is None:
            doc.image = _core.image
        elif doc.image != _core.image:
            raise Unavailable("core_changed")
        return body


def _with_doc(doc, request):
    """夕顔の番号つきの頼み。核が起き直していたり、番号を忘れていたりしたら、同じ夕顔を渡し直して、もう一度だけ。
    程序が置き換えられていたら、渡し直さずに止まる（一つの夕顔の読みを、二つの版で混ぜない）。"""
    with _core.lock:
        for again in (False, True):
            _core.ready()
            if doc.image != _core.image:
                raise Unavailable("core_changed")
            if doc.gen != _core.gen:
                _open(doc, False)
            reply = _core.call({**request, "doc": doc.key})
            if reply.get("error") == "unknown_doc" and not again:
                doc.gen = None
                continue
            return reply


def _with_record(doc, request, name, chunks):
    """記録（名前と、断片の列）も要る頼み。同じ記録は、核に一度だけ渡す。"""
    chunks = tuple(chunks)
    with _core.lock:
        for again in (False, True):
            _core.ready()
            key = _core.records.pop((name, chunks), None)
            if key is None:
                key = _core.key()
                _value(_core.call({"op": "record", "record": key, "name": name, "chunks": chunks}))
            _core.records[(name, chunks)] = key          # 使ったものを、いちばん新しい側へ
            while len(_core.records) > KEEP:
                del _core.records[next(iter(_core.records))]
            reply = _with_doc(doc, {**request, "record": key})
            if reply.get("error") == "unknown_record" and not again:
                _core.records.pop((name, chunks), None)
                continue
            return reply


# ---------- 夕顔を読む ----------

class _Index(dict):
    __slots__ = ("doc",)


class _Rev(dict):
    __slots__ = ("doc", "no")


class _Trace(dict):
    __slots__ = ("doc", "at", "norm", "valid")


_norm = {}


def parse(text, screen=False):
    """夕顔の平文を読む。形のおかしいところは probs に集まる（ここでは止めない）。
    entries: [{"name", "start", "end", "block": (頭の行, 終わり) か None, "revs", "no"}]
    revs:    [{"id", "kind", "entry", "ent", "f": {欄: 中身}, "traces", "prev", "start", "end", "ind"}]（書かれた順）
    by_id:   {番号: 直し}（番号の形が正しく、初めて出たものだけ）　next: {番号: それを「前の直し」にしている直し}
    screen=True なら、自分から届ける側の見立ても、同じ一回で聞いておく（screen(ix) が使う）。"""
    doc = _Doc(text)
    return _built(doc, text.split("\n"), _open(doc, screen))


def _built(doc, lines, body):
    shape = body["shape"]
    if shape["lines"] != len(lines):
        raise Unavailable("core_mismatch")
    doc.screened = body.get("index")
    doc.tips, doc.chains = shape["tips"], shape["chains"]
    ix = _Index(lines=lines, entries=[], revs=[], by_id={}, next={}, probs=[])
    ix.doc = doc
    for no, (name, start, end, block, _) in enumerate(shape["entries"]):
        ix["entries"].append({"name": name, "start": start, "end": end,
                              "block": tuple(block) if block is not None else None, "revs": [], "no": no})
    if len(_norm) > 4096:
        _norm.clear()
    for no, (rid, kind, ent_no, fields, traces, prev, start, end, ind) in enumerate(shape["revs"]):
        ent = ix["entries"][ent_no]
        r = _Rev(id=rid, kind=kind, entry=ent["name"], ent=ent, f=dict(map(tuple, fields)), traces=[], prev=prev,
                 start=start, end=end, ind=ind)
        r.doc, r.no = doc, no
        for k, (name, place, who, clue, line, norm, valid) in enumerate(traces):
            t = _Trace(name=name, place=place, who=who, clue=clue, line=line)
            t.doc, t.at, t.norm, t.valid = doc, (no, k), norm, valid
            _norm[name] = norm
            r["traces"].append(t)
        ix["revs"].append(r)
        ent["revs"].append(r)
    for rid, no in shape["by_id"]:
        ix["by_id"][rid] = ix["revs"][no]
    for rid, no in shape["next"]:
        ix["next"][rid] = ix["revs"][no]
    ix["probs"] = [_problem(ix, row) for row in shape["probs"]]
    return ix


def _problem(ix, row):
    line, ent, rid, msg, stop = row
    return {"line": line, "ent": ix["entries"][ent], "id": rid, "msg": msg, "stop": stop}


def tip(ix, r):
    """その直しから「前の直し」のつながりを先へたどった、いちばん新しい直し。"""
    return ix["revs"][ix.doc.tips[r.no]]


def chain(ix, r):
    """その直しを含む一連の直し。古い順。最後が、いま効いている直し。"""
    return [ix["revs"][no] for no in ix.doc.chains[r.no]]


def norm_name(name):
    """記録の名前を比べられる形に。ichifure:日 は、その日を含む週の月曜。"""
    name = name or ""
    if name not in _norm:
        _norm[name] = _value(_core.call({"op": "norm_name", "names": [name]}))[0]
    return _norm[name]


def named(t):
    """残っているところの名前が、記録の名前の形（strobe / shiori / ichifure:日 / ariake:日 / tm:日）か。"""
    return t.valid


def _check(ix, records=None):
    """(問題の列, そのうち止めるものがある項目の番号の集合)。records は {名前: 平文}（手がかりが本当にそこにあるかも見る）。"""
    given = None if records is None else [[k, v] for k, v in records.items() if v is not None]
    body = _value(_with_doc(ix.doc, {"op": "check", "records": given}))
    return [_problem(ix, row) for row in body["problems"]], set(body["bad"])


# ---------- 記録の中の位置と、注 ----------

class _Frames(list):
    __slots__ = ("source",)


def walk(name, text):
    """記録の平文を行ごとに。[{"text", "heads", "who", "day"}]。"""
    name = name or ""
    rows = _value(_core.call({"op": "walk", "name": name, "text": text}))
    out = _Frames({"text": line, "heads": tuple(heads), "who": who or None,
                   "day": date.fromisoformat(day) if day else None} for line, heads, who, day in rows)
    out.source = (name, text)
    return out


def _hits(t, fr, name):
    """残っているところの一件が当たる行。(行の番号の列, 当たらなかったわけ)。fr は walk が返したもの。"""
    walked, text = fr.source
    found, why = _value(_with_doc(t.doc, {"op": "hits1", "rev": t.at[0], "trace": t.at[1],
                                          "walk": walked, "text": text, "name": name}))
    return found, why


def trace_hits(t, name, chunks):
    """その記録（断片の列。空行でつないで歩く）の中で、残っているところの一件が当たる行。
    name が、その一件の名前（norm_name したもの）と同じときに使う。同じ記録は、一度だけ歩く。"""
    doc, key = t.doc, (name, tuple(chunks))
    table = doc.hits.get(key)
    if table is None:
        rows = _value(_with_record(doc, {"op": "hits"}, name, chunks))
        table = {(no, k): found for no, k, found in rows}
        while len(doc.hits) >= KEEP:
            del doc.hits[next(iter(doc.hits))]
        doc.hits[key] = table
    if t.at not in table:
        raise Unavailable("core_mismatch")
    return list(table[t.at])


def chunk_notes(ix, name, cs, with_now=True):
    """omoide.py の断片（cs：一つのファイルの断片の列）ごとの注。{断片の番号: 注の列}。"""
    rows = _value(_with_record(ix.doc, {"op": "notes", "with_now": bool(with_now)}, name or "", cs))
    return {j: notes for j, notes in rows}


# ---------- 自分から届けるとき ----------

def screen(ix):
    """夕顔ぜんたいの見立て。(届けないわけ か None, 形のおかしい項目, よりどころの無い項目, 枝分かれした番号)。"""
    doc = ix.doc
    if doc.screened is None:
        doc.screened = _value(_with_doc(doc, {"op": "index"}))
    seen = doc.screened
    if "raise" in seen:
        _raise(seen["raise"])
    if "withhold" in seen:
        return _reason(seen["withhold"]), set(), set(), set()
    return None, set(seen["uncertain"]), set(seen["unanchored"]), set(seen["branches"])


def verdict(ix, name, chunks, i, things):
    """その記録（原文）の i 番めの断片に、自分から添える直し。(確かめる日付の組の列, settle)。things は、関わる項目の名前。
    日付は、外した日にかかっていないかを、呼ぶ側が、この順に全部確かめる。通ったあとで settle() を呼ぶと、
    (注, 効いている直しの番号) が返るか、Refused（届けないわけ）が上がる。settle は、確かめが通ってから呼ぶこと
    （核の答えは一度に届いていて、ここで持っている。呼ぶ側に渡すのが、settle のとき）。"""
    request = {"op": "correction", "name": name, "things": list(things), "i": operator.index(i)}
    body = _value(_with_doc(ix.doc, {**request, "record": None}))
    if body.get("need"):       # 記録を読まないと決まらない
        body = _value(_with_record(ix.doc, request, name, chunks))
    groups = [list(days) for days in body["days"]]

    def settle():
        if "stop" in body:
            raise Refused(_reason(body["stop"]))
        if "raise" in body:
            _raise(body["raise"])
        return body["note"], tuple(body["refs"])
    return groups, settle

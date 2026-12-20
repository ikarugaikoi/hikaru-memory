#!/usr/bin/env python3


import argparse, json, os, random, re, shutil, subprocess, sys, tempfile, time, datetime as dt
from collections import Counter, defaultdict
from pathlib import Path

JST = dt.timezone(dt.timedelta(hours=9))
UTC = dt.timezone.utc
DAY0 = dt.datetime(2026, 10, 23, 5, 0, tzinfo=JST)
START = "SYNTHETIC PRIVATE START"
END = "SYNTHETIC PRIVATE END"
SYSTEM = "<task-notification>x</task-notification>"

def z(t):
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.") + "%03dZ" % (t.microsecond // 1000)
def jst(t):  # HIKARU_FIXED_NOW
    return t.astimezone(JST).strftime("%Y-%m-%dT%H:%M:%S+09:00")
def parse_stamp(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))

def user_line(sid, text, t, root, origin="human"):
    return json.dumps({"type": "user", "isSidechain": False, "timestamp": z(t), "cwd": root, "uuid": "u" + z(t) + sid,
                       "sessionId": sid, "origin": {"kind": origin}, "message": {"role": "user", "content": text}}, ensure_ascii=False)
def queued_line(sid, text, t, root, system=False):
    a = {"type": "queued_command", "prompt": text, "origin": {"kind": "task-notification", "producer": "session-task"}, "commandMode": "task-notification"} if system \
        else {"type": "queued_command", "prompt": text, "humanTurn": True, "origin": {"kind": "human"}, "commandMode": "prompt"}
    return json.dumps({"type": "attachment", "isSidechain": False, "timestamp": z(t), "cwd": root, "uuid": "q" + z(t) + sid, "sessionId": sid, "attachment": a}, ensure_ascii=False)
def enqueue_line(sid, text, t):
    return json.dumps({"type": "queue-operation", "operation": "enqueue", "timestamp": z(t), "sessionId": sid, "content": text}, ensure_ascii=False)
def dequeue_line(sid, t):
    return json.dumps({"type": "queue-operation", "operation": "dequeue", "timestamp": z(t), "sessionId": sid})
def remove_line(sid, text, t):
    return json.dumps({"type": "queue-operation", "operation": "remove", "timestamp": z(t), "sessionId": sid, "content": text,
                       "reason": "absorbed_mid_turn"}, ensure_ascii=False)
def assistant_line(sid, t, root):
    return json.dumps({"type": "assistant", "isSidechain": False, "timestamp": z(t), "cwd": root, "uuid": "a" + z(t) + sid,
                       "sessionId": sid, "message": {"role": "assistant", "content": [{"type": "text", "text": "嗯"}]}}, ensure_ascii=False)

MS = dt.timedelta(milliseconds=1)
KEEP = False

def remove_fixture(path):
    try:
        shutil.rmtree(path)
    except FileNotFoundError:
        pass


class Harness:

    def __init__(self, binary, tag, rng, hidden_rng=None):
        self.binary = binary; self.rng = rng
        self.hidden_rng = hidden_rng or random.Random(rng.random())
        self.dir = os.path.normpath(os.path.realpath(tempfile.mkdtemp(prefix="hikaru-stress-%s." % tag)))
        self.root = os.path.join(self.dir, "root"); self.logs = os.path.join(self.dir, "logs"); self.state = os.path.join(self.dir, "state")
        for d in (self.root, self.logs, os.path.join(self.state, "sessions")): os.makedirs(d)
        self.doko = os.path.join(self.dir, "doko.json")
        self.env = dict(os.environ, HIKARU_ROOT=self.root, HIKARU_LOG_ROOT=self.logs, HIKARU_OWNTIME_STATE=self.state, HIKARU_DOKO_FILE=self.doko)
        self.env["HOME"] = os.path.join(self.dir, "user-home")
        self.env.pop("HIKARU_OWNTIME_RUN", None); self.env.pop("CLAUDE_CODE_SESSION_ID", None)
        self.exits = Counter(); self.last_seen = None; self.violations = []; self.refusals = []
        self.busy = {}
        self.pending = {}
        self.landing = {}
        self.broken = set()
        self.must_stop = None
        self.halt = None
        self.frozen = None
        self.stops = 0
        self.partials = {}
    def close(self):
        remove_fixture(self.dir)
    def append(self, sid, line, newline=True):

        self.finish_partial(sid)
        path = os.path.join(self.logs, sid + ".jsonl")
        with open(path, "a", encoding="utf-8") as f:
            f.write(line + ("\n" if newline else ""))
    def broke(self, sid, at, error="JSON"):



        self.broken.add(sid)
        cache = os.path.join("sessions", sid + ".json")
        if self.must_stop is not None or not os.path.exists(os.path.join(self.state, cache)): return
        path = os.path.join(self.logs, sid + ".jsonl")
        with open(path, "rb") as f: row = f.read().count(b"\n")
        self.must_stop = at
        self.halt = "ValueError: invalid file '%s': line %d: invalid %s" % (path, row, error)
        self.frozen = (cache, self.read_json(cache))
    def cache_moved(self):
        cache, at_break = self.frozen
        return self.read_json(cache) != at_break
    def make_last_partial(self, sid):

        path = os.path.join(self.logs, sid + ".jsonl")
        try:
            handle = open(path, "rb+")
        except FileNotFoundError:
            return
        with handle as f:
            data = f.read()
            body = data.rstrip(b"\n")
            i = body.rfind(b"\n")
            try: line = body[i + 1:].decode("utf-8")
            except UnicodeDecodeError: return
            if len(line) < 50: return
            f.seek(i + 1); f.truncate(); f.write(line[:40].encode("utf-8"))
        self.partials[sid] = line[40:]
    def finish_partial(self, sid):

        if sid not in self.partials: return
        tail = self.partials.pop(sid)
        with open(os.path.join(self.logs, sid + ".jsonl"), "a", encoding="utf-8") as f:
            f.write(tail + "\n")
    def run(self, args, now, sid=None, stdin=None):
        env = dict(self.env, HIKARU_FIXED_NOW=jst(now))
        if sid: env["CLAUDE_CODE_SESSION_ID"] = sid
        p = subprocess.run([self.binary] + args, env=env, input=stdin, capture_output=True, text=True)
        self.exits[(args[0], p.returncode)] += 1
        return p
    def hook(self, sid, now):
        p = self.run(["talk-mark"], now, stdin=json.dumps({"session_id": sid, "prompt": "x"}))
        if p.returncode != 0: self.violations.append("talk-mark exit %d" % p.returncode)
        self.check_files(now)
    def presence(self, sid, now, args):
        p = self.run(["presence"] + args, now, sid=sid)
        if p.returncode not in (0, 1): self.violations.append("presence exit %d: %s" % (p.returncode, p.stderr.strip()[:80]))
        if p.returncode == 1: self.refusals.append((jst(now), sid, " ".join(args), p.stderr.strip()[:80]))
        self.check_files(now)
        return p.returncode
    def check(self, now):
        p = self.run(["check", "--dry-run"], now)
        if self.must_stop is not None:
            if p.returncode == 1 and p.stderr.strip() == self.halt: self.stops += 1
            else: self.violations.append("check did not stop on the broken row: exit %d: %s" % (p.returncode, p.stderr.strip()[-60:]))
        elif p.returncode != 0: self.violations.append("check exit %d: %s" % (p.returncode, p.stderr.strip()[:80]))
        self.check_files(now)
    def set_doko(self, home, since, before_since, before_until):
        d = {"updated": jst(since), "now": {"wifi": "SYNTHETIC-HOME" if home else None, "since": jst(since)},
             "before": {"wifi": "SYNTHETIC-HOME", "since": jst(before_since), "until": jst(before_until)}}
        with open(self.doko, "w") as f: json.dump(d, f)
    def read_json(self, name):
        try:
            with open(os.path.join(self.state, name)) as f: return json.load(f)
        except FileNotFoundError: return None
    def check_files(self, now):
        for name in ("talk.json", "presence.json", "state.json"):
            try: self.read_json(name)
            except (OSError, ValueError) as e: self.violations.append("%s broken: %s" % (name, e))
        t = self.read_json("talk.json")
        if t and t.get("last"):
            if self.last_seen and parse_stamp(t["last"]) < self.last_seen: self.violations.append("talk.json last went back")
            self.last_seen = parse_stamp(t["last"])
            recent = [parse_stamp(x) for x in t.get("recent", [])]
            if recent != sorted(set(recent)): self.violations.append("talk.json recent not sorted")
    def public_outputs(self):
        out = {}
        for name in ("dryrun.log", "trouble.log"):
            p = os.path.join(self.state, name)
            try:
                with open(p, encoding="utf-8") as f:
                    out[name] = f.read()
            except FileNotFoundError:
                out[name] = ""
        for name in ("talk.json", "state.json", "presence.json"):
            out[name] = self.read_json(name)
        return out


class Timeline:

    def __init__(self, rng, days, sessions=("s1", "s2")):
        self.rng = rng; self.days = days; self.sessions = sessions
        self.events = []   # (time, kind, payload)
        self.outings = []
        self.end = DAY0 + dt.timedelta(days=days)
        away = DAY0
        for d in range(days):
            day = DAY0 + dt.timedelta(days=d)

            away = max(away, day + dt.timedelta(minutes=rng.randint(60, 360)))
            for _ in range(rng.randint(0, 3)):
                left = away + dt.timedelta(minutes=rng.randint(0, 240))
                if left >= day + dt.timedelta(hours=23, minutes=50): break

                back = left + dt.timedelta(minutes=rng.choice([5, 8, 12, 25, 60, 120, 300, 300, 1500, 2000]))
                self.outings.append((left, back)); away = back + dt.timedelta(minutes=rng.randint(10, 120))
            cursor = day + dt.timedelta(minutes=rng.randint(0, 600))
            while cursor < day + dt.timedelta(hours=24):
                sid = rng.choice(sessions)
                for _ in range(rng.randint(1, 6)):
                    mode = rng.choices(["idle", "mid", "sys"], [0.6, 0.3, 0.1])[0]
                    self.events.append((cursor, "msg", {"sid": sid, "mode": mode}))
                    cursor += dt.timedelta(seconds=rng.randint(4, 600))
                    if cursor >= day + dt.timedelta(hours=24): break
                if rng.random() < 0.5:
                    kind = rng.choice([["home", "own"], ["home", "own"], ["home", "with"], ["home", "asleep"], ["out", "own", "場所A"],
                                       ["out", "with", "場所B"], ["out", "asleep", "場所D"], ["clear"], ["talk"], ["talk"]])
                    self.events.append((cursor + dt.timedelta(seconds=rng.randint(5, 90)), "mark", {"sid": sid, "args": kind}))
                cursor += dt.timedelta(minutes=rng.randint(5, 240))


        for left, back in self.outings:
            unknown_at = left + dt.timedelta(hours=24); stop = min(back, self.end)
            if unknown_at + dt.timedelta(minutes=20) >= stop: continue
            sid = rng.choice(sessions)
            open_at = day_start_of(unknown_at) + dt.timedelta(minutes=rng.randint(5, 50))
            close_at = unknown_at + dt.timedelta(minutes=rng.randint(5, min(240, int((stop - unknown_at).total_seconds() // 60) - 10)))
            self.events.append((open_at, "mark", {"sid": sid, "args": ["out", "own", "場所C"]}))
            self.events.append((close_at, "mark", {"sid": sid, "args": ["out", "asleep", "場所D"]}))
        self.events.sort(key=lambda e: e[0])

    def doko_at(self, t):
        home_since = DAY0 - dt.timedelta(hours=11); prev_home = None
        for left, back in self.outings:
            if t < left: return (True, home_since, prev_home or (home_since - dt.timedelta(hours=8), home_since))
            if t < back: return (False, left, (home_since, left))
            prev_home = (home_since, left); home_since = back
        return (True, home_since, prev_home or (home_since - dt.timedelta(hours=8), home_since))

def deliver(h, sid, text, t, mode, hidden=False):


    rng = h.hidden_rng if hidden else h.rng
    busy = h.busy.get(sid)
    queued = busy is not None and (t < busy or t <= h.landing.get(sid, t - MS))
    system = mode == "sys"
    body = SYSTEM if system else text
    h.append(sid, enqueue_line(sid, body, t))
    if queued or mode == "mid":

        if queued:
            b, n = h.pending.get(sid, (None, 0))
            n = n + 1 if b == busy else 1
            h.pending[sid] = (busy, n)
            at = max(busy, h.landing.get(sid, busy)) + n * 10 * MS
        else:
            at = t + dt.timedelta(seconds=rng.randint(1, 120))
            h.busy[sid] = at
        h.landing[sid] = at
        return [(at, "land", (sid, body, t, system, hidden))]
    h.append(sid, dequeue_line(sid, t + 5 * MS))
    h.append(sid, user_line(sid, body, t + 40 * MS, h.root, origin="task-notification" if system else "human"))
    h.busy[sid] = t + dt.timedelta(seconds=rng.randint(3, 240))
    return [] if system else [(t + 100 * MS, "hook", sid)]

def land(h, sid, text, t_enq, now, system, hidden=False):

    rng = h.hidden_rng if hidden else h.rng
    h.append(sid, assistant_line(sid, now - 50 * MS, h.root))
    h.append(sid, queued_line(sid, text, t_enq, h.root, system=system))
    h.append(sid, remove_line(sid, text, now))
    h.busy[sid] = max(h.busy.get(sid) or now, now + dt.timedelta(seconds=rng.randint(3, 240)))

def hidden_blocks(rng, tl, count):

    blocks = []; tries = 0
    while len(blocks) < count and tries < 300:
        tries += 1
        sid = rng.choice(tl.sessions)
        t = DAY0 + dt.timedelta(minutes=rng.randint(10, tl.days * 1440 - 60))
        length = rng.randint(30, 400)
        end = t + dt.timedelta(seconds=length)
        def near(x): return any(((e[1] == "msg" and e[2]["sid"] == sid) or e[1] == "mark") and abs((e[0] - x).total_seconds()) < 600 for e in tl.events)
        if near(t) or near(end): continue
        if any(abs((b - t).total_seconds()) < 1200 for b, _, _ in blocks): continue
        blocks.append((t, sid, length))
    return blocks

def play(h, tl, hidden, minutes_cb=None):

    rng = h.rng
    queue = [(t, k, p) for t, k, p in tl.events] + [(t, "hide", (sid, length)) for t, sid, length in hidden]
    for d in range(tl.days):
        for m in range(1440):
            queue.append((DAY0 + dt.timedelta(days=d, minutes=m), "check", None))
    counted = 0
    while queue:
        queue.sort(key=lambda e: (e[0], {"check": 1}.get(e[1], 0)))
        t, kind, payload = queue.pop(0)
        if kind == "check":
            home, since, prev = tl.doko_at(t)
            h.set_doko(home, since, prev[0], prev[1])
            h.check(t)
            if minutes_cb: minutes_cb(h, t)
        elif kind == "msg":
            counted += 1
            queue += deliver(h, payload["sid"], "公开的话 %d" % counted, t, payload["mode"])
        elif kind == "hook":
            h.hook(payload, t)
        elif kind == "land":
            land(h, *payload[:3], now=t, system=payload[3], hidden=payload[4])
        elif kind == "mark":
            h.presence(payload["sid"], t, payload["args"])
        elif kind == "hide":

            sid, length = payload; hr = h.hidden_rng
            end = t + dt.timedelta(seconds=length)
            queue.append((t, "hmsg", (sid, START, hr.choice(["idle", "mid"]), False)))
            cursor = t + dt.timedelta(seconds=hr.randint(1, 20))
            while cursor < end - dt.timedelta(seconds=5):
                partial = hr.random() < 0.1
                queue.append((cursor, "hmsg", (sid, "私密 %s" % z(cursor), hr.choice(["idle", "mid"]), partial)))
                cursor += dt.timedelta(seconds=hr.randint(5, 120))
            queue.append((end, "hmsg", (sid, END, hr.choice(["idle", "mid"]), False)))
        elif kind == "hmsg":
            sid, text, mode, partial = payload
            queue += deliver(h, sid, text, t, mode, hidden=True)
            if partial:
                h.make_last_partial(sid)
                queue.append((t + dt.timedelta(seconds=h.hidden_rng.randint(61, 120)), "finish-partial", sid))
        elif kind == "finish-partial":
            h.finish_partial(payload)
        elif kind == "junk":
            what = payload["what"]; sid = payload["sid"]
            if what == "badjson": h.append(sid, "{this is not json"); h.broke(sid, t)
            elif what == "partial" and sid not in h.broken:
                h.make_last_partial(sid)
                queue.append((t + dt.timedelta(seconds=90), "finish-partial", sid))
            elif what == "weirdop": h.append(sid, json.dumps({"type": "queue-operation", "operation": "shuffle", "timestamp": z(t), "sessionId": sid}))
            elif what == "utf8":
                h.finish_partial(sid)
                with open(os.path.join(h.logs, sid + ".jsonl"), "ab") as f: f.write(b'{"type":"user","timestamp":"\xff\xfe"}\n')
                h.broke(sid, t, error="UTF-8")
            elif what == "startbroken": h.append(sid, user_line(sid, START, t, h.root)[:-1]); h.broke(sid, t)

def day_start_of(t):

    d = (t.astimezone(JST) - dt.timedelta(hours=5)).date()
    return dt.datetime(d.year, d.month, d.day, 5, 0, tzinfo=JST)

def situation_applies(doko_at, t, mark_at, at_home):



    home, since, _ = doko_at(t)
    out = (not home) and (t - since).total_seconds() >= 10 * 60
    start = day_start_of(t)
    if at_home: return mark_at >= start and not (out and mark_at < since)
    return out and (mark_at >= start or since <= start)

def state_invariant(h, t, tl):



    pj = h.read_json("presence.json"); sj = h.read_json("state.json")
    if not pj or not sj or not sj.get("session"): return

    for key in ("waiting", "current"):
        cur = pj.get(key)
        if not cur or not cur.get("set"): continue
        s = cur["set"]
        if s["doing"] not in ("with", "asleep"): continue
        mark_at = parse_stamp(cur["since"])
        if mark_at > t or (key == "current" and parse_stamp(cur["committed"]) > t): continue
        if not situation_applies(tl.doko_at, t, mark_at, s["place"] == "home"): continue
        if any(b <= t and mark_at < b and (b - l).total_seconds() >= 600 for l, b in tl.outings): continue
        if s["doing"] == "asleep":
            basis_at = parse_stamp(cur["basis"]["at"]); basis_sid = cur["basis"].get("session")
            if any(e[1] == "msg" and e[0] <= t and (e[0] > basis_at or (e[0] == basis_at and e[2]["sid"] != basis_sid)) for e in tl.events): continue
        h.violations.append("closing mark %s but own time still running at %s" % ("waiting" if key == "waiting" else "in effect", jst(t)))

def talked_after(tl, basis, until):

    return any(e[1] == "msg" and basis < e[0] <= until for e in tl.events)

def invariants(h, name, doko_at=None, end_time=None, tl=None):



    log = h.public_outputs()["dryrun.log"].splitlines()
    paused_at = None; cover = Counter()
    running = False; closing_at = None
    marked = {}
    def stamp_of(row): return dt.datetime.strptime(row[:16], "%Y-%m-%d %H:%M").replace(tzinfo=JST)
    for row in log:
        day, rest = stamp_of(row), row[17:]
        if end_time is not None and day > end_time: break

        if closing_at is not None and (day - closing_at).total_seconds() > 60:
            h.violations.append("closing mark took effect but own time did not end within a minute"); closing_at = None
        if rest.startswith("记了一笔：") and "（回的是" in rest:
            what, tail = rest[len("记了一笔："):].split("（回的是", 1); marked[what] = day
            hh, mm = tail.strip()[:5].split(":")
            basis = day.replace(hour=int(hh), minute=int(mm), second=0)
            if basis > day: basis -= dt.timedelta(days=1)


            dropped = "睡了" in what and tl is not None and talked_after(tl, basis + dt.timedelta(minutes=1), day + dt.timedelta(minutes=1))
            if running and not dropped and ("一起做点事" in what or "睡了" in what) and (doko_at is None or situation_applies(doko_at, day, day, what.startswith("在家"))):
                closing_at = day
                if doko_at is not None:
                    home, since, _ = doko_at(day)
                    if not home and (day - since).total_seconds() > 24 * 3600: cover["closing_out_mark_while_unknown_and_running"] += 1
        if rest.startswith("开始："):
            running = True
            if "专心说话中" in rest or "等着生效" in rest: h.violations.append("started while talking/waiting")
        if rest.startswith("一笔生效了：") and running and ("一起做点事" in rest or "睡了" in rest):
            what = rest[len("一笔生效了："):]
            if doko_at is None or situation_applies(doko_at, day, marked.get(what, day), what.startswith("在家")):
                closing_at = day
        if rest.startswith("暂停："): paused_at = day
        if rest.startswith("继续：") or rest.startswith("结束："):
            if paused_at and (day - paused_at).total_seconds() > 31 * 60: h.violations.append("pause lasted over 30 min")
            paused_at = None
        if rest.startswith("结束："): running = False; closing_at = None
    last = end_time or (stamp_of(log[-1]) if log else None)
    if closing_at is not None and last is not None and (last - closing_at).total_seconds() > 60:
        h.violations.append("closing mark took effect but own time did not end (at the end)")
    if paused_at is not None and last is not None and (last - paused_at).total_seconds() > 31 * 60:
        h.violations.append("pause still open after 30 min at the end")
    return cover

def summarize(violations):
    c = Counter(v.split(":")[0] for v in violations)
    return dict(c)

def pair_test(binary, pairs, days, seed, report, only=None):
    rng = random.Random(seed)
    same = 0; different = []
    for i in range(pairs):
        blocks_n = rng.randint(1, 4)
        if only is not None and i != only: continue
        tl = Timeline(random.Random(seed * 1000 + i), days)
        blocks = hidden_blocks(random.Random(seed * 1000 + i + 7), tl, blocks_n)
        outs = {}; viol = {}; refs = {}
        for tag, hidden in (("A", []), ("B", blocks)):
            h = Harness(binary, "pair%d%s" % (i, tag), random.Random(seed * 1000 + i + 99), random.Random(seed * 1000 + i + 555))
            try:
                play(h, tl, hidden, minutes_cb=lambda h, t: state_invariant(h, t, tl))
                report["coverage"].update(invariants(h, "pair %d %s" % (i, tag), tl.doko_at, tl.end, tl))
                outs[tag] = h.public_outputs(); viol[tag] = list(h.violations); refs[tag] = list(h.refusals)
                report["exits"].update(h.exits)
            finally:
                if KEEP: print("kept", tag, h.dir)
                else: h.close()
        report["coverage"]["long_outings"] += sum(1 for l, b in tl.outings if b - l > dt.timedelta(hours=24))
        report["violations"] += viol["A"] + viol["B"]
        if outs["A"] == outs["B"]:
            same += 1
        else:
            keys = [k for k in outs["A"] if outs["A"][k] != outs["B"][k]]
            different.append(i)
            report["diff_examples"].append({"pair": i, "keys": keys, "blocks": [(jst(t), s, l) for t, s, l in blocks],
                                            "A": {k: outs["A"][k] for k in keys}, "B": {k: outs["B"][k] for k in keys},
                                            "refusals": {"A": refs["A"], "B": refs["B"]}})
    report["pair"] = {"pairs": pairs if only is None else 1, "same": same, "different": different}


    if only is None and report["coverage"]["closing_out_mark_while_unknown_and_running"] == 0:
        report["violations"].append("coverage: no closing out mark took effect while whereabouts unknown and own time running")

def fuzz_test(binary, rounds, seed, report):
    rng = random.Random(seed + 500)
    bad = 0; stopped = 0
    for i in range(rounds):
        h = Harness(binary, "fuzz%d" % i, random.Random(seed + i))
        try:
            tl = Timeline(random.Random(seed * 77 + i), 1)
            sid = tl.sessions[0]
            junk = [(DAY0 + dt.timedelta(minutes=rng.randint(0, 1439)), "junk", {"sid": sid, "what": rng.choice(["badjson", "partial", "weirdop", "utf8", "startbroken"])})
                    for _ in range(rng.randint(2, 9))]
            tl.events = sorted(tl.events + junk, key=lambda e: e[0])
            moved = []
            def cb(h, t):
                if h.must_stop is None: state_invariant(h, t, tl)
                elif h.cache_moved(): moved.append(t)
            play(h, tl, [], minutes_cb=cb)
            if moved: h.violations.append("cache moved after the broken row: first at %s" % jst(moved[0]))
            report["coverage"].update(invariants(h, "fuzz %d" % i, tl.doko_at, h.must_stop or tl.end, tl))
            if h.stops: stopped += 1
            report["exits"].update(h.exits); report["violations"] += h.violations
            if h.violations: bad += 1; print("fuzz %d violations: %s" % (i, h.violations))
        finally:
            if KEEP: print("kept fuzz%d %s" % (i, h.dir))
            else: h.close()
    report["fuzz"] = {"rounds": rounds, "with_violations": bad, "stopped": stopped}

    if not stopped: report["violations"].append("coverage: no round stopped on a broken row")

def race_test(binary, rounds, seed, report):
    rng = random.Random(seed + 900)
    h = Harness(binary, "race", rng)
    try:
        sids = ["r1", "r2", "r3"]
        t = DAY0 + dt.timedelta(hours=7)
        for sid in sids: h.append(sid, user_line(sid, "早", t, h.root))
        h.set_doko(True, DAY0 - dt.timedelta(hours=11), DAY0 - dt.timedelta(hours=19), DAY0 - dt.timedelta(hours=11))
        broken = 0; went_back = 0; last_seen = None
        for i in range(rounds):
            now = t + dt.timedelta(seconds=10 * i)
            for sid in sids: h.append(sid, user_line(sid, "话 %d" % i, now, h.root))
            procs = []
            for sid in sids:
                env = dict(h.env, HIKARU_FIXED_NOW=jst(now))
                procs.append((sid, subprocess.Popen([binary, "talk-mark"], env=env, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, text=True)))
            for sid in sids[:2]:
                env = dict(h.env, HIKARU_FIXED_NOW=jst(now + dt.timedelta(seconds=1)), CLAUDE_CODE_SESSION_ID=sid)
                procs.append((None, subprocess.Popen([binary, "presence"] + rng.choice([["home", "own"], ["home", "with"], ["clear"], ["talk"]]),
                                                     env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)))
            for _ in range(3):
                env = dict(h.env, HIKARU_FIXED_NOW=jst(now + dt.timedelta(seconds=2)))
                procs.append((None, subprocess.Popen([binary, "check", "--dry-run"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)))
            for sid, p in procs:
                if sid: p.communicate(json.dumps({"session_id": sid, "prompt": "x"}))
            for sid, p in procs:
                p.wait()
                h.exits[("race:" + (p.args[1] if len(p.args) > 1 else "?"), p.returncode)] += 1
                if (sid and p.returncode != 0) or (not sid and p.args[1] == "check" and p.returncode != 0) or (not sid and p.args[1] == "presence" and p.returncode not in (0, 1)):
                    h.violations.append("race: %s exit %d" % (p.args[1], p.returncode))
            for name in ("talk.json", "presence.json", "state.json"):
                try:
                    if h.read_json(name) is None and name != "presence.json": broken += 1
                except (OSError, ValueError): broken += 1
            tj = h.read_json("talk.json")
            if tj and tj.get("last"):
                if last_seen and parse_stamp(tj["last"]) < last_seen: went_back += 1
                last_seen = parse_stamp(tj["last"])
        invariants(h, "race")
        report["exits"].update(h.exits)
        report["race"] = {"rounds": rounds, "broken_json": broken, "last_went_back": went_back, "violations": len(h.violations)}
        report["violations"] += h.violations
        if broken or went_back: report["violations"].append("race: broken=%d went_back=%d" % (broken, went_back))
    finally:
        h.close()

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pairs", type=int, default=12); ap.add_argument("--days", type=int, default=2); ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--fuzz", type=int, default=12); ap.add_argument("--race", type=int, default=40)
    ap.add_argument("--out", default=None); ap.add_argument("--skip-replay", action="store_true"); ap.add_argument("--only-pair", type=int, default=None)
    ap.add_argument("--keep", action="store_true")
    a = ap.parse_args()
    if not a.skip_replay:
        ap.error('this synthetic harness requires --skip-replay; host state is forbidden')
    if os.environ.get("HIKARU_MURO") != "1":
        os.execv(sys.executable, [sys.executable, "-B", str(Path(__file__).with_name("muro.py")), "stress.py", *sys.argv[1:]])
    binary = os.environ["HIKARU_OWNTIME_BIN"]
    global KEEP; KEEP = a.keep
    report = {"binary": binary, "seed": a.seed, "exits": Counter(), "violations": [], "diff_examples": [], "coverage": Counter()}
    t0 = time.time()
    pair_test(binary, a.pairs, a.days, a.seed, report, only=a.only_pair); print("pair:", report["pair"], flush=True)
    if a.only_pair is None:
        fuzz_test(binary, a.fuzz, a.seed, report); print("fuzz:", report["fuzz"], flush=True)
        race_test(binary, a.race, a.seed, report); print("race:", report["race"], flush=True)
    report["exits"] = {"%s %s" % k: v for k, v in report["exits"].items()}; report["coverage"] = dict(report["coverage"])
    print("coverage:", report["coverage"])
    report["violation_summary"] = summarize(report["violations"]); report["violations"] = report["violations"][:200]
    report["seconds"] = round(time.time() - t0, 1)
    print("violations:", report["violation_summary"])
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f: json.dump(report, f, ensure_ascii=False, indent=1, default=str)
    sys.exit(1 if report["violations"] or report["pair"]["different"] else 0)

if __name__ == "__main__":
    main()

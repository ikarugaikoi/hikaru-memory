#!/usr/bin/env python3


import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from _tool_data import LOCATION_STATE   # noqa: E402
import _hk                              # noqa: E402
import _taguri_guard as guard           # noqa: E402


TAGS = re.compile(r"<(?:task-notification|scheduled-task|agent-message|side-sessions-event|ci-monitor-event)[\s>]")
OPENINGS = ("Another Claude session sent a", "Permission granted for this exact")
KINDS = {"human", "task-notification", "peer", "auto-continuation"}
FIELDS = ("prompt", "prompt_id", "session_id", "transcript_path")
STATE = LOCATION_STATE / "taguri" / "jidou.json"
LOCK = STATE.with_name(".jidou.lock")
SCAN_LOCK = STATE.with_name(".jidou.scan.lock")
STAMP = STATE.with_name(".jidou.stamp")
EVERY = 6 * 3600
RETRY = 10 * 60
PROJECTS = _hk.PROJECTS
FORM = 2
MODES = ("closed", "open", "tail", "unknown")
SAFE_KIND = re.compile(r"[a-z][a-z0-9_-]{0,39}")
SAFE_VERSION = re.compile(r"[0-9]{1,4}(?:\.[0-9]{1,6}){1,3}")
ANCHOR = 4096
TELL = {"fields": "フックに届く欄が欠けている", "kind": "知らない種類の自動の一言がある", "shape": "知らない形の自動の一言がある"}


def automated(prompt):
    s = (prompt or "").lstrip()
    return bool(TAGS.match(s)) or any(s.startswith(o) for o in OPENINGS)


def fresh():
    return {"form": FORM, "files": {}, "found": [], "told": [], "versions": [], "scanned": 0}


def load():

    try:
        value = json.loads(STATE.read_text())
    except FileNotFoundError:
        return fresh()
    if not isinstance(value, dict):
        raise ValueError(f"{STATE}: expected a JSON object")
    if value.get("form") != FORM:
        return fresh()
    broken = ValueError(f"{STATE}: unexpected shape（直すなら：python3 -B .tools/_jidou.py reset）")
    files = value.get("files")
    if not (isinstance(files, dict) and all(
            isinstance(e, dict) and isinstance(e.get("at"), int) and e["at"] >= 0 and isinstance(e.get("ino"), int)
            and isinstance(e.get("anchor"), str) and e.get("mode") in MODES for e in files.values())
            and all(isinstance(value.get(k), list) and all(isinstance(x, str) for x in value[k]) for k in ("found", "told", "versions"))
            and isinstance(value.get("scanned"), int)):
        raise broken
    return value


def save(state):
    STATE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = STATE.with_name(f".{STATE.name}.tmp-{os.getpid()}")
    old = os.umask(0o077)
    try:
        tmp.write_text(json.dumps(state, ensure_ascii=False, sort_keys=True))
    finally:
        os.umask(old)
    tmp.replace(STATE)


@contextmanager
def locked(path, wait=True):

    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        except BlockingIOError:
            yield False
            return
        yield True
    finally:
        os.close(fd)


def notify(kind_of):
    if os.environ.get("HIKARU_JIDOU_NOTIFY") != "1":
        return
    """Mac の通知（ユーザーに）。決まった言葉と類だけ。待たない（出せなくても、jidou.json に残っている）。"""
    head, _, what = kind_of.partition(":")
    text = f"{TELL[head]}：{what}（自動の一言の見分け方を見直す：.tools/tebiki/chizu.md の「自動の一言」）"
    subprocess.Popen(["/usr/bin/osascript", "-e", f"display notification {json.dumps(text, ensure_ascii=False)} with title \"ひかる\""],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)


def remember(found):

    with locked(LOCK):
        state = load()
        new = [c for c in dict.fromkeys(found) if c not in state["found"]]
        if not new:
            return
        tell = [c for c in new if not c.startswith("version:")]
        state["found"].extend(new)
        state["told"].extend(tell)
        save(state)
    for c in tell:
        notify(c)


def watch(data):
    if os.environ.get("HIKARU_JIDOU_WATCH") != "1":
        return
    """フックから（とばりの外の、確かめられた会話の一言のときだけ）。欄の欠けを見て、ときどき裏で scan を起こす（待たない）。"""
    missing = [k for k in FIELDS if not data.get(k)]
    if missing:
        remember(["fields:" + ",".join(missing)])
    now = time.time()
    retry = STAMP.with_name(".jidou.retry")
    if not (since(STAMP, now) >= EVERY and since(retry, now) >= RETRY):
        return
    try:
        subprocess.Popen([sys.executable, "-B", str(HERE / "_jidou.py"), "scan"], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)
    except OSError:
        mark(retry, now)
        raise
    mark(STAMP, now)
    retry.unlink(missing_ok=True)


def since(path, now):

    try:
        return now - path.stat().st_mtime
    except FileNotFoundError:
        return float("inf")


def mark(path, now):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.touch(mode=0o600)
    path.chmod(0o600)
    os.utime(path, (now, now))


def anchor(f, at):
    f.seek(max(0, at - ANCHOR))
    return hashlib.sha256(f.read(at - max(0, at - ANCHOR))).hexdigest()


def when(d):

    s = d.get("timestamp")
    if not isinstance(s, str):
        return None
    try:
        t = _hk.ts(s)
    except ValueError:
        return None
    return t if t.tzinfo is not None else None


def human(d, holder):



    cwd = d.get("cwd")
    if not isinstance(cwd, str) or not cwd:
        return "unknown"
    if not _hk.in_hikaru(d):
        return "skip"
    if when(d) is None:
        return "unknown"
    if holder is d:
        message = d.get("message")
        content = message.get("content") if isinstance(message, dict) else None
    else:
        content = holder.get("prompt")
    if not isinstance(content, (str, list)):
        return "unknown"
    try:
        m = _hk.parse_line(d)
    except (ValueError, TypeError, AttributeError, KeyError):
        return "unknown"
    if m is None:
        return "skip"
    return ("typed", m["text"]) if m["typed"] else "skip"


def classify(d):


    if not isinstance(d, dict):
        return "unknown"
    if d.get("isSidechain"):
        return "skip"
    kind = d.get("type")
    if not isinstance(kind, str):
        return "unknown"
    if kind == "user":
        if isinstance(d.get("toolUseResult"), dict) or d.get("isMeta") or d.get("isCompactSummary"):
            return "skip"
        holder = d
    elif kind == "attachment":
        a = d.get("attachment")
        if not isinstance(a, dict):
            return "unknown"
        if a.get("type") != "queued_command":
            return "skip"
        holder = a
    else:
        return "skip"
    if "origin" not in holder:
        return "skip"
    origin = holder["origin"]
    if not isinstance(origin, dict) or not isinstance(origin.get("kind"), str):
        return "unknown"
    if origin["kind"] == "human":
        return human(d, holder)
    if holder is d:
        message = d.get("message")
        body = message.get("content") if isinstance(message, dict) else None
    else:
        body = holder.get("prompt")
    if isinstance(body, list):
        body = "".join(b["text"] for b in body if isinstance(b, dict) and isinstance(b.get("text"), str))
    return ("auto", origin["kind"], body if isinstance(body, str) else None)


def look(raw, mode, ranges):

    try:
        d = json.loads(raw)
    except ValueError:
        return "unknown", None
    c = classify(d)
    if c == "skip":
        return mode, None
    if c == "unknown":
        return "unknown", None
    if c[0] == "typed":
        phrase = _hk.classify_phrase(c[1])
        if phrase == "start":
            return "open", None
        if phrase == "end":
            return "tail", None
        mode = "closed" if mode == "tail" else mode
    if mode != "closed":
        return mode, None
    t = when(d)
    if t is None or guard.voice.excluded(t, ranges):
        return mode, None
    return mode, (d, c)


def category(c, d):

    if c[0] != "auto":
        return None
    _, kind, body = c
    name = kind if SAFE_KIND.fullmatch(kind) else "?"
    if kind not in KINDS:
        return "kind:" + name
    if body is not None and not automated(body) and d.get("type") == "user":
        return "shape:" + name
    return None


def walk(path, before, ranges, versions):


    found = []
    with open(path, "rb") as f:
        st = os.fstat(f.fileno())
        start, mode = 0, "closed"
        if (before and before["ino"] == st.st_ino and before["at"] <= st.st_size
                and anchor(f, before["at"]) == before["anchor"]):
            start, mode = before["at"], before["mode"]
        f.seek(start)
        at = start
        for raw in f:
            if not raw.endswith(b"\n"):
                break
            at += len(raw)
            mode, seen = look(raw, mode, ranges)
            if seen is None:
                continue
            d, c = seen
            v = d.get("version")
            if isinstance(v, str) and SAFE_VERSION.fullmatch(v) and v not in versions:
                versions.add(v)
                found.append("version:" + v)
            k = category(c, d)
            if k:
                found.append(k)
        return {"at": at, "ino": st.st_ino, "anchor": anchor(f, at), "mode": mode}, found


def scan(projects=PROJECTS):


    with locked(SCAN_LOCK, wait=False) as mine:
        if not mine:
            return
        ranges = guard.ranges_now()
        with locked(LOCK):
            before = load()
        first = not before["files"] and not before["scanned"]
        versions = set(before["versions"])
        files, found = {}, []
        for p in sorted(projects.glob("*.jsonl")):
            mine_versions = set(versions)
            try:
                entry, new = walk(p, before["files"].get(p.name), ranges, mine_versions)
            except OSError:
                if p.name in before["files"]:
                    files[p.name] = before["files"][p.name]
                continue
            files[p.name], versions = entry, mine_versions
            found.extend(new)
        with locked(LOCK):
            if guard.ranges_now() != ranges:
                return
            state = load()
            state["files"], state["versions"], state["scanned"] = files, sorted(versions), int(time.time())
            new = [] if first else [c for c in dict.fromkeys(found) if c not in state["found"]]
            tell = [c for c in new if not c.startswith("version:")]
            state["found"].extend(new)
            state["told"].extend(tell)
            save(state)
    for c in tell:
        notify(c)


def clear():
    with locked(LOCK):
        state = load()
        state["found"], state["told"] = [], []
        save(state)


def reset(projects=PROJECTS):

    with locked(LOCK):
        try:
            load()
        except ValueError:
            STATE.replace(STATE.with_name(f"{STATE.name}.broken-{time.strftime('%Y%m%dT%H%M%S')}-{os.getpid()}"))
        else:
            return False
    scan(projects)
    return True


def main():
    if sys.argv[1:] == ["scan"]:
        scan()
    elif sys.argv[1:] == ["status"]:
        state = load()
        modes = {m: sum(e["mode"] == m for e in state["files"].values()) for m in MODES}
        print(json.dumps({"found": state["found"], "told": state["told"], "versions": state["versions"],
                          "scanned": state["scanned"], "files": len(state["files"]), "modes": modes}, ensure_ascii=False, indent=1))
    elif sys.argv[1:] == ["clear"]:
        clear()
    elif sys.argv[1:] == ["reset"]:
        if not reset():
            sys.exit("jidou.json は壊れていない（見つけたものを忘れるなら clear）")
    else:
        sys.exit("使い方：_jidou.py scan | status | clear | reset")


if __name__ == "__main__":
    main()

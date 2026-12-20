import json
import mmap
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import _hk

TOKYO = ZoneInfo("Asia/Tokyo")
READ_LIMIT = 64 << 20
NAMES = {"ふ": "ユーザー", "Claude": "わたし"}


def stamp(moment):
    return moment.astimezone(TOKYO).strftime("%Y-%m-%d %H:%M:%S")


def gap(seconds):

    if seconds < 60:
        return f"{seconds}秒"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes}分"
    hours, rest = divmod(minutes, 60)
    if hours < 24:
        return f"{hours}時間{rest}分" if rest else f"{hours}時間"
    days, hours = divmod(hours, 24)
    return f"{days}日{hours}時間" if hours else f"{days}日"


def line(data, now):
    found = history(data, now)
    head = f"いま {stamp(now)}"
    if not found:
        return head
    prev, other = found
    if prev["t"] > now:
        return head
    head += f"｜直前 {NAMES[prev['role']]} {stamp(prev['t'])}（{gap(int((now - prev['t']).total_seconds()))}前）"
    if other:
        head += f"｜{NAMES[other['role']]}の前回 {stamp(other['t'])}"
    return head


def lines_back(mm):

    end = len(mm)
    while end > 0:
        start = mm.rfind(b"\n", 0, end - 1) + 1 if end > 1 else 0
        row = mm[start:end].rstrip(b"\n")
        if row:
            yield start, row
        end = start


def history(data, now):

    path, pid, sid, prompt = data.get("transcript_path"), data.get("prompt_id"), data.get("session_id"), data.get("prompt")
    if not (isinstance(path, str) and isinstance(pid, str) and pid and isinstance(sid, str) and sid and isinstance(prompt, str)):
        return None
    if _hk.classify_phrase(prompt) is not None:
        return None
    try:
        ranges = _hk.read_exclude(_hk.TM / ".exclude")
        with open(path, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm:
            return judge(*walk(mm, pid, sid), ranges, now)
    except (OSError, ValueError):
        return None


def keyed(row, uuid):

    u = uuid.encode()
    return b'"uuid":"' + u + b'"' in row or b'"uuid": "' + u + b'"' in row


def walk(mm, pid, sid):


    """戻り値は (発言, 会話のはじめまで筋をたどれたか)。"""
    rows, read, want, seq = lines_back(mm), 0, None, []
    for start, row in rows:
        read += len(row)
        if read > READ_LIMIT:
            return seq, False
        if want is None:
            if b'"uuid"' not in row:
                continue
            value = json.loads(row)
            if not (isinstance(value, dict) and isinstance(value.get("uuid"), str) and not value.get("isSidechain")
                    and value.get("type") in ("user", "assistant", "system", "attachment")):
                continue
            if value.get("sessionId") != sid:
                return [], False
        elif not keyed(row, want):
            continue
        else:
            value = json.loads(row)
            if not (isinstance(value, dict) and value.get("uuid") == want):
                continue
        if value.get("promptId") == pid:
            seq = []
        else:
            m = _hk.parse_line(value)
            if m and not (m["role"] == "Claude" and not m["text"].replace("\u2800", "").strip()):
                m["phrase"] = _hk.classify_phrase(m["text"]) if m["typed"] else None
                seq.append(m)
                if m["phrase"] or enough(seq):
                    return seq, False
        if value.get("subtype") == "compact_boundary" and value.get("parentUuid") is None:
            parent = value.get("logicalParentUuid")
        else:
            parent = value.get("parentUuid", "")
        if isinstance(parent, str) and parent:
            want = parent
            continue

        return seq, "parentUuid" in value and value["parentUuid"] is None and value.get("subtype") != "compact_boundary"
    return seq, False


def enough(seq):

    roles = [m["role"] for m in seq]
    if len(set(roles)) < 2:
        return False
    other = roles.index("ふ" if roles[0] == "Claude" else "Claude")
    return roles[other] == "ふ" or "ふ" in roles[other + 1:]


def judge(seq, whole, ranges, now):



    out = set()
    end = next((i for i, m in enumerate(seq) if m["phrase"] == "end"), None)
    if end is not None:
        j = end - 1
        while j >= 0 and seq[j]["role"] == "Claude":
            out.add(j)
            j -= 1
    last = max((i for i, m in enumerate(seq) if m["role"] == "ふ"), default=-1)
    if not whole:
        out.update(range(last + 1, len(seq)))
    usable, newer = [], now
    for i, m in enumerate(seq):
        if i in out or m["phrase"] == "end":
            break
        if any(a <= newer and (b is None or m["t"] <= b) for a, b in ranges):
            break
        usable.append(m)
        newer = m["t"]
        if m["phrase"] == "start":
            break
    if not usable:
        return None
    prev = usable[0]
    other = next((m for m in usable[1:] if m["role"] != prev["role"]), None)
    times = [m["t"] for m in usable[:usable.index(other) + 1 if other else 1]]
    if any(a < b for a, b in zip(times, times[1:])):
        return None
    return prev, other

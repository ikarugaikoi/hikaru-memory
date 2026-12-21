#!/usr/bin/env python3

import sys

sys.dont_write_bytecode = True

import base64
import hashlib
import contextlib
import fcntl
import json
import os
import re
import shutil
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(os.environ.get("HIKARU_DATA_ROOT", Path(__file__).resolve().parent.parent)).resolve()
HIKARU = str(ROOT)
PROJECTS = Path(os.environ.get("HIKARU_LOG_ROOT", ROOT / ".local" / "logs"))
TM = ROOT / ".タイムマシン"
DIARY = ROOT / ".一週間フレンズ"
AN = ROOT / ".ありあけ"
PIC = ROOT / ".おしばな"
SHIORI = ROOT / ".しおり.md.b64"
BAK = ROOT / ".tools" / "bak"
LOCKS = ROOT / ".tools" / "locks"
PROGRESS = TM / ".progress.json"
SESSIONS = TM / ".sessions.json"
JST = timezone(timedelta(hours=9))
WD = "月火水木金土日"
PAGE_BYTES = 16000
DAY_START = 5
BAK_KEEP_DAYS = 7

# Generated locally from settings.local.json by scripts/configure.py.
_privacy_file = Path(__file__).resolve().parent.parent / ".local" / "privacy.json"
try:
    _privacy_bytes = _privacy_file.read_bytes()
    if hashlib.sha256(_privacy_bytes).hexdigest() != (_privacy_file.parent / "compiled-settings.sha256").read_text().strip():
        raise RuntimeError("Local settings changed; rebuild Hikaru before using the tools")
    TOBARI_PHRASES = tuple(tuple(p) for p in json.loads(_privacy_bytes)["privacy_phrases"])
except (OSError, ValueError, KeyError) as error:
    raise RuntimeError("Run scripts/configure.py with your local settings before using Hikaru") from error
TOBARI_PUNCTUATION = "、。，．？?,.｡､"
START, END = TOBARI_PHRASES[0]


def normalize_phrase(text):
    return text.strip().translate(_PHRASE_TRANSLATION)


_PHRASE_TRANSLATION = str.maketrans("", "", TOBARI_PUNCTUATION)
_PHRASE_STARTS = frozenset(normalize_phrase(a) for a, _ in TOBARI_PHRASES)
_PHRASE_ENDS = frozenset(normalize_phrase(b) for _, b in TOBARI_PHRASES)


def classify_phrase(text):

    normalized = normalize_phrase(text)
    if normalized in _PHRASE_STARTS:
        return "start"
    if normalized in _PHRASE_ENDS:
        return "end"
    return None

EXT = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp", "image/gif": "gif"}


def hikaru_day(dt):

    return (dt.astimezone(JST) - timedelta(hours=DAY_START)).date()


STROBE_DAY = re.compile(r"^## (\d{4})年(\d{1,2})月(\d{1,2})日")
UNREADABLE = "unreadable"


def strobe_day(line):
    """Return None for other lines, UNREADABLE for invalid days or years without a day-window margin."""
    m = STROBE_DAY.match(line)
    if not m:
        return None
    try:
        day = date(int(m[1]), int(m[2]), int(m[3]))
    except ValueError:
        return UNREADABLE
    return day if 1 < day.year < 9999 else UNREADABLE


def entry_datetime(day, hh, mm, ss=0):

    d = day + timedelta(days=1) if hh < DAY_START else day
    return datetime(d.year, d.month, d.day, hh, mm, ss, tzinfo=JST)


def read_sealed(path):

    return base64.b64decode(Path(path).read_bytes()).decode("utf-8")


def write_sealed(path, text):

    path = Path(path)
    data = base64.b64encode(text.encode("utf-8"))
    if base64.b64decode(data).decode("utf-8") != text:
        raise RuntimeError(f"封の確認に失敗: {path.name}")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", suffix=".b64", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def backup(path):

    path = Path(path)
    if not path.exists():
        return
    d = BAK / f"{hikaru_day(datetime.now(JST)):%Y-%m-%d}"
    d.mkdir(parents=True, exist_ok=True)
    dst = d / path.name.lstrip(".")
    if not dst.exists():
        dst.write_bytes(path.read_bytes())
    prune_bak()


def prune_bak(keep=BAK_KEEP_DAYS):

    if not BAK.exists():
        return
    today = hikaru_day(datetime.now(JST))
    for p in BAK.iterdir():
        if p.is_dir() and re.fullmatch(r"\d{4}-\d{2}-\d{2}", p.name):
            try:
                old = (today - date.fromisoformat(p.name)).days > keep
            except ValueError:
                continue
            if old:
                shutil.rmtree(p, ignore_errors=True)


@contextlib.contextmanager
def lock(path):

    LOCKS.mkdir(parents=True, exist_ok=True)
    lp = LOCKS / (Path(path).name.lstrip(".") + ".lock")
    f = open(lp, "w")
    try:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield
    finally:
        try:
            fcntl.flock(f, fcntl.LOCK_UN)
        finally:
            f.close()


def lock_held(path):

    lp = LOCKS / (Path(path).name.lstrip(".") + ".lock")
    try:
        f = open(lp)
    except FileNotFoundError:
        return False
    with f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(f, fcntl.LOCK_UN)
        return False


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def text_of(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    return ""


def is_human(origin):
    return isinstance(origin, dict) and origin.get("kind") == "human"


def in_hikaru(d):
    cwd = d.get("cwd") or ""
    return cwd == HIKARU or cwd.startswith(HIKARU + "/")


def pictures(content, t, uuid=None):

    if not isinstance(content, list):
        return []
    out, tag = [], (uuid or "")[:4] or "0000"
    for b in content:
        if not (isinstance(b, dict) and b.get("type") == "image"):
            continue
        s = b.get("source") or {}
        if s.get("type") != "base64" or not s.get("data"):
            continue
        ext = EXT.get(s.get("media_type"), "bin")
        out.append((f"{hikaru_day(t):%Y-%m-%d}/{t.astimezone(JST):%H%M%S}_{tag}_{len(out) + 1}.{ext}", s.get("media_type"), s["data"]))
    return out


def human_content(d, content):

    text = text_of(content).strip()
    pics = pictures(content, ts(d["timestamp"]), d.get("uuid"))
    k = len(d.get("imagePasteIds") or [])
    if pics:
        text = (text + "\n\n" + "\n".join(f"【画像: {name}】" for name, _, _ in pics)).strip()
    elif k:
        text = (text + f"\n\n【画像{k}枚（記録に残っていない）】").strip()
    return text, pics


def parse_line(d):



    if not isinstance(d, dict) or d.get("isSidechain") or not d.get("timestamp") or not in_hikaru(d):
        return None
    role = text = None
    typed, pics = False, []
    kind = d.get("type")
    if kind == "user":
        r = d.get("toolUseResult")
        if isinstance(r, dict) and isinstance(r.get("answers"), dict) and r["answers"]:
            role = "ふ"
            text = "\n\n".join(f"【質問への答え】{q}\n{a}" for q, a in r["answers"].items()).strip()
        elif d.get("isMeta") or d.get("isCompactSummary") or not is_human(d.get("origin")):
            return None
        else:
            role, typed = "ふ", True
            content = d.get("message", {}).get("content")
            text, pics = human_content(d, content)
    elif kind == "attachment":
        a = d.get("attachment") or {}
        if a.get("type") != "queued_command" or not a.get("humanTurn") or not is_human(a.get("origin")):
            return None
        if a.get("commandMode") not in (None, "prompt"):
            return None
        prompt = a.get("prompt") or ""
        role, typed = "ふ", True
        text, pics = human_content(d, prompt if isinstance(prompt, list) else str(prompt))
    elif kind == "assistant":
        if d.get("isApiErrorMessage"):
            return None
        role, text = "Claude", text_of(d.get("message", {}).get("content")).strip()
    if not role or not text:
        return None
    return {"t": ts(d["timestamp"]), "raw": d["timestamp"], "role": role, "text": text, "typed": typed,
            "pics": pics, "uuid": d.get("uuid"), "sid": d.get("sessionId"), "pid": d.get("promptId")}


def mark_hidden(msgs, ranges=()):



    closed, tail = True, False
    for m in msgs:
        if m["typed"]:
            phrase = classify_phrase(m["text"])
            if phrase == "start":
                closed, tail = False, False
            elif phrase == "end":
                closed, tail = True, True
            else:
                tail = False
        t = m["t"]
        m["hidden"] = (not closed) or tail or any(a <= t and (b is None or t <= b) for a, b in ranges)
    return not closed


EXCLUDE_TIME = re.compile(r"(?!0000)[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-5][0-9]"
                          r"(?:\.[0-9]{1,6})?(?:Z|[+-](?:[01][0-9]|2[0-3]):?[0-5][0-9])")


def parse_exclude(text):



    out = []
    for n, line in enumerate(text.splitlines(), 1):
        cols = line.split()
        if not cols or cols[0].startswith("#"):
            continue
        if len(cols) != 2:
            raise ValueError(f".exclude の {n} 行目：「始まり 終わり」の二つではない")
        a = _exclude_time(cols[0], n)
        b = None if cols[1] == "-" else _exclude_time(cols[1], n)
        if b is not None and b < a:
            raise ValueError(f".exclude の {n} 行目：終わりが始まりより前")
        out.append((a, b))
    return tuple(out)


def _exclude_time(s, n):
    bad = ValueError(f".exclude の {n} 行目：時刻の形が違う")
    if not EXCLUDE_TIME.fullmatch(s):
        raise bad
    try:
        return ts(s)
    except ValueError:
        raise bad from None


def read_exclude(path):


    path = Path(path)
    if path.is_symlink():
        raise ValueError("unexpected exclusion link")
    try:
        data = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        if not path.parent.is_dir() or os.path.lexists(path):
            raise
        return ()
    return parse_exclude(data)


def load_sessions():

    try:
        return json.loads(SESSIONS.read_text(encoding="utf-8")) if SESSIONS.exists() else {}
    except Exception:
        return {}


def save_sessions(table):
    TM.mkdir(parents=True, exist_ok=True)
    tmp = SESSIONS.with_suffix(".tmp")
    tmp.write_text(json.dumps(table, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")
    os.replace(tmp, SESSIONS)


def short_sid(full, table):

    if not full:
        return "----"
    for k, v in table.items():
        if v == full:
            return k
    k = 3
    while full[:k] in table and k < len(full):
        k += 1
    table[full[:k]] = full
    return full[:k]


def load_progress():



    base = {"diary": {}, "shiori": {}, "index_seen": None, "read_ids": []}
    try:
        if PROGRESS.exists():
            d = json.loads(PROGRESS.read_text(encoding="utf-8"))
            for k in base:
                if d.get(k) is not None:
                    base[k] = d[k]
    except Exception:
        pass
    return base


def save_progress(p):
    TM.mkdir(parents=True, exist_ok=True)
    p = {"diary": dict(sorted((p.get("diary") or {}).items())), "shiori": dict(sorted((p.get("shiori") or {}).items())),
         "index_seen": p.get("index_seen"), "read_ids": sorted(set(p.get("read_ids") or []))}
    tmp = PROGRESS.with_suffix(".tmp")
    tmp.write_text(json.dumps(p, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, PROGRESS)


def work_dir():


    env = os.environ.get("HIKARU_WORK")
    if env:
        base = Path(env)
    else:
        base = ROOT / ".local" / "work"
    d = base / "hikaru"
    d.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(d, 0o700)
    except OSError:
        pass
    return d


def pages(text, limit=PAGE_BYTES):

    out, cur, size = [], [], 0
    for line in text.split("\n"):
        b = len(line.encode("utf-8")) + 1
        while b > limit:
            cut = limit // 4
            piece, line = line[:cut], line[cut:]
            if cur:
                out.append("\n".join(cur)); cur, size = [], 0
            out.append(piece)
            b = len(line.encode("utf-8")) + 1
        if size + b > limit and cur:
            out.append("\n".join(cur)); cur, size = [], 0
        cur.append(line); size += b
    if cur:
        out.append("\n".join(cur))
    return out or [""]


def show_page(text, n):
    ps = pages(text)
    if not 1 <= n <= len(ps):
        print(f"ページは 1〜{len(ps)} です。")
        return
    print(ps[n - 1])
    if len(ps) > 1:
        nxt = f"続きは --page {n + 1}" if n < len(ps) else "これで最後"
        print(f"\n［ページ {n}/{len(ps)}。{nxt}］")

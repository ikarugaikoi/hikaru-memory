from __future__ import annotations

from collections import Counter
from contextlib import closing, contextmanager
from datetime import date, datetime
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import _hk
import _taguri_guard as guard
from _tool_data import LOCATION_STATE, index_dir

FLAG = index_dir(_hk.ROOT) / "note-read.on"
DB = LOCATION_STATE / "taguri" / "reads-v2.sqlite3"
KEEP = 20
AUTO = "timeline_emitted"
SHADOW = "similar_candidate"
SEARCH = "omoide_result"
ROUTES = (AUTO, SHADOW, SEARCH)
KINDS = {"utterance": "i", "strobe": "i", "footprint": "koma", "judgment": "line"}
VERSION = 2
COLUMNS = "route, loc, kind, observed, day, origin, until_at, prompt_at, recent"


def enabled():
    return not FLAG.is_symlink() and FLAG.is_file()


def aware(t):
    if not isinstance(t, datetime) or t.tzinfo is None or t.utcoffset() is None:
        raise ValueError("missing zone")
    return t.astimezone(_hk.JST)


def stamp(t):
    return aware(t).isoformat(timespec="microseconds")


def source(e):

    kind = e["kind"]
    n = e[KINDS[kind]]
    if type(n) is not int or n < 0 or not isinstance(e["file"], str) or not e["file"]:
        raise ValueError("invalid position")
    day = date.fromisoformat(e["day"]).isoformat()
    start = stamp(_hk.ts(e["at"])) if e.get("at") else None
    end = stamp(_hk.ts(e["at_end"])) if e.get("at_end") else None
    if end and (not start or end < start):
        raise ValueError("invalid span")
    coord = (kind, e["file"], day, start, e.get("sid"), n, e.get("who"))
    key = hashlib.sha256(json.dumps(coord, ensure_ascii=True, separators=(",", ":")).encode()).hexdigest()
    return key, kind, day, start, end


def _safe(path, directory=False):
    mode = path.lstat()
    if (mode.st_uid != os.getuid() or mode.st_mode & 0o077 or
            not (stat.S_ISDIR(mode.st_mode) if directory else
                 stat.S_ISREG(mode.st_mode) and mode.st_nlink == 1)):
        raise OSError("unsafe read history")


def _check_files():
    if DB.parent.resolve() != DB.parent:
        raise OSError("linked directory")
    _safe(DB.parent, True)
    _safe(DB)
    for suffix in ("-journal", "-shm", "-wal"):
        p = Path(str(DB) + suffix)
        if os.path.lexists(p):
            _safe(p)


@contextmanager
def _connection(write):
    if write:
        DB.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        if DB.parent.resolve() != DB.parent:
            raise OSError("linked directory")
        _safe(DB.parent, True)
        try:
            fd = os.open(DB, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)
    _check_files()
    with closing(sqlite3.connect(DB.as_uri() + ("?mode=rw" if write else "?mode=ro"),
                                 uri=True, timeout=0.2, isolation_level=None)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        if write:
            db.execute("PRAGMA secure_delete=ON")
            db.execute("BEGIN IMMEDIATE")
        else:
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
        v = db.execute("PRAGMA user_version").fetchone()[0]
        if write and v == 0 and not db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
            db.execute("""CREATE TABLE visits(
                seq INTEGER PRIMARY KEY, route TEXT NOT NULL, loc TEXT NOT NULL,
                kind TEXT NOT NULL, observed TEXT NOT NULL, day TEXT NOT NULL,
                origin TEXT, until_at TEXT, prompt_at TEXT NOT NULL, recent TEXT NOT NULL)""")
            db.execute("CREATE INDEX visits_by_source ON visits(loc,route,observed DESC,seq DESC)")
            db.execute("PRAGMA user_version=2")
        elif v != VERSION:
            raise ValueError("unknown access history")
        yield db   # close rolls back unless explicitly committed


def _visible(row, ranges):
    route, loc, kind, at, day, origin, end, prompt_at, recent = row
    if route not in ROUTES or kind not in KINDS or not re.fullmatch(r"[a-f0-9]{64}", loc):
        return False
    if stamp(_hk.ts(at)) != at or date.fromisoformat(day).isoformat() != day:
        return False
    if origin is not None and stamp(_hk.ts(origin)) != origin:
        return False
    if end is not None and (not origin or end < origin or stamp(_hk.ts(end)) != end):
        return False
    items = json.loads(recent)
    import _taguri
    if type(items) is not list or len(items) > _taguri.RECENT:
        return False
    if any(guard.voice.excluded(aware(_hk.ts(t)), ranges) for t in (at, prompt_at, *items)):
        return False
    return guard.eligible(dict(kind=kind, day=day, at=origin, at_end=end), ranges)


def note_read(pairs, *, prompt_at, recent, ranges, valid, observed=None):

    if not enabled() or not prompt_at or not guard.unchanged(ranges) or not valid():
        return 0
    at = stamp(observed or datetime.now(_hk.JST))
    context = json.dumps([stamp(t) for t in recent], separators=(",", ":"))
    rows = {}
    for route, entry in pairs:
        try:
            key, kind, day, start, end = source(entry)
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
            # An undated transcript, for example, cannot be checked against future
            # exclusions. Drop that position without losing independent valid ones.
            continue
        row = (route, key, kind, at, day, start, end, stamp(prompt_at), context)
        if _visible(row, ranges):
            rows[route, key] = row
    if not rows:
        return 0
    with _connection(True) as db:
        if not enabled() or not guard.unchanged(ranges) or not valid():
            return 0
        db.executemany(f"INSERT INTO visits ({COLUMNS}) VALUES (?,?,?,?,?,?,?,?,?)", rows.values())
        for route, key in rows:
            db.execute("""DELETE FROM visits WHERE seq IN
                (SELECT seq FROM visits WHERE loc=? AND route=?
                 ORDER BY observed DESC, seq DESC LIMIT -1 OFFSET ?)""", (key, route, KEEP))
        if not valid() or not guard.unchanged(ranges) or not enabled():
            return 0
        db.commit()
    return len(rows)


def _read(key=None):
    ranges = guard.ranges_now()
    if not guard.unchanged(ranges):
        raise ValueError("unavailable")
    if not os.path.lexists(DB):
        return []
    _check_files()
    if DB.stat().st_size == 0:
        # First writer rolled back before the schema was committed.
        return []
    rows = []
    with _connection(False) as db:
        clause = " WHERE loc=?" if key else ""
        for row in db.execute(f"SELECT {COLUMNS} FROM visits{clause} ORDER BY observed,seq",
                              (key,) if key else ()):
            if _visible(row, ranges):
                rows.append(row)
    if not guard.unchanged(ranges):
        raise ValueError("invalidated")
    return rows


def last_read(entry, *, route):

    if route not in ROUTES:
        raise ValueError("unknown route")
    key = source(entry)[0]
    return [row[3] for row in _read(key) if row[0] == route]


def summary():

    rows = _read()
    out = {"enabled": enabled(), "keep_per_position_per_route": KEEP}
    for route in ROUTES:
        counts = Counter(r[1] for r in rows if r[0] == route)
        out[route] = dict(events=sum(counts.values()), positions=len(counts),
                          revisited=sum(n > 1 for n in counts.values()),
                          at_limit=sum(n == KEEP for n in counts.values()))
    both = {row[1] for row in rows if row[0] == AUTO} & {row[1] for row in rows if row[0] == SEARCH}
    out["positions_both_emitted_and_searched"] = len(both)
    return out


def _offered(candidate, cat):

    import _taguri
    if not isinstance(candidate, dict) or not {"kind", "where", "sha", "day", "at", "who"} <= candidate.keys():
        return None
    rows = [e for e in cat["entries"] if e.get("kind") == candidate["kind"]
            and e["sha"] == candidate["sha"] and e["day"] == candidate["day"]
            and e.get("who") == candidate.get("who") and e.get("at") == candidate.get("at")
            and _taguri.where(e) == candidate["where"]]
    return rows[0] if len(rows) == 1 else None


def hook_observations(notes, cat, source_at, recent, ranges, valid):
    if not enabled() or not (notes.get("emitted_source") or notes.get("shadow_offer")):
        return None
    if source_at is None:
        return "missing_at"
    pairs = []
    if notes.get("emitted_source"):
        pairs.append((AUTO, notes["emitted_source"]))
    if notes.get("shadow_offer"):
        candidate = _offered(notes["shadow_offer"], cat)
        if candidate is not None:
            pairs.append((SHADOW, candidate))
    if not pairs:
        return "unmapped"
    n = note_read(pairs, prompt_at=source_at, recent=[m["t"] for m in recent],
                  ranges=ranges, valid=valid)
    if n == 0:
        return "skipped"
    return "written" if n == int(bool(notes.get("emitted_source"))) + int(bool(notes.get("shadow_offer"))) else "partial"


def search_snapshot():

    if not enabled():
        return None
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", sid):
        return None
    path = _hk.PROJECTS / (sid + ".jsonl")
    if path.is_symlink() or not path.is_file():
        return None
    before = _file_version(path)
    snapshot = guard.current(str(path), "")
    if snapshot is None:
        return None
    ranges, talk = snapshot
    last = next((m for m in reversed(talk) if m["role"] == "ふ"), None)
    if not last or not last.get("typed") or (last.get("sid") and last["sid"] != sid):
        return None
    import _taguri
    if before != _file_version(path):
        return None
    window = talk[-_taguri.RECENT:]
    # Keep turn identity in memory only. A rewind may retain the same timestamps.
    turns = (last.get("uuid"), tuple((m.get("uuid"), m["role"], m.get("epoch")) for m in window))
    return (sid, ranges, last["t"], tuple(m["t"] for m in window), turns, before)


def _file_version(path):
    s = path.lstat()
    if not stat.S_ISREG(s.st_mode):
        raise OSError("not a regular file")
    return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)


def _same_search(snapshot):
    sid, ranges, _, _, _, before = snapshot
    if not (enabled() and sid == os.environ.get("CLAUDE_CODE_SESSION_ID") and guard.unchanged(ranges)):
        return False
    if before == _file_version(_hk.PROJECTS / (sid + ".jsonl")):
        return True
    # Tool progress may have advanced the file without changing the user turn.
    # Recheck the guard, never treat a later public turn as the requesting turn.
    current = search_snapshot()
    return current is not None and current[:-1] == snapshot[:-1]


def record_search(snapshot, centers):

    if snapshot is None or not centers or not _same_search(snapshot):
        return 0
    import _koyori as k
    _, ranges, at, recent, _, _ = snapshot
    cat = k.read_rebuildable_json(k.CATALOG)
    sig = k.signature()
    if not k._fresh(cat, sig):
        return 0
    wanted = set(centers)
    matches = {}
    for e in cat["entries"]:
        if e["kind"] not in ("utterance", "strobe"):
            continue
        key = (e["file"], e["i"], e["sha"])
        if key in wanted:
            matches[key] = e if key not in matches else None
    pairs = [(SEARCH, e) for e in matches.values() if e is not None]

    def valid():
        return sig == k.signature() and _same_search(snapshot)

    return note_read(pairs, prompt_at=at, recent=recent, ranges=ranges, valid=valid)


def observe_search(snapshot, centers, status, n):

    import _taguri_state as state
    if snapshot is None or not _same_search(snapshot):
        return
    if status == "error":
        reason = "failed"
    elif status == "flush_uncertain":
        reason = "flush_uncertain"
    elif n is None:
        reason = "unavailable"
    elif not n:
        reason = "empty"
    else:
        try:
            saved = record_search(snapshot, centers)
            reason = "mapped" if saved == n else ("partial" if saved else "unmapped")
        except Exception:
            reason = "history_failed"
    if _same_search(snapshot):
        state.count([("manual_search", reason)])


if __name__ == "__main__":
    if sys.argv[1:] != ["--summary"]:
        raise SystemExit("usage: _note_read.py --summary")
    try:
        policy = guard.ranges_now()
        rendered = json.dumps(summary(), sort_keys=True, indent=2)
        if not guard.unchanged(policy):
            raise ValueError("invalidated")
        print(rendered)
    except Exception:
        raise SystemExit("read_history.unavailable") from None

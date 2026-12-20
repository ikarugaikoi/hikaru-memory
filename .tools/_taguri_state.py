from contextlib import contextmanager
import hashlib
import json
import os
import sqlite3
import time

if __name__ == "__main__":
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from _tool_data import LOCATION_STATE

DB = LOCATION_STATE / "taguri" / "prompt-v1.sqlite3"
TTL = 24 * 60 * 60
ALLOWED = {
    "manual_search": {"empty", "unavailable", "failed", "flush_uncertain", "mapped", "partial", "unmapped", "history_failed"},
    "read_history": {"written", "partial", "unmapped", "skipped", "missing_at", "failed"},
    "source": {"other_role", "not_typed", "other_session", "different_text", "other_prompt", "no_prompt_id", "matched", "image"},
    "catalog": {"unavailable", "stale", "changed", "failed", "rebuild_failed", "fill_failed"},
    "timeline": {"changed", "no_thing", "in_talk", "no_past", "no_text", "candidate", "disabled",
                 "annotated", "emitted", "duplicate", "no_session", "failed", "output_failed", "commit_uncertain",
                 "ambiguous_source", "unsupported_source", "invalid_revision", "ambiguous_revision",
                 "private_revision", "unresolved_trace", "revision_too_long", "invalid_source"},
    "similar": {"offer", "withhold", "unavailable", "lexical", "both", "none", "failed"},
    "item": {"none", "blocked", "eligible", "ambiguous", "failed", "detail_failed", "missing_at", "detail_written", "detail_skipped"},
    "yuugao": {"changed", "disabled", "lexical_preview", "short", "closing", "no_index", "stale", "damaged", "cold", "ranked", "all_filtered",
               "no_session", "emitted", "with_timeline", "output_failed", "commit_uncertain", "mark_failed", "rebuild_failed", "failed"},

    "ayame": {"disabled", "lexical_preview", "no_session", "untrusted", "unverified", "check_failed", "automated", "no_store", "no_index", "damaged", "empty", "stale",
              "partial", "cold", "observed", "quiet", "no_threshold", "below_threshold", "changed", "emitted",
              "with_others", "output_failed", "marked", "mark_failed", "mark_skipped", "rebuild_failed", "failed"},
    **{route: {"none", "lt30", "ge85", *(f"{n:02d}" for n in range(30, 85, 5))}
       for route in ("ayame_d", "ayame_h", "ayame_dq", "ayame_hq")},
    "ayame_pick": {"text", "history", "fill"},
    "jidou": {"failed"},
    "ayame_n": {"0", "1", "2", "3", "4"},
    "words": {"disabled", "no_match", "ambiguous", "blocked", "visible", "recent",
              "without_timeline", "alongside_timeline", "corrected", "timeline_overlap", "candidate_name",
              "candidate_literal", "repeat", "failed", "too_long", "not_description_mode"},
}


def location(e, revisions):
    # Resolve identities by coordinates, not by hashing any message or quote.
    return ("timeline", e["file"], e.get("at"), e.get("sid"), e["i"], tuple(revisions))


def identity(session, key):
    if not isinstance(session, str) or not session.strip():
        raise ValueError("missing session")
    return hashlib.sha256(json.dumps([session, key], separators=(",", ":")).encode()).hexdigest()


@contextmanager
def transaction():
    DB.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if DB.parent.is_symlink() or DB.parent.stat().st_mode & 0o077 or DB.is_symlink():
        raise OSError("unsafe state path")
    old = os.umask(0o077)
    try:
        db = sqlite3.connect(DB, timeout=0.2, isolation_level=None)
    finally:
        os.umask(old)
    try:
        db.execute("PRAGMA secure_delete=ON")
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS counts (route TEXT, reason TEXT, n INTEGER, PRIMARY KEY(route,reason))")
        db.execute("CREATE TABLE IF NOT EXISTS seen (k TEXT PRIMARY KEY, expires INTEGER)")
        db.execute("DELETE FROM seen WHERE expires <= ?", (int(time.time()),))
        db.execute("CREATE TABLE IF NOT EXISTS yuugao_sent (k TEXT PRIMARY KEY, at REAL, expires INTEGER)")
        db.execute("DELETE FROM yuugao_sent WHERE expires <= ?", (int(time.time()),))
        yield db
        db.commit()
    finally:
        db.close()


def bump(db, route, reason):
    if reason not in ALLOWED[route]:
        raise ValueError("unrecognized counter")
    db.execute("INSERT INTO counts VALUES (?,?,1) ON CONFLICT(route,reason) DO UPDATE SET n=n+1",
               (route, reason))


def count(events):
    with transaction() as db:
        for route, reason in events:
            bump(db, route, reason)


def once(session, key, action, valid, *, route="timeline", reason="emitted"):

    if not isinstance(session, str) or not session.strip():
        if route == "timeline":
            count([("timeline", "no_session")])
        return False
    k = identity(session, key)
    if not valid():
        return False
    with transaction() as db:
        if not valid():
            return False
        if db.execute("SELECT 1 FROM seen WHERE k=?", (k,)).fetchone():
            bump(db, route, "duplicate" if route == "timeline" else "repeat")
            return False
        db.execute("INSERT INTO seen VALUES (?,?)", (k, int(time.time()) + TTL))
        # A raised write error rolls back both the claim and the counter.
        action()
        bump(db, route, reason)
        return True


def yuugao_recent(session, titles, since):

    keys = {identity(session, ["yuugao", t]): t for t in titles}
    with transaction() as db:
        return {keys[k] for k in keys
                if (r := db.execute("SELECT at FROM yuugao_sent WHERE k=?", (k,)).fetchone()) and r[0] >= since}


def yuugao_mark(session, titles, at=None):

    at = time.time() if at is None else at
    with transaction() as db:
        for t in titles:
            db.execute("INSERT INTO yuugao_sent VALUES (?,?,?) ON CONFLICT(k) DO UPDATE SET at=excluded.at, "
                       "expires=excluded.expires", (identity(session, ["yuugao", t]), at, int(at) + TTL))


def ayame_recent(session, ids, since):

    keys = {identity(session, ["ayame", i]): i for i in ids}
    with transaction() as db:
        return {keys[k] for k in keys
                if (r := db.execute("SELECT at FROM yuugao_sent WHERE k=?", (k,)).fetchone()) and r[0] >= since}


def ayame_mark(session, ids, at=None):

    at = time.time() if at is None else at
    with transaction() as db:
        for i in ids:
            db.execute("INSERT INTO yuugao_sent VALUES (?,?,?) ON CONFLICT(k) DO UPDATE SET at=excluded.at, "
                       "expires=excluded.expires", (identity(session, ["ayame", i]), at, int(at) + TTL))


def totals():
    if not DB.is_file():
        return {}
    db = sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True)
    try:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='counts'").fetchone():
            return {}  # First transaction rolled back before the schema was committed.
        return {f"{a}.{b}": n for a, b, n in db.execute("SELECT route,reason,n FROM counts ORDER BY 1,2")
                if b in ALLOWED.get(a, ()) and type(n) is int}
    finally:
        db.close()


if __name__ == "__main__":
    print(json.dumps(totals(), indent=2))

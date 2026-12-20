import hashlib
import json
import re

import _hk
import _history
import _koyori
import _taguri
import _taguri_guard as guard
from _tool_data import read_protected_json

VERSION = "taguri-hook-v3"
FILENAME = "komoku-v3.jsonl.b64"  # legacy, read-only
MONTHS = "komoku-v3-months"
VOCAB_DIR = "komoku-v3-vocab"       # one sealed file per table: <id>.json.b64. Check identity before attaching a new row.
REASONS = frozenset(("daily", "common_and_spread", "shared", "tail_of_other",
                     "tegakari", "inside_longer"))


def catalog_id(cat):
    # Only global catalog metadata. Never hash a prompt, quote or match.
    source = [s for s in cat["sources"] if s[0] == _koyori.YUUGAO.name]
    if len(source) != 1:
        raise ValueError("ambiguous alias source")
    meta = [cat["code"], cat["version"], source, _taguri.KOMOKU_VERSION]
    return hashlib.sha256(json.dumps(meta, separators=(",", ":")).encode()).hexdigest()


def vocabulary(cat):

    # Both aliases and dropped aliases come from the same stable source.
    # Moving an alias between these sets must not renumber the vocabulary.
    table = _taguri.komoku_aliases(cat)
    names = sorted(table)
    return {"items": names, "aliases": [sorted({a for a, _ in table[n]}) for n in names]}


def vocab_id(vocab):

    body = {"items": vocab["items"], "aliases": vocab["aliases"]}
    return hashlib.sha256(json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def positions(cat):
    return _positions(vocabulary(cat))


def _positions(vocab):
    return {name: (i, {a: j for j, a in enumerate(vocab["aliases"][i])})
            for i, name in enumerate(vocab["items"])}


def project(km, cat, at, recent, *, vocab=None):
    if at is None or at.tzinfo is None:
        return None
    vocab = vocabulary(cat) if vocab is None else vocab
    coords = _positions(vocab)
    groups = []
    for g in km.get("groups", ()):
        candidates = []
        for c in g["candidates"]:
            i, ids = coords[c["thing"]]
            by = [{"slot": ids[a["alias"]], "dropped": sorted(REASONS.intersection(a["dropped"]))}
                  for a in c["by"]]
            candidates.append({"item": i, "by": by, "in_talk": bool(c["in_talk"]),
                               "common": bool(c["common"]), "deliver": bool(c["deliver"])})
        groups.append({"candidates": candidates, "would_deliver": bool(g["would_deliver"])})
    return {"version": VERSION, "catalog": catalog_id(cat), "vocab": vocab_id(vocab),
            "at": at.isoformat(), "recent": [m["t"].isoformat() for m in recent], "komoku": {"groups": groups}}


def allowed(row, ranges):

    if not isinstance(row, dict) or row.get("version") != VERSION:
        return False
    try:
        if not isinstance(row["recent"], list) or len(row["recent"]) > _taguri.RECENT:
            return False
        times = [_hk.ts(x) for x in [row["at"], *row["recent"]]]
        return all(t.tzinfo is not None and not guard.voice.excluded(t, ranges) for t in times)
    except (KeyError, AttributeError, ValueError, TypeError, OverflowError):
        return False


def vocab_path(key):
    if not _id(key):
        raise ValueError("bad vocabulary id")
    return _koyori.DIR / VOCAB_DIR / f"{key}.json.b64"


def _id(key):
    return isinstance(key, str) and re.fullmatch("[0-9a-f]{64}", key) is not None


def _ordered_strings(values):
    return (type(values) is list and all(type(v) is str and v for v in values)
            and values == sorted(set(values)))


def _valid_table(v):
    return (type(v) is dict and set(v) == {"items", "aliases"} and _ordered_strings(v["items"])
            and type(v["aliases"]) is list and len(v["items"]) == len(v["aliases"])
            and all(_ordered_strings(a) for a in v["aliases"]))


def _private_folder(path, create=False):
    if create:
        path.mkdir(mode=0o700, exist_ok=True)
    if path.is_symlink() or not path.is_dir() or path.stat().st_mode & 0o077:
        raise OSError("unsafe history folder")


def _check_path(path):
    if path.is_symlink() or (path.exists() and (not path.is_file() or path.stat().st_mode & 0o077)):
        raise OSError("unsafe history file")


def _read_table(key):
    path = vocab_path(key)
    _private_folder(path.parent)
    _check_path(path)
    v = read_protected_json(path)
    if not _valid_table(v) or vocab_id(v) != key:
        raise ValueError("invalid vocabulary")
    return v


def save_vocabulary(vocab, valid):

    if not _valid_table(vocab):
        raise ValueError("invalid vocabulary")
    key = vocab_id(vocab)
    path = vocab_path(key)
    if not valid():
        return False
    _private_folder(path.parent, create=True)
    with _hk.lock(path):
        if not valid():
            return False
        _check_path(path)
        if path.is_file():
            return _read_table(key) == vocab
        if not valid():
            return False
        _hk.write_sealed(path, json.dumps(vocab, ensure_ascii=False, separators=(",", ":")))
        return True


def volume(at):

    if at.tzinfo is None:
        raise ValueError("missing offset")
    return _koyori.DIR / MONTHS / f"komoku-v3-{_hk.hikaru_day(at):%Y-%m}.jsonl.b64"


def _index(i, seq):
    return type(i) is int and 0 <= i < len(seq)


def _checked(row, vocab, decode=False):

    try:
        if set(row) != {"at", "recent", "catalog", "vocab", "version", "komoku"} or not _id(row["catalog"]):
            return None
        if not isinstance(row["komoku"], dict) or set(row["komoku"]) != {"groups"}:
            return None
        groups = row["komoku"]["groups"]
        if not isinstance(groups, list):
            return None
        result = []
        for g in groups:
            if (not isinstance(g, dict) or set(g) != {"candidates", "would_deliver"}
                    or type(g["would_deliver"]) is not bool or not isinstance(g["candidates"], list)
                    or not g["candidates"]):
                return None
            cs = []
            for c in g["candidates"]:
                flags = ("common", "deliver", "in_talk")
                if (not isinstance(c, dict) or set(c) != {"item", "by", *flags}
                        or any(type(c[k]) is not bool for k in flags)
                        or not _index(c["item"], vocab["items"]) or not isinstance(c["by"], list) or not c["by"]):
                    return None
                i = c["item"]
                aliases = vocab["aliases"][i]
                by = []
                for b in c["by"]:
                    if (not isinstance(b, dict) or set(b) != {"slot", "dropped"} or not _index(b["slot"], aliases)
                            or not isinstance(b["dropped"], list) or not all(x in REASONS for x in b["dropped"])):
                        return None
                    if decode:
                        by.append({"alias": aliases[b["slot"]], "dropped": b["dropped"]})
                if decode:
                    cs.append({**c, "item": vocab["items"][i], "by": by})
            if decode:
                result.append({**g, "candidates": cs})
        return {**row, "komoku": {"groups": result}} if decode else row
    except (KeyError, TypeError, IndexError):
        return None


def append(row, ranges, valid, vocab):
    if row is None or not allowed(row, ranges) or not valid():
        return False
    if (row.get("vocab") != vocab_id(vocab) or _checked(row, vocab) is None):
        raise ValueError("invalid item observation")
    if not save_vocabulary(vocab, valid) or not valid():
        return False
    path = volume(_hk.ts(row["at"]))
    _private_folder(path.parent, create=True)
    with _hk.lock(path):
        if not valid():
            return False
        _check_path(path)
        old = _history.read_history_lines(path)
        encoded = json.dumps(row, ensure_ascii=False, separators=(",", ":"))
        if valid():
            _hk.write_sealed(path, old + encoded + "\n")
            return True
    return False


def _volumes():
    legacy = _koyori.DIR / FILENAME
    if legacy.exists() or legacy.is_symlink():
        yield legacy
    folder = _koyori.DIR / MONTHS
    if not folder.exists() and not folder.is_symlink():
        return
    _private_folder(folder)
    for p in sorted(folder.iterdir()):
        if re.fullmatch(r"komoku-v3-[0-9]{4}-(?:0[1-9]|1[0-2])\.jsonl\.b64", p.name):
            yield p


def _read(cat):
    ranges = guard.ranges_now()
    if not guard.unchanged(ranges):
        return []
    decoding = cat is None
    tables = {}
    if not decoding:
        token = catalog_id(cat)
        current = vocabulary(cat)
        expected = vocab_id(current)
    out = []
    for path in _volumes():
        _check_path(path)
        # Refuse malformed containers. Never rebuild a damaged history from an empty list.
        text = _history.read_history_lines(path)
        for line in text.splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            if not allowed(row, ranges):
                continue
            key = row.get("vocab")
            if not _id(key):
                continue
            if not decoding:
                if row.get("catalog") != token or key != expected:
                    continue
                tab = current
            else:
                if key not in tables:
                    try:
                        tables[key] = _read_table(key)
                    except (OSError, ValueError, TypeError, OverflowError, RecursionError):
                        tables[key] = None
                tab = tables[key]
            if tab is not None:
                checked = _checked(row, tab, decoding)
                if checked is not None:
                    out.append(checked)
    return out if guard.unchanged(ranges) else []


def visible_rows(cat):

    if not isinstance(cat, dict):
        raise ValueError("catalog required")
    return _read(cat)


def decoded_rows():

    return _read(None)

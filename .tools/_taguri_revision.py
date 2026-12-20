from collections import Counter
import re

import _misekechi as ms
import _taguri_guard as guard
import omoide

NOTE_LIMIT = 320  # Characters. A note is never cut into a partial assertion.


class Withhold(Exception):
    pass


def index(text):
    ix = ms.parse(text)
    if not ix["entries"]:
        raise Withhold("invalid_revision")
    # Validate links and mandatory fields with the same reader used by omoide.
    problems, _ = ms._check(ix)
    if any(p["stop"] for p in problems):
        raise Withhold("invalid_revision")
    ix["uncertain"] = {p["ent"]["no"] for p in ix["probs"]}
    # A later link can refine a prior, anchored correction without repeating its
    # source. Every independent chain affecting this item still needs an anchor.
    ix["unanchored"] = {
        r["ent"]["no"] for r in ix["revs"] if not r["prev"]
        and not any(t["name"].startswith("tm:") and ms.TRACE_NAME.fullmatch(t["name"])
                    and t["clue"] for part in ms.chain(ix, r) for t in part["traces"])
    }
    ix["branches"] = {key for key, n in Counter(r["prev"] for r in ix["revs"]
                                                 if r["prev"]).items() if n > 1}
    return ix


def source_of(candidate, cat):
    import _taguri
    rows = [e for e in cat["entries"] if e["kind"] == "utterance"
            and e["sha"] == candidate["sha"] and e["day"] == candidate["day"]
            and e["who"] == candidate["who"] and _taguri.where(e) == candidate["where"]]
    if len(rows) != 1:
        raise Withhold("ambiguous_source")
    return rows[0]


def correction(ix, entry, files, thing, ranges):

    rel, i = entry["file"], entry["i"]
    chunks = files[rel]
    if not chunks[i]:
        raise Withhold("ambiguous_source")
    name = omoide.name_of(rel)
    if not name or not name.startswith("tm:"):
        raise Withhold("unsupported_source")
    affected = {thing, *(entry.get("things") or [])}
    here = {e["no"] for e in ix["entries"] if e["name"] in affected}
    if here & ix["uncertain"]:
        raise Withhold("invalid_revision")
    if here & ix["unanchored"]:
        raise Withhold("unresolved_trace")
    pairs = [(r, t) for r in ix["revs"] for t in r["traces"] if ms.norm_name(t["name"]) == name]
    if not pairs:
        return "", ()
    # Full positions (speaker, heading, and original line) have to agree.
    # Empty placeholders retain file/chunk coordinates for excluded turns.
    frames = ms.walk(name, "\n\n".join(chunks))
    begin = sum(c.count("\n") + 2 for c in chunks[:i])
    end = begin + chunks[i].count("\n") + 1
    matched = {}
    for r, trace in pairs:
        hits, _ = ms._hits(trace, frames, name)
        local = any(begin <= pos < end for pos in hits)
        if not trace["clue"] or len(hits) != 1:
            if local or r["ent"]["no"] in here or ms.nfc(trace["clue"]) in ms.nfc(chunks[i]):
                raise Withhold("unresolved_trace")
            continue
        if not local:
            continue
        if r["ent"]["no"] in ix["uncertain"] or r["ent"]["no"] in ix["unanchored"]:
            raise Withhold("invalid_revision")
        tip = ms.tip(ix, r)
        for part in ms.chain(ix, tip):
            if part["id"] in ix["branches"]:
                raise Withhold("ambiguous_revision")
            dates = {part["id"][:10], *re.findall(r"\d{4}-\d{2}-\d{2}", part["f"]["よりどころ"])}
            if ranges and not all(guard.day_safe(day, ranges) for day in dates):
                raise Withhold("private_revision")
        matched[tip["id"]] = tip
    notes = ms.chunk_notes(ix, name, chunks).get(i, [])
    if bool(matched) != bool(notes):
        raise Withhold("unresolved_trace")
    if not notes:
        return "", ()
    for key, rev in matched.items():
        if not any(f"〔直 {key}〕" in n for n in notes):
            raise Withhold("unresolved_trace")
        scope = rev["f"].get("範囲")
        if scope:
            notes.append(f"〔直 {key}〕の範囲：{scope}")
        elif rev["kind"] == "読み違い":
            raise Withhold("unresolved_trace")
    note = "\n".join(notes)
    if len(note) > NOTE_LIMIT:
        raise Withhold("revision_too_long")
    return note, tuple(sorted(matched))

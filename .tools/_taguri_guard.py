from datetime import date, datetime, timedelta
from pathlib import Path

import _hk
import _tomonari_koe as voice

SECOND = timedelta(seconds=1)


def ranges_now():

    return _hk.read_exclude(_hk.TM / ".exclude")


def current(transcript, prompt, now=None, *, with_source=False, session=None, observations=None, prompt_id=None):

    now = now or datetime.now(_hk.JST)
    try:
        ranges = ranges_now()
        private, msgs, _ = voice.live_messages(transcript, prompt, now, ranges)
        if private or not any(m["role"] == "ふ" for m in msgs):
            return None
        # A hidden duplicate must never re-enter the recent window. live_messages
        # merges UUIDs with hidden-OR, including copies from forked conversations.
        at = None
        if prompt.strip():
            def echo(m):
                text = m["text"].strip()
                return m["role"] == "ふ" and (text == prompt.strip() or
                                            text.startswith(prompt.strip() + "\n\n【画像"))
            # A rewound session can replay an older hidden UUID after a newer
            # public turn. The merged copy is sorted by its original time.
            if any(m["hidden"] and echo(m) for m in msgs):
                return None
            tail = msgs[-1]
            if tail["role"] != "ふ":
                reason = "other_role"
            elif not tail.get("typed"):
                reason = "not_typed"
            elif not (isinstance(session, str) and session.strip() and tail.get("sid") == session):
                reason = "other_session"
            elif not echo(tail):
                reason = "different_text"
            elif not (isinstance(prompt_id, str) and prompt_id.strip()):
                reason = "no_prompt_id"
            elif tail.get("pid") != prompt_id:
                reason = "other_prompt"
            else:
                reason = "matched" if tail["text"].strip() == prompt.strip() else "image"
                at = tail["t"]
                msgs = msgs[:-1]
            if observations is not None:
                observations.append(("source", reason))
        public = [m for m in msgs if not m["hidden"]]
        return (ranges, public, at) if with_source else (ranges, public)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return None


def unchanged(ranges):
    try:
        return ranges_now() == ranges and not voice.excluded(datetime.now(_hk.JST), ranges)
    except (OSError, ValueError, OverflowError):
        return False


def day_safe(day, ranges):

    return not voice.day_excluded(date.fromisoformat(day), ranges)


def eligible(e, ranges):

    if not ranges:
        return True
    try:
        if not e.get("at") or e["kind"] in ("footprint", "strobe"):
            return day_safe(e["day"], ranges)
        at = _hk.ts(e["at"])
        until = _hk.ts(e["at_end"]) if e.get("at_end") else at
        if at.tzinfo is None or until.tzinfo is None or until < at:
            return False
        # The catalog maps both HH:MM and HH:MM:00 to second 00.
        width = timedelta(minutes=1) if e["kind"] == "utterance" and at.second == 0 else SECOND
        return not voice.excluded(at, ranges, until - at + width)
    except (KeyError, ValueError, TypeError, AttributeError, OverflowError):
        return False


class SourceChanged(ValueError):
    pass


def catalog_view(cat, ranges):
    seen = [e for e in cat["entries"] if eligible(e, ranges)]
    extra = {}
    if ranges and any(e["kind"] == "strobe" for e in seen):
        judged, hidden = hidden_strobe(ranges)
        seen = [e for e in seen if e["kind"] != "strobe" or e["sha"] not in hidden]
        extra["strobe_judged"] = judged
    return {**cat, "entries": seen, **extra}


def hidden_strobe(ranges):


    import _embed
    import _koyori
    import omoide
    rel = _koyori.STROBE.name
    text = omoide.load(_koyori.STROBE)
    cs = omoide.chunks(text)
    return _embed.sha(text), {_embed.sha(cs[i]) for i in omoide.hidden_chunks([(rel, 0, cs)], ranges).get(rel, ())}


def documents(cat):



    import _embed
    import _koyori
    import omoide
    by_file = {}
    for e in cat["entries"]:
        if e["kind"] in ("utterance", "strobe"):
            by_file.setdefault(e["file"], []).append(e)
    texts, files = {}, {}
    for rel, entries in by_file.items():
        path = _hk.ROOT / rel
        if ((not rel.startswith(omoide.DEFAULT_DIRS) and path != _koyori.STROBE)
                or path.resolve() != path or not path.is_relative_to(_hk.ROOT)
                or ".." in Path(rel).parts or not rel.endswith(".b64")):
            raise ValueError("unrecognized source")
        raw = omoide.load(path)
        if path == _koyori.STROBE and "strobe_judged" in cat and _embed.sha(raw) != cat["strobe_judged"]:
            raise SourceChanged("ストロボが、外すかどうかを決めてから読むまでのあいだに変わった。もう一度")
        chunks = omoide.chunks(raw)
        visible = [""] * len(chunks)
        for e in entries:
            i = e["i"]
            if type(i) is not int or not 0 <= i < len(chunks) or _embed.sha(chunks[i]) != e["sha"]:
                raise ValueError("catalog location changed")
            if rel.startswith(_hk.TM.name + "/") and e.get("scene") == "with_user":
                head = _koyori.HEAD.match(chunks[i])
                if not head or head[1] != e["who"] or head[5] != e.get("sid"):
                    raise ValueError("unknown speaker")
                day = _koyori.day_of(rel)
                at = _hk.entry_datetime(day, int(head[2]), int(head[3]), int(head[4] or 0))
                if day.isoformat() != e["day"] or at != _hk.ts(e["at"]):
                    raise ValueError("catalog time mismatch")
            texts[e["sha"]] = visible[i] = chunks[i]
        files[rel] = visible
    feet = {e["sha"] for e in cat["entries"] if e["kind"] == "footprint"}
    if feet:
        for *_, text in _koyori.load_footprints():
            key = _embed.sha(text)
            if key in feet:
                texts[key] = text
    return texts, files

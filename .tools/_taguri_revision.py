"""Anchor corrections in the complete eligible source, independent of clipping.

How a correction is read, chained, located and worded lives in the Haskell core
(Hikaru.Memory.Correction.Delivery, through _misekechi). This module keeps what
belongs to the caller: which catalogue row is meant, which kind of source
this path delivers from, which excerpt is visible, and whether a date falls
inside an excluded range. A date that cannot be read as a date is never
taken to lie outside one: the excerpt is withheld (invalid_revision)."""
import _misekechi as ms
import _taguri_guard as guard
import omoide


class Withhold(Exception):
    """Only fixed reason codes cross the hook boundary."""


def outside(day, ranges):
    """Whether the day lies outside every excluded range, or None when that
    cannot be told: the text is not a civil date (wide digits, a day the
    calendar does not have), or it is the calendar's last day, whose tail
    into the next morning cannot be counted. A day that cannot be told to be
    outside is never treated as outside."""
    try:
        return guard.day_safe(day, ranges)
    except (ValueError, OverflowError):
        return None


def index(text):
    ix = ms.parse(text, screen=True)
    # Links, mandatory fields and the per-item flags come from the same
    # reader that omoide and the opening display use.
    try:
        reason, ix["uncertain"], ix["unanchored"], ix["branches"] = ms.screen(ix)
    except (ValueError, OverflowError):
        # A correction names a month the calendar cannot hold (いつから: 9999-12).
        raise Withhold("invalid_revision") from None
    if reason:
        raise Withhold(reason)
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
    """Return the manual-search note plus its scope, or withhold an unsafe excerpt."""
    rel, i = entry["file"], entry["i"]
    chunks = files[rel]
    if not chunks[i]:
        raise Withhold("ambiguous_source")
    name = omoide.name_of(rel)
    if not name or not name.startswith("tm:"):
        raise Withhold("unsupported_source")
    # A damaged catalogue row (unhashable members) stops here, as it always did.
    affected = {thing, *(entry.get("things") or [])}
    # Empty placeholders retain file/chunk coordinates for excluded turns.
    groups, settle = ms.verdict(ix, name, chunks, i, sorted(t for t in affected if isinstance(t, str)))
    # The core names every date a matched chain rests on, in the order they
    # must hold. The note is not taken until all of them are outside .exclude.
    for days in groups:
        for day in days if ranges else ():
            safe = outside(day, ranges)
            if safe is None:
                raise Withhold("invalid_revision")
            if not safe:
                raise Withhold("private_revision")
    try:
        return settle()
    except ms.Refused as stop:
        raise Withhold(stop.args[0]) from None
    except (ValueError, OverflowError):
        # The note itself needs a date outside the calendar.
        raise Withhold("invalid_revision") from None

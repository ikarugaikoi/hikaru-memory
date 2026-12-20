from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
import re
import unicodedata

import _hk
from _taguri_guard import day_safe

MIN_LITERAL = 8
MAX_QUOTE = 120
STANDING = "（とこは）"
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
FIELD = re.compile(r"^- (説明|ユーザーの言葉)[:：]\s*(.*)$")
QUOTED = re.compile(r"「([^「」]+)」")
BY_USER = re.compile(r"ユーザー(?:が|は|の言葉[は：:]?)\s*「([^「」]+)」")


def norm(text):
    return "".join(unicodedata.normalize("NFKC", text).casefold().split())


def clauses(text):

    quotes = parens = start = 0
    for i, c in enumerate(text):
        if c in "「『":
            quotes += 1
        elif c in "」』":
            quotes = max(0, quotes - 1)
        elif not quotes and c in "（(":
            parens += 1
        elif not quotes and c in "）)":
            parens = max(0, parens - 1)
        elif not quotes and not parens and c == "。":
            yield text[start:i].strip()
            start = i + 1
    if text[start:].strip():
        yield text[start:].strip()


def fields(ix, entry):
    key, parts = None, []
    for line in ix["lines"][entry["start"]+1:entry["end"]]:
        if not line.strip():
            continue
        if line[:1].isspace():
            if key:
                parts.append(line.strip())
            continue
        if key:
            yield key, "".join(parts)
        m = FIELD.match(line)
        key, parts = (m[1], [m[2]]) if m else (None, [])
    if key:
        yield key, "".join(parts)


def grams(text):
    for i in range(len(text) - MIN_LITERAL + 1):
        gram = text[i:i + MIN_LITERAL]
        if sum(c.isalnum() for c in gram) >= 6:
            yield gram


@dataclass(frozen=True)
class Quote:
    name: str
    text: str
    coordinate: tuple
    blocked: str | None


class Index:
    def __init__(self, ix, ranges, cutoff):
        self.by_name = defaultdict(list)
        self.by_literal = defaultdict(set)
        self.visible = []
        self.ambiguous = {k for k, n in Counter(e["name"].casefold() for e in ix["entries"]).items() if n > 1}
        revised = {norm(t["clue"]) for r in ix["revs"] for t in r["traces"] if t["clue"]}
        for e in ix["entries"]:
            name = e["name"]
            self.visible.append(norm(name))
            for f, (key, value) in enumerate(fields(ix, e)):
                desc = key == "説明"
                if desc:
                    self.visible.append(norm(value))
                for j, part in enumerate(clauses(value)):
                    if not desc and part.endswith(STANDING):
                        self.visible.append(norm(part[:-len(STANDING)]))
                    if part.count("「") != 1 or part.count("」") != 1:
                        continue
                    match = BY_USER.search(part) if desc else QUOTED.match(part)
                    if not match:
                        continue
                    # Only dates outside the quote can be evidence for its origin.
                    outside = part[match.end():]
                    dates = DATE.findall(outside)
                    try:
                        if len(dates) != 1 or date.fromisoformat(dates[0]) >= _hk.hikaru_day(cutoff):
                            raise ValueError
                        if ranges and not day_safe(dates[0], ranges):
                            raise ValueError
                    except (ValueError, OverflowError):
                        continue
                    value_norm = norm(match[1])
                    if not value_norm:
                        continue
                    block = None
                    if e["revs"] or any(s in value_norm or value_norm in s for s in revised):
                        block = "corrected"
                    elif len(match[1]) > MAX_QUOTE:
                        block = "too_long"
                    elif desc or part.endswith(STANDING):
                        block = "visible"
                    q = Quote(name, value_norm, ("words", dates[0], e["no"], f, j), block)
                    self.by_name[name].append(q)
                    for gram in grams(value_norm):
                        self.by_literal[gram].add(q)

    def consider(self, prompt, recent, km, timeline=""):

        groups = km.get("groups", ())
        if any(g["kind"] == "choose" for g in groups):
            return "ambiguous", None
        names = {c["thing"] for g in groups for c in g["candidates"]
                 if c["deliver"] and any(not match["dropped"] for match in c["by"])}
        if len(names) > 1:
            return "ambiguous", None
        if groups and not names:
            return "blocked", None
        query = norm(prompt)
        # A single discriminating substring must have exactly one owner.
        hits = set()
        for gram in grams(query):
            bucket = self.by_literal.get(gram, ())
            if len(bucket) == 1:
                hits.update(bucket)
        if len(hits) > 1 or (hits and names and any(q.name not in names for q in hits)):
            return "ambiguous", None
        literal = bool(hits)
        choices = hits or (self.by_name.get(next(iter(names)), ()) if names else ())
        if not choices:
            return "no_match", None
        context = [query, *(norm(t) for t in recent)]
        prior = norm(timeline)
        keep, reasons = [], set()
        for q in choices:
            if q.name.casefold() in self.ambiguous:
                return "ambiguous", None
            if q.blocked:
                reasons.add(q.blocked)
            elif any(q.text in part for part in self.visible):
                reasons.add("visible")
            elif any(q.text in s for s in context):
                reasons.add("recent")
            elif prior and (q.text in prior or set(grams(q.text)).intersection(grams(prior))):
                reasons.add("timeline_overlap")
            else:
                keep.append(q)
        if len(keep) > 1:
            return "ambiguous", None
        if not keep:
            return (next(iter(reasons)) if len(reasons) == 1 else "blocked"), None
        return ("candidate_literal" if literal else "candidate_name"), keep[0].coordinate

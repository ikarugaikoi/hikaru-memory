#!/usr/bin/env python3


import argparse
import functools
import json
import math
import os
import random
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from collections.abc import Iterator
from datetime import date, datetime
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hk  # noqa: E402
import _embed  # noqa: E402
import omoide  # noqa: E402
from _koyori_types import BASE_IMPORTANCE, BuildResult, Chunk, Entry, Footprint, Judgment, JudgmentInput, KeepReport
from _koyori_types import MemoryPaths
from _tool_data import (index_dir, now_jst, read_frequency_cache as _read_frequency_cache, read_protected_json,
                        read_protected_text, read_rebuildable_json, run_cli, write_json)

ROOT = _hk.ROOT
DIR = index_dir(ROOT)
CATALOG = DIR / "catalog.json.b64"
READS = DIR / "reads.json.b64"
LINKS = DIR / "links.json.b64"
STROBE = ROOT / ".ストロボメモリー.md.b64"
YUUGAO = ROOT / ".夕顔.md.b64"
YONOTSUNE = DIR / "yonotsune.json.b64"
MICHIKUSA = ROOT / ".みちくさ"
FUUTOU = Path(__file__).resolve().parent / "bin" / "fuutou"

VERSION = 4
CODE_STAMP = _embed.hashlib.sha1(Path(__file__).read_bytes()).hexdigest()[:12]
IMPORTANCE_SCALE = "imp-v2"
IMPORTANCE = {"ねゆき": 1.0, "いけび": 1.0, "訂正候補": 0.8, "言い淀み候補": 0.7, "うれしい候補": 0.7}
HUMAN_MARKS = ("訂正候補", "言い淀み候補", "うれしい候補")
READS_KEEP = 20
QUOTE_MIN = 8
SPREAD_MAX = 0.35
RARE_MAX = 6
COMMON_MIN = 4.0
CLUMP_MIN = 0.25
CLUMP_SAMPLE = 3000
OWN_INDEX_KINDS = ("judgment", "footprint", "strobe")

RDY_DAY = date.fromisoformat(os.environ["HIKARU_IMPORT_DAY"]) if os.environ.get("HIKARU_IMPORT_DAY") else None

SID = r"[0-9a-f]{3,}(?:-[0-9a-f]+)*-?"  # Prefixes may extend past a UUID's first hyphen.
HEAD = re.compile(r"^\*\*(ふ|Claude)：\*\*\s*（(\d{1,2}):(\d{2})(?::(\d{2}))?(?:・(" + SID + r"))?）")
KEEP = re.compile(r"[（(](ねゆき|いけび)[）)]\s*$")
QUOTE = re.compile(r"「([^「」]{2,})」")
HITOTOKI_TAG = re.compile(r"〔(" + SID + r") (\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})〕")
SECTION_TIME = re.compile(r"^(\d{1,2}):(\d{2}):(\d{2})(?:〜(\d{1,2}):(\d{2}):(\d{2}))?")
KOMA = re.compile(r"^## (\d{1,2}):(\d{2})（第 (\d+) コマ）")


def sources():

    out = [p for d in (_hk.TM, omoide.RDY) for p in d.rglob("*.b64") if not p.name.endswith(".mark.json.b64")]
    out += list(_hk.AN.glob("*.mark.json.b64")) + list(_hk.AN.glob("*.read.md.b64"))
    out += list(MICHIKUSA.glob("*.md.b64"))
    out += [p for p in (STROBE, LINKS, YUUGAO, YONOTSUNE) if p.exists()]
    return sorted(out)


def signature():

    sig = []
    for p in sources():
        st = p.stat()
        sig.append([str(p.relative_to(ROOT)), st.st_size, st.st_mtime_ns])
    return sig


def read_mark_inputs(folder):

    marks, spans = {}, {}
    for p in sorted(folder.glob("*.mark.json.b64")):
        data = read_protected_json(p)
        for index, h in enumerate(data):
            try:
                sid = h.get("sid")
                start, end = datetime.fromisoformat(h["start"]), datetime.fromisoformat(h["end"])
                spans.setdefault(sid, []).append((start, end, h.get("id"), h.get("n_f", 0)))
                for m in h.get("marks", []):
                    if m.get("who") == "ふ" and m.get("kind") in HUMAN_MARKS:
                        marks.setdefault((sid, m.get("t")), set()).add(m["kind"])
            except (ValueError, KeyError, TypeError, AttributeError) as error:
                error.add_note(f"{p}: rows[{index}].start/end/marks")
                raise
    for v in spans.values():
        v.sort()
    return marks, spans


def read_keep_inputs(path):
    """Collect marked quotes only under readable day headings."""
    try:
        text = read_protected_text(path)
    except FileNotFoundError:
        return []
    out, day = [], None
    for n, line in enumerate(text.splitlines(), 1):
        d = _hk.strobe_day(line)
        if d is not None:
            day = None if d == _hk.UNREADABLE else d
            continue
        k = KEEP.search(line)
        if k and day and line.lstrip().startswith("- "):
            out.append((day, k[1], QUOTE.findall(line), n))
    return out


def day_of(rel):
    m = omoide.DATE_IN_NAME.search(rel)
    if m:
        return date.fromisoformat(m[1])
    if rel.startswith(omoide.RDY.name + "/"):
        return RDY_DAY
    return None


class JudgmentsUnavailable(RuntimeError):
    pass


def load_judgments():

    days = sorted(m[1] for p in _hk.AN.glob("*.read.md.b64") if (m := omoide.DATE_IN_NAME.search(p.name)))

    def one(day):
        try:
            r = subprocess.run([str(FUUTOU), "judgments", "ariake:" + day],
                               capture_output=True, text=True, timeout=20, env={**os.environ, "HIKARU_ROOT": str(ROOT)})
        except (OSError, subprocess.TimeoutExpired) as e:
            raise JudgmentsUnavailable(f"judgments {day}: {type(e).__name__}") from None
        if r.returncode:
            raise JudgmentsUnavailable(f"judgments {day}: exit {r.returncode}")
        try:
            rows = json.loads(r.stdout)
        except ValueError:
            raise JudgmentsUnavailable(f"judgments {day}: invalid JSON") from None
        if not isinstance(rows, list) or any(
                not isinstance(j, dict) or not isinstance(j.get("judgment"), str)
                or any(j.get(k) is not None and not isinstance(j[k], str) for k in ("section", "hitotoki", "shirushi"))
                for j in rows):
            raise JudgmentsUnavailable(f"judgments {day}: invalid rows")
        return date.fromisoformat(day), rows
    with ThreadPoolExecutor(max_workers=8) as ex:
        return list(ex.map(one, days))


CA_UTT = re.compile(r"(\d{1,2}):(\d{2})(?::(\d{2}))?(?:〜\d{1,2}:\d{2}(?::\d{2})?)?\s*(ふ|Claude)((?:「[^」]*」)*)［([^］]*)］")
CA_ITEM = re.compile(r"([^〈・／|\s]+?)((?:〈[^〉]*〉)+)")
CA_WORD = {"合っていた": "confirmed", "違った": "denied", "分からない": "unsure"}
CA_PART = re.compile(r"\s*(〈[^〉]*〉|[^〈は。]+?)は(合っていた|違った|分からない)(?:（[^）]*）)?\s*")


def ca_section(section):

    out = []
    for m in CA_UTT.finditer(section or ""):
        items = [(k.strip(), re.findall(r"〈([^〉]*)〉", t)) for k, t in CA_ITEM.findall(m[6])]
        out.append((int(m[1]), int(m[2]), int(m[3]) if m[3] else None, m[4], items))
    return out


def ca_targets(section, shirushi):



    utts = ca_section(section)
    marks = [(n, kind, trig) for n, (*_, items) in enumerate(utts) for kind, trig in items]
    s = (shirushi or "").strip()
    if not s or not marks:
        return [], None
    if len(re.findall(r"［[^］]*］", section or "")) != len(utts):
        return [], "header_incomplete"
    for m in CA_UTT.finditer(section or ""):
        if "候補" in CA_ITEM.sub("", m[6]):
            return [], "header_incomplete"
    head = re.fullmatch(r"(合っていた|違った|分からない)(?:（[^）]*）)?", s)
    if head:
        if len(marks) == 1:
            n, kind, _ = marks[0]
            return [(n, kind, CA_WORD[head[1]])], None
        return [], "plain_verdict_many_marks"
    out, depth, cur, parts = [], 0, "", []
    for ch in s:
        depth += (ch == "（") - (ch == "）")
        if ch == "。" and depth <= 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    for part in parts:
        if not part.strip():
            continue
        p = CA_PART.fullmatch(part)
        if not p:
            return [], "unparsed"
        subj, verdict = p[1].strip(), CA_WORD[p[2]]
        if subj.startswith("〈"):
            hit = [(n, kind) for n, kind, trig in marks if subj[1:-1] in trig]
        else:
            hit = [(n, kind) for n, kind, _ in marks if kind == subj]
        if len(hit) == 1:
            out.append((*hit[0], verdict))
        else:
            return [], "part_not_unique"
    return (out, None) if out else ([], "unparsed")


def ca_verdicts(judgments, marks):



    by_minute = {}
    for (sid, t), kinds in marks.items():
        dt = datetime.fromisoformat(t)
        by_minute.setdefault((sid, dt.replace(second=0)), []).append(t)
    seen, report = {}, {"plain_verdict_many_marks": 0, "part_not_unique": 0, "unparsed": 0, "header_incomplete": 0, "no_utterance": 0, "not_human_mark": 0}
    for day, js in judgments:
        for j in js:
            tag = HITOTOKI_TAG.search(j.hitotoki or "")
            if not tag:
                continue
            sid = tag[1]
            targets, why = ca_targets(j.section, j.shirushi)
            if why:
                report[why] += 1
            utts = ca_section(j.section)
            for n, kind, verdict in targets:
                hh, mm, ss, who, _ = utts[n]
                if who != "ふ" or kind not in HUMAN_MARKS:
                    report["not_human_mark"] += 1
                    continue
                at = _hk.entry_datetime(day, hh, mm, ss or 0)
                if ss is not None:
                    keys = [at.isoformat()] if (sid, at.isoformat()) in marks else []
                else:
                    keys = by_minute.get((sid, at.replace(second=0)), [])
                keys = [t for t in keys if kind in marks.get((sid, t), ())]
                if len(keys) != 1:
                    report["no_utterance"] += 1
                    continue
                seen.setdefault((sid, keys[0], kind), []).append(verdict)
    out = {}
    for key, vs in seen.items():
        decided = {v for v in vs if v != "unsure"}
        if len(decided) == 1:
            out[key] = decided.pop()
        elif decided:
            out[key] = "pending"
    report.update({k: sum(v == k for v in out.values()) for k in ("confirmed", "denied", "pending")})
    return out, report


TEGAKARI = "手がかりだけ"


def load_things():


    try:
        text = read_protected_text(YUUGAO)
    except FileNotFoundError:
        return {}
    out, sec, cur = {}, None, None
    for line in text.splitlines():
        if line.startswith("## "):
            sec, cur = line[3:].strip(), None
        elif line.startswith("### "):
            cur = line[4:].strip()
            out[cur] = {"section": sec, "aliases": [], "since": None, "tegakari": []}
        elif cur and line.startswith("- 別名:"):
            raw = [(x, re.sub(r"（.*?）", "", x).strip()) for x in line.split(":", 1)[1].split(",")]
            out[cur]["aliases"] = [a for _, a in raw if a]
            out[cur]["tegakari"] = [a for x, a in raw if a and f"（{TEGAKARI}）" in x]
        elif cur and line.startswith("- 日付:"):
            ds = re.findall(r"\d{4}-\d{2}-\d{2}", line)
            out[cur]["since"] = min(ds) if ds else None
    return out


SPEAKER_HEAD = re.compile(r"^\*\*(?:ふ|Claude)：\*\*[ \t]*(?:（\d{1,2}:\d{2}(?::\d{2})?(?:・" + SID + r")?）)?[ \t]*\n?")


def body_of(text):

    return SPEAKER_HEAD.sub("", text or "", count=1)


@functools.lru_cache(maxsize=None)
def alias_pattern(a):

    if re.fullmatch(r"[A-Za-z0-9 .\-]+", a):
        return re.compile(r"(?<![A-Za-z0-9])" + re.escape(a) + r"(?![A-Za-z0-9])", re.I)
    return re.compile(re.escape(a), re.I)


def outermost(spans):



    return [x for x in spans
            if not any(y[0] <= x[0] and x[1] <= y[1] and y[1] - y[0] > x[1] - x[0] for y in spans)]


def clumping(talk, body, counts):



    days = sorted({e.day for _, e in talk})
    di = {d: i for i, d in enumerate(days)}
    n_days = len(days)
    if not n_days:
        return {}
    expect = lambda cf: n_days * (1 - math.exp(-cf / n_days))
    text = "\n".join(body[k].lower() for k, _ in talk)
    day_at = []
    for k, e in talk:
        day_at.extend([di[e.day]] * (len(body[k].lower()) + 1))
    rng = random.Random(1)
    sample = set()
    for _ in range(CLUMP_SAMPLE * 4):
        if len(sample) >= CLUMP_SAMPLE or len(text) < 5:
            break
        i = rng.randrange(len(text) - 4)
        s = text[i:i + rng.randint(2, 4)]
        if "\n" not in s and s.strip() == s:
            sample.add(s)
    where = {s: [] for s in sample}
    for i in range(len(text)):
        for n in (2, 3, 4):
            s = text[i:i + n]
            if i + n <= len(text) and s in where:
                where[s].append(day_at[i])
    ratios = {}
    for s, ds in sorted(where.items()):
        if len(ds) >= 3:
            ratios.setdefault(int(math.log2(len(ds))), []).append(len(set(ds)) / expect(len(ds)))
    usual = {b: sorted(v)[len(v) // 2] for b, v in ratios.items() if len(v) >= 5}
    if not usual:
        return {}
    out = {}
    for a, (cf, ds) in counts.items():
        if cf > RARE_MAX and ds:
            b = min(usual, key=lambda x: (abs(x - int(math.log2(cf))), x))
            out[a] = math.log(expect(cf) * usual[b] / len(ds))
    return out


def annotate_things(entries, texts, things, general):



    pats = {a: alias_pattern(a) for v in things.values() for a in v["aliases"]
            if len(a) >= 2 and not re.fullmatch(r"[\u3040-\u309f]{1,2}", a)}
    talk = [(k, e) for k, e in enumerate(entries) if e.kind == "utterance" and e.scene == "with_user" and e.day]
    days = {e.day for _, e in talk} or {None}
    body = {k: body_of(texts[k]) for k, _ in talk}
    counts = {a: [0, set()] for a in pats}
    hits = {}
    for k, e in talk:
        spans = []
        for a, p in pats.items():
            ms = [(m.start(), m.end(), a) for m in p.finditer(body[k])]
            if ms:
                counts[a][0] += len(ms)
                counts[a][1].add(e.day)
                spans.extend(ms)
        if spans:
            hits[k] = {a for _, _, a in outermost(spans)}
    owner = {}
    for name, v in things.items():
        for a in v["aliases"]:
            owner.setdefault(a.lower(), set()).add(name)
    clump = clumping(talk, body, counts)
    why = {}
    for a in pats:
        if len(counts[a][1]) / len(days) > SPREAD_MAX:
            why.setdefault(a, []).append("daily")
        g = general.get(a)
        if counts[a][0] > RARE_MAX and g is not None and g >= COMMON_MIN and a in clump and clump[a] < CLUMP_MIN:
            why.setdefault(a, []).append("common_and_spread")
        if len(owner.get(a.lower(), ())) > 1:
            why.setdefault(a, []).append("shared")
        if any(a.lower() != b and b.endswith(a.lower()) and ns - owner.get(a.lower(), set()) for b, ns in owner.items()):
            why.setdefault(a, []).append("tail_of_other")
    for v in things.values():
        for a in v.get("tegakari", ()):
            if a in pats and "tegakari" not in why.get(a, ()):
                why.setdefault(a, []).append("tegakari")
    drop = set(why)
    for k, als in hits.items():
        names = sorted({n for a in als - drop for n in owner.get(a.lower(), ())})
        if names:
            entries[k].things = names
    table = {name: {"section": v["section"], "since": v["since"],
                    "aliases": [a for a in v["aliases"] if a in pats and a not in drop],
                    "dropped": [a for a in v["aliases"] if a in drop]}
             for name, v in things.items()}
    scores = {a: {"n": counts[a][0], "days": len(counts[a][1]), "clump": round(clump[a], 3) if a in clump else None,
                  "general": general.get(a)} for a in pats if counts[a][0] > RARE_MAX}
    return table, {"items": len(things), "aliases": len(pats), "dropped": sorted(drop), "why": why,
                   "tagged": sum(1 for e in entries if e.things), "scores": scores,
                   "general_known": sum(1 for a in pats if general.get(a) is not None)}


def read_frequency_cache(path):

    return _read_frequency_cache(path)


def load_footprints():

    out = []
    for p in sorted(MICHIKUSA.glob("*.md.b64")):
        m = omoide.DATE_IN_NAME.search(p.name)
        text = read_protected_text(p)
        cur = None
        for line in text.splitlines():
            k = KOMA.match(line)
            if k:
                if cur:
                    out.append(cur)
                cur = (date.fromisoformat(m[1]), int(k[3]), int(k[1]), int(k[2]), [line])
            elif cur and line.startswith("## "):
                out.append(cur)
                cur = None
            elif cur:
                cur[4].append(line)
        if cur:
            out.append(cur)
    return [(d, n, hh, mm, "\n".join(lines).strip()) for d, n, hh, mm, lines in out]


def judgment_text(j):

    return f"### {j.get('section') or ''}\n判：{j['judgment']}"


def texts_for(entries):

    kinds = {e["kind"] for e in entries}
    out = {}
    if "judgment" in kinds:
        out.update((_embed.sha(judgment_text(j)), judgment_text(j)) for _, js in load_judgments() for j in js)
    if "footprint" in kinds:
        out.update((_embed.sha(t), t) for *_, t in load_footprints())
    if "strobe" in kinds:
        out.update((_embed.sha(c), c) for c in omoide.chunks(_hk.read_sealed(STROBE)))
    return {e["sha"]: out[e["sha"]] for e in entries if e["sha"] in out}


def hitotoki_of(spans, sid, at):
    for start, end, hid, n_f in spans.get(sid, ()):
        if start <= at <= end:
            return hid, ("with_user" if n_f else "alone")
    return None, None


def utterance_entries(docs, marks, spans) -> tuple[list[Entry], list[str]]:
    entries, texts = [], []
    for rel, i, cs in docs:
        text = cs[i]
        first = text.split("\n", 1)[0]
        sp = omoide.SPEAKER.match(first)
        day = day_of(rel)
        e = Entry(Chunk(rel, i), _embed.sha(text), "utterance", "verbatim",
                  who=sp[1] if sp else None, day=day.isoformat() if day else None)
        h = HEAD.match(first)
        if h and day and rel.startswith(_hk.TM.name + "/"):
            at = _hk.entry_datetime(day, int(h[2]), int(h[3]), int(h[4] or 0))
            e.at, e.sid = at.isoformat(), h[5]
            e.hitotoki, e.scene = hitotoki_of(spans, h[5], at)
            why = marks.get((h[5], e.at), set()) if e.who == "ふ" else set()
            e.imp_why = sorted(why)
        elif rel.startswith(omoide.RDY.name + "/"):
            e.scene = "with_user"
        if not sp and first.startswith("# "):
            e.kind = "heading"
        entries.append(e)
        texts.append(text)

    return entries, texts


def manual_links(links):
    hand = {}
    try:
        for link in links["links"]:
            hand.setdefault((link.get("day"), link.get("mark"), link.get("quote_sha")), []).append(link.get("sha"))
    except (KeyError, TypeError, AttributeError) as error:
        error.add_note(f"{LINKS}: links")
        raise
    return hand


def link_keeps(entries: list[Entry], texts, hand, keeps) -> Iterator[KeepReport]:

    by_day, by_sha = {}, {}
    for k, e in enumerate(entries):
        by_day.setdefault(e.day, []).append(k)
        by_sha.setdefault(e.sha, []).append(k)
    for day, mark, quotes, line_no in keeps:
        linked = {"hand": 0, "exact": 0}
        for q in quotes:
            qn = q.strip()
            ks = [k for s in hand.get((day.isoformat(), mark, _embed.sha(qn)), ()) for k in by_sha.get(s, ())]
            by = "hand"
            if not ks and len(qn) >= QUOTE_MIN:
                by = "exact"
                for dd in (0, -1, 1):
                    d = date.fromordinal(day.toordinal() + dd).isoformat()
                    ks = [k for k in by_day.get(d, ()) if qn in texts[k]]
                    if ks:
                        break
            for k in ks:
                if mark not in entries[k].imp_why:
                    entries[k].imp_why.append(mark)
            linked[by] += bool(ks)
        yield KeepReport(day.isoformat(), mark, line_no, len(quotes), linked["hand"], linked["exact"])


def add_strobe(entries: list[Entry], rep: KeepReport, parts, name: str) -> None:
    strobe_chunks, owner, withheld = parts
    # 原文に場面がない。ストロボメモリーの項目そのものを入れる
    ci = owner[rep.line - 1]      # その行が入っている断片。同じ文がほかの見出しの下にもあるので、文では探さない
    if ci is not None and ci not in withheld:     # 同じ断片に、日の読めない見出しの下の行も入っていれば、断片ごと入れない
        entries.append(Entry(Chunk(name, ci), _embed.sha(strobe_chunks[ci]), "strobe",
                             "verbatim" if rep.mark == "ねゆき" else "transcribed", day=rep.day, imp_why=[rep.mark]))
        rep.as_strobe = True


def apply_verdicts(entries: list[Entry], judgments, marks) -> dict[str, int]:

    verdicts, ca_report = ca_verdicts(judgments, marks)
    for e in entries:
        if e.kind == "utterance" and e.sid and e.at:
            ca = {k: verdicts[(e.sid, e.at, k)] for k in e.imp_why if (e.sid, e.at, k) in verdicts}
            if ca:
                e.ca = ca
                e.imp_why = [w for w in e.imp_why if ca.get(w) != "denied"]
        e.importance = max([BASE_IMPORTANCE] + [IMPORTANCE[w] for w in e.imp_why])

    return ca_report


def add_judgments(entries, judgments, spans, annotations_name):

    by_sid = {}
    for e in entries:
        if e.kind == "utterance" and e.sid and e.at:
            by_sid.setdefault(e.sid, []).append((datetime.fromisoformat(e.at), e))
    for day, js in judgments:
        rel = f"{annotations_name}/{day:%Y-%m-%d}.read.md.b64"
        for j in js:
            text, sid, hid, scene, at, at_end = j.text(), None, None, None, None, None
            tag = HITOTOKI_TAG.search(j.hitotoki or "")
            if tag:
                sid = tag[1]
                hid, scene = next(((h_id, "with_user" if n_f else "alone") for start, _, h_id, n_f in spans.get(sid, ())
                                   if start.isoformat()[:19] == tag[2]), (None, None))
            st = SECTION_TIME.match(j.section or "")
            if st:
                at = _hk.entry_datetime(day, int(st[1]), int(st[2]), int(st[3]))
                at_end = _hk.entry_datetime(day, int(st[4]), int(st[5]), int(st[6])) if st[4] else at
            within = [u for t, u in by_sid.get(sid, ()) if at and at <= t <= at_end]
            certainty = ("unsure" if j.judgment.startswith("まだ分からない")
                         else "reread" if j.reread else "asserted")
            source = Judgment(rel, j.line, at_end.isoformat() if at_end else None, j.shirushi)
            entries.append(Entry(source, _embed.sha(text), "judgment", certainty, day=day.isoformat(),
                                 at=at.isoformat() if at else None, sid=sid, hitotoki=hid, scene=scene,
                                 importance=max([BASE_IMPORTANCE] + [u.importance for u in within]),
                                 imp_why=sorted({w for u in within for w in u.imp_why})))


def add_footprints(entries, footprints, folder_name):

    for day, koma, hh, mm, text in footprints:
        source = Footprint(f"{folder_name}/{day:%Y-%m-%d}.md.b64", koma)
        entries.append(Entry(source, _embed.sha(text), "footprint", "self_report", day=day.isoformat(),
                             at=_hk.entry_datetime(day, hh, mm).isoformat()))


def build(sig=None):

    t0 = time.perf_counter()
    paths = MemoryPaths(ROOT, DIR, _hk.AN)
    strobe = paths.root / STROBE.name
    docs = omoide.collect_from(paths.root)
    marks, spans = read_mark_inputs(paths.annotations)
    entries, texts = utterance_entries(docs, marks, spans)
    # Manual links are not a cache. Only their first absence permits an empty table.
    try:
        links = read_protected_json(paths.index / "links.json.b64")
    except FileNotFoundError:
        links = {"links": []}
    hand = manual_links(links)
    keeps, strobe_parts = [], None
    for keep in link_keeps(entries, texts, hand, read_keep_inputs(strobe)):
        if not keep.hand and not keep.exact:
            if strobe_parts is None:
                text = read_protected_text(strobe)
                chunks = omoide.chunks(text)
                hidden = omoide.hidden_chunks([(strobe.name, 0, chunks)], ())
                strobe_parts = chunks, omoide.chunk_of_lines(text), hidden.get(strobe.name, ())
            add_strobe(entries, keep, strobe_parts, strobe.name)
        keeps.append(keep)

    things, things_report = annotate_things(entries, texts, load_things(),
                                            read_frequency_cache(paths.index / "yonotsune.json.b64"))
    judgments = [(day, [JudgmentInput.from_json(j) for j in rows]) for day, rows in load_judgments()]
    ca_report = apply_verdicts(entries, judgments, marks)
    add_judgments(entries, judgments, spans, str(paths.annotations.relative_to(paths.root)))
    add_footprints(entries, load_footprints(), str(MICHIKUSA.relative_to(paths.root)))
    result = BuildResult(entries, keeps, ca_report, things, things_report)
    return {"version": VERSION, "code": CODE_STAMP, "scale": IMPORTANCE_SCALE, "built_at": now_jst(),
            "build_seconds": round(time.perf_counter() - t0, 3), "sources": sig if sig is not None else signature(),
            **result.to_json()}


_read = read_rebuildable_json


def _fresh(cat, sig):
    return (isinstance(cat, dict) and cat.get("version") == VERSION and cat.get("code") == CODE_STAMP
            and cat.get("scale") == IMPORTANCE_SCALE and cat.get("sources") == sig)


def load(rebuild=False):

    sig = signature()
    cat = None if rebuild else read_rebuildable_json(CATALOG)
    if _fresh(cat, sig):
        return cat
    with _hk.lock(CATALOG):
        cat = None if rebuild else read_rebuildable_json(CATALOG)
        if _fresh(cat, sig):
            return cat
        cat = build(sig)
        write_json(CATALOG, cat)
    return cat


def note_read(shas, when=None):

    when = (when or datetime.now(_hk.JST)).isoformat(timespec="seconds")
    with _hk.lock(READS):
        reads = last_read()
        for s in shas:
            reads[s] = (reads.get(s, []) + [when])[-READS_KEEP:]
        write_json(READS, reads)


def last_read():

    import _history
    return _history.read_history_reads(READS)


def main():
    ap = argparse.ArgumentParser(description="こより（記憶の流れの目録）を作って、あらましを出す（文は出さない）")
    ap.add_argument("--rebuild", action="store_true", help="古くなくても作り直す")
    a = ap.parse_args()
    t0 = time.perf_counter()
    cat = load(rebuild=a.rebuild)
    took = time.perf_counter() - t0
    es = cat["entries"]
    count = lambda key: sorted(((v, sum(1 for e in es if e.get(key) == v)) for v in {e.get(key) for e in es}), key=str)
    print(f"こより（{cat['scale']}、版 {cat['version']}）：断片 {len(es)}、作ったのは {cat['built_at']}（作るのに {cat['build_seconds']} 秒）、"
          f"今回 {took:.2f} 秒")
    print("  種類：" + "、".join(f"{v}={n}" for v, n in count("kind")))
    print("  確かさ：" + "、".join(f"{v}={n}" for v, n in count("certainty")))
    print("  だれ：" + "、".join(f"{v}={n}" for v, n in count("who")))
    print("  場面：" + "、".join(f"{v}={n}" for v, n in count("scene")))
    print(f"  時刻つき：{sum(1 for e in es if e['at'])}、ひとときが分かったもの：{sum(1 for e in es if e['hitotoki'])}")
    why = {}
    for e in es:
        for w in e["imp_why"]:
            why[w] = why.get(w, 0) + 1
    print("  大事さの理由：" + ("、".join(f"{w}={n}" for w, n in sorted(why.items())) or "なし"))
    for k in cat["keeps"]:
        tail = "。原文に場面がないので、項目そのものを入れた" if k["as_strobe"] else ""
        print(f"  （{k['mark']}）{k['day']}（ストロボ {k['line']} 行め）：引いている言葉 {k['quotes']}、"
              f"手でつないだもの {k['hand']}、字面でつないだもの {k['exact']}{tail}")

    idx = _embed.Index()
    missing = [e for e in es if e["kind"] in OWN_INDEX_KINDS and e["sha"] not in idx.rows]
    if missing:
        texts = texts_for(missing)
        items = list(texts.items())
        if items:
            t1 = time.perf_counter()
            idx.add(items, _embed.Embedder())
            print(f"  意味の索引に {len(items)} 件足した（{time.perf_counter() - t1:.1f} 秒）")
        if len(texts) < len(missing):
            print(f"  中身を作り直せなかったもの {len(missing) - len(texts)} 件（意味の索引には入っていない）")


if __name__ == "__main__":
    run_cli(main)

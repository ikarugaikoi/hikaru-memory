#!/usr/bin/env python3


import argparse
import math
import os
import re
import sys

sys.dont_write_bytecode = True
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hk  # noqa: E402
from _tool_data import index_dir, now_local, read_protected_text, run_cli

ROOT = _hk.ROOT
RDY = ROOT / ".Rabbit_Deer_and_You"
DEFAULT_DIRS = (_hk.TM.name + "/", RDY.name + "/")


SPEAKER = re.compile(r"^\*\*(ふ|Claude)：\*\*")
DATE_IN_NAME = re.compile(r"(\d{4}-\d{2}-\d{2})")
WEEK_IN_NAME = re.compile(r"(\d{4})-(\d{2})-(\d{2})〜(\d{2})-(\d{2})")
SECTION = re.compile(r"^## (\d{1,2})月(\d{1,2})日")
RRF_K = 60
SEM_MARGIN = 0.08


def read_search_source(path):
    return read_protected_text(path)


load = read_search_source


def is_head(line):

    return not line.startswith("\\") and SPEAKER.match(line) is not None


def chunks(text):

    lines = text.splitlines()
    if any(is_head(l) for l in lines):
        out, cur = [], []
        for l in lines:
            if is_head(l) and cur:
                out.append("\n".join(cur).strip())
                cur = []
            cur.append(l)
        if cur:
            out.append("\n".join(cur).strip())
    else:
        out = [p.strip() for p in re.split(r"\n\s*\n", text)]
    return [c for c in out if c]


def chunk_of_lines(text):
    """Map source lines to chunks by position, leaving separators unassigned. Keep in sync with chunks()."""
    lines = text.splitlines(keepends=True)
    owner, n = [None] * len(lines), 0
    if any(is_head(l) for l in text.splitlines()):
        groups, cur = [], []
        for i, l in enumerate(text.splitlines()):
            if is_head(l) and cur:
                groups.append(cur)
                cur = []
            cur.append((i, l))
        groups.append(cur)
        for group in groups:
            if "\n".join(l for _, l in group).strip():
                for i, _ in group:
                    owner[i] = n
                n += 1
        return owner
    starts, at = [], 0
    for l in lines:
        starts.append(at)
        at += len(l)
    pieces, at = [], 0
    for m in re.finditer(r"\n\s*\n", text):
        pieces.append((at, m.start()))
        at = m.end()
    pieces.append((at, len(text)))
    i = 0
    for a, b in pieces:
        if not text[a:b].strip():
            continue
        while i < len(lines) and starts[i] < a:
            i += 1
        while i < len(lines) and starts[i] < b:
            owner[i] = n
            i += 1
        n += 1
    return owner


def name_of(rel):

    m = DATE_IN_NAME.search(rel)
    if m and rel.startswith(_hk.TM.name + "/"):
        return "tm:" + m[1]
    if m and rel.startswith(_hk.AN.name + "/") and rel.endswith(".read.md.b64"):
        return "ariake:" + m[1]
    if m and rel.startswith(_hk.DIARY.name + "/"):
        return "ichifure:" + m[1]
    return {".ストロボメモリー.md.b64": "strobe", _hk.SHIORI.name: "shiori"}.get(rel)


def misekechi_notes():


    import _misekechi
    try:
        text = load(ROOT / ".夕顔.md.b64")
    except FileNotFoundError:
        text = None
    ix = _misekechi.parse(text) if text else None
    if not ix or not ix["revs"]:
        return lambda rel, cs: {}
    cache = {}

    def fn(rel, cs):
        if rel not in cache:
            name = name_of(rel)
            cache[rel] = _misekechi.chunk_notes(ix, name, cs) if name else {}
        return cache[rel]
    return fn


def bigrams(s):
    s = re.sub(r"\s+", "", s.lower())
    return [s[i:i + 2] for i in range(len(s) - 1)] or ([s] if s else [])


def chunk_days(cs, year, first_month):


    days, cur = [], None
    for c in cs:
        for line in c.splitlines():
            m = SECTION.match(line)
            if m:
                mo, d = int(m[1]), int(m[2])
                cur = f"{year + 1 if mo < first_month else year:04d}-{mo:02d}-{d:02d}"
                break
        days.append(cur)
    return days


def in_range(day, since, until):
    return not ((since and day < since) or (until and day > until))


def collect(only=None, since=None, until=None, all_=False):
    return collect_from(ROOT, only, since, until, all_)


def collect_from(root, only=None, since=None, until=None, all_=False):



    docs = []
    for p in sorted(root.rglob("*.b64")):
        rel = str(p.relative_to(root))
        if rel.startswith(".tools/") or p.name.endswith(".mark.json.b64"):
            continue
        if not all_ and not rel.startswith(DEFAULT_DIRS):
            continue
        if only and only not in rel:
            continue
        week = WEEK_IN_NAME.search(p.name)
        if (since or until) and week is None:
            m = DATE_IN_NAME.search(p.name)
            if m is None or not in_range(m.group(1), since, until):
                continue
        text = load(p)
        cs = chunks(text)
        if (since or until) and week:
            days = chunk_days(cs, int(week[1]), int(week[2]))
            docs.extend((rel, i, cs) for i in range(len(cs)) if days[i] and in_range(days[i], since, until))
        else:
            docs.extend((rel, i, cs) for i in range(len(cs)))
    return docs


def exclusion_ranges():

    import _taguri_guard as guard
    try:
        return guard.ranges_now()
    except (OSError, ValueError) as error:
        error.add_note(".タイムマシン/.exclude が読めないので、探さない（外した範囲を見せないため）")
        raise


def chunk_places(rel, cs):



    import _koyori
    if rel.startswith(DEFAULT_DIRS):
        day = _koyori.day_of(rel)
        out = []
        for c in cs:
            e = {"kind": "utterance", "day": day.isoformat() if day else None}
            h = _koyori.HEAD.match(c.split("\n", 1)[0]) if day and rel.startswith(_hk.TM.name + "/") else None
            if h:
                e["at"] = _hk.entry_datetime(day, int(h[2]), int(h[3]), int(h[4] or 0)).isoformat()
            out.append([e])
        return out
    name = Path(rel).name
    week = WEEK_IN_NAME.search(name)
    if week:
        def turn(line, cur):
            m = SECTION.match(line)
            return f"{int(week[1]) + (int(m[1]) < int(week[2])):04d}-{int(m[1]):02d}-{int(m[2]):02d}" if m else cur
        days = days_within(cs, turn)
    elif rel == _koyori.STROBE.name:
        def turn(line, cur):
            if not line.startswith("## "):
                return cur
            d = _hk.strobe_day(line)
            if d is None:
                return cur if cur == _hk.UNREADABLE else None
            return d if d == _hk.UNREADABLE else d.isoformat()
        days = days_within(cs, turn)
    else:
        m = DATE_IN_NAME.search(name)
        days = [[m[1]] if m else []] * len(cs)
    return [[{"kind": "strobe", "day": d} for d in ds] for ds in days]


def days_within(cs, turn):

    out, cur = [], None
    for c in cs:
        inside = {}
        for line in c.splitlines():
            cur = turn(line, cur)
            if cur:
                inside[cur] = True
        out.append(list(inside))
    return out


def hidden_chunks(docs, ranges):
    """Exclude private chunks and any Strobe chunk that includes content under an unreadable day."""
    import _koyori
    import _taguri_guard as guard
    files, out = {}, {}
    for rel, _, cs in docs:
        files.setdefault(rel, cs)
    for rel, cs in files.items():
        if not ranges and rel != _koyori.STROBE.name:
            continue
        hide = {j for j, es in enumerate(chunk_places(rel, cs))
                if any(e["day"] == _hk.UNREADABLE for e in es) or not all(guard.eligible(e, ranges) for e in es)}
        if hide:
            out[rel] = hide
    return out


def lexical_scores(docs, terms):

    N = len(docs)
    df = Counter()
    grams = []
    for _, i, cs in docs:
        g = bigrams(cs[i])
        grams.append(g)
        df.update(set(g))
    avg = sum(len(g) for g in grams) / max(N, 1)
    qgrams = set(g for t in terms for g in bigrams(t))
    k1, b = 1.5, 0.75
    out = []
    for (_, i, cs), g in zip(docs, grams):
        tf = Counter(g)
        L = len(g)
        s = 0.0
        for q in qgrams:
            if q in tf:
                idf = math.log(1 + (N - df[q] + 0.5) / (df[q] + 0.5))
                s += idf * tf[q] * (k1 + 1) / (tf[q] + k1 * (1 - b + b * L / avg))
        low = cs[i].lower()
        s += sum(2.0 for t in terms if t in low)
        out.append(s)
    return out


def semantic_scores(docs, terms, model=None):



    import _embed
    model = model or _embed.DEFAULT_MODEL
    idx = _embed.Index(model)
    emb = _embed.Embedder(model)
    items = [(_embed.sha(cs[i]), cs[i]) for _, i, cs in docs]
    missing = {s: t for s, t in items if s not in idx.rows}
    skipped = 0
    if missing and _embed.fits(missing.values(), _embed.SEARCH_BUDGET):
        print(f"（意味の索引に {len(missing)} 件を足しています…）", file=sys.stderr)
        idx.add(list(missing.items()), emb)
    else:
        skipped = len(missing)
    if not any(s in idx.rows for s, _ in items):
        return None, None, model, emb.margin, skipped
    qtexts = list(terms) + ([" ".join(terms)] if len(terms) > 1 else [])
    sem, best = idx.scores([s for s, _ in items], emb.queries(qtexts))
    return sem, best, model, emb.margin, skipped


def first_hit(text, terms):

    low = text.lower()
    hits = [(h, len(t)) for t in terms if t for h in (low.find(t),) if h >= 0]
    return min(hits) if hits else (None, 0)


def clip(text, width, center=None, span=0):



    if len(text) <= width:
        return text
    if center is None:
        return text[:width] + "…"
    lo = max(0, min(center - width // 2, len(text) - width))
    start = text.rfind("\n", 0, lo) + 1
    keep = min(len(text), center + max(span, 1) + width // 8)
    if start < lo and keep <= start + width:
        lo = start
    hi = lo + width
    return ("…" if lo > 0 else "") + text[lo:hi] + ("…" if hi < len(text) else "")


def fuse(rank_lists, k=RRF_K):

    agg = defaultdict(float)
    for ranks in rank_lists:
        for r, key in enumerate(ranks):
            agg[key] += 1.0 / (k + r + 1)
    return agg


def main(*, centers=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("terms", nargs="+")
    ap.add_argument("--context", type=int, default=1, help="前後に何断片つけるか")
    ap.add_argument("--top", type=int, default=8)
    ap.add_argument("--only", help="パスにこの文字列を含むファイルだけ")
    ap.add_argument("--since", help="この日から（YYYY-MM-DD。朝 5 時で切った日）")
    ap.add_argument("--until", help="この日まで（YYYY-MM-DD）")
    ap.add_argument("--all", action="store_true", help="全部の記録から探す（既定は原文：.タイムマシン/ と .Rabbit_Deer_and_You/ だけ）")
    ap.add_argument("--width", type=int, default=400, help="1断片の表示文字数（当たったところの周り）")
    ap.add_argument("--mode", choices=["hybrid", "lexical", "semantic"], default="hybrid")
    ap.add_argument("--model", help="埋め込みモデルの名前（既定は _embed.py の DEFAULT_MODEL）")
    ap.add_argument("--explain", action="store_true", help="字と意味それぞれの順位と点も表示")
    a = ap.parse_args()

    docs = collect(a.only, a.since, a.until, a.all)
    hidden = hidden_chunks(docs, exclusion_ranges())
    docs = [d for d in docs if d[1] not in hidden.get(d[0], ())]
    if not docs:
        print("対象の記録がありません。" + ("" if a.all else "（既定は原文だけ。ほかの記録も探すなら --all）"))
        return 0
    terms = [t.lower() for t in a.terms]
    pool = max(30, a.top * 5)

    lex = sem = best = None
    skipped = 0
    model = a.model
    if a.mode != "semantic":
        lex = lexical_scores(docs, terms)
    if a.mode != "lexical":
        sem, best, model, margin, skipped = semantic_scores(docs, a.terms, a.model)
        if sem is None:
            if a.mode == "semantic":
                print(f"意味の検索が使えません：この範囲の断片 {skipped} 件が、まだ意味の索引（{model}）にありません。")
                return None
            print(f"（この範囲の断片 {skipped} 件が、まだ意味の索引（{model}）にないので、字だけで探します）", file=sys.stderr)
        elif skipped:
            how = "意味では見ていません" if a.mode == "semantic" else "字だけで見ています"
            print(f"（断片 {skipped} 件は、まだ意味の索引にないので、{how}）", file=sys.stderr)

    lex_rank, sem_rank = [], []
    if lex is not None:
        lex_rank = [i for i in sorted(range(len(docs)), key=lambda i: -lex[i]) if lex[i] > 0][:pool]
    if sem is not None:
        order = sorted((i for i in range(len(docs)) if not math.isnan(sem[i])), key=lambda i: -sem[i])
        if order:
            top = sem[order[0]]
            sem_rank = [i for i in order if sem[i] >= top - (margin if margin is not None else SEM_MARGIN)][:pool]
    if not lex_rank and not sem_rank:
        if skipped and a.mode == "semantic":
            print(f"意味の索引にある分では、見つかりませんでした（まだ索引にない断片が {skipped} 件あり、そこは見ていません）。")
        else:
            print("見つかりませんでした。別の言い方や別の言語でも試してください。")
        return 0

    fused = fuse([r for r in (lex_rank, sem_rank) if r])
    lex_pos = {i: r for r, i in enumerate(lex_rank)}
    sem_pos = {i: r for r, i in enumerate(sem_rank)}

    def key(i):
        return (-fused[i], -(lex[i] if lex is not None else 0.0), -(sem[i] if i in sem_pos else 0.0))

    ranked = sorted(fused, key=key)[: a.top]

    parts = []
    if lex is not None:
        parts.append(f"字 {sum(1 for s in lex if s > 0)} 件")
    if sem is not None:
        parts.append(f"意 {len(sem_rank)} 件（{model}）")
    print(f"候補 {'・'.join(parts)} → 上位 {len(ranked)} 件")
    if lex is not None and not lex_rank and sem_rank:
        print("字では見つからなかったので、意味の近いものだけ。")
    print()
    emb_mod = sys.modules.get("_embed") if sem is not None else None
    notes = misekechi_notes()
    for i in ranked:
        rel, ci, cs = docs[i]
        tag = ("字" if i in lex_pos else "") + ("+" if i in lex_pos and i in sem_pos else "") + ("意" if i in sem_pos else "")
        head = f"=== {rel}  断片 {ci}/{len(cs) - 1}  ［{tag}］"
        win = int(best[i]) if (i in sem_pos and best is not None and best[i] >= 0) else None
        if a.explain:
            bits = []
            if i in lex_pos:
                bits.append(f"字 #{lex_pos[i] + 1} {lex[i]:.1f}")
            if i in sem_pos:
                bits.append(f"意 #{sem_pos[i] + 1} {sem[i]:.3f}" + (f" ウィンドウ{win}" if win is not None else ""))
            head += "   " + "  ".join(bits)
        print(head)
        lo, hi = max(0, ci - a.context), min(len(cs), ci + a.context + 1)
        for j in range(lo, hi):
            if j in hidden.get(rel, ()):
                continue
            c = cs[j]
            center, span = None, 0
            if j == ci:
                if win is not None and emb_mod is not None:
                    s0, s1 = emb_mod.window_span(c, win)
                    center, span = (s0 + s1) // 2, (s1 - s0) // 2
                elif i in lex_pos:
                    center, span = first_hit(c, terms)
            print(("▶ " if j == ci else "  ") + clip(c, a.width, center, span).replace("\n", "\n  "))
            if centers is not None and j == ci and a.width > 0:
                # Used only in RAM to join a result to its position in the existing catalog.
                import hashlib
                centers.append((rel, ci, hashlib.sha1(c.encode("utf-8")).hexdigest()))
            for note in notes(rel, cs).get(j, ()):
                print("  " + note)
        print()
    return len(ranked)


def note_call(status, n):



    import uuid
    import _history
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID") or ""
    if not sid:
        return
    import taguri_hook
    if taguri_hook.unrecorded(str(_hk.PROJECTS / f"{sid}.jsonl"), ""):
        return
    path = index_dir(_hk.ROOT) / "omoide_calls.jsonl.b64"
    row = {"at": now_local(), "sid": sid[:3],
           "call": uuid.uuid4().hex[:8], "status": status, "n": n}
    _history.append_history(path, row)


def command():

    status, n = "error", None
    snapshot = None
    try:
        import _note_read
        snapshot = _note_read.search_snapshot()
    except Exception:
        pass  # An unavailable observer must not break a manual search.
    centers = [] if snapshot else None
    try:
        n = main(centers=centers)
        status = "ok"
    finally:
        if snapshot is not None:
            try:
                outcome = status
                if centers:
                    try:
                        sys.stdout.flush()
                    except Exception:
                        outcome = "flush_uncertain"
                _note_read.observe_search(snapshot, centers, outcome, n)
            except Exception:
                pass  # The diagnostic path must never change the command's outcome.
        note_call(status, n)


if __name__ == "__main__":
    run_cli(command)

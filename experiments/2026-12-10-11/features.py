"""Prepare score rows from a chronological prefix. Standard library, offline.

Supply frozen per-turn semantic similarities, or explicitly use lexical-only mode.
Do not commit private input, embeddings, features or query terms.
"""
from collections import Counter, defaultdict
import json
import math
import re
import sys
import unicodedata
from replay import summarize


def norm(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text).casefold())


def spans(text):
    for run in re.findall(r"[^\W_]+", norm(text)):
        for i in range(len(run) - 1):
            for k in range(2, min(len(run) - i, 16) + 1):
                yield run[i:i+k]


def bigrams(text):
    s = re.sub(r"\s+", "", text.lower())
    return [s[i:i+2] for i in range(len(s) - 1)] or ([s] if s else [])


def scale(values, positive=False):
    subset = [v for v in values if not positive or v > 0]
    if not subset or min(subset) == max(subset):
        return [0.0] * len(values)
    lo, hi = min(subset), max(subset)
    return [(v - lo) / (hi - lo) if not positive or v > 0 else 0.0 for v in values]


def bm25(documents, queries):
    counts = [Counter(bigrams(d)) for d in documents]
    lengths = [sum(c.values()) for c in counts]
    avg = max(sum(lengths) / len(lengths), 1e-12)
    df = Counter(term for row in counts for term in row)
    for query in queries:
        terms = sorted(set(bigrams(query)))
        scores = []
        for count, length in zip(counts, lengths):
            k = 1.2 * (.25 + .75 * length / avg)
            score = 0.0
            for term in terms:
                tf = count[term]
                if tf:
                    idf = math.log((len(documents) + 1) / (df[term] + .5))
                    score += idf * 2.2 * tf / (tf + k)
            scores.append(score / max(1, len(terms)))
        yield scale(scores, positive=True)


def novelty(documents, events, current, prefix):
    needed = set(spans(current))
    for row in prefix:
        needed.difference_update(spans(row))
    matches = [set(spans(d)).intersection(needed) for d in documents]
    seen = defaultdict(set)
    for event, tokens in zip(events, matches):
        for token in tokens:
            seen[token].add(event)
    n = len(set(events))
    weight = {q: len(q) * math.log((n + 1) / (len(ids) + .5)) for q, ids in seen.items()}
    scores = [max((weight[q] for q in tokens), default=0.0) for tokens in matches]
    peak = max(scores)
    return [x / peak for x in scores] if peak else None


def rerank(documents, events, same_speaker, current, prefix, contextual):
    novel = novelty(documents, events, current, prefix)
    relevance = []
    for i, base in enumerate(contextual):
        score = base if novel is None else .75 * novel[i] + .25 * base
        relevance.append(score if same_speaker[i] else .5 * score)
    return relevance


def local_queries(current, pieces):
    fragments = [p.strip() for p in pieces if p.strip() in current and len(norm(p)) >= 2][:4]
    clauses = [s.strip() for s in re.split(r"[，。、,.!！?？\n；;：:]+", current) if len(norm(s)) >= 2][:4]
    result = {}
    for s in [current] + fragments + clauses:
        result.setdefault(norm(s), s)
    return list(result.values())


def prepare(case):
    """history excludes the 12 prefix turns, the current turn and everything after it."""
    history, prefix, current = case["history"], case["prefix"], case["current"]
    if not history or len(prefix) != 12 or not current["text"]:
        raise ValueError("Need history, exactly twelve recent strings and a current turn")
    documents = [z["text"] for z in history]
    events = [z["event"] for z in history]
    same = [z["speaker"] == current["speaker"] for z in history]
    local = local_queries(current["text"], case.get("pieces", []))
    given = case.get("given", [])
    expanded = case.get("expanded", [])
    queries = local + given + expanded
    lexical = list(bm25(documents, queries))
    if case["mode"] == "hybrid":
        dense = case["cosines"]
        if len(dense) != len(queries) or any(len(r) != len(history) for r in dense):
            raise ValueError("Expected one cosine per query and history turn")
        if not all(math.isfinite(x) for row in dense for x in row):
            raise ValueError("Nonfinite similarity")
        semantic = [scale(row) for row in dense]
        channels = [[max(a, b) for a, b in zip(l, s)] for l, s in zip(lexical, semantic)]
        direct = [(a+b)/2 for a, b in zip(lexical[0], semantic[0])]
        support = case["context_cosines"]
        if support is not None:
            if len(support) != len(history) or not all(math.isfinite(x) for x in support):
                raise ValueError("Invalid context profile")
            direct = [.8*a + .2*b for a, b in zip(direct, scale(support))]
    elif case["mode"] == "lexical":
        channels, direct = lexical, lexical[0]
    else:
        raise ValueError("Choose hybrid or lexical explicitly")
    relevance = rerank(documents, events, same, current["text"], prefix, direct)
    first, second = len(local), len(local) + len(given)
    data = dict(events=events, lengths=list(map(len, documents)), local=channels[:first],
                given=channels[first:second], expanded=channels[second:], relevance=relevance)
    return {"input": data, "targets": case["targets"]}


if __name__ == "__main__":
    with open(sys.argv[1], encoding="utf-8") as stream:
        print(json.dumps(summarize(prepare(c) for c in json.load(stream)), indent=2, sort_keys=True))

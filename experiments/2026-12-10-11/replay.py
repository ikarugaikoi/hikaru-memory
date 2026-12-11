"""Offline event and utterance selection. Input is numeric, with no text or model calls.

Use one query per case. All history arrays stop before the recent context.
Only evaluation and the post-hoc rank diagnostic see answer keys.
Main outputs are aggregate counts.
"""
from collections import Counter
import json
import math
from statistics import median
import sys


def order(scores, ids):
    return sorted(ids, key=lambda i: (-scores[i], i))


def rrf(rankings):
    """Reciprocal rank fusion with 1-based ranks. Ties follow the raw query."""
    total = {e: 0.0 for e in rankings[0]}
    for ranking in rankings:
        for pos, event in enumerate(ranking, 1):
            total[event] += 1.0 / (60 + pos)
    return sorted(rankings[0], key=lambda e: -total[e])


def allocate(ids, lengths, room=400):
    """Redistribute unused character quotas, respecting rank order."""
    used = dict.fromkeys(ids, 0)
    while room:
        active = [i for i in ids if lengths[i] > used[i]]
        if not active:
            break
        share = max(1, room // len(active))
        for i in active:
            take = min(share, room, lengths[i] - used[i])
            used[i] += take
            room -= take
    return used


def window(ranked, members, lengths, scores, fourth=False):
    chosen = ranked[:3]
    windows = [allocate(order(scores, members[e])[:3], lengths) for e in chosen]
    visible = {i: n for w in windows for i, n in w.items()}
    if fourth and len(ranked) > 3 and sum(visible.values()) < 1200:
        if len(visible) == 9:
            last = [next(reversed(w)) for w in windows]
            del visible[min(last, key=lambda i: (scores[i], -i))]
        chosen.append(ranked[3])
        i = order(scores, members[ranked[3]])[0]
        visible[i] = min(400, lengths[i], 1200 - sum(visible.values()))
    return chosen, visible


def retrieve(events, lengths, local, given, expanded, relevance):
    """Each lane is a list of per-utterance score rows. local[0] is the raw query."""
    n = len(events)
    if (len(lengths) != n or any(type(i) is not int or i < 0 for i in events)
            or sorted(events) != list(events) or len(set(events)) < 3
            or any(type(v) is not int or v < 1 for v in lengths) or not local):
        raise ValueError("Need ordered events, positive lengths and at least three events")
    rows = local + given + expanded
    if any(len(row) != n or not all(math.isfinite(v) for v in row)
           for row in rows + [relevance]):
        raise ValueError("Every score row must match the candidate prefix")
    members = {}
    for i, e in enumerate(events):
        members.setdefault(e, []).append(i)

    def by_event(scores, pool):
        return sorted(pool, key=lambda e: (-max(scores[i] for i in members[e]), e))

    a, b, c = ([by_event(row, members) for row in lane] for lane in (local, given, expanded))
    # Historical control: hold two raw-query seats, fill the third by local RRF.
    seed = list(dict.fromkeys(a[0][:2] + rrf(a)))[:3]
    pools = {"local": set(seed)}
    for name, ranks, previous in (("local", a, "local"), ("given", b, "local"),
                                  ("expanded", c, "given")):
        pools[name] = pools[previous] | {e for r in ranks for e in r[:3]}

    # Equal-size diagnostic. Use deeper non-expansion results in round-robin order.
    more = set(pools["given"])
    limit = len(pools["expanded"])
    for layer in zip(*(r[3:] for r in a + b)):
        for e in layer:
            if len(more) == limit:
                break
            more.add(e)
        if len(more) == limit:
            break
    pools["deeper"] = more
    output = {"baseline": window(seed, members, lengths, list(map(max, zip(*local))))}
    # Contrast with letting expansion terms vote AND choose sentences.
    for name, ranks, scores in (("rrf_given", a[:1] + b, local[:1] + given),
                                 ("rrf_expanded", a[:1] + b + c, local[:1] + given + expanded)):
        output[name] = window(rrf(ranks), members, lengths, list(map(max, zip(*scores))))
    for name, pool in pools.items():
        ranked = by_event(relevance, pool)
        for width in (3, 4):
            output[name + str(width)] = window(ranked, members, lengths, relevance, width == 4)
    return pools, output


def evaluate(case):
    pools, output = retrieve(**case["input"])
    x = case["input"]
    events, lengths = x["events"], x["lengths"]
    targets = set(case["targets"])
    if not targets or any(type(i) is not int or not 0 <= i < len(events) for i in targets):
        raise ValueError("A labeled positive needs valid historical target positions")
    goals = {events[i] for i in targets}
    result = {}
    for name, (chosen, w) in output.items():
        pool = pools.get(name[:-1], chosen)
        result[name] = (int(bool(goals.intersection(pool))), int(bool(goals.intersection(chosen))),
                        int(any(w.get(i, 0) > 0 for i in targets)),
                        int(any(w.get(i, 0) == lengths[i] for i in targets)))
    return result


def within_event_ranks(case):
    """Give the evaluator the true event. Do not change the selector or its inputs."""
    row = case["input"]
    scores, events = row["relevance"], row["events"]
    targets = set(case["targets"])
    relevant = {events[i] for i in targets}
    groups = {event: [] for event in relevant}
    for i, event in enumerate(events):
        if event in groups:
            groups[event].append(i)
    return [rank for ids in groups.values()
            for rank, i in enumerate(order(scores, ids), 1) if i in targets]


def summarize(cases):
    stats = {}
    changes = Counter(gain=0, loss=0, tie=0)
    best, total, top_three = [], 0, 0
    n = 0
    for case in cases:
        n += 1
        res = evaluate(case)
        ranks = within_event_ranks(case)
        best.append(min(ranks))
        total += len(ranks)
        top_three += sum(r <= 3 for r in ranks)
        for key, metrics in res.items():
            prev = stats.setdefault(key, [0] * 4)
            stats[key] = [a + b for a, b in zip(prev, metrics)]
        left, right = res["given4"][-1], res["expanded4"][-1]
        changes["gain" if right > left else "loss" if left > right else "tie"] += 1
    if not n:
        raise ValueError("No cases")
    return {"questions": n, "columns": ["pool", "selected", "visible", "whole"],
            "counts": stats, "expanded4_vs_given4": dict(changes),
            "within_true_event": {"targets": total, "targets_in_top_three": top_three,
                                  "questions_in_top_three": sum(r <= 3 for r in best),
                                  "best_rank": min(best), "median_best_rank": median(best)}}


if __name__ == "__main__":
    with open(sys.argv[1], encoding="utf-8") as stream:
        print(json.dumps(summarize(json.load(stream)), indent=2, sort_keys=True))

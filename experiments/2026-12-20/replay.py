"""Recalculate eight reports with Python 3. No network or project imports."""

import csv
import math
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data"


def check(condition, where):
    if not condition:
        raise ValueError(f"Inconsistent data: {where}")


def table(name, size):
    with (DATA / (name + ".csv")).open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    check(len(rows) == size, name)
    return rows


def counts(r, keys):
    result = tuple(int(r[k]) for k in keys.split())
    check(min(result) >= 0, keys)
    return result


def pct(num, denom):
    return f"{num}/{denom} ({num / denom:.1%})"


def answers():
    print("\n1  Evidence / immediate need")
    sample = table("random_sample", 4)
    print("Random sample, searched", pct(sum(int(r["searched"]) for r in sample),
                                       sum(int(r["n"]) for r in sample)))
    for r in table("answers", 3):
        n, got, need = counts(r, "n sufficient need")
        check(max(got, need) <= n, r["arm"])
        overlap = int(r["sufficient_and_explicit"])
        check(max(0, got + int(r["explicit"]) - n) <= overlap <= min(got, int(r["explicit"])), "overlap")
        print(r["arm"], pct(got, n), pct(need, n), "both sufficient and explicit", overlap)
    claims = table("claims", 3)
    total = sum(sum(counts(r, "visible_support visible_conflict visible_unknown")) for r in claims)
    check(total == 188, "claims")
    print("Claims without enough evidence at reply time:",
          pct(sum(sum(counts(r, "visible_conflict visible_unknown")) for r in claims), total))
    for r in table("preferences", 45):
        votes = counts(r, "wins losses unresolved")
        check(sum(votes) == 20, "pairwise votes")
        if r["pair"] == "BA" and r["axis"] in ("overall", "rapport", "tact"):
            print("B vs A", r["panel"], r["axis"], *votes)


def chance(n, relevant, draws=4):
    """Chance of touching at least one target by sampling distinct events."""
    check(0 <= relevant <= n and 0 <= draws <= n, "sampling frame")
    return 1 - math.comb(n - relevant, draws) / math.comb(n, draws)


def bank():
    print("\n2  First bank / expected random coverage")
    freq = table("frequency", 4)
    check(sum(int(t["targets"]) for t in freq) == 44, "target pairs")
    for r in table("small_bank", 6):
        method = r["method"]
        if method != "random_expected":
            check(sum(int(t[method]) for t in freq) == int(r["pairs"]), method)
        print(method, f'{float(r["any"]) / 36:.2%}', "all", r["all"], "pairs", r["pairs"])
    for subset in [freq[:2], freq[2:]]:
        print("By frequency", pct(sum(int(t["both"]) for t in subset),
                                  sum(int(t["targets"]) for t in subset)))
    print("Illustration only, 4 relevant events among 10:", f"{chance(10, 4):.2%}")


def paired(r):
    kept, gained, lost, neither = counts(r, "kept gained lost neither")
    n = int(r["n"])
    check(kept + gained + lost + neither == n, "paired denominator")
    check(float(r["lo_pp"]) <= float(r["hi_pp"]), "interval")
    return kept + lost, kept + gained


def windows():
    print("\n3  Fixed windows, then the per-question ceiling")
    fixed = {}
    for r in table("windows", 224):
        key = r["sample"], r["k"], r["target"]
        length = r["preceding"]
        before, after = paired(r)
        fixed.setdefault(key, {})[length] = after
        check(before == fixed[key]["0"], "window control")
    for r in table("coverage", 28):
        key = r["sample"], r["k"], r["target"]
        h = [int(r[f"h{i}"]) for i in range(8)]
        series = [fixed[key][str(i)] for i in range(7)]
        check(sum(h) == int(r["n"]) and sum(h[1:]) == int(r["oracle"]), key)
        check(sum(i * t for i, t in enumerate(h)) == sum(series), "window histogram")
        if key[:2] == ("old", "4"):
            print(key[2], series, "any length", sum(h[1:]), "all lengths", h[7])
    print("\n4  Same query, two targets")
    lookup = {}
    for r in table("queries", 128):
        sample, k, target = r["sample"], r["k"], r["target"]
        before, after = paired(r)
        test = r["contrast"]
        lookup.setdefault((sample, k, test), {})[target] = (before, after)
        if test.startswith("clean_"):
            match = fixed[sample, k, target]
            label = "6" if test == "clean_concat6" else "rewrite"
            check((before, after) == (match["0"], match[label]), "matched controls")
        if (sample, k) == ("old", "4") and target in ("y", "a", "any", "both"):
            print(test, target, before, "->", after, "gained/lost", r["gained"], r["lost"])
    for key, d in lookup.items():
        if "y" in d:
            for side in (0, 1):
                check(d["y"][side] + d["a"][side] == d["any"][side] + d["both"][side], key)


def delivery():
    print("\n5  Threshold, mean sent, current hits, recent-inclusive hits")
    curve = table("thresholds", 101)
    baseline = int(curve[0]["hits"])
    for i, r in enumerate(curve):
        check(math.isclose(float(r["threshold"]), i / 100), "threshold order")
        dist = counts(r, "zero n1 n2 n3 n4")
        check(sum(dist) == 753, "turn count")
        sent = sum(j * f for j, f in enumerate(dist))
        check(sent == int(r["sent"]), "sent count")
        gained, lost, now, recent = counts(r, "turns_gained turns_lost hits recent_hits")
        check(now == baseline + gained - lost and now <= recent <= 679, "coverage")
        check(now <= int(r["target_items"]) <= sent, "target items")
        if i == 0:
            print("Archive, current encoding, skip, dedup, recent only:",
                  *counts(r, "benchmark_hits pre_filter_hits pre_dedup_hits"), now, recent - now)
        if i in (0, 47, 50, 55, 60, 100):
            print(r["threshold"], f"{sent / 753:.2f}", pct(now, 679), pct(recent, 679))


def graph():
    print("\n6  Graph")
    for r in table("edges", 2):
        print(r["pool"], pct(int(r["reachable"]), int(r["unmentioned"])))
    for r in table("graph", 88):
        old, new, plus, minus, changed, n = counts(r, "before after gained lost changed n")
        check(new - old == plus - minus and plus + minus <= changed <= n, "graph changes")
        check(int(r["from_outside8"]) <= plus, "outside eight")
        if r["sample"] == "old" and r["target"] == "y":
            print(r["base"], "->", r["trial"], old, new, "+", plus, "-", minus)


def state():
    print("\n7  Synthetic state")
    for r in table("scalar", 150):
        rho = float(r["rho"])
        weight = {"unchanged": 1., "known_rho": rho, "off": 0.}[r["readout"]]
        scale = {"none": 0., "sign": 1 / math.pi, "real": .5}[r["encoder"]]
        expected = (2 * rho * weight - weight**2) * scale
        observed = float(r["observed_gain"])
        check(abs(expected - observed) <= 6 * float(r["paired_se"]) + 1e-12, "scalar")
        if r["seed"] == "pooled" and r["encoder"] == "sign" and r["readout"] == "unchanged":
            print("rho", rho, "relative gain", f"{expected / 2:.2%}", "observed", round(observed, 6))
    for r in table("language", 54):
        n, both, wrong, ties = counts(r, "pairs both both_wrong ties")
        check(ties == 0 and n + both - wrong == float(r["hits"]), "paired outcomes")
        if r["seed"] == "121901":
            print(r["model"], pct(n + both - wrong, 2 * n))


def labels():
    print("\n8  Same ranking scored twice")
    for r in table("relabel", 3):
        n, old, new = counts(r, "matched old_hits new_hits")
        check(max(old, new) <= n <= int(r["eligible"]), "matched subset")
        print(r["source"], pct(old, n), "->", pct(new, n))
    misses = {r["result"]: int(r["n"]) for r in table("misses", 4)}
    check(sum(misses.values()) == 290, "reviewable misses")
    print("Original target retained", pct(misses["kept_object"], 290))
    print("Other targets", misses["different_object"] + misses["reflection_only"])
    for r in table("double_review", 2):
        n, a, b, c = counts(r, "n top4 first5to8 outside8")
        check(a + b + c == n, "rank partitions")
        print(r["target"], "any top four", pct(a, n), "all", pct(int(r["complete4"]), n))


if __name__ == "__main__":
    for study in (answers, bank, windows, delivery, graph, state, labels):
        study()
    print("\nAll aggregate checks passed.")

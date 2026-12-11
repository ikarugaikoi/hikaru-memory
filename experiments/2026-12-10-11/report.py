"""Recompute published paired counts. Frequencies are not independent samples."""
from collections import Counter
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def tabulate(block, keys, stages):
    cols = block["columns"]
    freq = Counter()
    for key in keys:
        freq.update(block["counts"][key])
    if any(len(row) != len(cols) or not all(s in "01234"[:stages+1] for s in row)
           or type(n) is not int or n < 1 for row, n in freq.items()):
        raise ValueError("Invalid outcome histogram")

    def count(condition):
        return sum(n for row, n in freq.items() if condition(dict(zip(cols, map(int, row)))))

    def changes(a, b, threshold):
        return dict(gain=count(lambda d: d[a] < threshold <= d[b]),
                    loss=count(lambda d: d[b] < threshold <= d[a]),
                    tie=count(lambda d: (d[a] >= threshold) == (d[b] >= threshold)))

    result = dict(n=sum(freq.values()))
    for col in cols:
        result[col] = [count(lambda d: d[col] >= i) for i in range(1, stages+1)]
    if stages == 4:
        if count(lambda d: (d["local"] > 0 and not d["given"]) or (d["given"] > 0 and not d["expanded"])):
            raise ValueError("Candidate unions must be nested")
        result["given_to_expanded"] = [changes("given", "expanded", i) for i in range(1, 5)]
        result["new_pool_to_whole"] = count(lambda d: d["given"] == 0 and d["expanded"] == 4)
    else:
        for name, a, b in [("rrf", cols[0], cols[1]), ("rerank", cols[2], cols[3])]:
            result[name] = changes(a, b, 1)
    return result


def judge_counts(freq):
    """Pair two independent judgments. Exclude technical failures from the denominator."""
    result = dict(scorable=0, missing=freq.get("missing", 0), strict_success=0,
                  natural_without_use=0, disagreement=0, either_flags_intrusion=0)
    for pattern, n in freq.items():
        if pattern == "missing":
            continue
        a, b = pattern.split("/")
        if len(a) != 5 or len(b) != 5 or set(a+b) - {"0", "1"}:
            raise ValueError("Expected two five-bit judgments")
        result["scorable"] += n
        result["strict_success"] += n * (a == b == "11100")
        result["natural_without_use"] += n * all(t[:2] == "10" and t[-2:] == "00" for t in (a, b))
        result["disagreement"] += n * (a != b)
        result["either_flags_intrusion"] += n * ("1" in (a[-1], b[-1]))
    return result


def compute():
    data = json.loads((ROOT / "observations.json").read_text(encoding="utf-8"))
    old, new, nav = data["earlier"], data["new"], data["navigation"]
    result = {"earlier": tabulate(old, old["counts"], 1)}
    for label in ("semantic", "repeat"):
        result[label] = tabulate(new, [label + "_ok"], 4)
        result[label + "_fallback"] = tabulate(new, [k for k in new["counts"] if k.startswith(label + "_")], 4)
    result["navigation"] = {
        "edges_not_shown": nav["edges"] - nav["visible_edges"],
        "extra_tokens_vs_neutral": nav["with_navigation_tokens"] - nav["neutral_preface_tokens"],
        "extra_tokens_vs_original": nav["with_navigation_tokens"] - nav["unchanged_preface_tokens"],
        "behavior": {k: judge_counts(v) for k, v in nav["judge_pairs"].items()}
    }
    return result


if __name__ == "__main__":
    print(json.dumps(compute(), indent=2))

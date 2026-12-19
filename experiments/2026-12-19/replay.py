"""Recount overall preferences on synthetic pairs. Python 3, standard library only."""
import csv
from collections import Counter
from pathlib import Path


def choice(votes):
    # The second vote has already been mapped back to the first arm order.
    if len(votes) != 2 or set(votes) - set("ABT"):
        raise ValueError(f"Invalid votes {votes!r}")
    return votes[0] if votes in ("AA", "BB") else "?"


def tally(rows, panel):
    counts = Counter(r[panel] for r in rows if r[panel] != "-")
    return "/".join(str(counts[k]) for k in "AB?")


def report(label, rows, expected):
    panels = ("dialogue", "partial", "full", "alternate")
    totals = "  ".join(tally(rows, p) for p in panels)
    print(f"{label:25} {len(rows):3}  {totals}")
    if totals.split()[:3] != expected.split():
        raise ValueError(f"Unexpected totals for {label}")


def main():
    data = []
    with Path(__file__).with_name("votes.csv").open(encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            for key in ("dialogue", "partial", "full", "alternate"):
                if key != "alternate" or r[key] != "-":
                    r[key] = choice(r[key])
            data.append(r)

    def select(study, subset=None):
        return [r for r in data if r["study"] == study
                and (subset is None or r["subset"] == subset)]

    print("A/B/unresolved. Alternate counts only available controls.")
    print("Study                       n  dialogue  partial  full  alternate")
    report("lookup_first", select("lookup_first"), "18/10/12 11/13/16 19/8/13")
    lookup = select("lookup")
    report("lookup", lookup, "16/8/16 14/13/13 22/10/8")
    report("time", select("time"), "7/7/10 6/10/8 7/7/10")
    report("time_gap", select("time_gap"), "8/12/4 7/12/5 12/8/4")
    report("time_gap/visible", select("time_gap", "visible"), "3/2/3 3/2/3 3/2/3")
    hidden = select("time_gap", "hidden")
    report("time_gap/hidden", hidden, "1/7/0 1/7/0 6/2/0")
    first = select("lookup_first", "link_only")
    second = select("lookup", "link_only")
    report("lookup_first/link_only", first, "4/0/0 0/4/0 4/0/0")
    report("lookup/link_only", second, "1/0/1 0/2/0 2/0/0")

    flips = [r for r in hidden if r["dialogue"] == "B" and r["full"] == "A"]
    changes = Counter((r["dialogue"], r["full"]) for r in lookup)
    print("lookup: dialogue -> full, rows and columns in A, B, ? order")
    for a in "AB?":
        print([changes[a, b] for b in "AB?"])
    if (len(data) != 128 or len(flips) != 5
            or any(r["alternate"] != "B" for r in flips + first + second)
            or changes["?", "A"] != 7 or changes["?", "B"] != 2
            or changes["A", "B"] + changes["B", "A"] != 0):
        raise ValueError("Unexpected counts or transitions")
    print("Counts and transitions verified.")


if __name__ == "__main__":
    main()

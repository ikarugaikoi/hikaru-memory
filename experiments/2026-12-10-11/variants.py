"""Minimum-cost choice of one checked rendering per entry (requires SciPy).

If full coverage is impossible, distinguish unsupported units from conflicts.
No text is needed. Costs are integer proxy units. Output is aggregate only.
"""
import json
import sys


def solve(spec):
    import numpy as np
    from scipy.optimize import Bounds, LinearConstraint, milp
    from scipy.sparse import lil_matrix

    units = spec["required"]
    groups = spec["entries"]
    if not groups or not all(groups) or not units or len(set(units)) != len(units):
        raise ValueError("Need unique required units and nonempty choices per entry")
    variants = [v for group in groups for v in group]
    if any(type(v["cost"]) is not int or v["cost"] < 0 for v in variants):
        raise ValueError("Expected nonnegative integer costs")
    n = len(variants)
    m = len(units)
    # Each unit has a slack variable. One omission costs more than all display costs.
    penalty = 1 + sum(max(v["cost"] for v in group) for group in groups)
    matrix = lil_matrix((len(groups) + m, n + m))
    start = 0
    for i, group in enumerate(groups):
        matrix[i, start:start+len(group)] = 1
        start += len(group)
    missing_sources = 0
    for j, unit in enumerate(units):
        cols = [i for i, v in enumerate(variants) if unit in v["covers"]]
        missing_sources += int(not cols)
        for col in cols + [n + j]:
            matrix[len(groups) + j, col] = 1
    costs = [v["cost"] for v in variants] + [penalty] * m
    upper = np.r_[np.ones(len(groups)), np.full(m, np.inf)]
    fit = milp(costs, integrality=np.ones(n+m), bounds=Bounds(0, 1),
               constraints=LinearConstraint(matrix.tocsr(), np.ones(len(groups)+m), upper),
               options={"mip_rel_gap": 0})
    if not fit.success:
        raise RuntimeError("Optimality not established")
    picked = [v for i, v in enumerate(variants) if fit.x[i] > .5]
    uncovered = set(units).difference(*(v["covers"] for v in picked))
    total = sum(v["cost"] for v in picked)
    if len(picked) != len(groups) or total + penalty * len(uncovered) != round(fit.fun):
        raise RuntimeError("Invalid solution")
    return dict(units=m, missing_source=missing_sources,
                missing_from_conflicts=len(uncovered)-missing_sources,
                all_covered=not uncovered, proxy_cost=total)


if __name__ == "__main__":
    with open(sys.argv[1], encoding="utf-8") as stream:
        print(json.dumps(solve(json.load(stream)), indent=2))

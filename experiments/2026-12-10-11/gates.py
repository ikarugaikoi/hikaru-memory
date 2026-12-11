"""Offline dominating-set controls for a simplified hybrid layout.

Input units must be additive line costs, not token estimates for a whole prompt.
An isolated node is reported separately, as it would be in its own section.
"""
from itertools import combinations
import json
import sys


def solve(spec, milp=False):
    nodes = spec["nodes"]  # [full line, name-only reference, reference with hint]
    if any(len(row) != 3 or any(type(x) is not int or x < 0 for x in row)
           or row[2] < row[1] for row in nodes):
        raise ValueError("Expected nonnegative costs with hint >= name")
    edges = set()
    adj = [set() for row in nodes]
    for a, b in spec["edges"]:
        if not (type(a) is type(b) is int and 0 <= a < len(nodes) and 0 <= b < len(nodes) and a != b):
            raise ValueError("Missing or self edge")
        edges.add(tuple(sorted((a, b))))
        adj[a].add(b)
        adj[b].add(a)
    active = {i for i, nb in enumerate(adj) if nb}
    closed = {i: adj[i] | {i} for i in active}
    prices = {i: nodes[i][0] + sum(nodes[j][2] for j in adj[i]) for i in active}
    discount = {(a, b): sum(nodes[j][2] - nodes[j][1] for j in (a, b))
                for a, b in sorted(edges)}

    def covers(g):
        return all(g & nb for nb in closed.values())

    def measure(g):
        fixed = sum(prices[i] for i in g)
        # When both endpoints are gates, each references the other by name only.
        actual = fixed - sum(d for (a, b), d in discount.items() if a in g and b in g)
        return dict(gates=sorted(g), count=len(g), fixed=fixed, layout=actual,
                    edges_shown=sum(a in g or b in g for a, b in edges))

    def greedy():
        chosen = set()
        left = set(active)
        while left:
            i = min(active, key=lambda v: (-len(closed[v] & left), v))
            chosen.add(i)
            left -= closed[i]
        for i in sorted(chosen, reverse=True):
            if covers(chosen - {i}):
                chosen.remove(i)
        return chosen

    def exhaustive():
        if len(active) > 16:
            raise ValueError("For more than 16 linked entries, use --milp")
        best = {}
        for size in range(len(active)+1):
            for group in combinations(sorted(active), size):
                g = set(group)
                if covers(g):
                    values = measure(g)
                    for key in ("count", "fixed", "layout"):
                        candidate = (values[key], size, group)
                        if key not in best or candidate < best[key]:
                            best[key] = candidate
        return {k: set(v[2]) for k, v in best.items()}

    def integer_program():
        import numpy as np
        from scipy.optimize import Bounds, LinearConstraint, milp
        from scipy.sparse import lil_matrix

        if not active:
            return exhaustive()
        idx = {v: k for k, v in enumerate(sorted(active))}
        n = len(idx)
        m = n + len(discount)
        rows = [({idx[j]: 1 for j in nb}, 1, np.inf) for nb in closed.values()]
        for j, (a, b) in enumerate(discount, n):
            # y_ab = x_a AND x_b
            rows.extend([({j: 1, idx[a]: -1}, -np.inf, 0),
                         ({j: 1, idx[b]: -1}, -np.inf, 0),
                         ({j: 1, idx[a]: -1, idx[b]: -1}, -1, np.inf)])
        matrix = lil_matrix((len(rows), m))
        for r, (terms, _, _) in enumerate(rows):
            for i, value in terms.items():
                matrix[r, i] = value
        limits = LinearConstraint(matrix.tocsr(), [r[1] for r in rows], [r[2] for r in rows])
        count = np.r_[np.ones(n), np.zeros(m-n)]
        fixed = np.r_[[prices[i] for i in idx], np.zeros(m-n)]
        layout = fixed.copy()
        layout[n:] = [-d for d in discount.values()]
        answer = {}
        for key, cost in (("count", count), ("fixed", fixed), ("layout", layout)):
            # Integral costs: use gate count only as a secondary criterion.
            fit = milp(cost * (n + 1) + count, integrality=np.ones(m),
                       bounds=Bounds(0, 1), constraints=limits, options={"mip_rel_gap": 0})
            if not fit.success:
                raise RuntimeError("Optimality not established")
            chosen = {i for i in idx if fit.x[idx[i]] > .5}
            if not covers(chosen) or measure(chosen)[key] * (n + 1) + len(chosen) != round(fit.fun):
                raise RuntimeError("Inconsistent solution")
            answer[key] = chosen
        return answer

    solutions = integer_program() if milp else exhaustive()
    return dict(linked=len(active), isolated=len(nodes)-len(active), edges=len(edges),
                greedy=measure(greedy()), **{k: measure(g) for k, g in solutions.items()})


if __name__ == "__main__":
    with open(sys.argv[1], encoding="utf-8") as stream:
        print(json.dumps(solve(json.load(stream), "--milp" in sys.argv[2:]), indent=2))

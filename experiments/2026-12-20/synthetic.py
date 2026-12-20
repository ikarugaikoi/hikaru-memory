"""Regenerate two synthetic studies from seeds and a numerical sentence fixture."""

import argparse
import csv
import math
import random
from pathlib import Path

import numpy as np

DATA = Path(__file__).resolve().parent / "data"


def rows(name):
    with (DATA / name).open(encoding="utf-8", newline="") as f:
        yield from csv.DictReader(f)


def scalar():
    """Recreate paired losses. Each seed reuses the same draws across conditions."""
    observed = {}
    for seed in range(121919, 121923):
        rng = np.random.Generator(np.random.PCG64(seed))
        for _ in range(16):
            a, noise, change, x, eps = rng.standard_normal((5, 16384))
            h = a + noise
            bit = np.where(h > 0, 1., -1.) / math.sqrt(math.pi)
            for rho in (-1., 0., .25, .5, .75, 1.):
                y = (rho * a + math.sqrt(1 - rho**2) * change) * x + eps
                baseline = y * y
                for name, estimate in (("none", 0.), ("sign", bit), ("real", h / 2)):
                    weights = [("off", 0.)] if name == "none" else [
                        ("unchanged", 1.), ("known_rho", rho)]
                    for mode, weight in weights:
                        loss = (y - estimate * weight * x)**2
                        delta = baseline - loss
                        totals = (len(y), loss.sum(), delta.sum(), (delta**2).sum())
                        for label in (str(seed), "pooled"):
                            key = (label, rho, name, mode)
                            observed.setdefault(key, np.zeros(4))
                            observed[key] += totals
    for r in rows("scalar.csv"):
        key = r["seed"], float(r["rho"]), r["encoder"], r["readout"]
        n, loss, gain, gain2 = observed.pop(key)
        se = math.sqrt(max(0, gain2 - gain**2 / n) / (n * (n - 1)))
        expected = [float(r[k]) for k in ("n", "observed_mse", "observed_gain", "paired_se")]
        np.testing.assert_allclose([n, loss / n, gain / n, se], expected,
                                   rtol=1e-9, atol=1e-11, err_msg=str(key))
    if observed:
        raise ValueError("Missing scalar rows")
    print("Scalar: 120 seed results and 30 pooled results reproduced.")


def features():
    """Read the lower triangle of 294 synthetic sentence inner products."""
    lines = (DATA / "synthetic_gram.txt").read_text(encoding="ascii").splitlines()
    if len(lines) != 294:
        raise ValueError("Expected 294 rows")
    gram = np.zeros((294, 294))
    for i, line in enumerate(lines):
        v = [int(t) / 10**12 for t in line.split()]
        if len(v) != i + 1:
            raise ValueError(f"Bad triangle at row {i}")
        gram[i, :i+1] = v
        gram[:i+1, i] = v
    np.testing.assert_allclose(gram.diagonal(), 1., atol=4e-6)
    return np.linalg.cholesky(gram)


def history(seed, topic, world):
    """Rows 0..191 hold twelve topics. Final six sentences are identical."""
    rng = random.Random(seed)
    flips = [rng.randrange(2) for _ in range(12)]
    flips[topic] = world
    indices = []
    for repetition in range(4):
        pairs = [(t, kind) for t in range(12) for kind in (0, 1)]
        rng.shuffle(pairs)
        for t, kind in pairs:
            first = 16 * t + repetition
            indices.extend([first + 4 * kind, first + 8 + 4 * (kind ^ flips[t])])
    return indices + list(range(192, 198))


def cosine(a, b):
    def unit(x):
        return x / np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1e-12)
    return unit(a) @ unit(b).T


def fit(seq, q, lag):
    """Batch form of affine ridge regression with unit regularization."""
    x, y = seq[:-lag], seq[lag:]
    mx, my = x.mean(axis=0), y.mean(axis=0)
    x = x - mx
    dual = np.linalg.solve(np.eye(len(x)) + x @ x.T, y - my)
    return (q - mx) @ x.T @ dual, my


def margins(v, seed, topic, world):
    seq = v[history(seed, topic, world)]
    # Eight held-out rows per topic: two sets of three prompts, two outcomes.
    start = 198 + 8 * topic
    q, choices = v[start:start+6], v[start+6:start+8]
    residual, mean = fit(seq, q, 1)
    later, mean2 = fit(seq, q, 2)
    similarity = cosine(q, seq[:-1])
    nearest = similarity >= similarity.max(axis=1, keepdims=True) - 1e-10
    next_mean = (nearest @ seq[1:]) / nearest.sum(axis=1, keepdims=True)
    scores = {
        "e5": cosine(residual, choices - mean),
        "direct": cosine(q, choices),
        "neighbor": cosine(next_mean - mean, choices - mean),
        "skip": cosine(later, choices - mean2),
        "average": cosine(np.broadcast_to(mean, q.shape), choices),
        "absolute": cosine(residual + mean, choices),
    }
    sign = np.where((np.arange(6) // 3) == world, 1, -1)
    return {k: sign * (a[:, 0] - a[:, 1]) for k, a in scores.items()}


def language():
    v = features()
    expected = {(int(r["seed"]), r["model"]): r for r in rows("language.csv")}
    for seed in range(121901, 121910):
        samples = {}
        for topic in range(12):
            a, b = (margins(v, seed, topic, w) for w in (0, 1))
            for k in a:
                samples.setdefault(k, []).append(np.column_stack([a[k], b[k]]))
        for method, blocks in samples.items():
            y = np.vstack(blocks)
            win, lose = y > 1e-10, y < -1e-10
            ties = (~(win | lose)).sum()
            both, wrong = win.all(axis=1).sum(), lose.all(axis=1).sum()
            result = [len(y), y.size, win.sum() + ties / 2, both, wrong, both + wrong, ties]
            r = expected.pop((seed, method))
            keys = "pairs attempts hits both both_wrong changed ties".split()
            np.testing.assert_array_equal(result, [float(r[k]) for k in keys],
                                          err_msg=f"{seed} {method}")
        print(seed, "hits / 144", {k: int((np.vstack(b) > 1e-10).sum()) for k, b in samples.items()})
    if expected:
        raise ValueError("Extra language rows")
    print("Language: all six methods matched for all nine orders.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", nargs="?", choices=["scalar", "language", "both"], default="both")
    task = parser.parse_args().task
    if task != "language":
        scalar()
    if task != "scalar":
        language()

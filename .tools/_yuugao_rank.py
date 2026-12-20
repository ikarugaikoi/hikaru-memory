import numpy as np

VERSION = "yuugao-rank-v1"
STRENGTH = 0.75
MODES = ("soft", "cosine")


def normalize(v):
    v = np.asarray(v, dtype=np.float64)
    n = np.linalg.norm(v, axis=-1, keepdims=True)
    if not (np.isfinite(n).all() and (n > 1e-10).all()):
        raise ValueError("zero or non-finite vector")
    return v / n


def geometry(D, width):

    D = np.asarray(D, dtype=np.float64).reshape(-1, width)
    if not len(D):
        return np.zeros((width, 0)), np.zeros(0)
    d, B = np.linalg.eigh(D @ D.T)
    keep = d > 1e-12
    d, B = d[keep], B[:, keep]
    axes = D.T @ (B / np.sqrt(d))
    return axes, STRENGTH * d / (1 + d)


def transform(X, axes, shrink):
    X = normalize(X)
    if not axes.shape[1]:
        return X
    return normalize(X - ((X @ axes) * shrink) @ axes.T)


def scores(Q, W, owners, n, axes=None, shrink=None, mode="soft"):

    if mode not in MODES:
        raise ValueError("unknown mode")
    Q, W = np.atleast_2d(Q), np.atleast_2d(W)
    if mode == "soft" and axes is not None and axes.shape[1]:
        M = transform(Q, axes, shrink) @ transform(W, axes, shrink).T
    else:
        M = normalize(Q) @ normalize(W).T
    owners = np.asarray(owners, dtype=int)
    if not np.isfinite(M).all() or len(owners) != M.shape[1] or (len(owners) and (owners.min() < 0 or owners.max() >= n)):
        raise ValueError("bad scores or owners")
    out = np.full((M.shape[0], n), -np.inf)
    for j in range(n):
        cols = owners == j
        if cols.any():
            out[:, j] = M[:, cols].max(axis=1)
    return out


def order(values):

    v = np.where(np.isfinite(values), np.round(values, 11), -np.inf)
    return np.argsort(-v, axis=1, kind="stable")


def rank(Q, W, owners, n, axes=None, shrink=None, mode="soft"):
    return order(scores(Q, W, owners, n, axes, shrink, mode))


def selftest():
    rng = np.random.default_rng(7)
    X = normalize(rng.normal(size=(60, 32)))
    D = X[:5] - X[5:10]
    axes, shrink = geometry(D, 32)
    C = D.T @ D
    T = np.eye(32) - STRENGTH * C @ np.linalg.inv(C + np.eye(32))
    Q, W = X[10:14], X[14:40]
    ref = normalize(Q @ T) @ normalize(W @ T).T
    assert np.allclose(transform(Q, axes, shrink) @ transform(W, axes, shrink).T, ref, atol=1e-10)
    owners = np.repeat(np.arange(13), 2)
    a = rank(Q, W, owners, 13, *geometry(D[:0], 32), mode="soft")
    assert np.array_equal(a, rank(Q, W, owners, 13, mode="cosine"))
    assert np.array_equal(rank(Q, W, owners, 14, mode="cosine")[:, -1], [13] * 4)
    tie = order(np.array([[0.5, 0.7, 0.7, 0.1]]))
    assert tie.tolist() == [[1, 2, 0, 3]]
    D2 = np.vstack([D, D[0], -D[1]])
    assert np.allclose(transform(Q, *geometry(D2, 32)) @ transform(W, *geometry(D2, 32)).T,
                       normalize(Q @ (np.eye(32) - STRENGTH * D2.T @ D2 @ np.linalg.inv(D2.T @ D2 + np.eye(32))))
                       @ normalize(W @ (np.eye(32) - STRENGTH * D2.T @ D2 @ np.linalg.inv(D2.T @ D2 + np.eye(32)))).T,
                       atol=1e-10)
    return "ok"


if __name__ == "__main__":
    print(selftest())

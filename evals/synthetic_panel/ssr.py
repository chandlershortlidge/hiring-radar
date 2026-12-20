"""The panel's scoring maths (HIR-417 Part 1, HIR-1016): semantic similarity rating (SSR).

The method of arXiv 2510.08338 (Maier et al.), exactly as HIR-417 writes it:

    for each anchor set:  p[r] = cos(t, a_r) - min_k cos(t, a_k),  normalised to sum to 1
                          (epsilon = 0, temperature T = 1)
    one answer:           the average of the six anchor sets' distributions
    a concept / segment:  the average of its answers' distributions
    mean:                 sum over r of r * p[r], r = 1..5

Also the two comparisons the paper reports: KS similarity between two distributions
(1 - the largest gap between their cumulative distributions) and the share of answers
whose likeliest point is the same one (to say when a model's answers all sit on one point).

Pure functions on lists of floats; no model calls, no numpy. Unit-tested against a
hand-worked example in tests/test_synthetic_panel.py.
"""

from __future__ import annotations

import math

POINTS = (1, 2, 3, 4, 5)


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        raise ValueError("cosine of a zero vector")
    return dot / (na * nb)


def set_distribution(similarities: list[float]) -> list[float]:
    """One anchor set: p[r] proportional to sim[r] - min(sim). All equal -> uniform."""
    if len(similarities) != 5:
        raise ValueError(f"an anchor set has 5 anchors, got {len(similarities)}")
    low = min(similarities)
    raw = [s - low for s in similarities]
    total = sum(raw)
    if total == 0:
        return [0.2] * 5
    return [x / total for x in raw]


def average(dists: list[list[float]]) -> list[float]:
    if not dists:
        raise ValueError("nothing to average")
    return [sum(d[i] for d in dists) / len(dists) for i in range(5)]


def answer_distribution(
    answer_vec: list[float], anchor_vecs: list[list[list[float]]]
) -> list[float]:
    """One answer's distribution over 1..5: the six anchor sets' distributions averaged."""
    return average([set_distribution([cosine(answer_vec, a) for a in s]) for s in anchor_vecs])


def mean(dist: list[float]) -> float:
    return sum(r * p for r, p in zip(POINTS, dist, strict=True))


def ks_similarity(p: list[float], q: list[float]) -> float:
    """1 - max |CDF_p - CDF_q| over the five points (the paper's KS similarity)."""
    cp = cq = 0.0
    gap = 0.0
    for a, b in zip(p, q, strict=True):
        cp += a
        cq += b
        gap = max(gap, abs(cp - cq))
    return 1 - gap


def counts_distribution(ratings: list[int]) -> list[float]:
    """Direct 1-5 ratings as a distribution."""
    if not ratings:
        return [0.0] * 5
    return [ratings.count(r) / len(ratings) for r in POINTS]


def top_point_share(dists: list[list[float]]) -> tuple[int, float]:
    """The point most answers put most weight on, and the share of answers that do."""
    tops = [max(POINTS, key=lambda r: d[r - 1]) for d in dists]
    best = max(POINTS, key=tops.count)
    return best, tops.count(best) / len(tops)


def pearson(xs: list[float], ys: list[float]) -> float | None:
    n = len(xs)
    if n < 3 or n != len(ys):
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    sx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    sy = math.sqrt(sum((y - my) ** 2 for y in ys))
    if sx == 0 or sy == 0:
        return None
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / (sx * sy)


def spread(values: list[float]) -> dict:
    """Standard deviation, lowest and highest of respondents' means."""
    n = len(values)
    m = sum(values) / n
    sd = math.sqrt(sum((v - m) ** 2 for v in values) / n)
    return {"sd": sd, "min": min(values), "max": max(values)}

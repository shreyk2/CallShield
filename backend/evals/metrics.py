"""Speaker-verification metrics for the voice eval. Pure numpy, no model.

Terms:
- genuine scores: windows where the enrolled person is speaking
- impostor scores: windows where someone else is speaking
- false reject: a genuine window scored below the threshold (real customer flagged)
- false accept: an impostor window scored at or above it (impostor gets through)
"""
from dataclasses import dataclass
from typing import Sequence

import numpy as np


def false_reject_rate(genuine: Sequence[float], threshold: float) -> float:
    g = np.asarray(genuine, dtype=float)
    return float(np.mean(g < threshold)) if g.size else float("nan")


def false_accept_rate(impostor: Sequence[float], threshold: float) -> float:
    i = np.asarray(impostor, dtype=float)
    return float(np.mean(i >= threshold)) if i.size else float("nan")


@dataclass
class OperatingPoint:
    threshold: float
    frr: float
    far: float


def sweep(genuine, impostor, thresholds) -> list[OperatingPoint]:
    """FRR and FAR at each threshold."""
    return [
        OperatingPoint(float(t), false_reject_rate(genuine, t), false_accept_rate(impostor, t))
        for t in thresholds
    ]


def equal_error_rate(genuine, impostor) -> OperatingPoint:
    """The threshold where FRR and FAR are closest; EER is their average there.

    Candidate thresholds are the observed scores themselves, which is exact
    for a finite set of scores.
    """
    g = np.asarray(genuine, dtype=float)
    i = np.asarray(impostor, dtype=float)
    if not g.size or not i.size:
        raise ValueError("need both genuine and impostor scores")
    candidates = np.unique(np.concatenate([g, i]))
    points = sweep(g, i, candidates)
    best = min(points, key=lambda p: (abs(p.frr - p.far), p.threshold))
    eer = (best.frr + best.far) / 2
    return OperatingPoint(best.threshold, eer, eer)


VERIFIED, REVIEW, HIGH_RISK = "verified", "needs_review", "high_risk"


def dashboard_levels(
    scores: Sequence[float],
    verified_at: float = 0.8,
    alert_below: float = 0.5,
    window: int = 5,
) -> dict[str, float]:
    """Share of time the voice row would show each level on the dashboard.

    Mirrors the risk engine: average of the last `window` scores, ok at or
    above `verified_at`, alert below `alert_below`, warning in between.
    `scores` must be in time order.
    """
    s = np.asarray(scores, dtype=float)
    counts = {VERIFIED: 0, REVIEW: 0, HIGH_RISK: 0}
    for k in range(len(s)):
        mean = s[max(0, k - window + 1): k + 1].mean()
        if mean >= verified_at:
            counts[VERIFIED] += 1
        elif mean < alert_below:
            counts[HIGH_RISK] += 1
        else:
            counts[REVIEW] += 1
    n = len(s)
    return {level: (c / n if n else float("nan")) for level, c in counts.items()}

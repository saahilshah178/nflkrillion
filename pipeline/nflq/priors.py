"""Answer priors: the predicted share of players who give each answer before anyone has played.

    w(a)     = 10 ** (ALPHA * z(a)) * clamp(salience(a), SALIENCE_MIN, SALIENCE_MAX)
    prior(a) = max(1, round(1_000_000 * w(a) / sum(w)))      parts per million

z is the entity's fame on the log10(annual Wikipedia pageviews) scale (see nflq.fame), so with
ALPHA = 1 an answer twice as widely read is predicted to be given twice as often. ALPHA a little
above 1 sharpens that: what players type first under a 40-second clock is even more concentrated
on the household names than pageviews are. salience comes from the family (how strongly the
answer is tied to this category) and is clamped so a single outlier cannot dominate.
"""
from __future__ import annotations

import math
from typing import Sequence

ALPHA = 1.1
SALIENCE_MIN = 0.2
SALIENCE_MAX = 6.0
PPM = 1_000_000


def clamp_salience(s: float) -> float:
    if not isinstance(s, (int, float)) or not math.isfinite(s):
        return 1.0
    return min(SALIENCE_MAX, max(SALIENCE_MIN, float(s)))


def weights(zs: Sequence[float], saliences: Sequence[float], alpha: float = ALPHA) -> list[float]:
    # subtract the max exponent first so huge z never overflows; ratios are unchanged
    top = max(zs) if zs else 0.0
    return [10 ** (alpha * (z - top)) * clamp_salience(s) for z, s in zip(zs, saliences)]


def to_ppm(ws: Sequence[float]) -> list[int]:
    total = sum(ws)
    if total <= 0:
        return [max(1, round(PPM / len(ws)))] * len(ws) if ws else []
    return [max(1, round(PPM * w / total)) for w in ws]


def priors(zs: Sequence[float], saliences: Sequence[float], alpha: float = ALPHA) -> list[int]:
    """Integer ppm priors, aligned with the inputs."""
    return to_ppm(weights(zs, saliences, alpha))

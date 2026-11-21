"""Answer priors: the predicted share of players who give each answer before anyone has played.

    w(a)     = 10 ** (ALPHA * z_play(a)) * clamp(salience(a), SALIENCE_MIN, SALIENCE_MAX) ** SALIENCE_POWER
    prior(a) = max(1, round(1_000_000 * w(a) / sum(w)))      parts per million

z_play is the answer's playing fame on the log10(annual Wikipedia pageviews) scale: whole-person
web fame with the part the on-field record cannot explain discounted (nflq.fame_table.play_z;
teams, coaches and colleges use their plain z). ALPHA < 1 flattens fame a little and
SALIENCE_POWER > 1 lets the family's salience (how strongly the answer is tied to this category:
TD catches from the quarterback, sacks of him, starts) count for more: families mostly set
salience ~ sqrt(count), so salience ** 1.5 ~ count ** 0.75, and 30 TD catches beat 1 unless the
one-catch player is about 1.2 z units (16x the pageviews) better known. Chosen by inspecting
~40 questions across families (pipeline/README.md). salience is clamped so a single outlier
cannot dominate.
"""
from __future__ import annotations

import math
from typing import Sequence

ALPHA = 0.9
SALIENCE_POWER = 1.5
SALIENCE_MIN = 0.2
SALIENCE_MAX = 6.0
PPM = 1_000_000


def clamp_salience(s: float) -> float:
    if not isinstance(s, (int, float)) or not math.isfinite(s):
        return 1.0
    return min(SALIENCE_MAX, max(SALIENCE_MIN, float(s)))


def weights(zs: Sequence[float], saliences: Sequence[float], alpha: float = ALPHA,
            power: float = SALIENCE_POWER) -> list[float]:
    # subtract the max exponent first so huge z never overflows; ratios are unchanged
    top = max(zs) if zs else 0.0
    return [10 ** (alpha * (z - top)) * clamp_salience(s) ** power for z, s in zip(zs, saliences)]


def to_ppm(ws: Sequence[float]) -> list[int]:
    total = sum(ws)
    if total <= 0:
        return [max(1, round(PPM / len(ws)))] * len(ws) if ws else []
    return [max(1, round(PPM * w / total)) for w in ws]


def priors(zs: Sequence[float], saliences: Sequence[float], alpha: float = ALPHA,
           power: float = SALIENCE_POWER) -> list[int]:
    """Integer ppm priors, aligned with the inputs (zs: playing fame z_play)."""
    return to_ppm(weights(zs, saliences, alpha, power))

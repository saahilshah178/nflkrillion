"""Difficulty (1-5) and quality (0-100) of a question, plus the hard limits that reject a draft.

Both are computed from the answer set after priors are assigned. Inputs per answer: fame z,
clamped salience and prior share (0..1, sorted descending).

Difficulty - how easily an ordinary fan produces *some* correct answer:
    recall(a) = clamp((z - 5.0) / 1.5, 0, 1) * min(1, salience) ** 0.5
                (z >= 6.5 is a household name; z <= 5 is unknown to casual fans)
    F = sum of recall over the answers   ("famous answers")
    difficulty = 1 if F >= 8, 2 if F >= 4, 3 if F >= 2, 4 if F >= 0.75, else 5
    then one step easier when the set has 200+ answers (a fan can dredge one up).

Quality - base_quality from the family, then shape adjustments:
    answers      5-7: -15   8-11: -6   12-400: 0   401-800: -3   801-1500: -8
    famous       F < 1: -15   F < 2: -8   F < 3: -3          (casual players locked out)
    deep cuts    D = answers with prior rarity >= 0.9, i.e. at least 90% of the prior mass
                 is strictly more common (worth 18+ yards before anyone has played)
                 D < 2: -15   D < 4: -7   D < 6: -3          (nowhere to go long)
    concentration top share > 0.7: -25   > 0.5: -12   > 0.35: -5
    clamped to 0..100.

Hard limits (the draft is dropped with a logged reason): empty prompt, fewer than 5 or more
than 1,500 answers, duplicate answer ids, answer ids missing from the entity universe.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

MIN_ANSWERS = 5
MAX_ANSWERS = 1500
DAILY_MIN_QUALITY = 70


@dataclass
class Shape:
    n: int
    famous: float  # F
    deep: int  # D
    top_share: float


def recall(z: float, salience: float) -> float:
    return max(0.0, min(1.0, (z - 5.0) / 1.5)) * min(1.0, salience) ** 0.5


def shape(zs: Sequence[float], saliences: Sequence[float], shares: Sequence[float]) -> Shape:
    """`shares` must be sorted descending (the order answers are written in)."""
    famous = sum(recall(z, s) for z, s in zip(zs, saliences))
    deep = 0
    above = 0.0
    total = sum(shares) or 1.0
    i = 0
    n = len(shares)
    while i < n:
        j = i
        while j < n and shares[j] == shares[i]:  # ties are not "strictly more common"
            j += 1
        if above / total >= 0.9:
            deep += j - i
        above += sum(shares[i:j])
        i = j
    return Shape(n=n, famous=famous, deep=deep, top_share=(shares[0] / total) if shares else 0.0)


def difficulty(sh: Shape) -> int:
    f = sh.famous
    d = 1 if f >= 8 else 2 if f >= 4 else 3 if f >= 2 else 4 if f >= 0.75 else 5
    if sh.n >= 200 and d > 1:
        d -= 1
    return d


def quality(base: int, sh: Shape) -> tuple[int, list[str]]:
    """Quality and the list of adjustments applied (for the build log)."""
    q = float(base)
    why: list[str] = []

    def adj(delta: int, reason: str) -> None:
        nonlocal q
        q += delta
        why.append(f"{delta:+d} {reason}")

    n = sh.n
    if n <= 7:
        adj(-15, f"only {n} answers")
    elif n <= 11:
        adj(-6, f"only {n} answers")
    elif n > 800:
        adj(-8, f"{n} answers")
    elif n > 400:
        adj(-3, f"{n} answers")
    if sh.famous < 1:
        adj(-15, f"famous {sh.famous:.1f}")
    elif sh.famous < 2:
        adj(-8, f"famous {sh.famous:.1f}")
    elif sh.famous < 3:
        adj(-3, f"famous {sh.famous:.1f}")
    if sh.deep < 2:
        adj(-15, f"deep {sh.deep}")
    elif sh.deep < 4:
        adj(-7, f"deep {sh.deep}")
    elif sh.deep < 6:
        adj(-3, f"deep {sh.deep}")
    if sh.top_share > 0.7:
        adj(-25, f"top share {sh.top_share:.2f}")
    elif sh.top_share > 0.5:
        adj(-12, f"top share {sh.top_share:.2f}")
    elif sh.top_share > 0.35:
        adj(-5, f"top share {sh.top_share:.2f}")
    return int(max(0, min(100, round(q)))), why

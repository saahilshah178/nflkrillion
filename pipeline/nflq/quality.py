"""Difficulty (1-5) and quality (0-100) of a question, plus the hard limits that reject a draft.

Both are computed from the answer set after priors are assigned. Inputs per answer: playing
fame z (z_play, the fame the prior uses), clamped salience and prior share (0..1, sorted
descending); per question, the whole-person fame z of its anchor player when it has one.

Difficulty - how easily an ordinary fan produces *some* correct answer:
    recall(a) = clamp((z - 5.0) / 1.5, 0, 1) * min(1, salience) ** 0.5
                (z >= 6.5 is a household name; z <= 5 is unknown to casual fans)
    F = sum of recall over the answers   ("famous answers")
    difficulty = 1 if F >= 8, 2 if F >= 4, 3 if F >= 2, 4 if F >= 0.75, else 5
    then one step easier when the set has 200+ answers (a fan can dredge one up),
    then at least `anchor_difficulty` for an anchored question ("sacked by <anchor>"): a fan who
    does not know the anchor cannot tell which famous names are answers.
        anchor z < 4.33 (fame < 55): >= 4    z < 4.64 (fame < 60): >= 3    z < 4.95 (fame < 65): >= 2

Quality - base_quality from the family, then shape adjustments:
    answers      5-7: -20   8-11: -12   12-19: -8   20-29: -3   30-39: 0   40+: +3
                 (lots of ways to be right is the point of the game: long lists are favoured)
    famous       F < 1: -15   F < 2: -8   F < 3: -3          (casual players locked out)
    deep cuts    D = answers with prior rarity >= 0.9, i.e. at least 90% of the prior mass
                 is strictly more common (worth 18+ yards before anyone has played)
                 D < 2: -15   D < 4: -7   D < 6: -3          (nowhere to go long)
    concentration top share > 0.7: -25   > 0.5: -12   > 0.35: -5
                 (lists of <= 12 answers: the -5 step starts at 0.45; one answer at 35-45% is
                 expected when there are only ~9 names, and small lists already pay above)
    anchor       anchor z < 4.95 (fame < 65): -3   < 4.64 (fame < 60): -8
                 < 4.33 (fame < 55): -8 and capped at 69 (never a daily question)
    clamped to 0..100.

Small universes (SMALL_UNIVERSES: teams, Super Bowls - at most a hundred possible
answers, all of them known to a fan) are judged on their own scale, because a list of nine
teams is a perfectly good question:
    answers      5: -10   6-7: -5   8+: 0
    deep cuts    D < 1: -8   D < 2: -4
    the famous, concentration and anchor steps are unchanged.
Super Bowl answers are one difficulty step harder: few fans know the games by number.

Hard limits (the draft is dropped with a logged reason): empty prompt, fewer than MIN_ANSWERS (50)
or more than MAX_ANSWERS (6,500) answers, duplicate answer ids, answer ids missing from the entity
universe. A question with a handful of answers ("Name a team that has won the Super Bowl in the
2020s": five) leaves no room to go deep, so short lists are not asked at all. That also rules out
every team and Super Bowl question (32 teams, 60 games) and most coach questions.

Hail Mary: a question with HAIL_MARY_MIN_ANSWERS (1,000) or more answers gets exactly one secret
answer worth a touchdown (`hail_mary`). It is drawn by a hash of the question id from the answers
whose prior rarity lies in HAIL_MARY_BAND: a long shot a fan could still think of, not one of the
names everyone says and not one of the deepest cuts nobody would ever find. Once chosen it stays:
a rebuild keeps the previous build's Hail Mary while it is still an answer (`nflq.build`).
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Sequence

MIN_ANSWERS = 50
MAX_ANSWERS = 6500
HAIL_MARY_MIN_ANSWERS = 1000
HAIL_MARY_BAND = (0.7, 0.95)  # prior rarity: share of the prior mass strictly more common
DAILY_MIN_QUALITY = 70
SMALL_LIST = 12  # top-share penalty starts later for lists this small
LONG_LIST = 40  # player lists this long get a bonus: many ways to be right
SMALL_UNIVERSES = frozenset({"team", "superbowl"})
HARDER_TYPES = frozenset({"superbowl"})

# Anchor fame thresholds on the z scale (universe fame = 16.5 * (z - 1): 4.95 -> 65, 4.64 -> 60,
# 4.33 -> 55). Around 4.3-4.6 sit Rod Coleman, Bernard Berrian, Jason Babin, Keenan McCardell;
# around 4.6-4.95 Simeon Rice, Cameron Wake, Kyle Rudolph, Marc Bulger.
ANCHOR_Z_KNOWN = 4.95
ANCHOR_Z_OBSCURE = 4.64
ANCHOR_Z_UNKNOWN = 4.33


@dataclass
class Shape:
    n: int
    famous: float  # F
    deep: int  # D
    top_share: float
    anchor_z: float | None = None  # whole-person fame of the anchor player, if any


def recall(z: float, salience: float) -> float:
    return max(0.0, min(1.0, (z - 5.0) / 1.5)) * min(1.0, salience) ** 0.5


def shape(zs: Sequence[float], saliences: Sequence[float], shares: Sequence[float],
          anchor_z: float | None = None) -> Shape:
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
    return Shape(n=n, famous=famous, deep=deep, top_share=(shares[0] / total) if shares else 0.0,
                 anchor_z=anchor_z)


def anchor_difficulty(anchor_z: float | None) -> int:
    """Lowest difficulty an anchored question can have, from how well known its anchor is."""
    if anchor_z is None:
        return 1
    return 4 if anchor_z < ANCHOR_Z_UNKNOWN else 3 if anchor_z < ANCHOR_Z_OBSCURE else \
        2 if anchor_z < ANCHOR_Z_KNOWN else 1


def difficulty(sh: Shape, entity_type: str = "player") -> int:
    f = sh.famous
    d = 1 if f >= 8 else 2 if f >= 4 else 3 if f >= 2 else 4 if f >= 0.75 else 5
    if sh.n >= 200 and d > 1:
        d -= 1
    if entity_type in HARDER_TYPES:
        d = min(5, d + 1)
    return max(d, anchor_difficulty(sh.anchor_z))


def quality(base: int, sh: Shape, small: bool = False) -> tuple[int, list[str]]:
    """Quality and the list of adjustments applied (for the build log).
    `small`: the answers come from a small universe (SMALL_UNIVERSES)."""
    q = float(base)
    why: list[str] = []

    def adj(delta: int, reason: str) -> None:
        nonlocal q
        q += delta
        why.append(f"{delta:+d} {reason}")

    n = sh.n
    if small:
        if n <= 5:
            adj(-10, f"only {n} answers")
        elif n <= 7:
            adj(-5, f"only {n} answers")
    elif n <= 7:
        adj(-20, f"only {n} answers")
    elif n <= 11:
        adj(-12, f"only {n} answers")
    elif n <= 19:
        adj(-8, f"only {n} answers")
    elif n <= 29:
        adj(-3, f"only {n} answers")
    elif n >= LONG_LIST:
        adj(+3, f"{n} answers")
    if sh.famous < 1:
        adj(-15, f"famous {sh.famous:.1f}")
    elif sh.famous < 2:
        adj(-8, f"famous {sh.famous:.1f}")
    elif sh.famous < 3:
        adj(-3, f"famous {sh.famous:.1f}")
    if small:
        if sh.deep < 1:
            adj(-8, f"deep {sh.deep}")
        elif sh.deep < 2:
            adj(-4, f"deep {sh.deep}")
    elif sh.deep < 2:
        adj(-15, f"deep {sh.deep}")
    elif sh.deep < 4:
        adj(-7, f"deep {sh.deep}")
    elif sh.deep < 6:
        adj(-3, f"deep {sh.deep}")
    if sh.top_share > 0.7:
        adj(-25, f"top share {sh.top_share:.2f}")
    elif sh.top_share > 0.5:
        adj(-12, f"top share {sh.top_share:.2f}")
    elif sh.top_share > (0.45 if n <= SMALL_LIST else 0.35):
        adj(-5, f"top share {sh.top_share:.2f}")
    a = sh.anchor_z
    if a is not None:
        if a < ANCHOR_Z_OBSCURE:
            adj(-8, f"anchor z {a:.2f}")
        elif a < ANCHOR_Z_KNOWN:
            adj(-3, f"anchor z {a:.2f}")
    out = int(max(0, min(100, round(q))))
    if a is not None and a < ANCHOR_Z_UNKNOWN and out >= DAILY_MIN_QUALITY:
        why.append(f"capped {out}->{DAILY_MIN_QUALITY - 1}: anchor z {a:.2f}")
        out = DAILY_MIN_QUALITY - 1
    return out, why


def rarities(shares: Sequence[float]) -> list[float]:
    """Prior rarity of each answer (`shares` sorted descending): the share of the prior mass that is
    strictly more common. Ties share one rarity."""
    total = sum(shares) or 1.0
    out = [0.0] * len(shares)
    above = 0.0
    i = 0
    while i < len(shares):
        j = i
        while j < len(shares) and shares[j] == shares[i]:
            j += 1
        for k in range(i, j):
            out[k] = above / total
        above += sum(shares[i:j])
        i = j
    return out


def hail_mary(qid: str, ids: Sequence[str], shares: Sequence[float]) -> str | None:
    """The question's one Hail Mary answer (None below HAIL_MARY_MIN_ANSWERS answers).

    `ids` and `shares` are in bank order (prior descending). Deterministic: the same question and
    answers always give the same Hail Mary, whatever else is in the bank."""
    if len(ids) < HAIL_MARY_MIN_ANSWERS:
        return None
    lo, hi = HAIL_MARY_BAND
    pool = [i for i, r in zip(ids, rarities(shares)) if lo <= r < hi]
    if not pool:
        pool = list(ids)
    pool.sort()
    pick = int(hashlib.sha256(f"go-long:hail-mary:{qid}".encode()).hexdigest(), 16) % len(pool)
    return pool[pick]

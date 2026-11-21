"""Player-to-player connections from play-by-play: TD passes, interceptions, sacks.

All counts are regular season and playoffs, 1999-2026 (play-by-play coverage).
A question anchored on a player whose career began before 1999 says "since 1999"
in the prompt; otherwise the anchor's whole career is covered and the prompt is
unscoped.
"""
from __future__ import annotations

from collections import defaultdict
from itertools import combinations

from ..core import Answer, Ctx, QuestionDraft, family
from ._common import ensure, full_career, known, num, plural, sal, short, span


def _scope(ctx: Ctx, pid: str) -> tuple[str, int]:
    """(" since 1999" or "", quality penalty) for a question anchored on pid."""
    return ("", 0) if full_career(ctx, pid) else (" since 1999", 8)


def _note(a: int, b: int) -> str:
    return f"Regular season and playoffs, {a}-{b}" if a != b else f"Regular season and playoffs, {a}"


def _fame_quality(volume: float, tiers: list[tuple[float, int]]) -> int:
    for thr, q in tiers:
        if volume >= thr:
            return q
    return tiers[-1][1]


def _links(ctx: Ctx, sql: str) -> dict[str, dict[str, dict]]:
    """anchor -> partner -> {n, a, b} from rows (anchor, partner, season, w)."""
    out: dict[str, dict[str, dict]] = defaultdict(dict)
    for anchor, partner, season, w in ctx.con.execute(sql).fetchall():
        if not known(ctx, anchor) or not known(ctx, partner) or anchor == partner:
            continue
        d = out[anchor].setdefault(partner, {"n": 0.0, "a": season, "b": season})
        d["n"] += float(w)
        d["a"], d["b"] = min(d["a"], season), max(d["b"], season)
    return out


def _span_of(partners: dict[str, dict]) -> tuple[int, int]:
    return min(d["a"] for d in partners.values()), max(d["b"] for d in partners.values())


# ---------------------------------------------------------------------------
# Touchdown passes
# ---------------------------------------------------------------------------


@family("td-from-qb")
def td_from_qb(ctx: Ctx):
    ensure(ctx, "x_tdp")
    links = _links(ctx, "SELECT passer, scorer, season, 1.0 FROM x_tdp")
    for qb, recs in links.items():
        if ctx.players[qb]["pos"] != "QB":
            continue
        tds = sum(d["n"] for d in recs.values())
        scope, pen = _scope(ctx, qb)
        if len(recs) < (12 if not scope else 15) or (scope and tds < 60):
            continue
        a, b = _span_of(recs)
        nm, sn = ctx.name(qb), short(ctx, qb)
        q = _fame_quality(tds, [(300, 92), (200, 89), (120, 85), (70, 78), (35, 72), (0, 66)]) - pen
        yield QuestionDraft(
            id=f"td-from-qb:{qb}",
            prompt=f"Name a player who caught a touchdown pass from {nm}{scope}.",
            note=_note(a, b),
            family="td-from-qb",
            category="connections",
            answers=[
                Answer(r, f"{plural(int(d['n']), 'TD catch', 'TD catches')} from {sn}", sal(d["n"], 4))
                for r, d in recs.items()
            ],
            base_quality=q,
        )


@family("td-to-receiver")
def td_to_receiver(ctx: Ctx):
    ensure(ctx, "x_tdp")
    links = _links(ctx, "SELECT scorer, passer, season, 1.0 FROM x_tdp")
    for rec, qbs in links.items():
        scope, pen = _scope(ctx, rec)
        tds = sum(d["n"] for d in qbs.values())
        if len(qbs) < 6 or tds < 25:
            continue
        a, b = _span_of(qbs)
        nm, sn = ctx.name(rec), short(ctx, rec)
        q = _fame_quality(tds, [(100, 88), (70, 85), (50, 80), (35, 74), (0, 68)]) - pen
        yield QuestionDraft(
            id=f"td-to-receiver:{rec}",
            prompt=f"Name a player who threw a touchdown pass to {nm}{scope}.",
            note=_note(a, b),
            family="td-to-receiver",
            category="connections",
            answers=[
                Answer(p, f"{plural(int(d['n']), 'TD pass', 'TD passes')} to {sn}", sal(d["n"], 4))
                for p, d in qbs.items()
            ],
            base_quality=q,
        )


# Famous quarterback pairs for "caught a TD pass from both X and Y" (sets are computed, the pairs curated).
_PAIR_NAMES = [
    ("Tom Brady", "Peyton Manning"), ("Peyton Manning", "Eli Manning"), ("Tom Brady", "Drew Brees"),
    ("Aaron Rodgers", "Brett Favre"), ("Tom Brady", "Aaron Rodgers"), ("Drew Brees", "Philip Rivers"),
    ("Tom Brady", "Patrick Mahomes"), ("Peyton Manning", "Andrew Luck"), ("Tom Brady", "Josh Allen"),
    ("Aaron Rodgers", "Matthew Stafford"), ("Russell Wilson", "Peyton Manning"),
    ("Ben Roethlisberger", "Tom Brady"), ("Eli Manning", "Tom Brady"), ("Matt Ryan", "Drew Brees"),
    ("Patrick Mahomes", "Alex Smith"), ("Joe Flacco", "Lamar Jackson"), ("Kirk Cousins", "Aaron Rodgers"),
    ("Philip Rivers", "Justin Herbert"), ("Matthew Stafford", "Jared Goff"), ("Brett Favre", "Peyton Manning"),
    ("Tony Romo", "Dak Prescott"), ("Jay Cutler", "Kyle Orton"), ("Carson Palmer", "Andy Dalton"),
    ("Donovan McNabb", "Michael Vick"), ("Russell Wilson", "Geno Smith"), ("Cam Newton", "Tom Brady"),
]


@family("td-from-both-qbs")
def td_from_both(ctx: Ctx):
    ensure(ctx, "x_tdp")
    links = _links(ctx, "SELECT passer, scorer, season, 1.0 FROM x_tdp")
    res = ctx.resolver
    seen = set()
    for n1, n2 in _PAIR_NAMES:
        p1 = res.find(n1, pos="QB", strict=False)
        p2 = res.find(n2, pos="QB", strict=False)
        if not p1 or not p2 or p1 not in links or p2 not in links:
            continue
        p1, p2 = sorted((p1, p2), key=lambda p: int(p) if p.isdigit() else 0)
        if (p1, p2) in seen:
            continue
        seen.add((p1, p2))
        both = set(links[p1]) & set(links[p2])
        if len(both) < 5:
            continue
        scope = "" if full_career(ctx, p1) and full_career(ctx, p2) else " since 1999"
        allrec = list(links[p1].values()) + list(links[p2].values())
        a, b = min(d["a"] for d in allrec), max(d["b"] for d in allrec)
        s1, s2 = short(ctx, p1), short(ctx, p2)
        if s1 == s2:  # Peyton and Eli
            s1, s2 = ctx.name(p1).split()[0], ctx.name(p2).split()[0]
        yield QuestionDraft(
            id=f"td-from-both-qbs:{p1}:{p2}",
            prompt=f"Name a player who caught touchdown passes from both {ctx.name(p1)} and {ctx.name(p2)}{scope}.",
            note=_note(a, b),
            family="td-from-both-qbs",
            category="connections",
            answers=[
                Answer(r, f"{int(links[p1][r]['n'])} from {s1}, {int(links[p2][r]['n'])} from {s2}",
                       sal(min(links[p1][r]["n"], links[p2][r]["n"]), 2))
                for r in both
            ],
            base_quality=80 - (6 if scope else 0),
        )


# ---------------------------------------------------------------------------
# Defense against a quarterback
# ---------------------------------------------------------------------------


@family("intercepted-qb")
def intercepted_qb(ctx: Ctx):
    ensure(ctx, "x_int")
    links = _links(ctx, "SELECT passer, picker, season, 1.0 FROM x_int")
    for qb, picks in links.items():
        if ctx.players[qb]["pos"] != "QB":
            continue
        n_int = sum(d["n"] for d in picks.values())
        scope, pen = _scope(ctx, qb)
        if len(picks) < 20 or (scope and n_int < 60):
            continue
        a, b = _span_of(picks)
        nm, sn = ctx.name(qb), short(ctx, qb)
        q = _fame_quality(n_int, [(150, 84), (100, 80), (60, 74), (0, 66)]) - pen
        yield QuestionDraft(
            id=f"intercepted-qb:{qb}",
            prompt=f"Name a player who intercepted a pass from {nm}{scope}.",
            note=_note(a, b),
            family="intercepted-qb",
            category="connections",
            answers=[
                Answer(p, f"{plural(int(d['n']), 'INT')} of {sn}", sal(d["n"], 1.5))
                for p, d in picks.items()
            ],
            base_quality=q,
        )


@family("sacked-qb")
def sacked_qb(ctx: Ctx):
    ensure(ctx, "x_sack")
    links = _links(ctx, "SELECT qb, who, season, w FROM x_sack")
    for qb, sackers in links.items():
        if ctx.players[qb]["pos"] != "QB":
            continue
        total = sum(d["n"] for d in sackers.values())
        scope, pen = _scope(ctx, qb)
        if len(sackers) < 25 or (scope and total < 150):
            continue
        a, b = _span_of(sackers)
        nm, sn = ctx.name(qb), short(ctx, qb)
        q = _fame_quality(total, [(350, 84), (250, 80), (150, 74), (0, 66)]) - pen
        yield QuestionDraft(
            id=f"sacked-qb:{qb}",
            prompt=f"Name a player who sacked {nm}{scope}.",
            note=_note(a, b) + "; half sacks count",
            family="sacked-qb",
            category="connections",
            answers=[
                Answer(p, f"{num(d['n'])} {'sack' if d['n'] == 1 else 'sacks'} of {sn}", sal(d["n"], 1.5))
                for p, d in sackers.items()
            ],
            base_quality=q,
        )


@family("pick-six-of-qb")
def pick_six_of_qb(ctx: Ctx):
    ensure(ctx, "x_int")
    links = _links(ctx, "SELECT passer, picker, season, 1.0 FROM x_int WHERE ret_td = 1 AND scorer = picker")
    for qb, picks in links.items():
        if ctx.players[qb]["pos"] != "QB" or len(picks) < 7:
            continue
        scope, pen = _scope(ctx, qb)
        a, b = _span_of(picks)
        nm = ctx.name(qb)
        yield QuestionDraft(
            id=f"pick-six-of-qb:{qb}",
            prompt=f"Name a player who returned a {nm} interception for a touchdown{scope}.",
            note=_note(a, b),
            family="pick-six-of-qb",
            category="connections",
            answers=[
                Answer(p, ", ".join(str(s) for s in [d["a"]] + ([d["b"]] if d["b"] != d["a"] else []))
                       if d["n"] <= 2 else f"{int(d['n'])} pick-sixes", sal(d["n"], 1))
                for p, d in picks.items()
            ],
            base_quality=70 - pen,
        )


@family("threw-int-to")
def threw_int_to(ctx: Ctx):
    """Quarterbacks who threw an interception to a ball-hawking defender."""
    ensure(ctx, "x_int")
    links = _links(ctx, "SELECT picker, passer, season, 1.0 FROM x_int")
    for dfn, qbs in links.items():
        n_int = sum(d["n"] for d in qbs.values())
        scope, pen = _scope(ctx, dfn)
        if len(qbs) < 15 or n_int < 25:
            continue
        a, b = _span_of(qbs)
        sn = short(ctx, dfn)
        yield QuestionDraft(
            id=f"threw-int-to:{dfn}",
            prompt=f"Name a player who threw an interception to {ctx.name(dfn)}{scope}.",
            note=_note(a, b),
            family="threw-int-to",
            category="connections",
            answers=[Answer(p, f"{plural(int(d['n']), 'INT')} to {sn}", sal(d["n"], 1.5)) for p, d in qbs.items()],
            base_quality=_fame_quality(n_int, [(50, 80), (35, 76), (0, 70)]) - pen,
        )


@family("sacked-by")
def sacked_by(ctx: Ctx):
    """Passers (nearly always quarterbacks) sacked by a star pass rusher (half sacks count)."""
    ensure(ctx, "x_sack")
    links = _links(ctx, "SELECT who, qb, season, w FROM x_sack")
    for rusher, qbs in links.items():
        total = sum(d["n"] for d in qbs.values())
        scope, pen = _scope(ctx, rusher)
        if total < 60 or len(qbs) < 25:
            continue
        a, b = _span_of(qbs)
        sn = short(ctx, rusher)
        yield QuestionDraft(
            id=f"sacked-by:{rusher}",
            prompt=f"Name a player who was sacked by {ctx.name(rusher)}{scope}.",
            note=_note(a, b) + "; half sacks count",
            family="sacked-by",
            category="connections",
            answers=[Answer(p, f"{num(d['n'])} {'sack' if d['n'] == 1 else 'sacks'} by {sn}", sal(d["n"], 1.5))
                     for p, d in qbs.items()],
            base_quality=_fame_quality(total, [(120, 82), (90, 78), (0, 72)]) - pen,
        )

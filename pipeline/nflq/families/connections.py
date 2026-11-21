"""Player-to-player connections from play-by-play: TD passes, interceptions, sacks.

Counts are regular season and playoffs. The play-by-play misses three
regular-season games of 1999-2000 (core.MISSING_STATS_GAMES), so a question is
unscoped only when every game of the anchor's career is present
(_common.stats_complete: then every play the anchor was part of is counted, so
the set is exact whoever is on the other side of the play). Any other anchor
gets the scoped form: the prompt says "since 2001" and only plays from
FIRST_COMPLETE_STATS_SEASON on count, thresholds included.
"""
from __future__ import annotations

from collections import defaultdict
from itertools import combinations

from ..core import FIRST_COMPLETE_STATS_SEASON, Answer, Ctx, QuestionDraft, family
from ._common import SINCE, anchor_name, sentence, ensure, fame_z, known, num, plural, sal, season_span, short, span, stats_complete

SCOPE_PENALTY = 8  # quality penalty of the scoped form

# Defender-anchored questions (answer: "a quarterback") are fine now and then but never marquee:
# only defenders with a real body of work qualify (about 35 pass rushers, about 28 ball hawks),
# and their base quality stays below the quarterback- and receiver-anchored families.
SACKED_BY_MIN, SACKED_BY_MIN_QBS = 90, 40  # sacks (half sacks count), different passers sacked
THREW_INT_TO_MIN, THREW_INT_TO_MIN_QBS = 34, 20  # interceptions, different passers intercepted


def _anchored(ctx: Ctx, sql: str):
    """Yield (anchor, partners, scope, penalty) for every anchor in rows (anchor, partner, season, w).

    Complete anchors get all their plays and scope ""; the others get only plays from
    FIRST_COMPLETE_STATS_SEASON on and scope " since 2001" (skipped when they have none).
    """
    full = _links(ctx, sql)
    recent = _links(ctx, sql, since=FIRST_COMPLETE_STATS_SEASON)
    for anchor, partners in full.items():
        if stats_complete(ctx, anchor):
            yield anchor, partners, "", 0
        elif anchor in recent:
            yield anchor, recent[anchor], f" {SINCE}", SCOPE_PENALTY


def _note(ctx: Ctx, a: int, b: int) -> str:
    return f"Regular season and playoffs, {season_span(ctx, a, b)}"


def _fame_quality(volume: float, tiers: list[tuple[float, int]]) -> int:
    for thr, q in tiers:
        if volume >= thr:
            return q
    return tiers[-1][1]


def _links(ctx: Ctx, sql: str, since: int | None = None) -> dict[str, dict[str, dict]]:
    """anchor -> partner -> {n, a, b} from rows (anchor, partner, season, w); seasons >= since only."""
    out: dict[str, dict[str, dict]] = defaultdict(dict)
    if since is not None:
        sql = f"SELECT * FROM ({sql}) WHERE season >= {int(since)}"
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
    for qb, recs, scope, pen in _anchored(ctx, "SELECT passer, scorer, season, 1.0 FROM x_tdp"):
        if ctx.players[qb]["pos"] != "QB":
            continue
        tds = sum(d["n"] for d in recs.values())
        if len(recs) < (12 if not scope else 15) or (scope and tds < 60):
            continue
        a, b = _span_of(recs)
        nm, sn = anchor_name(ctx, qb), short(ctx, qb)
        q = _fame_quality(tds, [(300, 92), (200, 89), (120, 85), (70, 78), (35, 72), (0, 66)]) - pen
        yield QuestionDraft(
            id=f"td-from-qb:{qb}",
            prompt=sentence(f"Name a player who caught a touchdown pass from {nm}{scope}"),
            note=_note(ctx, a, b),
            family="td-from-qb",
            anchor=qb,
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
    for rec, qbs, scope, pen in _anchored(ctx, "SELECT scorer, passer, season, 1.0 FROM x_tdp"):
        tds = sum(d["n"] for d in qbs.values())
        if len(qbs) < 6 or tds < 25:
            continue
        a, b = _span_of(qbs)
        nm, sn = anchor_name(ctx, rec), short(ctx, rec)
        q = _fame_quality(tds, [(100, 88), (70, 85), (50, 80), (35, 74), (0, 68)]) - pen
        yield QuestionDraft(
            id=f"td-to-receiver:{rec}",
            prompt=sentence(f"Name a player who threw a touchdown pass to {nm}{scope}"),
            note=_note(ctx, a, b),
            family="td-to-receiver",
            anchor=rec,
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
    sql = "SELECT passer, scorer, season, 1.0 FROM x_tdp"
    full = _links(ctx, sql)
    recent = _links(ctx, sql, since=FIRST_COMPLETE_STATS_SEASON)
    res = ctx.resolver
    seen = set()
    for n1, n2 in _PAIR_NAMES:
        p1 = res.find(n1, pos="QB", strict=False)
        p2 = res.find(n2, pos="QB", strict=False)
        if not p1 or not p2:
            continue
        p1, p2 = sorted((p1, p2), key=lambda p: int(p) if p.isdigit() else 0)
        if (p1, p2) in seen:
            continue
        seen.add((p1, p2))
        # both quarterbacks complete: all their plays; otherwise both counted from 2001
        complete = stats_complete(ctx, p1) and stats_complete(ctx, p2)
        links, scope = (full, "") if complete else (recent, f" {SINCE}")
        if p1 not in links or p2 not in links:
            continue
        both = set(links[p1]) & set(links[p2])
        if len(both) < 5:
            continue
        allrec = list(links[p1].values()) + list(links[p2].values())
        a, b = min(d["a"] for d in allrec), max(d["b"] for d in allrec)
        s1, s2 = short(ctx, p1), short(ctx, p2)
        if s1 == s2:  # Peyton and Eli
            s1, s2 = ctx.name(p1).split()[0], ctx.name(p2).split()[0]
        yield QuestionDraft(
            id=f"td-from-both-qbs:{p1}:{p2}",
            prompt=sentence(f"Name a player who caught touchdown passes from both {anchor_name(ctx, p1)} and {anchor_name(ctx, p2)}{scope}"),
            note=_note(ctx, a, b),
            family="td-from-both-qbs",
            anchor=min((p1, p2), key=lambda p: (fame_z(ctx, p) or 0.0, p)),  # the less famous one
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
    for qb, picks, scope, pen in _anchored(ctx, "SELECT passer, picker, season, 1.0 FROM x_int"):
        if ctx.players[qb]["pos"] != "QB":
            continue
        n_int = sum(d["n"] for d in picks.values())
        if len(picks) < 20 or n_int < (60 if scope else 35):
            continue
        a, b = _span_of(picks)
        nm, sn = anchor_name(ctx, qb), short(ctx, qb)
        q = _fame_quality(n_int, [(150, 84), (100, 80), (60, 74), (0, 66)]) - pen
        yield QuestionDraft(
            id=f"intercepted-qb:{qb}",
            prompt=sentence(f"Name a player who intercepted a pass from {nm}{scope}"),
            note=_note(ctx, a, b),
            family="intercepted-qb",
            anchor=qb,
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
    for qb, sackers, scope, pen in _anchored(ctx, "SELECT qb, who, season, w FROM x_sack"):
        if ctx.players[qb]["pos"] != "QB":
            continue
        total = sum(d["n"] for d in sackers.values())
        if len(sackers) < 30 or total < (150 if scope else 100):
            continue
        a, b = _span_of(sackers)
        nm, sn = anchor_name(ctx, qb), short(ctx, qb)
        q = _fame_quality(total, [(350, 84), (250, 80), (150, 74), (0, 66)]) - pen
        yield QuestionDraft(
            id=f"sacked-qb:{qb}",
            prompt=sentence(f"Name a player who sacked {nm}{scope}"),
            note=_note(ctx, a, b) + "; half sacks count",
            family="sacked-qb",
            anchor=qb,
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
    sql = "SELECT passer, picker, season, 1.0 FROM x_int WHERE ret_td = 1 AND scorer = picker"
    for qb, picks, scope, pen in _anchored(ctx, sql):
        if ctx.players[qb]["pos"] != "QB" or len(picks) < 7:
            continue
        a, b = _span_of(picks)
        nm = anchor_name(ctx, qb)
        yield QuestionDraft(
            id=f"pick-six-of-qb:{qb}",
            prompt=sentence(f"Name a player who returned a {nm} interception for a touchdown{scope}"),
            note=_note(ctx, a, b),
            family="pick-six-of-qb",
            anchor=qb,
            category="connections",
            answers=[
                Answer(p, str(d["a"]) if d["n"] == 1 else f"{int(d['n'])} pick-sixes, {span(d['a'], d['b'])}",
                       sal(d["n"], 1))
                for p, d in picks.items()
            ],
            base_quality=70 - pen,
        )


@family("threw-int-to")
def threw_int_to(ctx: Ctx):
    """Quarterbacks who threw an interception to a ball-hawking defender."""
    ensure(ctx, "x_int")
    for dfn, qbs, scope, pen in _anchored(ctx, "SELECT picker, passer, season, 1.0 FROM x_int"):
        n_int = sum(d["n"] for d in qbs.values())
        if len(qbs) < THREW_INT_TO_MIN_QBS or n_int < THREW_INT_TO_MIN:
            continue
        a, b = _span_of(qbs)
        sn = short(ctx, dfn)
        yield QuestionDraft(
            id=f"threw-int-to:{dfn}",
            prompt=sentence(f"Name a player who threw an interception to {anchor_name(ctx, dfn)}{scope}"),
            note=_note(ctx, a, b),
            family="threw-int-to",
            anchor=dfn,
            category="connections",
            answers=[Answer(p, f"{plural(int(d['n']), 'INT')} to {sn}", sal(d["n"], 1.5)) for p, d in qbs.items()],
            base_quality=_fame_quality(n_int, [(50, 76), (40, 74), (0, 72)]) - pen,
        )


@family("sacked-by")
def sacked_by(ctx: Ctx):
    """Passers (nearly always quarterbacks) sacked by a star pass rusher (half sacks count)."""
    ensure(ctx, "x_sack")
    for rusher, qbs, scope, pen in _anchored(ctx, "SELECT who, qb, season, w FROM x_sack"):
        total = sum(d["n"] for d in qbs.values())
        if total < SACKED_BY_MIN or len(qbs) < SACKED_BY_MIN_QBS:
            continue
        a, b = _span_of(qbs)
        sn = short(ctx, rusher)
        yield QuestionDraft(
            id=f"sacked-by:{rusher}",
            prompt=sentence(f"Name a player who was sacked by {anchor_name(ctx, rusher)}{scope}"),
            note=_note(ctx, a, b) + "; half sacks count",
            family="sacked-by",
            anchor=rusher,
            category="connections",
            answers=[Answer(p, f"{num(d['n'])} {'sack' if d['n'] == 1 else 'sacks'} by {sn}", sal(d["n"], 1.5))
                     for p, d in qbs.items()],
            base_quality=_fame_quality(total, [(130, 76), (110, 74), (0, 72)]) - pen,
        )

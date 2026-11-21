"""Jersey number questions, 2000-2026.

Families
  team-jersey      "Name a player who has worn No. 12 for the Patriots since 2000."
  position-jersey  "Name a quarterback who has worn No. 7 since 2000."

Numbers come from the season roster (reliable from 1996; we use 2000+) and only
count for seasons in which the player played for that team under the
nflq.membership rule (a game, or a game-day roster spot), so practice-squad,
offseason and reserve-list-only numbers (a season on injured reserve without
dressing) never count.
"""
from __future__ import annotations

from collections import defaultdict

from ..core import Answer, Ctx, QuestionDraft, family
from ..membership import COUNTS, GROUPS, clamp, fmt_years, membership, stint
from .team_rosters import the_team

NOTE = ("Seasons 2000-2026, number as listed on that season's roster. Only seasons that count as playing for "
        f"the team: {COUNTS}.")


def _probowls(ctx: Ctx) -> dict[str, int]:
    return {r["pid"]: r["pb"] for r in ctx.q(
        "SELECT pid, max(coalesce(probowls, 0)) AS pb FROM draft WHERE pid IS NOT NULL GROUP BY pid")}


@family("team-jersey")
def team_jersey(ctx: Ctx):
    m = membership(ctx)
    pb = _probowls(ctx)
    acc: dict[tuple[str, int], dict[str, list[int]]] = defaultdict(lambda: defaultdict(list))
    for r in m.rows:
        if r["jersey"]:
            acc[(r["fr"], r["jersey"])][r["pid"]].append(r["season"])
    for (fr, num), players in sorted(acc.items()):
        if len(players) < 8:
            continue
        stars = [p for p, s in players.items() if pb.get(p, 0) >= 1 and len(s) >= 2]
        long_timers = [p for p, s in players.items() if len(s) >= 4]
        if len(set(stars) | set(long_timers)) < 2 or not stars:
            continue
        answers = [Answer(p, fmt_years(s), clamp(0.3 + 0.35 * len(s))) for p, s in players.items()]
        q = 50 + min(14, 4 * len(stars))
        yield QuestionDraft(
            id=f"team-jersey:{fr.lower()}:{num}",
            prompt=f"Name a player who has worn No. {num} for {the_team(fr)} since 2000.",
            note=NOTE,
            family="team-jersey",
            category="teams",
            answers=answers,
            base_quality=q,
        )


# Position groups worth asking league-wide, with the base quality of the question.
_POS_Q = {"QB": 66, "RB": 54, "WR": 54, "TE": 50, "LB": 46, "DB": 46, "DL": 44, "KP": 46}


@family("position-jersey")
def position_jersey(ctx: Ctx):
    m = membership(ctx)
    acc: dict[tuple[str, int], dict[str, list[tuple[str, int]]]] = defaultdict(lambda: defaultdict(list))
    for r in m.rows:
        if r["jersey"] and r["grp"] in _POS_Q:
            acc[(r["grp"], r["jersey"])][r["pid"]].append((r["fr"], r["season"]))
    for (grp, num), players in sorted(acc.items()):
        if not 8 <= len(players) <= 400:
            continue
        answers = []
        for p, stints in players.items():
            by_team: dict[str, list[int]] = defaultdict(list)
            for fr, s in stints:
                by_team[fr].append(s)
            order = sorted(by_team, key=lambda f: min(by_team[f]))
            detail = ", ".join(stint(fr, by_team[fr]) for fr in order)
            answers.append(Answer(p, detail, clamp(0.3 + 0.3 * len(stints))))
        sing = GROUPS[grp][0]
        art = "an" if sing[0] in "aeiou" else "a"
        yield QuestionDraft(
            id=f"position-jersey:{grp.lower()}:{num}",
            prompt=f"Name {art} {sing} who has worn No. {num} since 2000.",
            note=NOTE + " Position as listed that season.",
            family="position-jersey",
            category="teams",
            answers=answers,
            base_quality=_POS_Q[grp] - (6 if len(players) > 150 else 0),
        )

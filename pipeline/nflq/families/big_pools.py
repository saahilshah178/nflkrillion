"""Wide-open questions with hundreds or thousands of right answers.

Families
  league-feats      league-wide feats since 2001: scored a touchdown, caught a touchdown pass, ran
                    for a touchdown, recorded a sack, intercepted a pass (1,000-3,600 answers each)
  division-roster   played for a team in a division since 2000 (~2,700-3,000 answers each)
  team-roster       played for a franchise since 2000 (~600-950 answers each)
  first-round-all   drafted in the first round since 1980 (~1,400) and in each decade (~250-320)

These are the questions where knowing deep cuts pays the most: almost any fan can name someone,
and there are hundreds of names nobody else will think of. Questions with 1,000 or more answers
also get a Hail Mary (`nflq.build`, HAIL_MARY_MIN_ANSWERS): one secret answer worth a touchdown.

Scopes follow the conventions of the families they extend: pbp-based feats count 2001 on (SINCE,
regular season and playoffs, `_common.stats_span`), team membership follows nflq.membership
(2000 on), draft questions use `draft_picks.draft_rows` and are skipped when a pick in scope has
no player id (`draft_picks._complete`).
"""
from __future__ import annotations

from collections import defaultdict

from ..core import FIRST_COMPLETE_STATS_SEASON, Answer, Ctx, QuestionDraft, family
from ..membership import COUNTS, clamp, membership, stint
from ..teams import TEAMS
from ._common import SINCE, ensure, known, plural, sal, span, stats_span
from .draft_picks import DECADES, _complete, _pick_detail, _pick_salience, draft_rows
from .team_rosters import the_team

# ---------------------------------------------------------------------------
# League-wide feats since 2001
# ---------------------------------------------------------------------------

# key: (scratch table, SQL giving pid / amount / first / last season, prompt, unit, salience ref, base quality)
_FEATS: dict[str, tuple[str, str, str, tuple[str, str], float, int]] = {
    "td": (
        "x_td",
        "SELECT scorer AS pid, count(*) AS n, min(season) AS a, max(season) AS b FROM x_td "
        "WHERE season >= {first} AND scorer IS NOT NULL GROUP BY 1",
        f"Name a player who scored a touchdown {SINCE}.",
        ("TD", "TDs"), 8.0, 86,
    ),
    "rec-td": (
        "x_td",
        "SELECT scorer AS pid, count(*) AS n, min(season) AS a, max(season) AS b FROM x_td "
        "WHERE season >= {first} AND kind = 'pass' AND scorer IS NOT NULL GROUP BY 1",
        f"Name a player who caught a touchdown pass {SINCE}.",
        ("TD catch", "TD catches"), 6.0, 86,
    ),
    "rush-td": (
        "x_td",
        "SELECT scorer AS pid, count(*) AS n, min(season) AS a, max(season) AS b FROM x_td "
        "WHERE season >= {first} AND kind = 'rush' AND scorer IS NOT NULL GROUP BY 1",
        f"Name a player who ran for a touchdown {SINCE}.",
        ("rushing TD", "rushing TDs"), 6.0, 84,
    ),
    "sack": (
        "x_sack",
        "SELECT who AS pid, sum(w) AS n, min(season) AS a, max(season) AS b FROM x_sack "
        "WHERE season >= {first} AND who IS NOT NULL GROUP BY 1",
        f"Name a player who recorded a sack {SINCE}.",
        ("sack", "sacks"), 8.0, 84,
    ),
    "int": (
        "x_int",
        "SELECT picker AS pid, count(*) AS n, min(season) AS a, max(season) AS b FROM x_int "
        "WHERE season >= {first} AND picker IS NOT NULL GROUP BY 1",
        f"Name a player who intercepted a pass {SINCE}.",
        ("interception", "interceptions"), 4.0, 84,
    ),
}


@family("league-feats")
def league_feats(ctx: Ctx):
    note = f"Regular season and playoffs, {stats_span(ctx)}"
    for key, (table, sql, prompt, (one, many), ref, q) in _FEATS.items():
        ensure(ctx, table)
        answers = []
        for r in ctx.q(sql.format(first=FIRST_COMPLETE_STATS_SEASON)):
            if not known(ctx, r["pid"]):
                continue
            n = float(r["n"])
            answers.append(Answer(r["pid"], f"{plural(n, one, many)}, {span(r['a'], r['b'])}",
                                  sal(n, ref, lo=0.3, hi=4.0)))
        yield QuestionDraft(
            id=f"league-feats:{key}:since2001",
            prompt=prompt,
            note=note,
            family="league-feats",
            category="stats",
            answers=answers,
            base_quality=q,
        )


# ---------------------------------------------------------------------------
# Played for a team / a division since 2000
# ---------------------------------------------------------------------------

ROSTER_NOTE = f"Seasons 2000-2026. Counts {COUNTS}."


@family("team-roster")
def team_roster(ctx: Ctx):
    m = membership(ctx)
    by_team: dict[str, dict[str, list[int]]] = defaultdict(dict)
    for pid, teams in m.by_player.items():
        for fr, seasons in teams.items():
            by_team[fr][pid] = seasons
    for fr in sorted(TEAMS):
        answers = [Answer(pid, stint(fr, seasons), clamp(0.3 + 0.4 * len(seasons)))
                   for pid, seasons in by_team.get(fr, {}).items()]
        yield QuestionDraft(
            id=f"team-roster:{fr.lower()}:since2000",
            prompt=f"Name a player who has played for {the_team(fr)} since 2000.",
            note=ROSTER_NOTE,
            family="team-roster",
            category="teams",
            answers=answers,
            base_quality=80,
        )


def _division(fr: str) -> str:
    conf, div = TEAMS[fr][2], TEAMS[fr][3]
    return f"{conf} {div}"


@family("division-roster")
def division_roster(ctx: Ctx):
    m = membership(ctx)
    divisions = sorted({_division(fr) for fr in TEAMS})
    for div in divisions:
        members = sorted(fr for fr in TEAMS if _division(fr) == div)
        answers = []
        for pid, teams in m.by_player.items():
            mine = [(seasons[0], fr) for fr, seasons in teams.items() if fr in members]
            if not mine:
                continue
            mine.sort()
            seasons = sum(len(teams[fr]) for _, fr in mine)
            answers.append(Answer(pid, ", ".join(stint(fr, teams[fr]) for _, fr in mine),
                                  clamp(0.3 + 0.3 * seasons)))
        art = "an" if div[0] in "AEIOU" else "a"
        names = ", ".join(the_team(fr).removeprefix("the ") for fr in members)
        yield QuestionDraft(
            id=f"division-roster:{div.lower().replace(' ', '-')}:since2000",
            prompt=f"Name a player who has played for {art} {div} team since 2000.",
            note=f"Today's {div}: {names}. {ROSTER_NOTE}",
            family="division-roster",
            category="teams",
            answers=answers,
            base_quality=78,
        )


# ---------------------------------------------------------------------------
# First-round picks, every position
# ---------------------------------------------------------------------------


@family("first-round-all")
def first_round_all(ctx: Ctx):
    rows = [r for r in draft_rows(ctx) if r["round"] == 1]
    scopes = [("since1980", 1980, 2026, "since 1980", 82)]
    scopes += [(k, lo, hi, phrase, 74) for k, (lo, hi, phrase) in DECADES.items()]
    for key, lo, hi, phrase, q in scopes:
        scope = [r for r in rows if lo <= r["season"] <= hi]
        if not _complete(scope):
            continue
        answers, seen = [], set()
        for r in sorted(scope, key=lambda r: (r["season"], r["pick"])):
            if r["pid"] and r["pid"] not in seen:  # a player picked twice keeps his first pick
                seen.add(r["pid"])
                answers.append(Answer(r["pid"], _pick_detail(r), _pick_salience(r)))
        yield QuestionDraft(
            id=f"first-round-all:{key}",
            prompt=f"Name a player drafted in the first round {phrase}.",
            note=f"Drafts {lo}-{hi}, every position.",
            family="first-round-all",
            category="draft",
            answers=answers,
            base_quality=q,
        )


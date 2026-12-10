"""Wide-open questions with hundreds or thousands of right answers.

Families
  league-feats      league-wide feats since 2001: scored a touchdown, caught a touchdown pass, ran
                    for a touchdown, recorded a sack, intercepted a pass (1,000-3,600 answers each)
  division-roster   played for a team in a division since 2000 (~2,700-3,000 answers each)
  team-roster       played for a franchise since 2000 (~600-950 answers each)
  first-round-all   drafted in the first round since 1980 (~1,400) and in each decade (~250-320)
  division-era      played for a team in a division in the 2000s / 2010s / 2020s (~950-1,300)
  conference-era    played for an AFC / NFC team in each decade (~3,100-3,800)
  league-era        played in the NFL in the 2000s / 2010s / 2020s (~4,800-6,000)
  position-pool     played a position since 2000 (~1,300-2,500), and in a decade where that
                    tops 1,000 (defensive backs in the 2010s)
  feats-era         league-wide feats in the 2010s and the 2020s, plus caught a pass and carried
                    the ball since 2001 (~1,000-3,200)
  draft-round       drafted in round 2, 3, ... 7 since 1980 (~1,400-1,550), drafted in a decade
  current-pool      every current player (~2,100) and current players with two or more teams
  name-pool         played since 2000 and the first / last name starts with a letter (~1,000-1,900)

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

from ..core import CURRENT_SEASON, FIRST_COMPLETE_STATS_SEASON, Answer, Ctx, QuestionDraft, family
from ..membership import COUNTS, GROUPS, clamp, membership, stint
from ..teams import TEAMS
from ._common import SINCE, ensure, known, plural, sal, span, stats_span
from .careers import _current, _teams_detail, current_note
from .draft_picks import DECADES, _complete, _pick_detail, _pick_salience, draft_rows
from .names import split_name
from .team_rosters import the_team

# A big pool of names is the point of these families: a split that falls short is not asked
# (team-roster and the full-span lists above stand on their own at 600+).
BIG = 1000
ERAS: dict[str, tuple[int, int, str, str]] = {
    # key: (first, last, phrase, note)
    "2000s": (2000, 2009, "in the 2000s", "Seasons 2000-2009"),
    "2010s": (2010, 2019, "in the 2010s", "Seasons 2010-2019"),
    "2020s": (2020, 2026, "in the 2020s", "Seasons 2020-2026 (2026 in progress)"),
}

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
        art = "an"  # "an AFC ...", "an NFC ..."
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



# ---------------------------------------------------------------------------
# Membership pools by era: divisions, conferences, the whole league, positions
# ---------------------------------------------------------------------------


def _pool(m, keep) -> dict[str, dict[str, list[int]]]:
    """pid -> franchise -> seasons, for the membership rows `keep(row)` accepts."""
    out: dict[str, dict[str, list[int]]] = defaultdict(lambda: defaultdict(list))
    for r in m.rows:
        if keep(r):
            out[r["pid"]][r["fr"]].append(r["season"])
    return out


def _pool_answers(pool: dict[str, dict[str, list[int]]], per_season: float = 0.3) -> list[Answer]:
    answers = []
    for pid, teams in pool.items():
        order = sorted(teams, key=lambda fr: min(teams[fr]))
        seasons = len({s for ss in teams.values() for s in ss})
        detail = ", ".join(stint(fr, sorted(set(teams[fr]))) for fr in order[:4])
        if len(order) > 4:
            detail += f" +{len(order) - 4} more"
        answers.append(Answer(pid, detail, clamp(0.3 + per_season * seasons)))
    return answers


@family("division-era")
def division_era(ctx: Ctx):
    m = membership(ctx)
    for div in sorted({_division(fr) for fr in TEAMS}):
        members = sorted(fr for fr in TEAMS if _division(fr) == div)
        names = ", ".join(the_team(fr).removeprefix("the ") for fr in members)
        for era, (lo, hi, phrase, note) in ERAS.items():
            answers = _pool_answers(_pool(m, lambda r: r["fr"] in members and lo <= r["season"] <= hi), 0.45)
            if len(answers) < BIG:
                continue
            art = "an"  # "an AFC ...", "an NFC ..."
            yield QuestionDraft(
                id=f"division-era:{div.lower().replace(' ', '-')}:{era}",
                prompt=f"Name a player who played for {art} {div} team {phrase}.",
                note=f"Today's {div}: {names}. {note}. Counts {COUNTS}.",
                family="division-era", category="teams", answers=answers, base_quality=76,
            )


@family("conference-era")
def conference_era(ctx: Ctx):
    m = membership(ctx)
    for conf in ("AFC", "NFC"):
        for era, (lo, hi, phrase, note) in ERAS.items():
            answers = _pool_answers(_pool(m, lambda r: TEAMS[r["fr"]][2] == conf and lo <= r["season"] <= hi), 0.4)
            art = "an"  # "an AFC", "an NFC"
            yield QuestionDraft(
                id=f"conference-era:{conf.lower()}:{era}",
                prompt=f"Name a player who played for {art} {conf} team {phrase}.",
                note=f"{note}. Teams by today's conference. Counts {COUNTS}.",
                family="conference-era", category="teams", answers=answers, base_quality=74,
            )


@family("league-era")
def league_era(ctx: Ctx):
    m = membership(ctx)
    for era, (lo, hi, phrase, note) in ERAS.items():
        answers = _pool_answers(_pool(m, lambda r: lo <= r["season"] <= hi), 0.4)
        yield QuestionDraft(
            id=f"league-era:{era}",
            prompt=f"Name a player who played in the NFL {phrase}.",
            note=f"{note}. Counts {COUNTS}.",
            family="league-era", category="careers", answers=answers, base_quality=72,
        )


@family("position-pool")
def position_pool(ctx: Ctx):
    m = membership(ctx)
    scopes = [("since2000", 2000, 2026, "since 2000", "Seasons 2000-2026")]
    scopes += [(k, lo, hi, phrase, note) for k, (lo, hi, phrase, note) in ERAS.items()]
    for g, (sing, _plural) in GROUPS.items():
        for key, lo, hi, phrase, note in scopes:
            answers = _pool_answers(_pool(m, lambda r: r["grp"] == g and lo <= r["season"] <= hi), 0.4)
            if len(answers) < BIG:
                continue
            art = "an" if sing[0] in "aeiou" else "a"
            yield QuestionDraft(
                id=f"position-pool:{g.lower()}:{key}",
                prompt=f"Name {art} {sing} who played in the NFL {phrase}.",
                note=f"{note}. Position as listed on that season's roster. Counts {COUNTS}.",
                family="position-pool", category="teams", answers=answers,
                base_quality=78 if key == "since2000" else 72,
            )


# ---------------------------------------------------------------------------
# Feats by decade (stats complete from 2001, so the 2000s are left out)
# ---------------------------------------------------------------------------

_ERA_FEATS: dict[str, tuple[str | None, str, str, tuple[str, str], float]] = {
    # key: (scratch table, SQL with {lo} {hi}, prompt verb phrase, unit, salience ref)
    "td": ("x_td", "SELECT scorer AS pid, count(*) AS n, min(season) AS a, max(season) AS b FROM x_td "
           "WHERE season BETWEEN {lo} AND {hi} AND scorer IS NOT NULL GROUP BY 1",
           "scored a touchdown", ("TD", "TDs"), 6.0),
    "sack": ("x_sack", "SELECT who AS pid, sum(w) AS n, min(season) AS a, max(season) AS b FROM x_sack "
             "WHERE season BETWEEN {lo} AND {hi} AND who IS NOT NULL GROUP BY 1",
             "recorded a sack", ("sack", "sacks"), 6.0),
    "int": ("x_int", "SELECT picker AS pid, count(*) AS n, min(season) AS a, max(season) AS b FROM x_int "
            "WHERE season BETWEEN {lo} AND {hi} AND picker IS NOT NULL GROUP BY 1",
            "intercepted a pass", ("interception", "interceptions"), 3.0),
    "catch": (None, "SELECT pid, sum(receptions) AS n, min(season) AS a, max(season) AS b FROM stats_week "
              "WHERE season BETWEEN {lo} AND {hi} AND receptions > 0 AND pid IS NOT NULL GROUP BY 1",
              "caught a pass", ("catch", "catches"), 150.0),
    "carry": (None, "SELECT pid, sum(carries) AS n, min(season) AS a, max(season) AS b FROM stats_week "
              "WHERE season BETWEEN {lo} AND {hi} AND carries > 0 AND pid IS NOT NULL GROUP BY 1",
              "had a rushing attempt", ("carry", "carries"), 150.0),
}


def _feat_answers(ctx: Ctx, table: str | None, sql: str, lo: int, hi: int,
                  unit: tuple[str, str], ref: float) -> list[Answer]:
    if table:
        ensure(ctx, table)
    out = []
    for r in ctx.q(sql.format(lo=lo, hi=hi)):
        if known(ctx, r["pid"]):
            n = float(r["n"])
            out.append(Answer(r["pid"], f"{plural(n, *unit)}, {span(r['a'], r['b'])}", sal(n, ref, lo=0.3, hi=4.0)))
    return out


@family("feats-era")
def feats_era(ctx: Ctx):
    last = CURRENT_SEASON
    for era, (lo, hi, phrase, _note) in ERAS.items():
        if lo < FIRST_COMPLETE_STATS_SEASON:
            continue
        span_note = stats_span(ctx) if hi >= last else f"{lo}-{hi}"
        if hi >= last:
            span_note = span_note.replace(str(FIRST_COMPLETE_STATS_SEASON), str(lo), 1)
        for key, (table, sql, verb, unit, ref) in _ERA_FEATS.items():
            answers = _feat_answers(ctx, table, sql, lo, hi, unit, ref)
            if len(answers) < BIG:
                continue
            yield QuestionDraft(
                id=f"feats-era:{key}:{era}",
                prompt=f"Name a player who {verb} {phrase}.",
                note=f"Regular season and playoffs, {span_note}",
                family="feats-era", category="stats", answers=answers, base_quality=80,
            )
    for key in ("catch", "carry"):
        table, sql, verb, unit, ref = _ERA_FEATS[key]
        yield QuestionDraft(
            id=f"feats-era:{key}:since2001",
            prompt=f"Name a player who {verb} {SINCE}.",
            note=f"Regular season and playoffs, {stats_span(ctx)}",
            family="feats-era", category="stats",
            answers=_feat_answers(ctx, table, sql, FIRST_COMPLETE_STATS_SEASON, last, unit, ref),
            base_quality=78,
        )


# ---------------------------------------------------------------------------
# Draft rounds and draft classes
# ---------------------------------------------------------------------------

_ROUND_WORD = {2: "second", 3: "third", 4: "fourth", 5: "fifth", 6: "sixth", 7: "seventh"}


def _draft_answers(scope: list[dict]) -> list[Answer]:
    answers, seen = [], set()
    for r in sorted(scope, key=lambda r: (r["season"], r["pick"])):
        if r["pid"] and r["pid"] not in seen:  # a player picked twice keeps his first pick
            seen.add(r["pid"])
            games = r.get("games") or 0
            answers.append(Answer(r["pid"], _pick_detail(r), clamp(0.3 + games / 60, 0.3, 4.0)))
    return answers


@family("draft-round")
def draft_round(ctx: Ctx):
    rows = draft_rows(ctx)
    for rnd, word in _ROUND_WORD.items():
        scope = [r for r in rows if r["round"] == rnd and r["season"] >= 1980]
        answers = _draft_answers(scope)
        if len(answers) < BIG or not _complete(scope):
            continue
        yield QuestionDraft(
            id=f"draft-round:{rnd}:since1980",
            prompt=f"Name a player drafted in the {word} round since 1980.",
            note=f"Drafts 1980-{CURRENT_SEASON}. Only picks who reached an NFL roster count.",
            family="draft-round", category="draft", answers=answers, base_quality=76,
        )
    for key, (lo, hi, phrase) in DECADES.items():
        scope = [r for r in rows if lo <= r["season"] <= hi]
        answers = _draft_answers(scope)
        if len(answers) < BIG or not _complete(scope):
            continue
        yield QuestionDraft(
            id=f"draft-round:any:{key}",
            prompt=f"Name a player drafted {phrase}.",
            note=f"Drafts {lo}-{hi}, any round. Only picks who reached an NFL roster count.",
            family="draft-round", category="draft", answers=answers, base_quality=74,
        )


# ---------------------------------------------------------------------------
# Current players
# ---------------------------------------------------------------------------


@family("current-pool")
def current_pool(ctx: Ctx):
    cur = _current(ctx)
    note = current_note(ctx)
    y = CURRENT_SEASON

    def seasons(teams):
        return len({s for ss in teams.values() for s in ss})

    yield QuestionDraft(
        id=f"current-pool:all:{y}",
        prompt="Name a current NFL player.",
        note=note,
        family="current-pool", category="careers",
        answers=[Answer(pid, _teams_detail(teams) if len(teams) > 1 else stint(*next(iter(teams.items()))),
                        clamp(0.3 + 0.3 * seasons(teams))) for pid, teams in cur.items()],
        base_quality=84,
    )
    yield QuestionDraft(
        id=f"current-pool:teams-2:{y}",
        prompt="Name a current player who has played for two or more NFL teams.",
        note=note,
        family="current-pool", category="careers",
        answers=[Answer(pid, _teams_detail(teams), clamp(0.3 + 0.4 * len(teams)))
                 for pid, teams in cur.items() if len(teams) >= 2],
        base_quality=82,
    )


# ---------------------------------------------------------------------------
# Names of everyone since 2000
# ---------------------------------------------------------------------------


@family("name-pool")
def name_pool(ctx: Ctx):
    m = membership(ctx)
    pool = {pid: teams for pid, teams in m.by_player.items() if known(ctx, pid)}
    split = {pid: split_name(ctx.name(pid)) for pid in pool}
    for which, idx in (("first", 0), ("last", 1)):
        by_letter: dict[str, list[str]] = defaultdict(list)
        for pid, parts in split.items():
            if parts[idx]:
                by_letter[parts[idx][0].upper()].append(pid)
        for letter in sorted(by_letter):
            pids = by_letter[letter]
            if len(pids) < BIG or not letter.isalpha():
                continue
            answers = _pool_answers({pid: pool[pid] for pid in pids}, 0.4)
            yield QuestionDraft(
                id=f"name-pool:{which}-{letter.lower()}:since2000",
                prompt=f"Name a player who has played since 2000 whose {which} name starts with {letter}.",
                note=f"Names as the game shows them (\"A.J. Brown\": first name A.J., last name Brown); "
                     f"Jr., Sr. and the like don't count. {ROSTER_NOTE}",
                family="name-pool", category="names", answers=answers, base_quality=74,
            )

"""Name games: questions about players' names rather than their play ("Name a current player whose
first name starts with J"). Lists run long (50-400 names), so they are open to every fan, and
the daily game keeps them to a minority (group "wordplay", daily.ts).

Names are the names the game shows and accepts (the universe display name: "CeeDee Lamb",
"A.J. Brown", "Amon-Ra St. Brown"), split as first word / the rest, with a generational suffix
dropped ("Marvin Harrison Jr." -> last name "Harrison"):

  first name   the first word ("A.J.", "CeeDee", "Amon-Ra")
  last name    everything after it, without the suffix ("St. Brown", "Smith-Schuster")

  name-game:first-<letter>:<season>   current player, first name starts with the letter
  name-game:initials:<season>         current player, first and last name start with the same letter
  name-game:president:<season>        current player, last name is a U.S. president's last name
  name-game:son:<season>              current player, last name ends in "son"
  name-game:color                     last name is a color word (COLORS), since 2000
  name-game:hyphen                    hyphen in the first or last name, since 2000
  name-game:qb-first-<letter>         started at quarterback since 1999, first name starts with the letter

"Current player" and "since 2000" follow nflq.membership (careers.current_note).
"""
from __future__ import annotations

import re

from ..core import CURRENT_SEASON, FIRST_STATS_SEASON, Answer, Ctx, QuestionDraft, family
from ..membership import clamp, code_then, membership
from ..universe import clean_name
from ._common import known, plural, sal, span, to_now
from .careers import _current, current_note

_SUFFIX = re.compile(r"\s+(Jr\.?|Sr\.?|II|III|IV|V)$", re.I)

PRESIDENTS = {
    "washington", "adams", "jefferson", "madison", "monroe", "jackson", "van buren", "harrison", "tyler",
    "polk", "taylor", "fillmore", "pierce", "buchanan", "lincoln", "johnson", "grant", "hayes", "garfield",
    "arthur", "cleveland", "mckinley", "roosevelt", "taft", "wilson", "harding", "coolidge", "hoover",
    "truman", "eisenhower", "kennedy", "nixon", "ford", "carter", "reagan", "bush", "clinton", "obama",
    "trump", "biden",
}
# Last names that are a color word as they are spelled ("Greene" and "Browne" are not).
COLORS = {"brown", "green", "white", "black", "gray", "grey", "blue", "gold", "silver", "orange", "pink",
          "purple", "red", "yellow", "violet", "tan", "scarlet"}

# Letters asked about for current players: every list has 75-380 names.
CURRENT_LETTERS = ["J", "D", "C", "T", "A", "M", "K", "B", "S", "R", "E"]
QB_LETTERS = ["J", "M", "B", "D", "C"]  # not T: Tom Brady alone is three quarters of the prior


def split_name(display: str) -> tuple[str, str]:
    name = _SUFFIX.sub("", clean_name(display)).strip()
    first, _, last = name.partition(" ")
    return first, last.strip()


def _names(ctx: Ctx, pids) -> dict[str, tuple[str, str]]:
    return {pid: split_name(ctx.name(pid)) for pid in pids if known(ctx, pid)}


def _seasons(teams: dict[str, list[int]]) -> list[int]:
    return sorted({s for ss in teams.values() for s in ss})


def _cur_detail(teams: dict[str, list[int]]) -> str:
    """Current team and career span: "DAL; 2020-2026"."""
    now = [code_then(f, CURRENT_SEASON) for f, ss in teams.items() if CURRENT_SEASON in ss]
    s = _seasons(teams)
    return f"{'/'.join(sorted(now))}; {span(s[0], s[-1])}"


def _span_detail(teams: dict[str, list[int]]) -> str:
    s = _seasons(teams)
    main = max(teams, key=lambda f: len(teams[f]))
    return f"{code_then(main, teams[main][0])}, {span(s[0], s[-1])}"


@family("name-game")
def name_game(ctx: Ctx):
    y = CURRENT_SEASON
    cur = _current(ctx)
    cur_names = _names(ctx, cur)
    note = current_note(ctx, counts=False) + " Names as the game shows them."

    def answers_for(pred, pool_names, teams_of, detail) -> list[Answer]:
        out = []
        for pid, (first, last) in pool_names.items():
            if first and last and pred(first, last):
                out.append(Answer(pid, detail(teams_of[pid]), clamp(0.6 + 0.08 * len(_seasons(teams_of[pid])), hi=2.0)))
        return out

    for letter in CURRENT_LETTERS:
        yield QuestionDraft(
            id=f"name-game:first-{letter.lower()}:{y}",
            prompt=f"Name a current player whose first name starts with {letter}.",
            note=note,
            family="name-game", category="names",
            answers=answers_for(lambda f, l, L=letter: f[0].upper() == L, cur_names, cur, _cur_detail),
            base_quality=80,
        )
    yield QuestionDraft(
        id=f"name-game:initials:{y}",
        prompt="Name a current player whose first and last names start with the same letter.",
        note=note + " The first letters of the first and last names match; an initial such as A.J. counts by its first letter.",
        family="name-game", category="names",
        answers=answers_for(lambda f, l: f[0].lower() == l[0].lower(), cur_names, cur, _cur_detail),
        base_quality=84,
    )
    yield QuestionDraft(
        id=f"name-game:president:{y}",
        prompt="Name a current player who shares a last name with a U.S. president.",
        note=note + " Any president's last name, Washington to Biden (Johnson, Jackson, Carter ...).",
        family="name-game", category="names",
        answers=answers_for(lambda f, l: l.lower() in PRESIDENTS, cur_names, cur, _cur_detail),
        base_quality=84,
    )
    yield QuestionDraft(
        id=f"name-game:son:{y}",
        prompt='Name a current player whose last name ends in "son".',
        note=note,
        family="name-game", category="names",
        answers=answers_for(lambda f, l: l.lower().endswith("son"), cur_names, cur, _cur_detail),
        base_quality=80,
    )

    m = membership(ctx)
    all_teams = {pid: teams for pid, teams in m.by_player.items() if known(ctx, pid)}
    all_names = _names(ctx, all_teams)
    since_note = "Played for a team in seasons 2000-2026. Names as the game shows them."
    yield QuestionDraft(
        id="name-game:color",
        prompt="Name a player whose last name is a color, since 2000.",
        note=since_note + " The last name is exactly a color word: Brown, Green, White, Black, Gray ... (not Greene).",
        family="name-game", category="names",
        answers=answers_for(lambda f, l: l.lower() in COLORS, all_names, all_teams, _span_detail),
        base_quality=82,
    )
    yield QuestionDraft(
        id="name-game:hyphen",
        prompt="Name a player with a hyphen in his name, since 2000.",
        note=since_note + " A hyphen in the first or the last name.",
        family="name-game", category="names",
        answers=answers_for(lambda f, l: "-" in f or "-" in l, all_names, all_teams, _span_detail),
        base_quality=80,
    )

    rows = ctx.q("""
        WITH s AS (SELECT home_qb_pid AS pid, season FROM games UNION ALL SELECT away_qb_pid, season FROM games)
        SELECT pid, count(*) AS n, min(season) AS a, max(season) AS b FROM s WHERE pid IS NOT NULL GROUP BY pid
    """)
    qbs = {r["pid"]: r for r in rows if known(ctx, r["pid"])}
    qb_names = _names(ctx, qbs)
    for letter in QB_LETTERS:
        answers = [Answer(pid, f"{plural(qbs[pid]['n'], 'start')}, {span(qbs[pid]['a'], qbs[pid]['b'])}",
                          sal(qbs[pid]["n"], 16, lo=0.4))
                   for pid, (first, last) in qb_names.items() if first and first[0].upper() == letter]
        yield QuestionDraft(
            id=f"name-game:qb-first-{letter.lower()}",
            prompt=f"Name a quarterback whose first name starts with {letter} who has started a game since {FIRST_STATS_SEASON}.",
            note=f"Started at quarterback, regular season or playoffs, {to_now(ctx, FIRST_STATS_SEASON)}. Names as the game shows them.",
            family="name-game", category="names",
            answers=answers,
            base_quality=82,
        )

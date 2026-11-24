"""Questions whose answer is a season (a year): when a team made the playoffs, when a star had
his big years, when the league saw a 2,000-yard rusher, when a team picked in the top 10.

The answer entity is the NFL season ("2016"; nflq.superbowls.season_entries). For draft
questions the year is the draft's year, which is also that season's year.

Coverage (rules in nflq.core):
  * playoff and win-loss questions use x_starts (games table, complete from 1999) and stop at
    the last finished season.
  * player seasons use stats_season: unscoped when the player's whole career is in the data
    (_common.stats_complete), otherwise "since 2001". The season in progress counts once the
    mark has been reached.
  * league seasons use x_season (FIRST_COMPLETE_STATS_SEASON on, official totals applied).
  * draft questions use the draft table (1980 on): the team that made the pick.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Callable

from ..core import CURRENT_SEASON, FIRST_COMPLETE_STATS_SEASON, FIRST_STATS_SEASON, Answer, Ctx, QuestionDraft, family
from ..membership import full_then
from ..teams import team_full
from ._common import (FRANCHISES, LAST_FULL_SEASON, SINCE, anchor_name, data_week, ensure, fame_z, full_career,
                      known, margin_sal, num, sal, sb_name, stats_complete, stats_span, team_prompt, team_then)
from .draft_picks import draft_rows, draft_team

FIRST = FIRST_COMPLETE_STATS_SEASON
PLAYOFF_NOTE = (f"{FIRST_STATS_SEASON}-{LAST_FULL_SEASON} seasons; a season's playoffs are played the "
                "following January and February")
_WORD = {4: "four", 5: "five", 6: "six", 10: "10", 11: "11", 12: "12", 13: "13"}
_REACHED = {1: "Lost in the Wild Card round", 2: "Lost in the Divisional round",
            3: "Lost the conference championship game"}
MIN_SEASONS = 6


def _season(y: int, detail: str, weight: float = 1.0) -> Answer:
    return Answer(str(y), detail, round(max(0.3, min(6.0, weight)), 3))


def _then(fr: str, season: int) -> str:
    """" (as the St. Louis Rams)" when the franchise had another name that season."""
    then = full_then(fr, season)
    return f" (as the {then})" if then != team_full(fr) else ""


# ---------------------------------------------------------------------------
# A franchise's seasons
# ---------------------------------------------------------------------------


@family("team-playoff-seasons")
def team_playoff_seasons(ctx: Ctx):
    ensure(ctx, "x_starts")
    rows = ctx.q("""
        SELECT fr, season,
               max(CASE game_type WHEN 'WC' THEN 1 WHEN 'DIV' THEN 2 WHEN 'CON' THEN 3 ELSE 4 END) AS rnd,
               bool_or(game_type = 'SB' AND res = 'W') AS champ
        FROM x_starts WHERE playoff AND season <= ? GROUP BY fr, season ORDER BY season
    """, [LAST_FULL_SEASON])
    by: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by[r["fr"]].append(r)
    for fr in FRANCHISES:
        answers = []
        for r in by[fr]:
            if r["champ"]:
                d = f"Won {sb_name(r['season']).replace('SB', 'Super Bowl')}"
            elif r["rnd"] == 4:
                d = f"Lost {sb_name(r['season']).replace('SB', 'Super Bowl')}"
            else:
                d = _REACHED[r["rnd"]]
            answers.append(_season(r["season"], d + _then(fr, r["season"]),
                                   1.0 + 0.3 * (r["rnd"] - 1) + (0.6 if r["champ"] else 0.0)))
        yield QuestionDraft(
            id=f"team-playoff-seasons:{fr.lower()}",
            prompt=f"Name a season since 1999 in which {team_prompt(fr, FIRST_STATS_SEASON)} made the playoffs.",
            note=PLAYOFF_NOTE, family="team-playoff-seasons", category="games", entity_type="season",
            answers=answers, base_quality=84)


@family("team-record-seasons")
def team_record_seasons(ctx: Ctx):
    """Big-win and lean seasons by franchise (regular season, 1999 to the last full season)."""
    ensure(ctx, "x_starts")
    rows = ctx.q("""
        SELECT fr, season, sum((res = 'W')::INT) AS w, sum((res = 'L')::INT) AS l, sum((res = 'T')::INT) AS t
        FROM x_starts WHERE NOT playoff AND season <= ? GROUP BY fr, season ORDER BY season
    """, [LAST_FULL_SEASON])
    by: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by[r["fr"]].append(r)
    note = f"Regular season, {FIRST_STATS_SEASON}-{LAST_FULL_SEASON}"

    def rec(r: dict[str, Any]) -> str:
        return f"{r['w']}-{r['l']}" + (f"-{r['t']}" if r["t"] else "")

    for fr in FRANCHISES:
        team = team_prompt(fr, FIRST_STATS_SEASON)
        for thr in (13, 12, 11, 10):  # the strongest mark the franchise has reached often enough
            hit = [r for r in by[fr] if r["w"] >= thr]
            if len(hit) >= MIN_SEASONS:
                yield QuestionDraft(
                    id=f"team-record-seasons:wins:{thr}:{fr.lower()}",
                    prompt=f"Name a season since 1999 in which {team} won {thr} or more regular-season games.",
                    note=note, family="team-record-seasons", category="games", entity_type="season",
                    answers=[_season(r["season"], rec(r) + _then(fr, r["season"]), margin_sal(r["w"], thr, hi=2.0))
                             for r in hit], base_quality=80)
                break
        for thr in (4, 5, 6):  # the leanest mark with enough seasons
            hit = [r for r in by[fr] if r["w"] <= thr]
            if len(hit) >= MIN_SEASONS:
                yield QuestionDraft(
                    id=f"team-record-seasons:max-wins:{thr}:{fr.lower()}",
                    prompt=f"Name a season since 1999 in which {team} won {_WORD[thr]} or fewer games.",
                    note=note, family="team-record-seasons", category="games", entity_type="season",
                    answers=[_season(r["season"], rec(r) + _then(fr, r["season"]), 1.0 + 0.2 * (thr - r["w"]))
                             for r in hit], base_quality=78)
                break


# ---------------------------------------------------------------------------
# A player's seasons
# ---------------------------------------------------------------------------

# key, stats_season column, thresholds (highest first), phrase, unit, minimum fame z of the player
PLAYER_SPECS: list[tuple[str, str, list[float], str, str, float]] = [
    ("pass-yds", "passing_yards", [4500, 4000, 3500], "threw for {n} or more yards", "pass yds", 5.5),
    ("pass-td", "passing_tds", [35, 30, 25], "threw {n} or more touchdown passes", "TD passes", 5.5),
    ("rush-yds", "rushing_yards", [1200, 1000], "rushed for {n} or more yards", "rush yds", 5.3),
    ("rec-yds", "receiving_yards", [1200, 1000], "had {n} or more receiving yards", "rec yds", 5.3),
    ("rec", "receptions", [100, 90, 80], "caught {n} or more passes", "catches", 5.3),
    ("rush-td", "rushing_tds", [12, 10], "ran for {n} or more touchdowns", "rush TDs", 5.3),
    ("rec-td", "receiving_tds", [10, 8], "caught {n} or more touchdown passes", "TD catches", 5.3),
    ("sacks", "def_sacks", [12, 10, 8], "had {n} or more sacks", "sacks", 5.2),
]


def _fmt(v: float) -> str:
    return num(int(v) if float(v).is_integer() else float(v))


def _season_teams(ctx: Ctx) -> dict[tuple[str, int], list[str]]:
    """(pid, season) -> the franchises he played regular-season games for, in order (a traded
    player has two; stats_season only names the last)."""
    cached = getattr(ctx, "_season_teams", None)
    if cached is None:
        cached = defaultdict(list)
        for r in ctx.q("""
            SELECT pid, season, fr, min(week) AS w FROM stats_week
            WHERE season_type = 'REG' AND pid IS NOT NULL AND fr IS NOT NULL GROUP BY ALL ORDER BY pid, season, w
        """):
            cached[(r["pid"], r["season"])].append(r["fr"])
        ctx._season_teams = cached  # type: ignore[attr-defined]
    return cached


@family("player-seasons")
def player_seasons(ctx: Ctx):
    """Name a season in which <star> threw for 4,000 yards (regular season)."""
    ensure(ctx, "x_season")
    week = data_week(ctx)
    for key, col, thresholds, phrase, unit, min_z in PLAYER_SPECS:
        # official totals from FIRST on; the raw table for a complete career's 1999-2000 seasons
        rows = ctx.q(f"""
            SELECT pid, season, fr, {col} AS v FROM x_season WHERE pid IS NOT NULL AND {col} >= {min(thresholds)}
            UNION ALL
            SELECT pid, season, fr, {col} FROM stats_season
            WHERE pid IS NOT NULL AND season < {FIRST} AND {col} >= {min(thresholds)}
        """)
        by: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for r in rows:
            if known(ctx, r["pid"]) and (fame_z(ctx, r["pid"]) or 0.0) >= min_z:
                by[r["pid"]].append(r)
        teams = _season_teams(ctx)
        for pid in sorted(by):
            whole = stats_complete(ctx, pid)
            seasons = by[pid] if whole else [r for r in by[pid] if r["season"] >= FIRST]
            for thr in thresholds:
                hit = [r for r in seasons if float(r["v"]) >= thr]
                if len(hit) >= MIN_SEASONS:
                    break
            else:
                continue
            p = ctx.players[pid]
            active = (p["last"] or 0) >= CURRENT_SEASON
            first = p["rookie"] if whole else FIRST
            span = f"{first}-{p['last']}" if not active else (
                f"{first} through Week {week} of {CURRENT_SEASON}" if week else f"{first}-{LAST_FULL_SEASON}")
            answers = []
            for r in hit:
                frs = teams.get((pid, r["season"])) or ([r["fr"]] if r["fr"] else [])
                d = f"{_fmt(r['v'])} {unit}" + (
                    ", " + " and ".join(team_then(fr, r["season"]) for fr in frs) if frs else "")
                if r["season"] == CURRENT_SEASON and week:
                    d += f" (through Week {week})"
                answers.append(_season(r["season"], d, margin_sal(float(r["v"]), thr, hi=2.5)))
            yield QuestionDraft(
                id=f"player-seasons:{key}:{int(thr)}:{pid}",
                prompt=(f"Name a season in which {anchor_name(ctx, pid)} {phrase.format(n=num(thr))}"
                        f"{'' if whole else ' ' + SINCE}."),
                note=f"Regular season, {span}",
                family="player-seasons", category="stats", entity_type="season", anchor=pid,
                answers=answers, base_quality=84)


@family("qb-playoff-seasons")
def qb_playoff_seasons(ctx: Ctx):
    """Name a season in which <quarterback> started a playoff game."""
    ensure(ctx, "x_starts")
    rows = ctx.q("SELECT * FROM x_starts WHERE playoff AND qb IS NOT NULL ORDER BY gameday")
    by: dict[str, dict[int, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    for r in rows:
        if known(ctx, r["qb"]) and (fame_z(ctx, r["qb"]) or 0.0) >= 5.2:
            by[r["qb"]][r["season"]].append(r)
    for qb in sorted(by):
        seasons = by[qb]
        if len(seasons) < MIN_SEASONS:
            continue
        whole = full_career(ctx, qb)
        answers = []
        for y, gs in sorted(seasons.items()):
            w = sum(g["res"] == "W" for g in gs)
            l = sum(g["res"] == "L" for g in gs)
            last = gs[-1]
            end = (("won " if last["res"] == "W" else "lost ") + sb_name(y).replace("SB", "Super Bowl")
                   if last["game_type"] == "SB" else {"WC": "out in the Wild Card round", "DIV": "out in the Divisional round",
                                                      "CON": "out in the conference championship game"}[last["game_type"]])
            answers.append(_season(y, f"{team_then(last['fr'], y)}, {w}-{l}: {end}", 1.0 + 0.25 * w))
        yield QuestionDraft(
            id=f"qb-playoff-seasons:{qb}",
            prompt=(f"Name a season in which {anchor_name(ctx, qb)} started a playoff game"
                    f"{'' if whole else ' since the 1999 season'}."),
            note=PLAYOFF_NOTE, family="qb-playoff-seasons", category="games", entity_type="season", anchor=qb,
            answers=answers, base_quality=82)


# ---------------------------------------------------------------------------
# League-wide seasons
# ---------------------------------------------------------------------------

# key, x_season column, threshold, what happened, unit, base quality
LEAGUE_SPECS = [
    ("pass-yds", "passing_yards", 5000, "a quarterback threw for 5,000 or more yards", "pass yds", 86),
    ("pass-td", "passing_tds", 40, "a quarterback threw 40 or more touchdown passes", "TD passes", 86),
    ("pass-int", "passing_interceptions", 22, "a quarterback threw 22 or more interceptions", "INTs", 76),
    ("rush-yds", "rushing_yards", 1800, "a player rushed for 1,800 or more yards", "rush yds", 86),
    ("rush-td", "rushing_tds", 18, "a player ran for 18 or more touchdowns", "rush TDs", 82),
    ("rec-yds", "receiving_yards", 1700, "a player had 1,700 or more receiving yards", "rec yds", 86),
    ("rec", "receptions", 125, "a player caught 125 or more passes", "catches", 80),
    ("rec-td", "receiving_tds", 16, "a player caught 16 or more touchdown passes", "TD catches", 82),
    ("sacks", "def_sacks", 20, "a player had 20 or more sacks", "sacks", 86),
    ("def-int", "def_interceptions", 9, "a player had nine or more interceptions", "INTs", 80),
]


@family("league-seasons")
def league_seasons(ctx: Ctx):
    """Name a season since 2001 in which a player rushed for 1,800 yards."""
    ensure(ctx, "x_season")
    week = data_week(ctx)
    for key, col, thr, what, unit, quality in LEAGUE_SPECS:
        rows = ctx.q(f"SELECT pid, season, {col} AS v FROM x_season WHERE pid IS NOT NULL AND {col} >= {thr}")
        by: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for r in rows:
            if known(ctx, r["pid"]):
                by[r["season"]].append(r)
        answers = []
        for y, rs in sorted(by.items()):
            rs = sorted(rs, key=lambda r: -float(r["v"]))
            d = ", ".join(f"{ctx.name(r['pid'])} ({_fmt(r['v'])})" for r in rs[:3]) + (
                f" +{len(rs) - 3}" if len(rs) > 3 else "")
            if y == CURRENT_SEASON and week:
                d += f" (through Week {week})"
            answers.append(_season(y, d, sal(len(rs), 1) * margin_sal(float(rs[0]["v"]), thr, hi=1.6)))
        yield QuestionDraft(
            id=f"league-seasons:{key}:{thr}",
            prompt=f"Name a season {SINCE} in which {what}.",
            note=f"Regular season, {stats_span(ctx)}",
            family="league-seasons", category="stats", entity_type="season", answers=answers, base_quality=quality)


# ---------------------------------------------------------------------------
# Draft years
# ---------------------------------------------------------------------------


@family("draft-years")
def draft_years(ctx: Ctx):
    rows = [r for r in draft_rows(ctx) if r["fr"]]
    by_year: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by_year[r["season"]].append(r)

    def pick(r: dict[str, Any]) -> str:
        return f"{r['name']} ({r['pos']}, {team_then(r['fr'], r['season'])})"

    def q(key: str, prompt: str, lo: int, keep: Callable[[list[dict[str, Any]]], list[dict[str, Any]]],
          quality: int):
        answers = []
        for y in sorted(by_year):
            if y < lo:
                continue
            hit = keep(sorted(by_year[y], key=lambda r: r["pick"]))
            if hit:
                answers.append(_season(y, ", ".join(pick(r) for r in hit[:3]), sal(len(hit), 1, hi=1.6)))
        return QuestionDraft(
            id=f"draft-years:{key}", prompt=prompt, note=f"Drafts {lo}-{CURRENT_SEASON}",
            family="draft-years", category="draft", entity_type="season", answers=answers, base_quality=quality)

    def top(n: int, grp: str) -> Callable[[list[dict[str, Any]]], list[dict[str, Any]]]:
        return lambda rs: [r for r in rs if r["pick"] <= n and r["grp"] == grp]

    defense = {"DL", "LB", "DB"}
    yield q("qb-first:since1980", "Name a draft year since 1980 in which a quarterback was taken first overall.",
            1980, top(1, "QB"), 86)
    yield q("non-qb-first:since1990",
            "Name a draft year since 1990 in which the first overall pick was not a quarterback.",
            1990, lambda rs: [r for r in rs if r["pick"] == 1 and r["grp"] != "QB"], 86)
    yield q("defense-first:since1980",
            "Name a draft year since 1980 in which a defensive player was taken first overall.",
            1980, lambda rs: [r for r in rs if r["pick"] == 1 and r["grp"] in defense], 84)
    yield q("qb-1-2:since1980",
            "Name a draft year since 1980 in which quarterbacks went first and second overall.",
            1980, lambda rs: [r for r in rs if r["pick"] <= 2] if all(
                r["grp"] == "QB" for r in rs if r["pick"] <= 2) else [], 84)
    yield q("rb-top5:since2000", "Name a draft year since 2000 in which a running back was taken in the top five.",
            2000, top(5, "RB"), 82)
    yield q("wr-top5:since2000", "Name a draft year since 2000 in which a wide receiver was taken in the top five.",
            2000, top(5, "WR"), 80)
    yield q("te-top10:since1980", "Name a draft year since 1980 in which a tight end was taken in the top 10.",
            1980, top(10, "TE"), 78)
    yield q("three-qb-top10:since1980",
            "Name a draft year since 1980 in which three or more quarterbacks went in the top 10.",
            1980, lambda rs: [r for r in rs if r["pick"] <= 10 and r["grp"] == "QB"] if sum(
                r["pick"] <= 10 and r["grp"] == "QB" for r in rs) >= 3 else [], 82)

    # A franchise's top-10 picks since 2000.
    for fr in FRANCHISES:
        answers = []
        for y in sorted(by_year):
            hit = [r for r in by_year[y] if y >= 2000 and r["fr"] == fr and r["pick"] <= 10]
            if hit:
                answers.append(_season(y, ", ".join(f"Pick {r['pick']}: {r['name']} ({r['pos']})" for r in hit),
                                       1.0 + 0.5 * (hit[0]["pick"] <= 3)))
        if len(answers) >= 5:
            yield QuestionDraft(
                id=f"draft-years:top10:{fr.lower()}",
                prompt=f"Name a year since 2000 in which {draft_team(fr, 2000)} made a top-10 pick in the NFL Draft.",
                note=f"Drafts 2000-{CURRENT_SEASON}; picks the team made itself, whatever trades followed",
                family="draft-years", category="draft", entity_type="season", answers=answers, base_quality=78)

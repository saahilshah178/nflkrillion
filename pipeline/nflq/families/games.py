"""Games: starting quarterbacks, playoff runs, Thanksgiving, and franchise results (1999 to date).

Starting quarterbacks come from x_qb_start (games.home_qb_id / away_qb_id checked
against the play-by-play; for the three games missing from the play-by-play,
core.MISSING_STATS_GAMES, the games-table starter is used as is), so these
questions are complete from 1999 and keep "since 1999" (core coverage rules).
Playoff rounds use game_type (WC, DIV, CON, SB). "Since the 1999 season" covers
the Super Bowl played in January 2000 onwards.
"""
from __future__ import annotations

from collections import defaultdict

from ..core import Answer, Ctx, QuestionDraft, family
from ..core import FIRST_STATS_SEASON
from ._common import (FRANCHISES, LAST_FULL_SEASON, anchor_name, ensure, full_career, known, plural, sal, sb_name,
                      seasons_text, short, team_prompt, team_then, to_now)

PO_NOTE = f"Playoffs after the 1999-{LAST_FULL_SEASON} seasons"


def _starts(ctx: Ctx, where: str = "TRUE") -> list[dict]:
    ensure(ctx, "x_starts")
    return [r for r in ctx.q(f"SELECT * FROM x_starts WHERE {where} ORDER BY gameday") if known(ctx, r["qb"])]


def _by(rows: list[dict], key: str = "qb") -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        out[r[key]].append(r)
    return out


def all_note(ctx: Ctx) -> str:
    return f"Regular season and playoffs, {to_now(ctx, FIRST_STATS_SEASON)}"


def _starts_detail(rs: list[dict]) -> str:
    return f"{plural(len(rs), 'start')}, {seasons_text(r['season'] for r in rs)}"


@family("qb-started-for")
def qb_started_for(ctx: Ctx):
    rows = _starts(ctx)
    by_team: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_team[r["fr"]].append(r)
    for fr in FRANCHISES:
        by = _by(by_team[fr])
        yield QuestionDraft(
            id=f"qb-started-for:{fr.lower()}",
            prompt=f"Name a quarterback who started a game for {team_prompt(fr, FIRST_STATS_SEASON)} since 1999.",
            note=all_note(ctx),
            family="qb-started-for",
            category="games",
            answers=[Answer(q, _starts_detail(rs), sal(len(rs), 16, lo=0.4)) for q, rs in by.items()],
            base_quality=90,
        )


@family("qb-playoff-start-for")
def qb_playoff_start_for(ctx: Ctx):
    rows = _starts(ctx, "playoff")
    by_team: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_team[r["fr"]].append(r)
    for fr in FRANCHISES:
        by = _by(by_team[fr])
        yield QuestionDraft(
            id=f"qb-playoff-start-for:{fr.lower()}",
            prompt=f"Name a quarterback who started a playoff game for {team_prompt(fr, FIRST_STATS_SEASON)} since the 1999 season.",
            note=PO_NOTE,
            family="qb-playoff-start-for",
            category="games",
            answers=[Answer(q, f"{_wl(rs)} in {plural(len({r['season'] for r in rs}), 'postseason')}", sal(len(rs), 2))
                     for q, rs in by.items()],
            base_quality=80,
        )


def _wl(rs: list[dict]) -> str:
    w = sum(r["res"] == "W" for r in rs)
    l = sum(r["res"] == "L" for r in rs)
    return f"{w}-{l}"


@family("qb-franchises")
def qb_franchises(ctx: Ctx):
    rows = _starts(ctx)
    by = _by(rows)
    for thr, q in [(4, 82), (5, 80)]:
        answers = []
        for qb, rs in by.items():
            teams: dict[str, int] = {}
            for r in rs:
                teams.setdefault(r["fr"], r["season"])
            if len(teams) >= thr:
                order = sorted(teams, key=lambda t: teams[t])
                answers.append(Answer(qb, ", ".join(order), sal(len(teams), thr)))
        yield QuestionDraft(
            id=f"qb-franchises:{thr}",
            prompt=f"Name a quarterback who has started games for {thr} or more franchises since 1999.",
            note=all_note(ctx) + "; starts before 1999 do not count",
            family="qb-franchises",
            category="games",
            answers=answers,
            base_quality=q,
        )


@family("qb-playoffs")
def qb_playoffs(ctx: Ctx):
    rows = _starts(ctx, "playoff")
    specs = [
        ("started", lambda r: True, "Name a quarterback who started a playoff game since the 1999 season.", "playoff start", 80),
        ("won", lambda r: r["res"] == "W", "Name a quarterback who won a playoff game as a starter since the 1999 season.", "playoff win", 84),
        ("started-ccg", lambda r: r["game_type"] == "CON",
         "Name a quarterback who started a conference championship game since the 1999 season.", "title-game start", 84),
        ("started-sb", lambda r: r["game_type"] == "SB", "Name a quarterback who started a Super Bowl since the 1999 season.", "", 90),
        ("won-sb", lambda r: r["game_type"] == "SB" and r["res"] == "W",
         "Name a quarterback who won a Super Bowl as a starter since the 1999 season.", "", 92),
        ("lost-sb", lambda r: r["game_type"] == "SB" and r["res"] == "L",
         "Name a quarterback who lost a Super Bowl as a starter since the 1999 season.", "", 88),
    ]
    for key, pred, prompt, word, q in specs:
        by = _by([r for r in rows if pred(r)])
        answers = []
        for qb, rs in by.items():
            if word:
                d = f"{plural(len(rs), word)}, {seasons_text(r['season'] for r in rs)}"
            else:
                d = ", ".join(f"{sb_name(r['season'])} ({team_then(r['fr'], r['season'])})" for r in rs[:3]) + (
                    f" +{len(rs) - 3}" if len(rs) > 3 else "")
            answers.append(Answer(qb, d, sal(len(rs), 1 if not word else 2)))
        yield QuestionDraft(
            id=f"qb-playoffs:{key}", prompt=prompt, note=PO_NOTE,
            family="qb-playoffs", category="games", answers=answers, base_quality=q,
        )
    # Rookie playoff starters.
    by = _by([r for r in rows if ctx.players[r["qb"]]["rookie"] == r["season"]])
    yield QuestionDraft(
        id="qb-playoffs:rookie-started",
        prompt="Name a quarterback who started a playoff game as a rookie since the 1999 season.",
        note=PO_NOTE + "; rookie season as listed in league data",
        family="qb-playoffs", category="games",
        answers=[Answer(qb, f"{rs[0]['season']} {team_then(rs[0]['fr'], rs[0]['season'])}" + (f", {len(rs)} starts" if len(rs) > 1 else ""),
                        sal(len(rs), 1)) for qb, rs in by.items()],
        base_quality=80,
    )


@family("qb-beat-qb-playoffs")
def qb_beat_qb_playoffs(ctx: Ctx):
    """Starting quarterbacks who beat (or lost to) a star quarterback in the playoffs."""
    rows = _starts(ctx, "playoff")
    beat: dict[str, list[dict]] = defaultdict(list)
    lost: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        if not known(ctx, r["opp_qb"]):
            continue
        if r["res"] == "W":
            beat[r["opp_qb"]].append(r)  # r["qb"] beat opp_qb
        elif r["res"] == "L":
            lost[r["opp_qb"]].append(r)  # r["qb"] lost to opp_qb
    for kind, table, verb, q in [("beat", beat, "beat", 86), ("lost-to", lost, "lost to", 80)]:
        for victim, rs in table.items():
            by = _by(rs)
            if len(by) < 5:
                continue
            vn = short(ctx, victim)
            answers = []
            for qb, gs in by.items():
                d = ", ".join(f"{g['season']} {g['game_type'] if g['game_type'] != 'CON' else 'CCG'}" for g in gs[:3])
                answers.append(Answer(qb, d + (f" +{len(gs) - 3}" if len(gs) > 3 else ""), sal(len(gs), 1)))
            yield QuestionDraft(
                id=f"qb-beat-qb-playoffs:{kind}:{victim}",
                prompt=f"Name a quarterback who {verb} {anchor_name(ctx, victim)} in a playoff game{' since the 1999 season' if not full_career(ctx, victim) else ''}.",
                note=PO_NOTE + "; starting quarterbacks",
                family="qb-beat-qb-playoffs",
                anchor=victim,
                category="games",
                answers=answers,
                base_quality=q if len(rs) >= 8 else q - 6,
            )


@family("qb-thanksgiving")
def qb_thanksgiving(ctx: Ctx):
    rows = _starts(ctx, "weekday = 'Thursday' AND month(gameday) = 11 AND day(gameday) BETWEEN 22 AND 28")
    by = _by(rows)
    yield QuestionDraft(
        id="qb-thanksgiving:started",
        prompt="Name a quarterback who started a Thanksgiving Day game since 1999.",
        note=f"Regular season, {to_now(ctx, FIRST_STATS_SEASON)}",
        family="qb-thanksgiving", category="games",
        answers=[Answer(q, f"{plural(len(rs), 'start')}, {seasons_text(r['season'] for r in rs)}", sal(len(rs), 1))
                 for q, rs in by.items()],
        base_quality=76,
    )
    for fr in ("DET", "DAL"):
        by = _by([r for r in rows if r["fr"] == fr])
        yield QuestionDraft(
            id=f"qb-thanksgiving:started:{fr.lower()}",
            prompt=f"Name a quarterback who started a Thanksgiving Day game for {team_prompt(fr, FIRST_STATS_SEASON)} since 1999.",
            note=f"Regular season, {to_now(ctx, FIRST_STATS_SEASON)}",
            family="qb-thanksgiving", category="games",
            answers=[Answer(q, ", ".join(f"{r['season']} {r['res']}" for r in rs[:4]) + (f" +{len(rs) - 4}" if len(rs) > 4 else ""),
                            sal(len(rs), 1)) for q, rs in by.items()],
            base_quality=78,
        )


# ---------------------------------------------------------------------------
# Franchise results (entity type "team")
# ---------------------------------------------------------------------------


@family("team-results")
def team_results(ctx: Ctx):
    ensure(ctx, "x_starts")
    sb = ctx.q("SELECT fr, season, res FROM x_starts WHERE game_type = 'SB' ORDER BY season")
    won: dict[str, list[int]] = defaultdict(list)
    lost: dict[str, list[int]] = defaultdict(list)
    for r in sb:
        (won if r["res"] == "W" else lost)[r["fr"]].append(r["season"])

    def sbs(seasons: list[int]) -> str:
        return ", ".join(sb_name(s) for s in seasons)

    yield QuestionDraft(
        id="team-results:won-sb", prompt="Name a franchise that has won a Super Bowl since the 1999 season.",
        note=f"Super Bowls after the 1999-{LAST_FULL_SEASON} seasons", family="team-results", category="games",
        entity_type="team", answers=[Answer(t, sbs(s), sal(len(s), 1)) for t, s in won.items()], base_quality=88,
    )
    yield QuestionDraft(
        id="team-results:lost-sb", prompt="Name a franchise that has lost a Super Bowl since the 1999 season.",
        note=f"Super Bowls after the 1999-{LAST_FULL_SEASON} seasons", family="team-results", category="games",
        entity_type="team", answers=[Answer(t, sbs(s), sal(len(s), 1)) for t, s in lost.items()], base_quality=84,
    )
    appeared = set(won) | set(lost)
    last_po = {r["fr"]: r["s"] for r in ctx.q("SELECT fr, max(season) AS s FROM x_starts WHERE playoff GROUP BY fr")}
    yield QuestionDraft(
        id="team-results:no-sb", prompt="Name a franchise that has not played in a Super Bowl since the 1999 season.",
        note=f"Super Bowls after the 1999-{LAST_FULL_SEASON} seasons", family="team-results", category="games",
        entity_type="team",
        answers=[Answer(t, f"last playoff trip: {last_po[t]} season" if t in last_po else "no playoff trips", 1.0)
                 for t in FRANCHISES if t not in appeared],
        base_quality=80,
    )
    ccg = ctx.q("SELECT fr, season, res FROM x_starts WHERE game_type = 'CON' ORDER BY season")
    ccg_by: dict[str, list[dict]] = defaultdict(list)
    for r in ccg:
        ccg_by[r["fr"]].append(r)
    yield QuestionDraft(
        id="team-results:lost-ccg:3",
        prompt="Name a franchise that has lost three or more conference championship games since the 1999 season.",
        note=f"Playoffs after the 1999-{LAST_FULL_SEASON} seasons", family="team-results", category="games",
        entity_type="team",
        answers=[Answer(t, f"{sum(r['res'] == 'L' for r in rs)} losses: " + ", ".join(str(r["season"]) for r in rs if r["res"] == "L"),
                        sal(sum(r["res"] == "L" for r in rs), 3))
                 for t, rs in ccg_by.items() if sum(r["res"] == "L" for r in rs) >= 3],
        base_quality=72,
    )

    rec = ctx.q("""
        SELECT fr, season, sum((res = 'W')::INT) AS w, sum((res = 'L')::INT) AS l, sum((res = 'T')::INT) AS t
        FROM x_starts WHERE NOT playoff AND season <= ? GROUP BY fr, season ORDER BY season
    """, [LAST_FULL_SEASON])

    def record(r):
        return f"{r['w']}-{r['l']}" + (f"-{r['t']}" if r["t"] else "") + f" in {r['season']}"

    for key, pred, prompt, q in [
        ("wins-14", lambda r: r["w"] >= 14, "Name a franchise that won 14 or more regular-season games in a season since 1999.", 82),
        ("wins-max-2", lambda r: r["w"] <= 2, "Name a franchise that won two or fewer games in a season since 1999.", 82),
    ]:
        by: dict[str, list[dict]] = defaultdict(list)
        for r in rec:
            if pred(r):
                by[r["fr"]].append(r)
        yield QuestionDraft(
            id=f"team-results:{key}", prompt=prompt, note=f"Regular season, 1999-{LAST_FULL_SEASON}",
            family="team-results", category="games", entity_type="team",
            answers=[Answer(t, ", ".join(record(r) for r in rs[:3]) + (f" +{len(rs) - 3}" if len(rs) > 3 else ""),
                            sal(len(rs), 1)) for t, rs in by.items()],
            base_quality=q,
        )

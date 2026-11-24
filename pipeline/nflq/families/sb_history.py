"""Super Bowl history, all sixty games: teams, Super Bowls, seasons and head coaches as answers.

Built on the curated table (nflq.superbowls, pipeline/curated/super_bowls.json), not on the
league database, so nothing here is limited to 1999 onwards. Every question says it covers
Super Bowls I through the latest one played.

Conventions:
  * A franchise carries its history with it: the Colts' win as Baltimore and the Raiders'
    wins as Oakland and Los Angeles count for today's Colts and Raiders (FRANCHISE_NOTE).
  * "in the 1980s" means the game was played in that decade (Super Bowl XIV, January 1980,
    is a 1980s game); the note lists the numerals.
  * A season answer is the NFL season, whose Super Bowl is played early in the next year
    (SEASON_NOTE).
"""
from __future__ import annotations

from collections import defaultdict
from typing import Callable, Iterable

import re

from ..coaches import coach_id
from ..core import Answer, Ctx, QuestionDraft, family
from ..superbowls import SuperBowl, numerals, super_bowls
from ..teams import TEAMS, team_nick
from . import curated as cur
from ._common import anchor_name, plural, sal

GAMES = super_bowls()
LAST = GAMES[-1]
ALL_NOTE = f"Super Bowls I-{LAST.numeral} (the 1966-{LAST.season} seasons)"
FRANCHISE_NOTE = "a franchise counts with every city and name it has had"
SEASON_NOTE = (f"NFL seasons 1966-{LAST.season}; a season's Super Bowl is played early the next year "
               "(the 2016 season ended with Super Bowl LI in February 2017)")
NUMBER_HINT = "Answer with the game's number (51 or LI) or the year it was played"


def _recency(g: SuperBowl) -> float:
    """Recent games are recalled more easily: 0.7 for Super Bowl I up to 1.5 for the latest."""
    return 0.7 + 0.8 * (g.n - 1) / max(1, LAST.n - 1)


def _games_detail(games: Iterable[SuperBowl]) -> str:
    return numerals([g.n for g in games])


def _team_answers(by_team: dict[str, list[SuperBowl]], word: str, ref: float = 1.0) -> list[Answer]:
    out = []
    for fr, gs in by_team.items():
        d = f"{plural(len(gs), word)}: {_games_detail(gs)}" if len(gs) > 1 else f"Super Bowl {gs[0].numeral}"
        out.append(Answer(fr, d, sal(len(gs), ref) * (1.25 if max(g.n for g in gs) >= LAST.n - 4 else 1.0)))
    return out


def _wins_losses() -> tuple[dict[str, list[SuperBowl]], dict[str, list[SuperBowl]]]:
    won: dict[str, list[SuperBowl]] = defaultdict(list)
    lost: dict[str, list[SuperBowl]] = defaultdict(list)
    for g in GAMES:
        won[g.winner].append(g)
        lost[g.loser].append(g)
    return won, lost


def _record(fr: str, won: dict, lost: dict) -> str:
    return f"{len(won.get(fr, []))}-{len(lost.get(fr, []))}"


_NUMERALS = re.compile(r"((?:[IVXL]+|50)(?:, (?:[IVXL]+|50))*) \(([^)]+)\)")


def team_matches(g: SuperBowl, fr: str, text: str) -> bool:
    """Whether a curated list's team label names franchise `fr` in game g ("Washington" for the Redskins)."""
    return text == g.nick(fr) or (fr == "WAS" and text == "Washington")


def qb_starts(ctx: Ctx) -> dict[str, list[tuple[SuperBowl, bool]]]:
    """pid -> [(game, won)] for every Super Bowl starting quarterback.

    Read from the two curated lists (curated/lists/super-bowl-winning-qb.json and
    super-bowl-losing-qb.json), whose details name the games: "7x: Super Bowls XXXVI, XXXVIII,
    XXXIX, XLIX, LI, LIII (Patriots); LV (Buccaneers)". Every game must come out with exactly
    one winning and one losing starter, and the team in the detail must be the team in the
    Super Bowl table; anything else is an error.
    """
    cached = getattr(ctx, "_sb_qb_starts", None)
    if cached is not None:
        return cached
    by_numeral = {g.numeral: g for g in GAMES}
    legends = cur._legend_index(cur.load_legends())
    specs = {s["id"]: s for s in cur.load_list_files()}
    out: dict[str, list[tuple[SuperBowl, bool]]] = defaultdict(list)
    for list_id, won in (("super-bowl-winning-qb", True), ("super-bowl-losing-qb", False)):
        seen: set[int] = set()
        for entry in specs[list_id]["answers"]:
            pid = cur.resolve_entry(ctx, legends, list_id, entry)
            found = _NUMERALS.findall(entry["detail"])
            assert found, (list_id, entry["name"], entry["detail"])
            for nums, team in found:
                for numeral in nums.split(", "):
                    g = by_numeral[numeral]
                    assert team_matches(g, g.winner if won else g.loser, team), (list_id, entry["name"], numeral, team)
                    assert g.n not in seen, (list_id, numeral)
                    seen.add(g.n)
                    out[pid].append((g, won))
        assert len(seen) == len(GAMES), (list_id, sorted(set(range(1, len(GAMES) + 1)) - seen))
    for games in out.values():
        games.sort(key=lambda t: t[0].n)
    ctx._sb_qb_starts = out  # type: ignore[attr-defined]
    return out


# ---------------------------------------------------------------------------
# Team answers
# ---------------------------------------------------------------------------


@family("sb-teams")
def sb_teams(ctx: Ctx):
    won, lost = _wins_losses()
    played = {fr: sorted(won.get(fr, []) + lost.get(fr, []), key=lambda g: g.n) for fr in set(won) | set(lost)}
    note = f"{ALL_NOTE}; {FRANCHISE_NOTE}"

    def q(key: str, prompt: str, answers: list[Answer], quality: int, extra: str = ""):
        return QuestionDraft(id=f"sb-teams:{key}", prompt=prompt, note=note + extra, family="sb-teams",
                             category="superbowl", entity_type="team", answers=answers, base_quality=quality)

    yield q("won", "Name a team that has won a Super Bowl.", _team_answers(won, "win"), 92)
    yield q("lost", "Name a team that has lost a Super Bowl.", _team_answers(lost, "loss", ), 88)
    yield q("won-2", "Name a team that has won more than one Super Bowl.",
            _team_answers({t: g for t, g in won.items() if len(g) >= 2}, "win", 2), 86)
    yield q("lost-2", "Name a team that has lost more than one Super Bowl.",
            _team_answers({t: g for t, g in lost.items() if len(g) >= 2}, "loss", 2), 82)
    yield q("played-5", "Name a team that has played in five or more Super Bowls.",
            [Answer(t, f"{len(gs)} Super Bowls ({_record(t, won, lost)})", sal(len(gs), 5))
             for t, gs in played.items() if len(gs) >= 5], 84)
    yield q("never-won", "Name a team that has never won a Super Bowl.",
            [Answer(t, f"{_record(t, won, lost)} in Super Bowls ({_games_detail(lost[t])})" if t in lost
                    else "Has never played in one", 1.0 + 0.25 * len(lost.get(t, [])))
             for t in sorted(TEAMS) if t not in won], 88)
    yield q("lost-never-won", "Name a team that has played in a Super Bowl but never won one.",
            [Answer(t, f"{_record(t, won, lost)}: lost {_games_detail(gs)}", sal(len(gs), 1))
             for t, gs in lost.items() if t not in won], 82)
    yield q("won-all", "Name a team that has never lost a Super Bowl it played in.",
            [Answer(t, f"{_record(t, won, lost)}: won {_games_detail(gs)}", sal(len(gs), 1))
             for t, gs in won.items() if t not in lost], 78)

    # By decade the game was played in.
    for decade in range(1970, LAST.date.year + 1, 10):
        gs = [g for g in GAMES if decade <= g.date.year <= decade + 9]
        if len(gs) < 5:
            continue
        span = f"Super Bowls {gs[0].numeral}-{gs[-1].numeral}, played {gs[0].date.year}-{gs[-1].date.year}"
        w: dict[str, list[SuperBowl]] = defaultdict(list)
        p: dict[str, list[SuperBowl]] = defaultdict(list)
        for g in gs:
            w[g.winner].append(g)
            p[g.winner].append(g)
            p[g.loser].append(g)
        yield QuestionDraft(
            id=f"sb-teams:won:{decade}s", prompt=f"Name a team that won a Super Bowl played in the {decade}s.",
            note=f"{span}; {FRANCHISE_NOTE}", family="sb-teams", category="superbowl", entity_type="team",
            answers=_team_answers(w, "win"), base_quality=82)
        yield QuestionDraft(
            id=f"sb-teams:played:{decade}s", prompt=f"Name a team that played in a Super Bowl in the {decade}s.",
            note=f"{span}; {FRANCHISE_NOTE}", family="sb-teams", category="superbowl", entity_type="team",
            answers=[Answer(t, f"{sum(g.winner == t for g in x)}-{sum(g.loser == t for g in x)}: {_games_detail(x)}",
                            sal(len(x), 1)) for t, x in p.items()], base_quality=78)


@family("sb-opponents")
def sb_opponents(ctx: Ctx):
    """Franchises a team has faced, beaten or lost to in Super Bowls."""
    faced: dict[str, dict[str, list[tuple[SuperBowl, bool]]]] = defaultdict(lambda: defaultdict(list))
    for g in GAMES:
        faced[g.winner][g.loser].append((g, True))
        faced[g.loser][g.winner].append((g, False))
    note = f"{ALL_NOTE}; {FRANCHISE_NOTE}"
    for fr in sorted(faced):
        opps = faced[fr]
        nick = team_nick(fr)
        specs: list[tuple[str, str, Callable[[bool], bool], int]] = [
            ("faced", f"Name a team the {nick} have faced in a Super Bowl.", lambda w: True, 82),
            ("beat", f"Name a team the {nick} have beaten in a Super Bowl.", lambda w: w, 80),
            ("lost-to", f"Name a team that has beaten the {nick} in a Super Bowl.", lambda w: not w, 80),
        ]
        for key, prompt, keep, quality in specs:
            answers = []
            for opp, rs in opps.items():
                rs = [(g, w) for g, w in rs if keep(w)]
                if not rs:
                    continue
                d = ", ".join(f"{g.numeral} ({'W' if w else 'L'} {g.winner_pts}-{g.loser_pts})" for g, w in rs)
                answers.append(Answer(opp, d, sal(len(rs), 1) * max(_recency(g) for g, _ in rs)))
            if len(answers) >= 5:
                yield QuestionDraft(id=f"sb-opponents:{key}:{fr.lower()}", prompt=prompt, note=note,
                                    family="sb-opponents", category="superbowl", entity_type="team",
                                    answers=answers, base_quality=quality)


# ---------------------------------------------------------------------------
# Super Bowl answers
# ---------------------------------------------------------------------------


def _sb_answer(g: SuperBowl, detail: str, weight: float = 1.0) -> Answer:
    return Answer(g.id, detail, round(_recency(g) * weight, 3))


def _sb_question(key: str, prompt: str, games: Iterable[tuple[SuperBowl, str]], quality: int,
                 note: str = "") -> QuestionDraft:
    return QuestionDraft(
        id=f"sb-games:{key}", prompt=prompt, note=f"{note or ALL_NOTE}. {NUMBER_HINT}.", family="sb-games",
        category="superbowl", entity_type="superbowl",
        answers=[_sb_answer(g, d) for g, d in games], base_quality=quality)


@family("sb-games")
def sb_games(ctx: Ctx):
    won, lost = _wins_losses()
    # A franchise's Super Bowls.
    for fr in sorted(TEAMS):
        nick = team_nick(fr)
        w, l = won.get(fr, []), lost.get(fr, [])
        both = sorted(w + l, key=lambda g: g.n)
        for key, prompt, gs, quality in (
            ("played", f"Name a Super Bowl the {nick} played in.", both, 84),
            ("won", f"Name a Super Bowl the {nick} won.", w, 84),
            ("lost", f"Name a Super Bowl the {nick} lost.", l, 80),
        ):
            if len(gs) >= 5:
                yield _sb_question(f"{key}:{fr.lower()}", prompt,
                                   [(g, f"{g.date_text}: {g.score_line}") for g in gs], quality,
                                   note=f"{ALL_NOTE}; {FRANCHISE_NOTE}")

    # Where it was played.
    by_metro: dict[str, list[SuperBowl]] = defaultdict(list)
    by_state: dict[str, list[SuperBowl]] = defaultdict(list)
    by_stadium: dict[str, list[SuperBowl]] = defaultdict(list)
    for g in GAMES:
        by_metro[g.metro].append(g)
        by_state[g.state].append(g)
        by_stadium[g.stadium].append(g)
    area = {"Miami": "the Miami area", "Los Angeles": "the Los Angeles area", "Phoenix": "the Phoenix area",
            "San Francisco Bay Area": "the San Francisco Bay Area"}
    for metro, gs in sorted(by_metro.items()):
        if len(gs) >= 5:
            cities = sorted({g.city.split(",")[0] for g in gs})
            where = f"{ALL_NOTE}" + (f"; counts games in {', '.join(cities)}" if len(cities) > 1 else "")
            yield _sb_question(f"site:{metro.lower().replace(' ', '-')}",
                               f"Name a Super Bowl played in {area.get(metro, metro)}.",
                               [(g, f"{g.date_text}, {g.venue}: {g.score_line}") for g in gs], 80, note=where)
    for state, gs in sorted(by_state.items()):
        if len(gs) >= 8:
            yield _sb_question(f"state:{state.lower()}", f"Name a Super Bowl played in {state}.",
                               [(g, f"{g.date_text}, {g.city.split(',')[0]}: {g.score_line}") for g in gs], 76)
    for stadium, gs in sorted(by_stadium.items()):
        if len(gs) >= 5:
            names = sorted({g.venue for g in gs} - {stadium})
            aka = f"; the stadium has also been called {', '.join(names)}" if names else ""
            the = "" if stadium.startswith(("Hard Rock", "State Farm", "NRG", "Raymond James")) else "the "
            yield _sb_question(f"stadium:{stadium.lower().replace(' ', '-').replace('.', '')}",
                               f"Name a Super Bowl played at {the}{stadium}.",
                               [(g, f"{g.date_text}: {g.score_line}") for g in gs], 74, note=ALL_NOTE + aka)

    # How it went.
    def line(g: SuperBowl) -> str:
        return f"{g.date_text}: {g.score_line}"

    yield _sb_question("margin-3", "Name a Super Bowl decided by three points or fewer.",
                       [(g, line(g)) for g in GAMES if g.margin <= 3], 86)
    yield _sb_question("margin-7", "Name a Super Bowl decided by a touchdown or less (seven points or fewer).",
                       [(g, line(g)) for g in GAMES if g.margin <= 7], 80)
    yield _sb_question("margin-21", "Name a Super Bowl won by 21 or more points.",
                       [(g, line(g)) for g in GAMES if g.margin >= 21], 84)
    yield _sb_question("winner-40", "Name a Super Bowl in which the winning team scored 40 or more points.",
                       [(g, line(g)) for g in GAMES if g.winner_pts >= 40], 80)
    yield _sb_question("loser-10", "Name a Super Bowl in which the losing team scored 10 points or fewer.",
                       [(g, line(g)) for g in GAMES if g.loser_pts <= 10], 76)
    yield _sb_question("total-60", "Name a Super Bowl in which the teams combined for 60 or more points.",
                       [(g, line(g)) for g in GAMES if g.winner_pts + g.loser_pts >= 60], 76)
    first_title: list[tuple[SuperBowl, str]] = []
    seen: set[str] = set()
    for g in GAMES:
        if g.winner not in seen:
            seen.add(g.winner)
            first_title.append((g, f"{g.date_text}: the {g.nick(g.winner)}' first, {g.winner_pts}-{g.loser_pts} over the {g.nick(g.loser)}"))
    yield _sb_question("first-title", "Name a Super Bowl in which a team won its first Super Bowl title.",
                       first_title, 80, note=f"{ALL_NOTE}; {FRANCHISE_NOTE}")

    # The MVP.
    def mvp(g: SuperBowl) -> str:
        team = g.nick(g.loser if g.mvps[0][2] else g.winner)
        return f"{' and '.join(f'{n} ({p})' for n, p, _ in g.mvps)}, {team}" + (" (lost)" if g.mvps[0][2] else "")

    groups = {
        "mvp-not-qb": ("Name a Super Bowl whose MVP was not a quarterback.", lambda p: p != "QB", 84),
        "mvp-wr": ("Name a Super Bowl whose MVP was a wide receiver.", lambda p: p == "WR", 82),
        "mvp-rb": ("Name a Super Bowl whose MVP was a running back.", lambda p: p == "RB", 82),
        "mvp-defense": ("Name a Super Bowl whose MVP was a defensive player.",
                        lambda p: p in ("LB", "S", "DE", "DT", "CB"), 84),
    }
    for key, (prompt, keep, quality) in groups.items():
        gs = [g for g in GAMES if any(keep(p) for _, p, _ in g.mvps)]
        yield _sb_question(key, prompt, [(g, f"{g.date_text}: {mvp(g)}") for g in gs], quality,
                           note=f"{ALL_NOTE}; Super Bowl XII had co-MVPs")

    # Starting quarterbacks with five or more.
    for pid, rs in sorted(qb_starts(ctx).items()):
        if len(rs) >= 5:
            yield QuestionDraft(
                id=f"sb-games:qb:{pid}", prompt=f"Name a Super Bowl {anchor_name(ctx, pid)} started at quarterback.",
                note=f"{ALL_NOTE}. {NUMBER_HINT}.", family="sb-games", category="superbowl",
                entity_type="superbowl", anchor=pid,
                answers=[_sb_answer(g, f"{g.date_text}: {'won' if w else 'lost'} {g.winner_pts}-{g.loser_pts} with the "
                                       f"{g.nick(g.winner if w else g.loser)}", 1.2 if w else 1.0) for g, w in rs],
                base_quality=84)

    # Head coaches with five or more.
    by_coach: dict[str, list[tuple[SuperBowl, bool]]] = defaultdict(list)
    for g in GAMES:
        by_coach[g.winner_coach].append((g, True))
        by_coach[g.loser_coach].append((g, False))
    for name, rs in sorted(by_coach.items()):
        if len(rs) >= 5:
            yield _sb_question(
                f"coach:{coach_id(name)}", f"Name a Super Bowl in which {name} was a head coach.",
                [(g, f"{g.date_text}: {'won' if w else 'lost'} {g.winner_pts}-{g.loser_pts} with the "
                     f"{g.nick(g.winner if w else g.loser)}") for g, w in rs], 80)


# ---------------------------------------------------------------------------
# Season answers
# ---------------------------------------------------------------------------


@family("sb-seasons")
def sb_seasons(ctx: Ctx):
    won, lost = _wins_losses()
    for fr in sorted(TEAMS):
        nick = team_nick(fr)
        w, l = won.get(fr, []), lost.get(fr, [])
        both = sorted(w + l, key=lambda g: g.n)
        for key, prompt, gs, quality in (
            ("played", f"Name a season in which the {nick} reached the Super Bowl.", both, 86),
            ("won", f"Name a season in which the {nick} won the Super Bowl.", w, 86),
        ):
            if len(gs) < 5:
                continue
            yield QuestionDraft(
                id=f"sb-seasons:{key}:{fr.lower()}", prompt=prompt, note=f"{SEASON_NOTE}; {FRANCHISE_NOTE}",
                family="sb-seasons", category="superbowl", entity_type="season",
                answers=[Answer(str(g.season),
                                f"Super Bowl {g.numeral}: {'beat' if g.winner == fr else 'lost to'} the "
                                f"{g.nick(g.loser if g.winner == fr else g.winner)} {g.winner_pts}-{g.loser_pts}",
                                1.3 if g.winner == fr and key == "played" else 1.0) for g in gs],
                base_quality=quality)

    for pid, rs in sorted(qb_starts(ctx).items()):
        if len(rs) >= 5:
            yield QuestionDraft(
                id=f"sb-seasons:qb:{pid}",
                prompt=f"Name a season in which {anchor_name(ctx, pid)} started the Super Bowl at quarterback.",
                note=SEASON_NOTE, family="sb-seasons", category="superbowl", entity_type="season", anchor=pid,
                answers=[Answer(str(g.season), f"Super Bowl {g.numeral}: {'won' if w else 'lost'} "
                                               f"{g.winner_pts}-{g.loser_pts} with the {g.nick(g.winner if w else g.loser)}",
                                1.2 if w else 1.0) for g, w in rs],
                base_quality=84)

    # Seasons by the kind of champion.
    def champs(key: str, prompt: str, keep: Callable[[SuperBowl], bool], quality: int, extra: str = ""):
        gs = [g for g in GAMES if keep(g)]
        return QuestionDraft(
            id=f"sb-seasons:{key}", prompt=prompt, note=SEASON_NOTE + extra, family="sb-seasons",
            category="superbowl", entity_type="season",
            answers=[Answer(str(g.season), f"Super Bowl {g.numeral}: {g.score_line}", 1.0) for g in gs],
            base_quality=quality)

    divisions: dict[tuple[str, str], list[str]] = defaultdict(list)
    for fr, (_, _, conf, div, _) in TEAMS.items():
        divisions[(conf, div)].append(fr)
    for (conf, div), teams in sorted(divisions.items()):
        names = ", ".join(team_nick(t) for t in sorted(teams, key=team_nick))
        if sum(g.winner in teams for g in GAMES) >= 5:
            yield champs(f"division:{conf.lower()}-{div.lower()}",
                         f"Name a season that ended with a team from today's {conf} {div} winning the Super Bowl.",
                         lambda g, teams=teams: g.winner in teams, 78,
                         f"; today's {conf} {div}: {names}, wherever they played then")


# ---------------------------------------------------------------------------
# Head coach answers
# ---------------------------------------------------------------------------


@family("sb-coaches")
def sb_coaches(ctx: Ctx):
    wins: dict[str, list[SuperBowl]] = defaultdict(list)
    losses: dict[str, list[SuperBowl]] = defaultdict(list)
    for g in GAMES:
        wins[coach_id(g.winner_coach)].append(g)
        losses[coach_id(g.loser_coach)].append(g)

    def detail(cid: str) -> str:
        parts = []
        if wins.get(cid):
            parts.append(f"won {_games_detail(wins[cid])}")
        if losses.get(cid):
            parts.append(f"lost {_games_detail(losses[cid])}")
        text = "; ".join(parts)
        return text[:1].upper() + text[1:]

    def weight(cid: str, n: int, ref: float = 1.0) -> float:
        latest = max(g.n for g in wins.get(cid, []) + losses.get(cid, []))
        return round(sal(n, ref) * (0.8 + 0.6 * (latest - 1) / max(1, LAST.n - 1)), 3)

    def q(key: str, prompt: str, ids: Iterable[str], count: Callable[[str], int], quality: int, ref: float = 1.0):
        return QuestionDraft(
            id=f"sb-coaches:{key}", prompt=prompt, note=f"{ALL_NOTE}; head coaches only", family="sb-coaches",
            category="superbowl", entity_type="coach",
            answers=[Answer(c, detail(c), weight(c, count(c), ref)) for c in ids], base_quality=quality)

    everyone = sorted(set(wins) | set(losses))
    total = lambda c: len(wins.get(c, [])) + len(losses.get(c, []))  # noqa: E731
    yield q("won", "Name a head coach who has won a Super Bowl.", sorted(wins), lambda c: len(wins[c]), 92)
    yield q("lost", "Name a head coach who has lost a Super Bowl.", sorted(losses), lambda c: len(losses[c]), 86)
    yield q("won-2", "Name a head coach who has won more than one Super Bowl.",
            [c for c in sorted(wins) if len(wins[c]) >= 2], lambda c: len(wins[c]), 88, 2)
    yield q("coached-3", "Name a head coach who has taken a team to three or more Super Bowls.",
            [c for c in everyone if total(c) >= 3], total, 84, 3)
    yield q("won-and-lost", "Name a head coach who has both won and lost a Super Bowl.",
            [c for c in everyone if c in wins and c in losses], total, 84, 2)
    yield q("never-won", "Name a head coach who has lost a Super Bowl and never won one.",
            [c for c in sorted(losses) if c not in wins], lambda c: len(losses[c]), 82)

"""College questions.

Families
  college-players     "Name a player from Alabama who has played in the NFL since 2000."
  college-position    "Name a quarterback from USC who has played in the NFL since 2000."
  college-producers   college-entity questions built from the draft
                      (first-overall picks, first-round QBs, a team's first-round picks ...)

Player-side scope: anyone who played in the NFL in 2000-2026 under the
nflq.membership rule. A player counts for EVERY school in his college history
(players.college lists them final school first: Joe Burrow counts for LSU and
Ohio State); the final school gets the higher salience. See nflq.colleges for
how school names are canonicalised.

College-side questions use draft.college (the school at draft time).
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any

from ..colleges import college_name, player_schools
from ..core import Answer, Ctx, QuestionDraft, family, slugify
from ..membership import GROUPS, clamp, code_then, membership
from ..teams import TEAMS
from .draft_picks import draft_rows, draft_team, team_pick_rows, traded_picks_note

PLAYER_NOTE = ("Played in the NFL in 2000-2026: a game or a game-day roster spot (active or inactive); "
               "injured reserve without playing, practice squad and offseason-only stints don't count. "
               "Any college the player attended counts, transfers included.")


def _school_names(ctx: Ctx) -> dict[str, str]:
    names: dict[str, str] = {}
    for (raw,) in ctx.con.execute("SELECT college FROM players WHERE college IS NOT NULL ORDER BY college").fetchall():
        for part in raw.split(";"):
            nm = college_name(part)
            if nm:
                names.setdefault(slugify(nm), nm)
    return names


def _players_by_school(ctx: Ctx) -> dict[str, list[tuple[str, int]]]:
    """school id -> [(pid, index of the school in his history: 0 = final school)]"""
    m = membership(ctx)
    out: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for pid in m.by_player:
        for i, cid in enumerate(player_schools(ctx.players[pid]["college"])):
            out[cid].append((pid, i))
    return out


def _career(ctx: Ctx, pid: str) -> tuple[list[int], list[str]]:
    teams = membership(ctx).teams_of(pid)
    seasons = sorted({s for ss in teams.values() for s in ss})
    order = [code_then(f, teams[f][0]) for f in sorted(teams, key=lambda f: teams[f][0])]
    return seasons, order


def _detail(ctx: Ctx, pid: str, idx: int, schools: list[str], names: dict[str, str]) -> str:
    seasons, order = _career(ctx, pid)
    pos = ctx.players[pid]["pos"] or ""
    teams = ", ".join(order[:3]) + ("..." if len(order) > 3 else "")
    span = f"{seasons[0]}-{seasons[-1]}" if seasons[0] != seasons[-1] else str(seasons[0])
    d = f"{pos}, {teams} {span}".strip(", ")
    if idx > 0:
        d += f" (finished at {names.get(schools[0], schools[0])})"
    return d


@family("college-players")
def college_players(ctx: Ctx):
    names = _school_names(ctx)
    for cid, members in sorted(_players_by_school(ctx).items()):
        if len(members) < 10:
            continue
        answers = []
        for pid, idx in members:
            seasons, _ = _career(ctx, pid)
            sal = clamp((0.4 + 0.12 * len(seasons)) * (1.0 if idx == 0 else 0.35))
            schools = player_schools(ctx.players[pid]["college"])
            answers.append(Answer(pid, _detail(ctx, pid, idx, schools, names), sal))
        if len(answers) > 800:
            continue
        q = min(76, 48 + len(answers) // 10)
        yield QuestionDraft(
            id=f"college-players:{cid}",
            prompt=f"Name a player from {names.get(cid, cid)} who has played in the NFL since 2000.",
            note=PLAYER_NOTE,
            family="college-players",
            category="college",
            answers=answers,
            base_quality=q,
        )


_POS_Q = {"QB": 70, "RB": 60, "WR": 60, "TE": 54, "OL": 48, "DL": 50, "LB": 50, "DB": 50, "KP": 44}


@family("college-position")
def college_position(ctx: Ctx):
    names = _school_names(ctx)
    m = membership(ctx)
    grps: dict[str, set[str]] = defaultdict(set)
    for r in m.rows:
        if r["grp"]:
            grps[r["pid"]].add(r["grp"])
    for cid, members in sorted(_players_by_school(ctx).items()):
        if len(members) < 60:
            continue  # position splits only for big programs
        for g, (sing, _plural) in GROUPS.items():
            sub = [(pid, idx) for pid, idx in members if g in grps[pid]]
            if len(sub) < 8:
                continue
            answers = []
            for pid, idx in sub:
                seasons, _ = _career(ctx, pid)
                sal = clamp((0.4 + 0.15 * len(seasons)) * (1.0 if idx == 0 else 0.35))
                schools = player_schools(ctx.players[pid]["college"])
                answers.append(Answer(pid, _detail(ctx, pid, idx, schools, names), sal))
            art = "an" if sing[0] in "aeiou" else "a"
            yield QuestionDraft(
                id=f"college-position:{cid}:{g.lower()}",
                prompt=f"Name {art} {sing} from {names.get(cid, cid)} who has played in the NFL since 2000.",
                note=PLAYER_NOTE + " Position as listed on an NFL roster.",
                family="college-position",
                category="college",
                answers=answers,
                base_quality=_POS_Q[g],
            )


# ---------------------------------------------------------------------------
# College entities, from the draft
# ---------------------------------------------------------------------------


def _college_answers(rows: list[dict[str, Any]], max_names: int = 2) -> list[Answer]:
    by: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        if r["cid"]:
            by[r["cid"]].append(r)
    out = []
    for cid, rs in by.items():
        rs = sorted(rs, key=lambda r: (r["season"], r["pick"]))
        shown = ", ".join(f"{r['name']} {r['season']}" for r in rs[-max_names:])
        detail = f"{len(rs)}: {shown}" + (" ..." if len(rs) > max_names else "") if len(rs) > 1 else shown
        out.append(Answer(cid, detail, clamp(0.6 + 0.4 * len(rs))))
    return out


@family("college-producers")
def college_producers(ctx: Ctx):
    rows = [r for r in draft_rows(ctx) if r["cid"]]
    # College questions do not need a player id: the answer is the school, so
    # picks who never played still count ("produced a first-overall pick").

    def q(qid: str, prompt: str, note: str, scope: list[dict[str, Any]], quality: int, min_n: int = 8):
        answers = _college_answers(scope)
        if min_n <= len(answers) <= 800:
            yield QuestionDraft(id=f"college-producers:{qid}", prompt=prompt, note=note,
                                family="college-producers", category="college", entity_type="college",
                                answers=answers, base_quality=quality)

    note = "Drafts {lo}-{hi}; school as listed at the draft."
    yield from q("pick1", "Name a college that has produced a first-overall NFL Draft pick since 1980.",
                 note.format(lo=1980, hi=2026), [r for r in rows if r["pick"] == 1], 86)
    yield from q("top3:since2000", "Name a college that has produced a top-3 NFL Draft pick since 2000.",
                 note.format(lo=2000, hi=2026), [r for r in rows if r["pick"] <= 3 and r["season"] >= 2000], 78)
    yield from q("top10:since2010", "Name a college that has produced a top-10 NFL Draft pick since 2010.",
                 note.format(lo=2010, hi=2026), [r for r in rows if r["pick"] <= 10 and r["season"] >= 2010], 72)
    yield from q("r1-qb:since1980", "Name a college that has produced a first-round quarterback since 1980.",
                 note.format(lo=1980, hi=2026), [r for r in rows if r["round"] == 1 and r["grp"] == "QB"], 82)
    yield from q("r1-qb:since2000", "Name a college that has produced a first-round quarterback since 2000.",
                 note.format(lo=2000, hi=2026),
                 [r for r in rows if r["round"] == 1 and r["grp"] == "QB" and r["season"] >= 2000], 80)
    for g, word in (("RB", "running back"), ("WR", "wide receiver"), ("TE", "tight end")):
        yield from q(f"r1-{g.lower()}:since2000",
                     f"Name a college that has produced a first-round {word} since 2000.",
                     note.format(lo=2000, hi=2026),
                     [r for r in rows if r["round"] == 1 and r["grp"] == g and r["season"] >= 2000], 66)
    # 5+ first-round picks since 2010
    since = [r for r in rows if r["round"] == 1 and r["season"] >= 2010]
    cnt: dict[str, int] = defaultdict(int)
    for r in since:
        cnt[r["cid"]] += 1
    for n in (5, 10):
        yield from q(f"r1-count{n}:since2010",
                     f"Name a college with {n} or more first-round NFL Draft picks since 2010.",
                     note.format(lo=2010, hi=2026), [r for r in since if cnt[r["cid"]] >= n], 74 if n == 5 else 72)
    # Hall of Famers drafted since 1980, by school.
    hof = [r for r in rows if r["hof"]]
    yield from q("hof:since1980", "Name a college whose player was drafted since 1980 and reached the Hall of Fame.",
                 "Pro Football Hall of Fame members drafted 1980-2026; school as listed at the draft.", hof, 70)
    # Pro Bowl quarterbacks drafted since 1980.
    yield from q("probowl-qb:since1980", "Name a college that produced a Pro Bowl quarterback drafted since 1980.",
                 "Quarterbacks drafted 1980-2026 who made at least one Pro Bowl; school as listed at the draft.",
                 [r for r in rows if r["grp"] == "QB" and r["probowls"] > 0], 76)
    # A team's first-round picks (a pick traded before he played for the drafting team counts for both).
    by_team = team_pick_rows(ctx, [r for r in rows if r["round"] == 1])
    for fr in sorted(TEAMS):
        for key, lo, hi, phrase in (("since1980", 1980, 2026, "since 1980"), ("since2000", 2000, 2026, "since 2000")):
            scope = [r for r in by_team.get(fr, []) if lo <= r["season"] <= hi]
            yield from q(f"team-r1:{fr.lower()}:{key}",
                         f"Name a college that produced a first-round pick of {draft_team(fr, lo)} {phrase}.",
                         note.format(lo=lo, hi=hi) + " Picks the team made itself." + traded_picks_note(ctx, scope),
                         scope, 62 if key == "since1980" else 58)

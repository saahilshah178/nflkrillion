"""Team roster questions, 2000-2026: who played for whom.

Families
  played-both          played for franchise A and franchise B (all 496 pairs)
  team-position        position group x team x era
  sb-roster            players on each Super Bowl winner and loser, 2000-2025 seasons
  notable-team-roster  players on historic regular seasons (16-0 Patriots, 0-16 Lions ...)
  one-team-career      10+ seasons, all with one franchise (league-wide and per team)
  journeyman           played for many franchises since 2000

"Played for" follows nflq.membership (see its docstring): an in-season roster
stint (active or game-day inactive) or a game appearance; practice-squad-only
and offseason-only stints never count.
"""
from __future__ import annotations

import math
from collections import defaultdict
from itertools import combinations

from ..core import Answer, Ctx, QuestionDraft, family
from ..membership import FIRST, GROUPS, LAST, clamp, fmt_years, membership, nick_then
from ..teams import TEAMS, team_nick

PLAYED_NOTE = (
    "Seasons 2000-2026. Counts time on the in-season roster (active or inactive on game days) "
    "or any game played for the team; practice-squad-only and offseason-only stints don't count."
)


def the_team(fr: str) -> str:
    """Prompt name of a franchise, true for every season since 2000."""
    if fr == "WAS":
        return "Washington"  # Redskins, Football Team, Commanders
    return f"the {team_nick(fr)}"


def same_division(a: str, b: str) -> bool:
    return TEAMS[a][2:4] == TEAMS[b][2:4]


def same_conference(a: str, b: str) -> bool:
    return TEAMS[a][2] == TEAMS[b][2]


ERAS: dict[str, tuple[int, int, str]] = {
    # key: (first, last, phrase used in prompt)
    "since2000": (2000, 2026, "since 2000"),
    "2000s": (2000, 2009, "in the 2000s"),
    "2010s": (2010, 2019, "in the 2010s"),
    "2020s": (2020, 2026, "in the 2020s"),
}
ERA_NOTE = {
    "since2000": "Seasons 2000-2026",
    "2000s": "Seasons 2000-2009",
    "2010s": "Seasons 2010-2019",
    "2020s": "Seasons 2020-2026 (2026 in progress)",
}


# ---------------------------------------------------------------------------
# Played for both A and B
# ---------------------------------------------------------------------------


@family("played-both")
def played_both(ctx: Ctx):
    m = membership(ctx)
    pair_answers: dict[tuple[str, str], list[Answer]] = defaultdict(list)
    for pid, teams in m.by_player.items():
        frs = sorted(teams)
        if len(frs) < 2:
            continue
        for a, b in combinations(frs, 2):
            sa, sb = teams[a], teams[b]
            first = sorted([(sa[0], a), (sb[0], b)])
            detail = ", ".join(f"{fr} {fmt_years(teams[fr])}" for _, fr in first)
            pair_answers[(a, b)].append(Answer(pid, detail, clamp(0.5 * math.sqrt(len(sa) * len(sb)))))
    for a, b in combinations(sorted(TEAMS), 2):
        answers = pair_answers.get((a, b), [])
        if same_division(a, b):
            q = 80
        elif same_conference(a, b):
            q = 70
        else:
            q = 64
        yield QuestionDraft(
            id=f"played-both:{a.lower()}:{b.lower()}",
            prompt=f"Name a player who has played for both {the_team(a)} and {the_team(b)} since 2000.",
            note=PLAYED_NOTE,
            family="played-both",
            category="teams",
            answers=answers,
            base_quality=q,
        )


# ---------------------------------------------------------------------------
# Position group x team x era
# ---------------------------------------------------------------------------

_GRP_QUALITY = {"QB": 70, "RB": 58, "WR": 58, "TE": 54, "OL": 46, "DL": 48, "LB": 50, "DB": 48, "KP": 46}


@family("team-position")
def team_position(ctx: Ctx):
    m = membership(ctx)
    # (fr, grp) -> pid -> seasons
    acc: dict[tuple[str, str], dict[str, list[int]]] = defaultdict(lambda: defaultdict(list))
    for r in m.rows:
        g = r["grp"]
        if g:
            acc[(r["fr"], g)][r["pid"]].append(r["season"])
    for fr in sorted(TEAMS):
        for g, (sing, _plural) in GROUPS.items():
            players = acc.get((fr, g), {})
            for era, (lo, hi, phrase) in ERAS.items():
                if g == "KP" and era != "since2000":
                    continue  # three or four names a decade: too thin
                answers = []
                for pid, seasons in players.items():
                    s = sorted({x for x in seasons if lo <= x <= hi})
                    if s:
                        answers.append(Answer(pid, f"{fr} {fmt_years(s)}", clamp(0.3 + 0.4 * len(s))))
                if not 8 <= len(answers) <= 800:
                    continue
                q = _GRP_QUALITY[g] - (0 if era == "since2000" else 6)
                yield QuestionDraft(
                    id=f"team-position:{fr.lower()}:{g.lower()}:{era}",
                    prompt=f"Name {'an' if sing[0] in 'aeiou' else 'a'} {sing} who played for {the_team(fr)} {phrase}.",
                    note=f"{ERA_NOTE[era]}. Position as listed on that season's roster. "
                    "Counts in-season roster time or any game played; practice squad doesn't count.",
                    family="team-position",
                    category="teams",
                    answers=answers,
                    base_quality=q,
                )


# ---------------------------------------------------------------------------
# Single famous team-seasons
# ---------------------------------------------------------------------------


def roman(n: int) -> str:
    if n == 50:
        return "50"
    vals = [(1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"),
            (50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")]
    out = ""
    for v, s in vals:
        while n >= v:
            out += s
            n -= v
    return out


def _season_answers(ctx: Ctx, fr: str, season: int) -> list[Answer]:
    m = membership(ctx)
    out = []
    for r in m.by_team_season.get((fr, season), []):
        bits = [r["pos"] or ctx.players[r["pid"]]["pos"] or ""]
        if r["jersey"]:
            bits.append(f"No. {r['jersey']}")
        g = r["games"]
        if g:
            bits.append(f"{g} game{'s' if g != 1 else ''}")
        sal = 1.0 if g is None else clamp(0.3 + g / 8, 0.3, 3.0)
        out.append(Answer(r["pid"], ", ".join(b for b in bits if b), sal))
    return out


TEAM_SEASON_NOTE = (
    "Anyone on that team's in-season roster (active or inactive on game days) or who played a game "
    "for them that season, playoffs included. Practice squad doesn't count."
)


@family("sb-roster")
def sb_roster(ctx: Ctx):
    rows = ctx.q(
        "SELECT season, winner_fr, loser_fr FROM games WHERE game_type = 'SB' "
        f"AND season BETWEEN {FIRST} AND {LAST} ORDER BY season"
    )
    for r in rows:
        s = r["season"]
        sb = f"Super Bowl {roman(s - 1965)}"
        for fr, verb, q in ((r["winner_fr"], "won", 78), (r["loser_fr"], "lost", 68)):
            yield QuestionDraft(
                id=f"sb-roster:{s}:{fr.lower()}",
                prompt=f"Name a player on the {s} {nick_then(fr, s)}, who {verb} {sb}.",
                note=TEAM_SEASON_NOTE,
                family="sb-roster",
                category="teams",
                answers=_season_answers(ctx, fr, s),
                base_quality=q,
            )


@family("notable-team-roster")
def notable_team_roster(ctx: Ctx):
    rows = ctx.q(f"""
        WITH t AS (
            SELECT season, home_fr AS fr, (home_score > away_score)::INT AS w, (home_score < away_score)::INT AS l,
                   (home_score = away_score)::INT AS ti FROM games WHERE game_type = 'REG'
            UNION ALL
            SELECT season, away_fr, (away_score > home_score)::INT, (away_score < home_score)::INT,
                   (home_score = away_score)::INT FROM games WHERE game_type = 'REG'
        )
        SELECT season, fr, sum(w) AS w, sum(l) AS l, sum(ti) AS t, count(*) AS g FROM t
        WHERE season BETWEEN {FIRST} AND {LAST - 1}
        GROUP BY ALL HAVING sum(w) >= 15 OR sum(w) <= 1
        ORDER BY season
    """)
    for r in rows:
        rec = f"{r['w']}-{r['l']}" + (f"-{r['t']}" if r["t"] else "")
        if r["w"] == r["g"] or r["l"] == r["g"]:
            how = f"went {rec} in the regular season"
            q = 82
        else:
            how = f"went {rec} in the regular season"
            q = 64 if r["w"] >= 15 else 58
        s, fr = r["season"], r["fr"]
        yield QuestionDraft(
            id=f"notable-team-roster:{s}:{fr.lower()}",
            prompt=f"Name a player on the {s} {nick_then(fr, s)}, who {how}.",
            note=TEAM_SEASON_NOTE,
            family="notable-team-roster",
            category="teams",
            answers=_season_answers(ctx, fr, s),
            base_quality=q,
        )


# ---------------------------------------------------------------------------
# Careers
# ---------------------------------------------------------------------------


_WORDS = {5: "five", 6: "six", 7: "seven", 8: "eight", 10: "ten"}


def _pre2000(ctx: Ctx) -> set[str]:
    return {r["pid"] for r in ctx.q("SELECT DISTINCT pid FROM rosters WHERE season < 2000 AND pid IS NOT NULL")}


@family("one-team-career")
def one_team_career(ctx: Ctx):
    m = membership(ctx)
    early = _pre2000(ctx)
    by_team: dict[str, list[tuple[str, list[int]]]] = defaultdict(list)
    for pid, teams in m.by_player.items():
        if len(teams) != 1 or pid in early:
            continue
        rookie = ctx.players[pid]["rookie"]
        if rookie is not None and rookie < FIRST:
            continue
        (fr, seasons), = teams.items()
        by_team[fr].append((pid, seasons))
    note = ("Careers that began in 2000 or later, every season with the same team "
            "(through 2026, so active careers count so far). A season counts with time on the in-season "
            "roster or a game played; practice squad doesn't count.")
    league = [Answer(pid, f"{fr} {fmt_years(s)}", clamp(0.2 * len(s)))
              for fr, lst in by_team.items() for pid, s in lst if len(s) >= 10]
    yield QuestionDraft(
        id="one-team-career:10",
        prompt="Name a player who debuted in 2000 or later and has played 10 or more seasons, all with one team.",
        note=note,
        family="one-team-career",
        category="teams",
        answers=league,
        base_quality=76,
    )
    for fr in sorted(TEAMS):
        lst = by_team.get(fr, [])
        for n in (10, 8, 7, 6):
            answers = [Answer(pid, fmt_years(s), clamp(0.25 * len(s))) for pid, s in lst if len(s) >= n]
            if len(answers) >= 8:
                break
        if len(answers) < 8:
            continue
        yield QuestionDraft(
            id=f"one-team-career:{fr.lower()}:{n}",
            prompt=(f"Name a player who debuted in 2000 or later and has spent his whole career, "
                    f"{_WORDS[n]} or more seasons, with {the_team(fr)}."),
            note=note,
            family="one-team-career",
            category="teams",
            answers=answers,
            base_quality=70,
        )


@family("journeyman")
def journeyman(ctx: Ctx):
    m = membership(ctx)
    note = ("Different franchises played for in seasons 2000-2026 (earlier stops don't count). "
            "Counts in-season roster time or any game played; practice squad doesn't count.")

    def detail(teams: dict[str, list[int]]) -> str:
        order = sorted(teams, key=lambda f: teams[f][0])
        return f"{len(teams)} teams: " + ", ".join(order)

    specs = [
        ("all", 7, "Name a player who has played for seven or more different teams since 2000.", 74),
        ("all", 8, "Name a player who has played for eight or more different teams since 2000.", 72),
        ("QB", 5, "Name a quarterback who has played for five or more different teams since 2000.", 80),
        ("QB", 7, "Name a quarterback who has played for seven or more different teams since 2000.", 78),
        ("RB", 5, "Name a running back who has played for five or more different teams since 2000.", 64),
        ("WR", 6, "Name a wide receiver who has played for six or more different teams since 2000.", 66),
        ("TE", 5, "Name a tight end who has played for five or more different teams since 2000.", 58),
        ("KP", 5, "Name a kicker or punter who has played for five or more different teams since 2000.", 60),
    ]
    # pid -> grp -> franchises where he was listed at that position group
    teams_at: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for r in m.rows:
        if r["grp"]:
            teams_at[r["pid"]][r["grp"]].add(r["fr"])
    for grp, n, prompt, q in specs:
        answers = []
        for pid, teams in m.by_player.items():
            if len(teams) < n:
                continue
            if grp != "all" and len(teams_at[pid][grp]) < n:
                continue
            answers.append(Answer(pid, detail(teams), clamp(0.4 * (len(teams) - n + 1) + 0.6)))
        yield QuestionDraft(
            id=f"journeyman:{grp.lower()}:{n}",
            prompt=prompt,
            note=note,
            family="journeyman",
            category="teams",
            answers=answers,
            base_quality=q,
        )

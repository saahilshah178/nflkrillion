"""Career-shape questions with long answer lists: journeys across teams, long careers, undrafted
players, and players who produced for several teams.

  current-players   "current player" (on a 2026 team, CURRENT) who played for 3+ / 4+ teams,
                    has played 10+ / 12+ seasons, or went undrafted
  many-teams        played for 3+ / 4+ teams at a position since 2000 (complements journeyman's
                    5+ / 7+ lists with lists of 100-400 names)
  scored-for-teams  scored / threw a touchdown for 3+ teams, a 1,000-yard season for two teams
  undrafted         undrafted players with a starting job or a big season

"Played for" follows nflq.membership (a game or a game-day roster spot; reserve-list-only
seasons do not count). Every current player's career is inside the membership data
(complete from 2000; the build asserts that no current player debuted earlier), so the
current-player questions need no "since 2000".

Undrafted: no pick in the draft table (1980 on) and no draft round in the players table, and
not a supplemental-draft pick (SUPPLEMENTAL: the draft table leaves those out). Careers that
began before 1980 are left out, since the draft table cannot tell.

Question ids carry the season of "current" (current-players:...:2026), so an id keeps its
meaning when the next season starts.
"""
from __future__ import annotations

from collections import defaultdict

from ..core import CURRENT_SEASON, FIRST_COMPLETE_STATS_SEASON, FIRST_STATS_SEASON, Answer, Ctx, QuestionDraft, family
from ..membership import COUNTS, clamp, code_then, membership
from ._common import SINCE, data_week, ensure, known, num, plural, sal, span, stats_span, to_now

# Supplemental-draft picks since 1980 (NFL supplemental draft, Wikipedia), by name and the year
# they were picked. The draft table holds only the regular draft, so without this list they
# would look undrafted (Josh Gordon, Terrelle Pryor, Jalen Thompson).
SUPPLEMENTAL: dict[str, int] = {
    "Bernie Kosar": 1985, "Cris Carter": 1987, "Brian Bosworth": 1987, "Bobby Humphrey": 1989,
    "Steve Walsh": 1989, "Timm Rosenbach": 1989, "Rob Moore": 1990, "Darren Mickell": 1992,
    "Dave Brown": 1992, "Mike Wahle": 1998, "Jamal Williams": 1998, "J'Juan Cherry": 1999,
    "Manny Wright": 2005, "Ahmad Brooks": 2006, "Paul Oliver": 2007, "Jared Gaither": 2007,
    "Jeremy Jarmon": 2009, "Harvey Unga": 2010, "Terrelle Pryor": 2011, "Josh Gordon": 2012,
    "Isaiah Battle": 2015, "Sam Beal": 2018, "Adonis Alexander": 2018, "Jalen Thompson": 2019,
}


def _supplemental_pids(ctx: Ctx) -> set[str]:
    out = set()
    for pid, r in ctx.players.items():
        y = SUPPLEMENTAL.get(r["name"] or "")
        if y is not None and r["rookie"] is not None and y <= r["rookie"] <= y + 1:
            out.add(pid)
    return out


def undrafted(ctx: Ctx) -> set[str]:
    """pids of undrafted players whose careers began in 1980 or later."""
    if not hasattr(ctx, "_undrafted"):
        drafted = {r["pid"] for r in ctx.q("SELECT DISTINCT pid FROM draft WHERE pid IS NOT NULL")}
        supp = _supplemental_pids(ctx)
        ctx._undrafted = {
            pid for pid, r in ctx.players.items()
            if pid not in drafted and pid not in supp and r["draft_round"] is None
            and r["rookie"] is not None and r["rookie"] >= 1980
        }
    return ctx._undrafted


def current_note(ctx: Ctx, counts: bool = True) -> str:
    w = data_week(ctx)
    through = f" (through Week {w})" if w is not None else ""
    out = f"Current player: played for or was on a game-day roster of a team in {CURRENT_SEASON}{through}."
    return out + (f" Counts {COUNTS}." if counts else "")


def _teams_detail(teams: dict[str, list[int]]) -> str:
    order = sorted(teams, key=lambda f: teams[f][0])
    return f"{len(teams)} teams: " + ", ".join(code_then(f, teams[f][0]) for f in order)


def _current(ctx: Ctx) -> dict[str, dict[str, list[int]]]:
    m = membership(ctx)
    cur = {pid: teams for pid, teams in m.by_player.items()
           if known(ctx, pid) and any(CURRENT_SEASON in s for s in teams.values())}
    early = [pid for pid in cur if (ctx.players[pid]["rookie"] or CURRENT_SEASON) < 2000]
    assert not early, f"current players who debuted before 2000: {early[:5]}"
    return cur


@family("current-players")
def current_players(ctx: Ctx):
    cur = _current(ctx)
    note = current_note(ctx)
    y = CURRENT_SEASON
    for n, word, q in [(3, "three", 86), (4, "four", 84)]:
        answers = [Answer(pid, _teams_detail(teams), clamp(0.5 + 0.5 * (len(teams) - n + 1)))
                   for pid, teams in cur.items() if len(teams) >= n]
        yield QuestionDraft(
            id=f"current-players:teams-{n}:{y}",
            prompt=f"Name a current player who has played for {word} or more NFL teams.",
            note=note,
            family="current-players", category="careers", answers=answers, base_quality=q,
        )
    for n, q in [(10, 86), (12, 84)]:
        answers = []
        for pid, teams in cur.items():
            seasons = sorted({s for ss in teams.values() for s in ss})
            if len(seasons) >= n:
                answers.append(Answer(pid, f"{len(seasons)} seasons, {span(seasons[0], seasons[-1])}",
                                      clamp(0.6 + 0.3 * (len(seasons) - n + 1))))
        yield QuestionDraft(
            id=f"current-players:seasons-{n}:{y}",
            prompt=f"Name a current player who has played in {n} or more NFL seasons.",
            note=note + " A season counts when he played for or dressed for a team that year.",
            family="current-players", category="careers", answers=answers, base_quality=q,
        )
    und = undrafted(ctx)
    answers = []
    for pid, teams in cur.items():
        if pid in und:
            seasons = sorted({s for ss in teams.values() for s in ss})
            answers.append(Answer(pid, f"Undrafted, {ctx.players[pid]['rookie']}; {plural(len(seasons), 'season')}",
                                  clamp(0.5 + 0.15 * len(seasons))))
    yield QuestionDraft(
        id=f"current-players:undrafted:{y}",
        prompt="Name a current player who went undrafted.",
        note=note + " Undrafted: not picked in the NFL Draft (supplemental-draft picks don't count as undrafted).",
        family="current-players", category="careers", answers=answers, base_quality=84,
    )


@family("many-teams")
def many_teams(ctx: Ctx):
    """Played for N+ franchises since 2000, listed at the position group with N+ of them."""
    m = membership(ctx)
    note = ("Different franchises played for in seasons 2000-2026 (earlier stops don't count), "
            f"at that position. Counts {COUNTS}.")
    teams_at: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for r in m.rows:
        if r["grp"]:
            teams_at[r["pid"]][r["grp"]].add(r["fr"])
    specs = [
        ("QB", 3, "quarterback", "three", 86),
        ("RB", 4, "running back", "four", 80),
        ("WR", 4, "wide receiver", "four", 80),
        ("TE", 4, "tight end", "four", 74),
    ]
    for grp, n, word, nword, q in specs:
        answers = []
        for pid, teams in m.by_player.items():
            if known(ctx, pid) and len(teams_at[pid][grp]) >= n:
                answers.append(Answer(pid, _teams_detail(teams), clamp(0.5 + 0.4 * (len(teams_at[pid][grp]) - n + 1))))
        yield QuestionDraft(
            id=f"many-teams:{grp.lower()}:{n}",
            prompt=f"Name a {word} who has played for {nword} or more different teams since 2000.",
            note=note,
            family="many-teams", category="careers", answers=answers, base_quality=q,
        )


@family("scored-for-teams")
def scored_for_teams(ctx: Ctx):
    """Touchdowns (play-by-play, 2001 on) and 1,000-yard seasons (x_season) for several franchises."""
    first = FIRST_COMPLETE_STATS_SEASON
    note = f"Regular season and playoffs, {stats_span(ctx)}; teams counted by the franchise he scored for"
    specs = [
        ("td-3", "td_player_id", "(rush_touchdown = 1 OR pass_touchdown = 1 OR return_touchdown = 1)", 3,
         f"Name a player who scored a touchdown for three or more teams {SINCE}.", 84),
        ("td-pass-3", "passer_player_id", "pass_touchdown = 1", 3,
         f"Name a quarterback who threw a touchdown pass for three or more teams {SINCE}.", 86),
        ("td-catch-4", "receiver_player_id", "pass_touchdown = 1", 4,
         f"Name a player who caught a touchdown pass for four or more teams {SINCE}.", 82),
    ]
    for key, col, cond, n, prompt, q in specs:
        tcol = "td_team" if col == "td_player_id" else "posteam"
        rows = ctx.q(f"""
            SELECT pid({col}) AS pid, fr({tcol}, season) AS fr, min(season) AS a, max(season) AS b, count(*) AS tds
            FROM pbp WHERE {cond} AND coalesce(two_point_attempt, 0) = 0 AND season >= {first}
              AND {col} IS NOT NULL AND {tcol} IS NOT NULL
            GROUP BY 1, 2
        """)
        by: dict[str, list[dict]] = defaultdict(list)
        for r in rows:
            if known(ctx, r["pid"]):
                by[r["pid"]].append(r)
        answers = []
        for pid, rs in by.items():
            if len(rs) < n:
                continue
            rs.sort(key=lambda r: r["a"])
            d = f"{len(rs)} teams: " + ", ".join(code_then(r["fr"], r["a"]) for r in rs)
            answers.append(Answer(pid, d, clamp(0.5 + 0.4 * (len(rs) - n + 1))))
        yield QuestionDraft(
            id=f"scored-for-teams:{key}", prompt=prompt, note=note,
            family="scored-for-teams", category="careers", answers=answers, base_quality=q,
        )
    # A 1,000-yard rushing or receiving season for two or more franchises.
    ensure(ctx, "x_season")
    rows = ctx.q(f"""
        WITH t AS (
            SELECT pid, season, fr,
                   sum(rushing_yards) AS ry, sum(receiving_yards) AS cy
            FROM stats_week WHERE season >= {first} AND season_type = 'REG' AND pid IS NOT NULL
            GROUP BY 1, 2, 3
        )
        SELECT x.pid, x.season, x.rushing_yards AS ry, x.receiving_yards AS cy, t.fr
        FROM x_season x JOIN t ON t.pid = x.pid AND t.season = x.season
        WHERE (x.rushing_yards >= 1000 OR x.receiving_yards >= 1000)
          AND (t.ry >= 1000 OR t.cy >= 1000)
    """)
    by2: dict[str, dict[str, list[int]]] = defaultdict(lambda: defaultdict(list))
    for r in rows:
        if known(ctx, r["pid"]):
            by2[r["pid"]][r["fr"]].append(r["season"])
    answers = []
    for pid, teams in by2.items():
        if len(teams) >= 2:
            order = sorted(teams, key=lambda f: teams[f][0])
            d = ", ".join(f"{code_then(f, teams[f][0])} {', '.join(str(s) for s in sorted(teams[f])[:3])}" for f in order)
            answers.append(Answer(pid, d, clamp(0.5 + 0.4 * (len(teams) - 1))))
    yield QuestionDraft(
        id="scored-for-teams:1000-yd-2",
        prompt=f"Name a player who had a 1,000-yard rushing or receiving season for two or more teams {SINCE}.",
        note=f"Regular season, {stats_span(ctx)}; the 1,000 yards all with that team (traded players' split seasons count only if one team got all 1,000)",
        family="scored-for-teams", category="careers", answers=answers, base_quality=84,
    )


@family("undrafted")
def undrafted_family(ctx: Ctx):
    und = undrafted(ctx)
    # Quarterbacks who started a game (games table, complete from 1999).
    rows = ctx.q("""
        WITH s AS (SELECT home_qb_pid AS pid, season FROM games UNION ALL SELECT away_qb_pid, season FROM games)
        SELECT pid, count(*) AS n, min(season) AS a, max(season) AS b FROM s WHERE pid IS NOT NULL GROUP BY pid
    """)
    yield QuestionDraft(
        id="undrafted:qb-start",
        prompt=f"Name an undrafted quarterback who has started an NFL game since {FIRST_STATS_SEASON}.",
        note=f"Regular season and playoffs, {to_now(ctx, FIRST_STATS_SEASON)}. "
             "Undrafted: not picked in the NFL Draft (supplemental-draft picks don't count as undrafted).",
        family="undrafted", category="careers",
        answers=[Answer(r["pid"], f"{plural(r['n'], 'start')}, {span(r['a'], r['b'])}", sal(r["n"], 8))
                 for r in rows if r["pid"] in und and known(ctx, r["pid"])],
        base_quality=84,
    )
    ensure(ctx, "x_season")
    rows = ctx.q("""
        SELECT pid, season, rushing_yards AS ry, receiving_yards AS cy FROM x_season
        WHERE pid IS NOT NULL AND (rushing_yards >= 1000 OR receiving_yards >= 1000)
    """)
    by: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        if r["pid"] in und and known(ctx, r["pid"]):
            by[r["pid"]].append(r)
    answers = []
    for pid, rs in by.items():
        best = max(rs, key=lambda r: max(r["ry"], r["cy"]))
        kind = "rush" if best["ry"] >= best["cy"] else "rec"
        d = f"{num(max(best['ry'], best['cy']))} {kind} yds in {best['season']}" + (f" ({len(rs)}x)" if len(rs) > 1 else "")
        answers.append(Answer(pid, d, clamp(0.6 + 0.3 * len(rs))))
    yield QuestionDraft(
        id="undrafted:1000-yd",
        prompt=f"Name an undrafted player with a 1,000-yard rushing or receiving season {SINCE}.",
        note=f"Regular season, {stats_span(ctx)}. Undrafted: not picked in the NFL Draft "
             "(supplemental-draft picks don't count as undrafted).",
        family="undrafted", category="careers", answers=answers, base_quality=86,
    )

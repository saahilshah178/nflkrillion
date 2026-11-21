"""Single-game feats, rookie seasons and age feats (2001 to date; young starters 1999 to date).

Everything built on stats_week / stats_season / pbp starts at FIRST_COMPLETE_STATS_SEASON
(1999 and 2000 miss whole games, core.MISSING_STATS_GAMES); the young-starter question
uses only the games table, complete from 1999.

Single games come from stats_week (regular season and playoffs). Rookie seasons
use players.rookie (the league's rookie season), and only count when that is
also the first season the player appears in the weekly stats. Ages use
players.birth_date against the game date.
"""
from __future__ import annotations

from collections import defaultdict

from ..core import FIRST_COMPLETE_STATS_SEASON, FIRST_STATS_SEASON, Answer, Ctx, QuestionDraft, family
from ._common import SINCE, known, margin_sal, num, plural, sal, stats_span, team_then, to_now

FIRST = FIRST_COMPLETE_STATS_SEASON


def _note(ctx: Ctx) -> str:
    return f"Regular season and playoffs, {stats_span(ctx)}"

# key, SQL expression, threshold, extra filter, prompt, unit, base quality
GAME_SPECS = [
    ("pass-td", "passing_tds", 5, "", f"Name a quarterback who threw 5 or more touchdown passes in a game {SINCE}.", "TD passes", 84),
    ("pass-td", "passing_tds", 6, "", f"Name a quarterback who threw 6 or more touchdown passes in a game {SINCE}.", "TD passes", 84),
    ("pass-yds", "passing_yards", 450, "", f"Name a quarterback who passed for 450 or more yards in a game {SINCE}.", "pass yds", 80),
    ("pass-yds", "passing_yards", 500, "", f"Name a quarterback who passed for 500 or more yards in a game {SINCE}.", "pass yds", 84),
    ("rush-yds", "rushing_yards", 200, "", f"Name a player who ran for 200 or more yards in a game {SINCE}.", "rush yds", 86),
    ("rush-td", "rushing_tds", 4, "", f"Name a player who ran for 4 or more touchdowns in a game {SINCE}.", "rush TDs", 80),
    ("rec-yds", "receiving_yards", 200, "", f"Name a player with 200 or more receiving yards in a game {SINCE}.", "rec yds", 84),
    ("rec-td", "receiving_tds", 3, "", f"Name a player who caught 3 or more touchdown passes in a game {SINCE}.", "TD catches", 74),
    ("rec", "receptions", 15, "", f"Name a player who caught 15 or more passes in a game {SINCE}.", "catches", 76),
    ("total-td", "rushing_tds + receiving_tds", 4, "",
     f"Name a player who scored 4 or more rushing and receiving touchdowns in a game {SINCE}.", "TDs", 78),
    ("qb-rush-yds", "rushing_yards", 150, "AND position = 'QB'",
     f"Name a quarterback who ran for 150 or more yards in a game {SINCE}.", "rush yds", 80),
    ("sacks", "def_sacks", 4, "", f"Name a player with 4 or more sacks in a game {SINCE}.", "sacks", 80),
    ("def-int", "def_interceptions", 3, "", f"Name a player with 3 or more interceptions in a game {SINCE}.", "INTs", 76),
    ("fg", "fg_made", 6, "", f"Name a kicker who made 6 or more field goals in a game {SINCE}.", "FGs", 66),
]


# Single games stats_week over-credits enough to cross a GAME_SPECS threshold: (key, name, position,
# game_id, value in stats_week). Excluded from that key's question with the official figure noted.
# Single games were not audited one by one; this is the known play-by-play error that crosses a
# threshold here.
NOT_OFFICIAL_GAMES: list[tuple[str, str, str, str, float]] = [
    # 2011 Week 13 Lions at Saints: officially about 400 passing yards (his official 2011 total is
    # 5,038, 62 below stats_season), so not a 450-yard game. Brees (401 here, 342 officially) is
    # below 450 either way.
    ("pass-yds", "Matthew Stafford", "QB", "2011_13_DET_NO", 461),
]


def _not_official(ctx: Ctx) -> set[tuple[str, str, str]]:
    out = set()
    for key, name, pos, game_id, _have in NOT_OFFICIAL_GAMES:
        pid = ctx.resolver.find(name, pos=pos, year=int(game_id[:4]))
        assert pid, name
        out.add((key, pid, game_id))
    return out


def _v(x) -> str:
    x = float(x)
    return num(int(x) if x.is_integer() else x)


@family("game-feat")
def game_feat(ctx: Ctx):
    skip = _not_official(ctx)
    for key, expr, thr, extra, prompt, unit, q in GAME_SPECS:
        rows = ctx.q(f"""
            SELECT pid, season, week, season_type, opp_fr, game_id, {expr} AS v
            FROM stats_week WHERE pid IS NOT NULL AND season >= {FIRST} AND {expr} >= {thr} {extra}
        """)
        by: dict[str, list[dict]] = defaultdict(list)
        for r in rows:
            if known(ctx, r["pid"]) and (key, r["pid"], r["game_id"]) not in skip:
                by[r["pid"]].append(r)
        answers = []
        for p, rs in by.items():
            best = max(rs, key=lambda r: (r["v"], r["season"]))
            opp = f" vs {team_then(best['opp_fr'], best['season'])}" if best["opp_fr"] else ""
            d = f"{_v(best['v'])} {unit}{opp}, {best['season']}" + (" playoffs" if best["season_type"] == "POST" else "")
            if len(rs) > 1:
                d += f" ({len(rs)}x)"
            answers.append(Answer(p, d, round(min(6.0, margin_sal(float(best["v"]), thr) * (1 + 0.3 * (len(rs) - 1))), 3)))
        yield QuestionDraft(
            id=f"game-feat:{key}:{thr}",
            prompt=prompt,
            note=_note(ctx),
            family="game-feat",
            category="stats",
            answers=answers,
            base_quality=q,
        )


ROOKIE_SPECS = [
    ("rush-yds", "rushing_yards", 1000, f"Name a player who ran for 1,000 yards as a rookie {SINCE}.", "rush yds", 84),
    ("rec-yds", "receiving_yards", 1000, f"Name a player with 1,000 receiving yards as a rookie {SINCE}.", "rec yds", 84),
    ("pass-yds", "passing_yards", 3500, f"Name a quarterback who passed for 3,500 yards as a rookie {SINCE}.", "pass yds", 82),
    ("pass-td", "passing_tds", 20, f"Name a quarterback who threw 20 or more touchdown passes as a rookie {SINCE}.", "TD passes", 82),
    ("sacks", "def_sacks", 10, f"Name a player with 10 or more sacks as a rookie {SINCE}.", "sacks", 80),
    ("def-int", "def_interceptions", 5, f"Name a player with 5 or more interceptions as a rookie {SINCE}.", "INTs", 72),
    ("rec", "receptions", 80, f"Name a player who caught 80 or more passes as a rookie {SINCE}.", "catches", 78),
]


@family("rookie-season")
def rookie_season(ctx: Ctx):
    for key, col, thr, prompt, unit, q in ROOKIE_SPECS:
        rows = ctx.q(f"""
            WITH first AS (SELECT pid, min(season) AS s FROM stats_week WHERE pid IS NOT NULL GROUP BY pid)
            SELECT s.pid, s.season, s.{col} AS v, s.fr
            FROM stats_season s JOIN players p USING (pid) JOIN first f USING (pid)
            WHERE s.season = p.rookie AND s.season = f.s AND s.season >= {FIRST} AND s.{col} >= {thr}
        """)
        yield QuestionDraft(
            id=f"rookie-season:{key}:{thr}",
            prompt=prompt,
            note=f"Regular season, {stats_span(ctx)}; rookie season as listed in league data",
            family="rookie-season",
            category="stats",
            answers=[Answer(r["pid"], f"{_v(r['v'])} {unit} in {r['season']} ({team_then(r['fr'], r['season'])})" if r["fr"]
                            else f"{_v(r['v'])} {unit} in {r['season']}",
                            margin_sal(float(r["v"]), thr)) for r in rows if known(ctx, r["pid"])],
            base_quality=q,
        )


@family("age-feat")
def age_feat(ctx: Ctx):
    """Feats by age at the date of the game (players.birth_date)."""
    specs = [
        ("td-pass-40", "pass_touchdown = 1", "passer_player_id", ">= 40",
         f"Name a quarterback who threw a touchdown pass at age 40 or older {SINCE}.", "TD pass", 84),
        ("td-36", "(rush_touchdown = 1 OR pass_touchdown = 1) AND td_player_id IS NOT NULL", "td_player_id", ">= 36",
         f"Name a player who scored a rushing or receiving touchdown at age 36 or older {SINCE}.", "TD", 74),
        ("fg-44", "field_goal_attempt = 1 AND field_goal_result = 'made'", "kicker_player_id", ">= 44",
         f"Name a kicker who made a field goal at age 44 or older {SINCE}.", "FG", 72),
    ]
    for key, cond, col, age_cmp, prompt, unit, q in specs:
        thr = int(age_cmp.split()[-1])
        rows = ctx.q(f"""
            WITH plays AS (
                SELECT pid({col}) AS pid, CAST(game_date AS DATE) AS gd, season
                FROM pbp WHERE {cond} AND coalesce(two_point_attempt, 0) = 0 AND season >= {FIRST}
            )
            SELECT p.pid, max(gd) AS last_gd, count(*) AS n, min(season) AS a, max(season) AS b,
                   max(date_diff('year', CAST(pl.birth_date AS DATE), gd)
                       - CASE WHEN strftime(gd, '%m%d') < strftime(CAST(pl.birth_date AS DATE), '%m%d') THEN 1 ELSE 0 END) AS age
            FROM plays p JOIN players pl ON pl.pid = p.pid
            WHERE pl.birth_date IS NOT NULL AND gd >= CAST(pl.birth_date AS DATE) + INTERVAL {thr} YEAR
            GROUP BY p.pid
        """)
        yield QuestionDraft(
            id=f"age-feat:{key}",
            prompt=prompt,
            note=_note(ctx) + "; age on the day of the game",
            family="age-feat",
            category="stats",
            answers=[Answer(r["pid"], f"{plural(r['n'], unit, unit + ('es' if unit.endswith('s') else 's'))} at {thr}+, oldest at {r['age']} ({r['b']})",
                            sal(r["age"] - thr + 1, 1)) for r in rows if known(ctx, r["pid"])],
            base_quality=q,
        )
    # Young starting quarterbacks: games table only, complete from 1999.
    rows = ctx.q("""
        WITH s AS (SELECT home_qb_pid AS pid, gameday FROM games UNION ALL SELECT away_qb_pid, gameday FROM games)
        SELECT s.pid, min(gameday) AS first_gd, count(*) AS n
        FROM s JOIN players pl ON pl.pid = s.pid
        WHERE pl.birth_date IS NOT NULL AND gameday < CAST(pl.birth_date AS DATE) + INTERVAL 22 YEAR
        GROUP BY s.pid
    """)
    yield QuestionDraft(
        id="age-feat:qb-start-under-22",
        prompt=f"Name a quarterback who started a game before his 22nd birthday since {FIRST_STATS_SEASON}.",
        note=f"Regular season and playoffs, {to_now(ctx, FIRST_STATS_SEASON)}; age on the day of the game",  # games only
        family="age-feat",
        category="games",
        answers=[Answer(r["pid"], f"{plural(r['n'], 'start')} before 22, first on {r['first_gd']}", sal(r["n"], 3))
                 for r in rows if known(ctx, r["pid"])],
        base_quality=70,
    )

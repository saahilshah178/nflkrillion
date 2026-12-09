"""Season and career statistical feats and league leaders (regular season, 2001 to date).

Source: x_season = stats_season (nflverse regular-season player totals; a traded
player's season is summed across his teams) from FIRST_COMPLETE_STATS_SEASON, since
1999 and 2000 miss whole games (core.MISSING_STATS_GAMES), with the hand-checked
OFFICIAL_SEASON_TOTALS applied. Seasons of 2026 count once a player has already
reached the threshold, since the season is in progress.
"""
from __future__ import annotations

from collections import defaultdict

from ..core import FIRST_COMPLETE_STATS_SEASON, Answer, Ctx, QuestionDraft, family
from ._common import (LAST_FULL_SEASON, SINCE, STATS_SPAN_FULL, ensure, known, margin_sal, num, recency_sal, span,
                      stats_span, table)

FIRST = FIRST_COMPLETE_STATS_SEASON

# key, SQL value expression, threshold, extra filter, prompt, unit, base quality
SEASON_SPECS: list[tuple[str, str, float, str, str, str, int]] = [
    ("pass-yds", "passing_yards", 4500, "", f"Name a quarterback who passed for 4,500 yards in a season {SINCE}.", "yds", 86),
    ("pass-yds", "passing_yards", 5000, "", f"Name a quarterback who passed for 5,000 yards in a season {SINCE}.", "yds", 90),
    ("pass-td", "passing_tds", 35, "", f"Name a quarterback who threw 35 or more touchdown passes in a season {SINCE}.", "TD passes", 86),
    ("pass-td", "passing_tds", 40, "", f"Name a quarterback who threw 40 or more touchdown passes in a season {SINCE}.", "TD passes", 89),
    ("pass-int", "passing_interceptions", 20, "", f"Name a quarterback who threw 20 or more interceptions in a season {SINCE}.", "INTs", 78),
    ("cmp-pct", "100.0 * completions / attempts", 70, "AND attempts >= 300",
     f"Name a quarterback who completed 70% of his passes in a season {SINCE}.", "%", 74),
    ("qb-rush-yds", "rushing_yards", 600, "AND position = 'QB'",
     f"Name a quarterback who ran for 600 or more yards in a season {SINCE}.", "rush yds", 84),
    ("qb-dual", "least(passing_yards / 3000.0, rushing_yards / 600.0) * 3000", 3000, "AND rushing_yards >= 600",
     f"Name a quarterback who passed for 3,000 yards and ran for 600 in the same season {SINCE}.", "", 80),
    ("rush-yds", "rushing_yards", 1500, "", f"Name a player who ran for 1,500 yards in a season {SINCE}.", "yds", 86),
    ("rush-yds", "rushing_yards", 1800, "", f"Name a player who ran for 1,800 yards in a season {SINCE}.", "yds", 86),
    ("rush-yds", "rushing_yards", 2000, "", f"Name a player who ran for 2,000 yards in a season {SINCE}.", "yds", 93),
    ("rush-td", "rushing_tds", 15, "", f"Name a player who ran for 15 or more touchdowns in a season {SINCE}.", "rush TDs", 82),
    ("rush-td", "rushing_tds", 18, "", f"Name a player who ran for 18 or more touchdowns in a season {SINCE}.", "rush TDs", 84),
    ("rec-yds", "receiving_yards", 1400, "", f"Name a player with 1,400 receiving yards in a season {SINCE}.", "yds", 86),
    ("rec-yds", "receiving_yards", 1500, "", f"Name a player with 1,500 receiving yards in a season {SINCE}.", "yds", 87),
    ("rec-yds", "receiving_yards", 1600, "", f"Name a player with 1,600 receiving yards in a season {SINCE}.", "yds", 87),
    ("rec", "receptions", 110, "", f"Name a player who caught 110 or more passes in a season {SINCE}.", "catches", 82),
    ("rec", "receptions", 120, "", f"Name a player who caught 120 or more passes in a season {SINCE}.", "catches", 84),
    ("rec-td", "receiving_tds", 14, "", f"Name a player who caught 14 or more touchdown passes in a season {SINCE}.", "TD catches", 84),
    ("te-rec-td", "receiving_tds", 12, "AND position = 'TE'",
     f"Name a tight end who caught 12 or more touchdown passes in a season {SINCE}.", "TD catches", 82),
    ("te-rec-yds", "receiving_yards", 1000, "AND position = 'TE'",
     f"Name a tight end with a 1,000-yard receiving season {SINCE}.", "yds", 86),
    ("te-rec", "receptions", 90, "AND position = 'TE'",
     f"Name a tight end who caught 90 or more passes in a season {SINCE}.", "catches", 80),
    ("rb-rec", "receptions", 70, "AND position = 'RB'",
     f"Name a running back who caught 70 or more passes in a season {SINCE}.", "catches", 78),
    ("rb-rec", "receptions", 80, "AND position = 'RB'",
     f"Name a running back who caught 80 or more passes in a season {SINCE}.", "catches", 80),
    ("scrimmage-yds", "rushing_yards + receiving_yards", 2000, "",
     f"Name a player with 2,000 yards from scrimmage in a season {SINCE}.", "scrimmage yds", 86),
    ("total-td", "rushing_tds + receiving_tds", 20, "",
     f"Name a player who scored 20 or more rushing and receiving touchdowns in a season {SINCE}.", "TDs", 84),
    ("sacks", "def_sacks", 15, "", f"Name a player with 15 or more sacks in a season {SINCE}.", "sacks", 86),
    ("sacks", "def_sacks", 17, "", f"Name a player with 17 or more sacks in a season {SINCE}.", "sacks", 86),
    ("def-int", "def_interceptions", 8, "", f"Name a player with 8 or more interceptions in a season {SINCE}.", "INTs", 80),
    ("def-int", "def_interceptions", 9, "", f"Name a player with 9 or more interceptions in a season {SINCE}.", "INTs", 80),
    ("solo-tackles", "def_tackles_solo", 100, "", f"Name a player with 100 or more solo tackles in a season {SINCE}.", "solo tackles", 58),
    ("forced-fumbles", "def_fumbles_forced", 6, "", f"Name a player who forced 6 or more fumbles in a season {SINCE}.", "forced fumbles", 66),
    ("fg-made", "fg_made", 36, "", f"Name a kicker who made 36 or more field goals in a season {SINCE}.", "FGs", 68),
    # Round-number milestones with long answer lists (hundreds of names: every one-time
    # 1,000-yard back is a deep cut). Seasons within 1% of these thresholds were checked
    # against official totals (OFFICIAL_SEASON_TOTALS, "wide thresholds" audit).
    ("rush-yds", "rushing_yards", 1000, "", f"Name a player who ran for 1,000 yards in a season {SINCE}.", "yds", 90),
    ("rush-yds", "rushing_yards", 1200, "", f"Name a player who ran for 1,200 yards in a season {SINCE}.", "yds", 86),
    ("rec-yds", "receiving_yards", 1000, "", f"Name a player with 1,000 receiving yards in a season {SINCE}.", "yds", 90),
    ("rec-yds", "receiving_yards", 1200, "", f"Name a player with 1,200 receiving yards in a season {SINCE}.", "yds", 86),
    ("pass-yds", "passing_yards", 4000, "", f"Name a quarterback who passed for 4,000 yards in a season {SINCE}.", "yds", 88),
    ("pass-td", "passing_tds", 30, "", f"Name a quarterback who threw 30 or more touchdown passes in a season {SINCE}.", "TD passes", 86),
    ("rec", "receptions", 100, "", f"Name a player who caught 100 or more passes in a season {SINCE}.", "catches", 86),
    ("rec-td", "receiving_tds", 10, "", f"Name a player who caught 10 or more touchdown passes in a season {SINCE}.", "TD catches", 86),
    ("rush-td", "rushing_tds", 12, "", f"Name a player who ran for 12 or more touchdowns in a season {SINCE}.", "rush TDs", 82),
    ("sacks", "def_sacks", 10, "", f"Name a player with 10 or more sacks in a season {SINCE}.", "sacks", 88),
    ("sacks", "def_sacks", 12, "", f"Name a player with 12 or more sacks in a season {SINCE}.", "sacks", 86),
    ("def-int", "def_interceptions", 6, "", f"Name a player with 6 or more interceptions in a season {SINCE}.", "INTs", 80),
    ("qb-rush-yds", "rushing_yards", 400, "AND position = 'QB'",
     f"Name a quarterback who ran for 400 or more yards in a season {SINCE}.", "rush yds", 84),
    ("scrimmage-yds", "rushing_yards + receiving_yards", 1500, "",
     f"Name a player with 1,500 yards from scrimmage in a season {SINCE}.", "scrimmage yds", 84),
    ("wr-rec-td", "receiving_tds", 8, "AND position = 'WR'",
     f"Name a wide receiver who caught 8 or more touchdown passes in a season {SINCE}.", "TD catches", 80),
    ("rb-rec-yds", "receiving_yards", 500, "AND position = 'RB'",
     f"Name a running back with 500 receiving yards in a season {SINCE}.", "rec yds", 80),
]


# Official regular-season totals where stats_season (built from play-by-play) is wrong.
# Audited by hand: every 2001+ season within 2% of the 5,000 / 4,500 passing-yard, 2,000 / 1,800 /
# 1,500 rushing-yard, 1,400 / 1,500 / 1,600 receiving-yard, 35 / 40 TD-pass and 15 / 17 sack
# thresholds, plus every 5,000-yard, 40-TD, 1,900-yard rushing, 1,500-yard receiving and
# 15-sack season. Seasons of 2025-26 were not audited. A correction can move a season across a
# threshold (marked IN / OUT) or only fix the number shown in the answer detail and the leaders.
# Also audited for the per-team 10-sack questions (team-season-feat, x_pts): every player-team
# season since 2001 of 9.5 or 10 sacks in the data whose answer depends on it, plus the 10.5 and 11
# ones whose career total disagrees with Pro-Football-Reference (draft table). Seasons whose
# player's career total in the data equals the official career total were accepted as is.
# (name, position, season, column, value in stats_season, official value)
OFFICIAL_SEASON_TOTALS: list[tuple[str, str, int, str, float, float]] = [
    ("Shawne Merriman", "LB", 2006, "def_sacks", 16.5, 17.0),     # IN sacks:17 (led the NFL with 17)
    ("Joey Porter", "LB", 2008, "def_sacks", 16.5, 17.5),         # IN sacks:17
    ("Elvis Dumervil", "LB", 2009, "def_sacks", 16.5, 17.0),      # IN sacks:17 (led the NFL with 17)
    ("Jared Allen", "DE", 2008, "def_sacks", 15.0, 14.5),         # OUT of sacks:15 for 2008 (still in via 2007, 2011)
    ("Anquan Boldin", "WR", 2005, "receiving_yards", 1398, 1402),  # IN rec-yds:1400
    ("Aaron Kampman", "DE", 2006, "def_sacks", 15.0, 15.5),       # detail only
    ("Michael Strahan", "DE", 2003, "def_sacks", 18.0, 18.5),     # detail only (led the NFL with 18.5)
    ("Jamal Lewis", "RB", 2003, "rushing_yards", 2063, 2066),     # detail only
    ("Calvin Johnson", "WR", 2011, "receiving_yards", 1686, 1681),  # detail only
    # 2011 Week 13 Lions at Saints is over-credited in the play-by-play (Brees 401 for an official
    # 342; Stafford about 60 too many): both seasons stay over 5,000, the numbers shown are official.
    ("Drew Brees", "QB", 2011, "passing_yards", 5535, 5476),      # detail only
    ("Matthew Stafford", "QB", 2011, "passing_yards", 5091, 5038),  # detail only
    # per-team 10-sack audit
    ("Bobby McCray", "DE", 2006, "def_sacks", 9.5, 10.0),         # IN team sacks:10:jax (career-high 10)
    ("Raheem Brock", "DE", 2010, "def_sacks", 10.0, 9.0),         # OUT of team sacks:10:sea (9 sacks)
    ("Robert Geathers", "DE", 2006, "def_sacks", 10.0, 10.5),     # detail only (10.5)
    # Wide thresholds audit (1,000 / 1,200 rushing and receiving yards, 1,500 scrimmage yards, 100
    # catches, 4,000 passing yards, 500 receiving yards by backs, 10 / 12 sacks): every 2001-2025
    # season within 1% (sacks: half a sack) of a threshold whose player has no season clearly past it,
    # checked against the player's Wikipedia regular-season table. Sack seasons whose player's career
    # total in the data equals Pro-Football-Reference's (draft table) were accepted as is.
    ("Darrell Jackson", "WR", 2004, "receiving_yards", 1207, 1199),  # OUT rec-yds:1200
    ("Mike Vrabel", "LB", 2007, "def_sacks", 10.5, 12.5),        # IN sacks:12 (12.5)
    ("Steve Breaston", "WR", 2008, "receiving_yards", 1003, 1006),  # detail only
    ("Ronnie Brown", "RB", 2006, "rushing_yards", 1005, 1008),    # detail only
    ("Chester Taylor", "RB", 2006, "rushing_yards", 1214, 1216),  # detail only (1,504 scrimmage)
    ("Darnell Dockett", "DT", 2007, "def_sacks", 9.5, 9.0),       # detail only
    ("Darren Howard", "DE", 2004, "def_sacks", 11.5, 11.0),       # detail only
    ("Kamerion Wimbley", "DE", 2006, "def_sacks", 11.5, 11.0),    # detail only
    ("Trent Cole", "DE", 2007, "def_sacks", 12.0, 12.5),          # detail only
    ("Trevor Pryce", "DE", 2006, "def_sacks", 12.5, 13.0),        # detail only
]


def official_corrections(ctx: Ctx) -> list[tuple[str, int, str, float, float]]:
    """OFFICIAL_SEASON_TOTALS resolved to pids: [(pid, season, column, value in the data, official)]."""
    out = []
    for name, pos, season, col, have, official in OFFICIAL_SEASON_TOTALS:
        pid = ctx.resolver.find(name, pos=pos, year=season)
        assert pid, name
        out.append((pid, season, col, have, official))
    return out


@table("x_season")
def _x_season(ctx: Ctx) -> None:
    """stats_season from FIRST_COMPLETE_STATS_SEASON with OFFICIAL_SEASON_TOTALS applied."""
    ctx.con.execute(f"CREATE TEMP TABLE IF NOT EXISTS x_season AS SELECT * FROM stats_season WHERE season >= {FIRST}")
    for pid, season, col, have, official in official_corrections(ctx):
        name = ctx.name(pid)
        got = ctx.con.execute(f"SELECT {col} FROM x_season WHERE pid = ? AND season = ?", [pid, season]).fetchall()
        assert len(got) == 1 and float(got[0][0]) in (float(have), float(official)), (
            f"{name} {season} {col}: stats_season has {got}, expected {have}: re-check OFFICIAL_SEASON_TOTALS")
        ctx.con.execute(f"UPDATE x_season SET {col} = ? WHERE pid = ? AND season = ?", [official, pid, season])


def _thr_id(thr: float) -> str:
    return str(int(thr)) if float(thr).is_integer() else str(thr)


def _fmt(v: float, unit: str) -> str:
    if unit == "%":
        return f"{v:.1f}%"
    return f"{num(round(v, 1) if not float(v).is_integer() else int(v))} {unit}".strip()


def season_answers(ctx: Ctx, rows: list[dict], thr: float, unit: str, detail_fn=None) -> list[Answer]:
    """rows: pid, season, v (one per qualifying season) -> one Answer per player (best season shown)."""
    by: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        if known(ctx, r["pid"]):
            by[r["pid"]].append(r)
    out = []
    for p, rs in by.items():
        best = max(rs, key=lambda r: (r["v"], r["season"]))
        d = detail_fn(best) if detail_fn else f"{_fmt(best['v'], unit)} in {best['season']}"
        if len(rs) > 1:
            d += f" ({len(rs)}x)"
        s = margin_sal(best["v"], thr) * (1 + 0.3 * (len(rs) - 1))
        out.append(Answer(p, d, round(min(6.0, s), 3)))
    return out


@family("season-feat")
def season_feat(ctx: Ctx):
    ensure(ctx, "x_season")
    for key, expr, thr, extra, prompt, unit, q in SEASON_SPECS:
        rows = ctx.q(f"""
            SELECT pid, season, {expr} AS v, passing_yards, rushing_yards
            FROM x_season WHERE pid IS NOT NULL AND {expr} >= {thr} {extra}
        """)
        detail_fn = None
        if key == "qb-dual":
            detail_fn = lambda r: f"{num(r['passing_yards'])} pass, {num(r['rushing_yards'])} rush yds in {r['season']}"
        yield QuestionDraft(
            id=f"season-feat:{key}:{_thr_id(thr)}",
            prompt=prompt,
            note=f"Regular season, {stats_span(ctx)}" + ("; minimum 300 attempts" if key == "cmp-pct" else "")
            + ("; tackles as credited in play-by-play" if key == "solo-tackles" else ""),
            family="season-feat",
            category="stats",
            answers=season_answers(ctx, rows, thr, unit, detail_fn),
            base_quality=q,
        )


# key, column, threshold, prompt, unit, quality
CAREER_SPECS: list[tuple[str, str, float, str, str, int]] = [
    ("pass-yds", "passing_yards", 40000, f"Name a quarterback who has passed for 40,000 yards {SINCE}.", "yds", 86),
    ("pass-td", "passing_tds", 300, f"Name a quarterback who has thrown 300 touchdown passes {SINCE}.", "TD passes", 86),
    ("rush-yds", "rushing_yards", 10000, f"Name a player who has run for 10,000 yards {SINCE}.", "yds", 86),
    ("rush-td", "rushing_tds", 80, f"Name a player who has run for 80 touchdowns {SINCE}.", "rush TDs", 82),
    ("rec-yds", "receiving_yards", 10000, f"Name a player with 10,000 receiving yards {SINCE}.", "yds", 86),
    ("rec", "receptions", 800, f"Name a player with 800 catches {SINCE}.", "catches", 84),
    ("rec-td", "receiving_tds", 75, f"Name a player with 75 touchdown catches {SINCE}.", "TD catches", 84),
    ("sacks", "def_sacks", 100, f"Name a player with 100 sacks {SINCE}.", "sacks", 84),
    ("def-int", "def_interceptions", 40, f"Name a player with 40 interceptions {SINCE}.", "INTs", 80),
    ("fg-made", "fg_made", 300, f"Name a kicker with 300 field goals {SINCE}.", "FGs", 72),
]


@family("career-since-2001")
def career_since_2001(ctx: Ctx):
    """Totals since 2001 (for players who debuted earlier, only their 2001+ seasons count)."""
    ensure(ctx, "x_season")
    for key, col, thr, prompt, unit, q in CAREER_SPECS:
        rows = ctx.q(f"""
            SELECT pid, sum({col}) AS v, min(season) AS a, max(season) AS b
            FROM x_season WHERE pid IS NOT NULL
            GROUP BY pid HAVING sum({col}) >= {thr}
        """)
        yield QuestionDraft(
            id=f"career-since-2001:{key}:{_thr_id(thr)}",
            prompt=prompt,
            note=f"Regular season, {stats_span(ctx)}; seasons before {FIRST} do not count",
            family="career-since-2001",
            category="stats",
            answers=[Answer(r["pid"], f"{_fmt(float(r['v']), unit)}, {span(r['a'], r['b'])}", margin_sal(float(r["v"]), thr, hi=4))
                     for r in rows if known(ctx, r["pid"])],
            base_quality=q,
        )


# key, column, prompt phrase, unit, quality
LEADER_SPECS: list[tuple[str, str, str, str, int]] = [
    ("pass-yds", "passing_yards", "passing yards", "yds", 86),
    ("pass-td", "passing_tds", "touchdown passes", "TD passes", 84),
    ("rush-yds", "rushing_yards", "rushing yards", "yds", 88),
    ("rush-td", "rushing_tds", "rushing touchdowns", "rush TDs", 80),
    ("rec-yds", "receiving_yards", "receiving yards", "yds", 88),
    ("rec", "receptions", "receptions", "catches", 82),
    ("rec-td", "receiving_tds", "touchdown catches", "TD catches", 80),
    ("sacks", "def_sacks", "sacks", "sacks", 82),
    ("def-int", "def_interceptions", "interceptions", "INTs", 76),
]


@family("league-leader")
def league_leader(ctx: Ctx):
    ensure(ctx, "x_season")
    for key, col, phrase, unit, q in LEADER_SPECS:
        rows = ctx.q(f"""
            WITH s AS (SELECT pid, season, {col} AS v FROM x_season
                       WHERE pid IS NOT NULL AND season <= {LAST_FULL_SEASON}),
                 m AS (SELECT season, max(v) AS mx FROM s GROUP BY season)
            SELECT s.pid, s.season, s.v FROM s JOIN m ON s.season = m.season AND s.v = m.mx AND m.mx > 0
            ORDER BY s.season
        """)
        by: dict[str, list[dict]] = defaultdict(list)
        for r in rows:
            if known(ctx, r["pid"]):
                by[r["pid"]].append(r)
        answers = []
        for p, rs in by.items():
            if len(rs) == 1:
                d = f"{_fmt(float(rs[0]['v']), unit)} in {rs[0]['season']}"
            elif len(rs) <= 4:
                d = f"{len(rs)}x: " + ", ".join(str(r["season"]) for r in rs)
            else:
                d = f"{len(rs)}x, {span(rs[0]['season'], rs[-1]['season'])}"
            s = recency_sal(max(r["season"] for r in rs)) * (1 + 0.4 * (len(rs) - 1))
            answers.append(Answer(p, d, round(min(6.0, s), 3)))
        yield QuestionDraft(
            id=f"league-leader:{key}",
            prompt=f"Name a player who led the NFL in {phrase} in a season {SINCE}.",
            note=f"Regular season, {STATS_SPAN_FULL}; ties count",
            family="league-leader",
            category="stats",
            answers=answers,
            base_quality=q,
        )

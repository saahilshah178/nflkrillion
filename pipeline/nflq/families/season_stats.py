"""Season and career statistical feats (regular season, 1999-2026) and league leaders.

Source: stats_season (nflverse regular-season player totals; a traded player's
season is summed across his teams). Seasons of 2026 count once a player has
already reached the threshold, since the season is in progress.
"""
from __future__ import annotations

from collections import defaultdict

from ..core import Answer, Ctx, QuestionDraft, family
from ._common import LAST_FULL_SEASON, known, margin_sal, num, recency_sal, span

NOTE = "Regular season, 1999-2026"

# key, SQL value expression, threshold, extra filter, prompt, unit, base quality
SEASON_SPECS: list[tuple[str, str, float, str, str, str, int]] = [
    ("pass-yds", "passing_yards", 4500, "", "Name a quarterback who passed for 4,500 yards in a season since 1999.", "yds", 86),
    ("pass-yds", "passing_yards", 5000, "", "Name a quarterback who passed for 5,000 yards in a season since 1999.", "yds", 90),
    ("pass-td", "passing_tds", 35, "", "Name a quarterback who threw 35 or more touchdown passes in a season since 1999.", "TD passes", 86),
    ("pass-td", "passing_tds", 40, "", "Name a quarterback who threw 40 or more touchdown passes in a season since 1999.", "TD passes", 89),
    ("pass-int", "passing_interceptions", 20, "", "Name a quarterback who threw 20 or more interceptions in a season since 1999.", "INTs", 78),
    ("cmp-pct", "100.0 * completions / attempts", 70, "AND attempts >= 300",
     "Name a quarterback who completed 70% of his passes in a season since 1999.", "%", 74),
    ("qb-rush-yds", "rushing_yards", 600, "AND position = 'QB'",
     "Name a quarterback who ran for 600 or more yards in a season since 1999.", "rush yds", 84),
    ("qb-dual", "least(passing_yards / 3000.0, rushing_yards / 600.0) * 3000", 3000, "AND rushing_yards >= 600",
     "Name a quarterback who passed for 3,000 yards and ran for 600 in the same season since 1999.", "", 80),
    ("rush-yds", "rushing_yards", 1500, "", "Name a player who ran for 1,500 yards in a season since 1999.", "yds", 86),
    ("rush-yds", "rushing_yards", 1800, "", "Name a player who ran for 1,800 yards in a season since 1999.", "yds", 86),
    ("rush-yds", "rushing_yards", 2000, "", "Name a player who ran for 2,000 yards in a season since 1999.", "yds", 93),
    ("rush-td", "rushing_tds", 15, "", "Name a player who ran for 15 or more touchdowns in a season since 1999.", "rush TDs", 82),
    ("rush-td", "rushing_tds", 18, "", "Name a player who ran for 18 or more touchdowns in a season since 1999.", "rush TDs", 84),
    ("rec-yds", "receiving_yards", 1400, "", "Name a player with 1,400 receiving yards in a season since 1999.", "yds", 86),
    ("rec-yds", "receiving_yards", 1500, "", "Name a player with 1,500 receiving yards in a season since 1999.", "yds", 87),
    ("rec-yds", "receiving_yards", 1600, "", "Name a player with 1,600 receiving yards in a season since 1999.", "yds", 87),
    ("rec", "receptions", 110, "", "Name a player who caught 110 or more passes in a season since 1999.", "catches", 82),
    ("rec", "receptions", 120, "", "Name a player who caught 120 or more passes in a season since 1999.", "catches", 84),
    ("rec-td", "receiving_tds", 14, "", "Name a player who caught 14 or more touchdown passes in a season since 1999.", "TD catches", 84),
    ("te-rec-td", "receiving_tds", 12, "AND position = 'TE'",
     "Name a tight end who caught 12 or more touchdown passes in a season since 1999.", "TD catches", 82),
    ("te-rec-yds", "receiving_yards", 1000, "AND position = 'TE'",
     "Name a tight end with a 1,000-yard receiving season since 1999.", "yds", 86),
    ("te-rec", "receptions", 90, "AND position = 'TE'",
     "Name a tight end who caught 90 or more passes in a season since 1999.", "catches", 80),
    ("rb-rec", "receptions", 70, "AND position = 'RB'",
     "Name a running back who caught 70 or more passes in a season since 1999.", "catches", 78),
    ("rb-rec", "receptions", 80, "AND position = 'RB'",
     "Name a running back who caught 80 or more passes in a season since 1999.", "catches", 80),
    ("scrimmage-yds", "rushing_yards + receiving_yards", 2000, "",
     "Name a player with 2,000 yards from scrimmage in a season since 1999.", "scrimmage yds", 86),
    ("total-td", "rushing_tds + receiving_tds", 20, "",
     "Name a player who scored 20 or more rushing and receiving touchdowns in a season since 1999.", "TDs", 84),
    ("sacks", "def_sacks", 15, "", "Name a player with 15 or more sacks in a season since 1999.", "sacks", 86),
    ("sacks", "def_sacks", 17, "", "Name a player with 17 or more sacks in a season since 1999.", "sacks", 86),
    ("def-int", "def_interceptions", 8, "", "Name a player with 8 or more interceptions in a season since 1999.", "INTs", 80),
    ("def-int", "def_interceptions", 9, "", "Name a player with 9 or more interceptions in a season since 1999.", "INTs", 80),
    ("solo-tackles", "def_tackles_solo", 100, "", "Name a player with 100 or more solo tackles in a season since 1999.", "solo tackles", 58),
    ("forced-fumbles", "def_fumbles_forced", 6, "", "Name a player who forced 6 or more fumbles in a season since 1999.", "forced fumbles", 66),
    ("fg-made", "fg_made", 36, "", "Name a kicker who made 36 or more field goals in a season since 1999.", "FGs", 68),
]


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
    for key, expr, thr, extra, prompt, unit, q in SEASON_SPECS:
        rows = ctx.q(f"""
            SELECT pid, season, {expr} AS v, passing_yards, rushing_yards
            FROM stats_season WHERE pid IS NOT NULL AND {expr} >= {thr} {extra}
        """)
        detail_fn = None
        if key == "qb-dual":
            detail_fn = lambda r: f"{num(r['passing_yards'])} pass, {num(r['rushing_yards'])} rush yds in {r['season']}"
        yield QuestionDraft(
            id=f"season-feat:{key}:{_thr_id(thr)}",
            prompt=prompt,
            note=NOTE + ("; minimum 300 attempts" if key == "cmp-pct" else "")
            + ("; tackles as credited in play-by-play" if key == "solo-tackles" else ""),
            family="season-feat",
            category="stats",
            answers=season_answers(ctx, rows, thr, unit, detail_fn),
            base_quality=q,
        )


# key, column, threshold, prompt, unit, quality
CAREER_SPECS: list[tuple[str, str, float, str, str, int]] = [
    ("pass-yds", "passing_yards", 40000, "Name a quarterback who has passed for 40,000 yards since 1999.", "yds", 86),
    ("pass-td", "passing_tds", 300, "Name a quarterback who has thrown 300 touchdown passes since 1999.", "TD passes", 86),
    ("rush-yds", "rushing_yards", 10000, "Name a player who has run for 10,000 yards since 1999.", "yds", 86),
    ("rush-td", "rushing_tds", 80, "Name a player who has run for 80 touchdowns since 1999.", "rush TDs", 82),
    ("rec-yds", "receiving_yards", 10000, "Name a player with 10,000 receiving yards since 1999.", "yds", 86),
    ("rec", "receptions", 800, "Name a player with 800 catches since 1999.", "catches", 84),
    ("rec-td", "receiving_tds", 75, "Name a player with 75 touchdown catches since 1999.", "TD catches", 84),
    ("sacks", "def_sacks", 100, "Name a player with 100 sacks since 1999.", "sacks", 84),
    ("def-int", "def_interceptions", 40, "Name a player with 40 interceptions since 1999.", "INTs", 80),
    ("fg-made", "fg_made", 300, "Name a kicker with 300 field goals since 1999.", "FGs", 72),
]


@family("career-since-1999")
def career_since_1999(ctx: Ctx):
    """Totals since 1999 (for players who debuted earlier, only their 1999+ seasons count)."""
    for key, col, thr, prompt, unit, q in CAREER_SPECS:
        rows = ctx.q(f"""
            SELECT pid, sum({col}) AS v, min(season) AS a, max(season) AS b
            FROM stats_season WHERE pid IS NOT NULL
            GROUP BY pid HAVING sum({col}) >= {thr}
        """)
        yield QuestionDraft(
            id=f"career-since-1999:{key}:{_thr_id(thr)}",
            prompt=prompt,
            note=NOTE + "; seasons before 1999 do not count",
            family="career-since-1999",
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
    for key, col, phrase, unit, q in LEADER_SPECS:
        rows = ctx.q(f"""
            WITH s AS (SELECT pid, season, {col} AS v FROM stats_season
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
            prompt=f"Name a player who led the NFL in {phrase} in a season since 1999.",
            note=f"Regular season, 1999-{LAST_FULL_SEASON}; ties count",
            family="league-leader",
            category="stats",
            answers=answers,
            base_quality=q,
        )

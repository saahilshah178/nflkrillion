"""Franchise-specific statistical questions for all 32 teams (1999-2026).

Season totals are per player AND team (summed from stats_week), so a player
traded mid-season only counts what he did for that franchise.
"""
from __future__ import annotations

from collections import defaultdict

from ..core import Answer, Ctx, QuestionDraft, family
from ..teams import team_nick
from ._common import FRANCHISES, LAST_FULL_SEASON, ensure, known, margin_sal, num, plural, recency_sal, sal, span

NOTE = "Regular season, 1999-2026; only games for that franchise count"

# key, column, threshold, prompt template ({team} = "the Steelers"), unit, base quality
TEAM_SEASON_SPECS = [
    ("rush-yds", "rushing_yards", 1000, "Name a player with a 1,000-yard rushing season for {team} since 1999.", "rush yds", 86),
    ("rec-yds", "receiving_yards", 1000, "Name a player with a 1,000-yard receiving season for {team} since 1999.", "rec yds", 86),
    ("pass-yds", "passing_yards", 3500, "Name a quarterback with a 3,500-yard passing season for {team} since 1999.", "pass yds", 82),
    ("sacks", "def_sacks", 10, "Name a player with a 10-sack season for {team} since 1999.", "sacks", 80),
    ("def-int", "def_interceptions", 5, "Name a player with 5 or more interceptions in a season for {team} since 1999.", "INTs", 68),
]

# key, column, phrase, unit, base quality
TEAM_LEADER_SPECS = [
    ("pass-yds", "passing_yards", "passing yards", "pass yds", 80),
    ("rush-yds", "rushing_yards", "rushing yards", "rush yds", 84),
    ("rec-yds", "receiving_yards", "receiving yards", "rec yds", 86),
    ("sacks", "def_sacks", "sacks", "sacks", 76),
    ("def-int", "def_interceptions", "interceptions", "INTs", 66),
]


def _fmtv(v, unit: str) -> str:
    v = float(v)
    return f"{num(int(v) if v.is_integer() else v)} {unit}"


@family("team-season-feat")
def team_season_feat(ctx: Ctx):
    ensure(ctx, "x_pts")
    for key, col, thr, tmpl, unit, q in TEAM_SEASON_SPECS:
        rows = ctx.q(f"SELECT pid, fr, season, {col} AS v FROM x_pts WHERE {col} >= {thr}")
        by: dict[str, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
        for r in rows:
            if known(ctx, r["pid"]):
                by[r["fr"]][r["pid"]].append(r)
        for fr in FRANCHISES:
            answers = []
            for p, rs in by[fr].items():
                best = max(rs, key=lambda r: (r["v"], r["season"]))
                d = f"{_fmtv(best['v'], unit)} in {best['season']}" + (f" ({len(rs)}x)" if len(rs) > 1 else "")
                answers.append(Answer(p, d, round(min(6.0, margin_sal(float(best["v"]), thr) * (1 + 0.35 * (len(rs) - 1))), 3)))
            yield QuestionDraft(
                id=f"team-season-feat:{key}:{thr}:{fr.lower()}",
                prompt=tmpl.format(team=f"the {team_nick(fr)}"),
                note=NOTE,
                family="team-season-feat",
                category="stats",
                answers=answers,
                base_quality=q,
            )


@family("team-leader")
def team_leader(ctx: Ctx):
    ensure(ctx, "x_pts")
    for key, col, phrase, unit, q in TEAM_LEADER_SPECS:
        rows = ctx.q(f"""
            WITH m AS (SELECT fr, season, max({col}) AS mx FROM x_pts WHERE season <= {LAST_FULL_SEASON} GROUP BY ALL)
            SELECT x.pid, x.fr, x.season, x.{col} AS v
            FROM x_pts x JOIN m ON x.fr = m.fr AND x.season = m.season AND x.{col} = m.mx AND m.mx > 0
            ORDER BY x.season
        """)
        by: dict[str, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
        for r in rows:
            if known(ctx, r["pid"]):
                by[r["fr"]][r["pid"]].append(r)
        for fr in FRANCHISES:
            answers = []
            for p, rs in by[fr].items():
                if len(rs) == 1:
                    d = f"{_fmtv(rs[0]['v'], unit)} in {rs[0]['season']}"
                elif len(rs) <= 3:
                    d = f"{len(rs)}x: " + ", ".join(str(r["season"]) for r in rs)
                else:
                    d = f"{len(rs)}x, {span(rs[0]['season'], rs[-1]['season'])}"
                s = recency_sal(rs[-1]["season"], 0.6, 1.6) * (1 + 0.35 * (len(rs) - 1))
                answers.append(Answer(p, d, round(min(6.0, s), 3)))
            yield QuestionDraft(
                id=f"team-leader:{key}:{fr.lower()}",
                prompt=f"Name a player who led the {team_nick(fr)} in {phrase} in a season since 1999.",
                note=f"Regular season, 1999-{LAST_FULL_SEASON}; ties count",
                family="team-leader",
                category="stats",
                answers=answers,
                base_quality=q,
            )


@family("team-td-pass")
def team_td_pass(ctx: Ctx):
    ensure(ctx, "x_tdp")
    rows = ctx.q("SELECT passer AS pid, off AS fr, season FROM x_tdp")
    by: dict[str, dict[str, list[int]]] = defaultdict(lambda: defaultdict(list))
    for r in rows:
        if known(ctx, r["pid"]) and r["fr"]:
            by[r["fr"]][r["pid"]].append(r["season"])
    for fr in FRANCHISES:
        yield QuestionDraft(
            id=f"team-td-pass:{fr.lower()}",
            prompt=f"Name a player who threw a touchdown pass for the {team_nick(fr)} since 1999.",
            note="Regular season and playoffs, 1999-2026",
            family="team-td-pass",
            category="stats",
            answers=[Answer(p, f"{plural(len(ss), 'TD pass', 'TD passes')}, {span(min(ss), max(ss))}", sal(len(ss), 10))
                     for p, ss in by[fr].items()],
            base_quality=82,
        )

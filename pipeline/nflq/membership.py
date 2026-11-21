"""Who played for which team in which season, 2000-2026 ("played for" rule).

Shared by the roster, jersey, career and college families.

THE RULE. A player played for franchise F in season S (2000 <= S <= 2026) when
  1. the season roster lists him with F as active (ACT) or game-day inactive (INA), or
     (from 2013, when snap counts can check it) such a listing whose last week is
     week 1 or 2 is backed by a snap: the 2016 file in particular carries ~380
     stale preseason "ACT" rows (Johnny Manziel CLE 2016, released in March), or
  2. for 2000-2015, the roster lists him with F on reserve (RES/PUP/NWT/SUS):
     rosters before 2016 are assembled from in-season game-week rosters, so a
     reserve listing there means he was on the team during the season, or
  3. any roster listing with F (including RES, CUT, DEV, TRD ...) is backed by a
     game appearance for F that season: a stats_week row (any stat) or a snaps
     row with at least one snap, or
  4. a snaps row (2013+) with at least one snap for F that season, even with no
     roster row. From 2016 the season roster keeps only a player's LAST team, so
     the first team of a mid-season trade or release is only visible here
     (McCaffrey CAR 2022, Davante Adams LV 2024).
Practice-squad-only (DEV) and offseason-only stints (CUT/RET/UFA rows with no
game) do not count; 2016+ season-long injured reserve with no game does not
count either.

Data quirks handled here:
  * snaps rows for three Super Bowls (2014, 2015, 2018 seasons) carry the
    opponent's team code, so Super Bowl snap rows are never used (both teams'
    players are on the roster with ACT for that week anyway).
  * stats_week sometimes credits a special-teams stat to the wrong team
    (Micah Ross "played" for six teams in 2002), so a stats_week row only
    confirms an existing roster listing; it never creates membership alone.

The table built here, `gl_member`, lives in the connection's memory:
  pid, fr, season, pos (roster position or the player's main one), grp
  (position group, see GROUPS), jersey (season roster; for stints the roster
  misses, the number printed before the player's name in play-by-play
  descriptions, which matches the roster number 99.8% of the time where both
  exist; NULL when unknown), games (games with a
  stat or snap for that team that season, playoffs included; NULL before 2013
  for players without a stat, e.g. linemen)
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any

from .core import RAW, Ctx
from .teams import team_nick

FIRST = 2000
LAST = 2026

# Position group keys used in prompts.
GROUPS: dict[str, tuple[str, str]] = {
    # key: (singular, plural)
    "QB": ("quarterback", "quarterbacks"),
    "RB": ("running back", "running backs"),
    "WR": ("wide receiver", "wide receivers"),
    "TE": ("tight end", "tight ends"),
    "OL": ("offensive lineman", "offensive linemen"),
    "DL": ("defensive lineman", "defensive linemen"),
    "LB": ("linebacker", "linebackers"),
    "DB": ("defensive back", "defensive backs"),
    "KP": ("kicker or punter", "kickers and punters"),
}

_POS2GRP = {
    "QB": "QB", "RB": "RB", "HB": "RB", "FB": "RB", "WR": "WR", "TE": "TE",
    "OL": "OL", "OT": "OL", "T": "OL", "G": "OL", "OG": "OL", "C": "OL",
    "DL": "DL", "DE": "DL", "DT": "DL", "NT": "DL",
    "LB": "LB", "OLB": "LB", "ILB": "LB", "MLB": "LB",
    "DB": "DB", "CB": "DB", "S": "DB", "SS": "DB", "FS": "DB", "SAF": "DB",
    "K": "KP", "P": "KP",
}


def grp_of(pos: str | None) -> str | None:
    return _POS2GRP.get((pos or "").upper())


# pbp roles whose player is written "NN-F.Name" in the play description; used to
# recover jersey numbers for stints the season roster does not list.
_PBP_ROLES = ["passer", "receiver", "rusher", "interception", "punt_returner", "kickoff_returner", "punter",
              "kicker", "blocked", "tackle_for_loss_1", "qb_hit_1", "qb_hit_2", "solo_tackle_1", "solo_tackle_2",
              "assist_tackle_1", "assist_tackle_2", "tackle_with_assist_1", "pass_defense_1", "pass_defense_2",
              "fumble_recovery_1", "sack", "half_sack_1", "half_sack_2", "penalty"]
_PBP_STRUCTS = ", ".join(f"{{'id': {r}_player_id, 'nm': {r}_player_name}}" for r in _PBP_ROLES)

_SQL = f"""
CREATE OR REPLACE TEMP TABLE gl_snap AS
SELECT pid, fr, season, count(DISTINCT week) AS g, any_value(position) AS pos
FROM snaps
WHERE pid IS NOT NULL AND fr IS NOT NULL AND game_type <> 'SB'
  AND coalesce(offense_snaps, 0) + coalesce(defense_snaps, 0) + coalesce(st_snaps, 0) > 0
  AND season BETWEEN {FIRST} AND {LAST}
GROUP BY ALL;

CREATE OR REPLACE TEMP TABLE gl_stat AS
SELECT pid, fr, season, count(DISTINCT week) AS g
FROM stats_week
WHERE pid IS NOT NULL AND fr IS NOT NULL AND season BETWEEN {FIRST} AND {LAST}
GROUP BY ALL;

CREATE OR REPLACE TEMP TABLE gl_week AS
SELECT CAST(season AS INT) AS season, pid(gsis_id) AS pid, fr(team, CAST(season AS INT)) AS fr,
       max(TRY_CAST(week AS INT)) AS wk
FROM read_csv_auto('{RAW / "roster_*.csv"}', union_by_name=true, all_varchar=true)
WHERE TRY_CAST(season AS INT) >= 2013
GROUP BY ALL;

CREATE OR REPLACE TEMP TABLE gl_pbp_jersey AS
WITH p AS (
    SELECT season, week, "desc" AS d, [{_PBP_STRUCTS}] AS roles
    FROM pbp WHERE season >= 2013 AND "desc" IS NOT NULL
), u AS (
    SELECT season, week, d, unnest(roles) AS x FROM p
), v AS (
    SELECT season, week, pid(x.id) AS pid, x.nm AS nm, d, strpos(d, '-' || x.nm) AS pos
    FROM u WHERE x.id IS NOT NULL AND x.nm IS NOT NULL
), w AS (
    SELECT season, week, pid,
           TRY_CAST(regexp_extract(substr(d, greatest(1, pos - 2), least(pos - 1, 2)), '(\\d{{1,2}})$', 1) AS INT) AS j
    FROM v WHERE pos > 1 AND NOT regexp_matches(substr(d, pos + 1 + length(nm), 1), '[A-Za-z]')
), wk AS (
    SELECT season, week, pid, mode(j) AS j FROM w WHERE j > 0 GROUP BY ALL
)
SELECT s.pid, s.fr, s.season, mode(wk.j) AS jersey
FROM (SELECT DISTINCT pid, fr, season, week FROM snaps WHERE pid IS NOT NULL AND fr IS NOT NULL AND game_type <> 'SB') s
JOIN wk ON wk.pid = s.pid AND wk.season = s.season AND wk.week = s.week
GROUP BY ALL;

CREATE OR REPLACE TEMP TABLE gl_member AS
WITH r AS (
    SELECT season, fr, pid, pos, jersey, status FROM rosters
    WHERE season BETWEEN {FIRST} AND {LAST} AND pid IS NOT NULL
), keys AS (
    SELECT r.pid, r.fr, r.season FROM r
    LEFT JOIN gl_snap s USING (pid, fr, season)
    LEFT JOIN gl_stat t USING (pid, fr, season)
    LEFT JOIN gl_week w USING (pid, fr, season)
    WHERE (r.status IN ('ACT', 'INA') AND (r.season < 2013 OR coalesce(w.wk, 99) >= 3))
       OR (r.season < 2016 AND r.status IN ('RES', 'PUP', 'NWT', 'SUS'))
       OR s.pid IS NOT NULL OR t.pid IS NOT NULL
    UNION
    SELECT pid, fr, season FROM gl_snap
)
SELECT k.pid, k.fr, k.season,
       coalesce(nullif(r.pos, 'SPEC'), s.pos, p.pos) AS pos,
       coalesce(r.jersey, pj.jersey) AS jersey,
       CASE WHEN k.season >= 2013 THEN greatest(coalesce(s.g, 0), coalesce(t.g, 0)) ELSE t.g END AS games,
       p.pos AS main_pos
FROM keys k
JOIN players p ON p.pid = k.pid
LEFT JOIN r ON r.pid = k.pid AND r.fr = k.fr AND r.season = k.season
LEFT JOIN gl_snap s ON s.pid = k.pid AND s.fr = k.fr AND s.season = k.season
LEFT JOIN gl_stat t ON t.pid = k.pid AND t.fr = k.fr AND t.season = k.season
LEFT JOIN gl_pbp_jersey pj ON pj.pid = k.pid AND pj.fr = k.fr AND pj.season = k.season;
"""


class Membership:
    """Python view of gl_member, built once per connection."""

    def __init__(self, ctx: Ctx) -> None:
        for stmt in _SQL.split(";\n"):
            if stmt.strip():
                ctx.con.execute(stmt)
        self.rows: list[dict[str, Any]] = ctx.q("SELECT * FROM gl_member ORDER BY pid, season, fr")
        for r in self.rows:
            g = grp_of(r["pos"])
            if r["pos"] == "LS":
                g = None
            r["grp"] = g
            r["main_grp"] = grp_of(r["main_pos"])
        # pid -> fr -> sorted seasons
        self.by_player: dict[str, dict[str, list[int]]] = defaultdict(lambda: defaultdict(list))
        # (fr, season) -> rows
        self.by_team_season: dict[tuple[str, int], list[dict[str, Any]]] = defaultdict(list)
        for r in self.rows:
            self.by_player[r["pid"]][r["fr"]].append(r["season"])
            self.by_team_season[(r["fr"], r["season"])].append(r)
        for teams in self.by_player.values():
            for fr in teams:
                teams[fr] = sorted(set(teams[fr]))

    def teams_of(self, pid: str) -> dict[str, list[int]]:
        return self.by_player.get(pid, {})


_CACHE: dict[int, Membership] = {}


def membership(ctx: Ctx) -> Membership:
    key = id(ctx.con)
    if key not in _CACHE:
        _CACHE[key] = Membership(ctx)
    return _CACHE[key]


def fmt_years(seasons: list[int]) -> str:
    """[2003, 2004, 2005, 2006, 2011] -> "2003-06, 2011"."""
    seasons = sorted(set(seasons))
    if not seasons:
        return ""
    runs: list[list[int]] = [[seasons[0], seasons[0]]]
    for s in seasons[1:]:
        if s == runs[-1][1] + 1:
            runs[-1][1] = s
        else:
            runs.append([s, s])
    out = []
    for a, b in runs:
        if a == b:
            out.append(str(a))
        elif a // 100 == b // 100:
            out.append(f"{a}-{b % 100:02d}")
        else:
            out.append(f"{a}-{b}")
    return ", ".join(out)


def clamp(x: float, lo: float = 0.25, hi: float = 6.0) -> float:
    return round(max(lo, min(hi, x)), 3)


def nick_then(fr: str, season: int) -> str:
    """Team nickname as it was in a given season (for answer details)."""
    if fr == "TEN" and season <= 1998:
        return "Oilers"
    if fr == "WAS":
        return "Redskins" if season <= 2019 else ("Football Team" if season <= 2021 else "Commanders")
    return team_nick(fr)

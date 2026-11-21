"""Who played for which team in which season, 2000-2026 ("played for" rule).

Shared by the roster, jersey, career and college families.

THE RULE. A player played for franchise F in season S (2000 <= S <= 2026) when
  1. the season roster lists him with F as active (ACT) or game-day inactive (INA), or
     (from 2013, when snap counts can check it) such a listing whose last week is
     week 1 or 2 is backed by a snap: the 2016 file in particular carries ~380
     stale preseason "ACT" rows (Johnny Manziel CLE 2016, released in March), or
  2. for 2002-2015, the weekly roster (weekly_roster_<season>.csv) shows him
     with F as active (status_description_abbr A01) for a week in which F
     played a game, whatever his end-of-season status (RES, CUT, DEV ...);
     from 2013 a stint whose last such week is week 1 or 2 needs a snap, as
     in rule 1, or
  3. any roster listing with F (including RES, CUT, DEV, TRD ...) is backed by a
     game appearance for F that season: a stats_week row (any stat) or a snaps
     row with at least one snap, or
  4. a snaps row (2013+) with at least one snap for F that season, even with no
     roster row. From 2016 the season roster keeps only a player's LAST team, so
     the first team of a mid-season trade or release is only visible here
     (McCaffrey CAR 2022, Davante Adams LV 2024).
Practice-squad-only (DEV) and offseason-only stints (CUT/RET/UFA rows with no
game) do not count. Neither does a season spent only on a reserve list
(injured reserve, PUP, non-football injury, suspension, left squad) with no
game and no game-day active listing, in any year.

Why rule 2 and not "any reserve row" (the earlier rule for 2000-2015): every
season file has ONE row per player-team, and `status` is his status at the
END of the season (or of his stint). Before 2016 a lone RES row therefore
covers both "played a few games, then went on IR" (Luke Petitgout TB 2007,
Flozell Adams DAL 2005) and "never played: PUP / NFI / IR / suspended all
year" (Tony Boselli HOU 2002, Robert Edwards NE 2000, Dale Carter DEN 2000).
  * 2000-2001: no per-week data at all, so only a game (stats_week) tells
    the two apart. A reserve row without one does not count, so a lineman who
    played a few games without recording any stat and then went on reserve
    loses that season (Tony Boselli JAX 2001); other seasons with the team
    still count.
  * 2002-2015: the weekly roster repeats the end-of-season `status` in every
    week (useless), but its status_description_abbr is per week: A01 =
    dressed / active that game day, I01 = inactive or on a reserve list.
    Bye weeks always read A01, so only weeks with a game count. In 2013-2015,
    where snap counts check it, every non-ACT row with a snap has such an A01
    week, and only ~3% of rows with one have no snap (backups who dressed and
    did not play: Charlie Whitehurst TEN 2015). I01 weeks alone do not count:
    PUP and NFI weeks read I01 too (Boselli, Brady Quinn NYJ 2013), so a
    player who was a game-day inactive all year and ended it on reserve
    (Breshad Perriman BAL 2015) does not count for that season.
  * 2016+: the season file lists injured reserve explicitly (RES/R01) and a
    game-day status per week, so rule 1 plus games already decide it.

Data quirks handled here:
  * snaps rows for three Super Bowls (2014, 2015, 2018 seasons) carry the
    opponent's team code, so Super Bowl snap rows are never used (both teams'
    players are on the roster with ACT for that week anyway).
  * snaps join players by pfr id, and three pfr ids are shared with an older
    namesake (2026 Lions snaps of the rookie Anthony Lucas carry the id of the
    2000 Packers receiver), so snap rows outside the player's career span
    (players.rookie .. players.last) are ignored.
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
from .teams import TEAMS, team_nick

FIRST = 2000
LAST = 2026
# Seasons with nflverse weekly rosters (per-week game-day status), see rule 2.
WEEKLY_FIRST = 2002
WEEKLY_LAST = 2015
WEEKLY_GLOB = RAW / "weekly_roster_*.csv"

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


# The rule in a player's words, for question notes (keep in step with THE RULE above).
COUNTS = ("a game played for the team or a spot on its game-day roster (active or inactive); "
          "a season spent on injured reserve, PUP or suspension without playing doesn't count, "
          "nor do practice-squad-only or offseason-only stints")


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
SELECT s.pid, s.fr, s.season, count(DISTINCT s.week) AS g, any_value(s.position) AS pos
FROM snaps s JOIN players p ON p.pid = s.pid
WHERE s.fr IS NOT NULL AND s.game_type <> 'SB'
  AND coalesce(s.offense_snaps, 0) + coalesce(s.defense_snaps, 0) + coalesce(s.st_snaps, 0) > 0
  AND s.season BETWEEN {FIRST} AND {LAST}
  AND s.season BETWEEN p.rookie AND p.last  -- pfr id reused by a namesake (2026 DET snaps on the 2000 Anthony Lucas)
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

CREATE OR REPLACE TEMP TABLE gl_dressed AS
WITH w AS (
    SELECT DISTINCT CAST(season AS INT) AS season, pid(gsis_id) AS pid, fr(team, CAST(season AS INT)) AS fr,
           TRY_CAST(week AS INT) AS week
    FROM read_csv_auto('{WEEKLY_GLOB}', union_by_name=true, all_varchar=true)
    WHERE status_description_abbr = 'A01' AND TRY_CAST(season AS INT) BETWEEN {WEEKLY_FIRST} AND {WEEKLY_LAST}
), g AS (
    SELECT season, week, home_fr AS fr FROM games UNION SELECT season, week, away_fr FROM games
)
SELECT pid, fr, season, count(DISTINCT week) AS wks, max(week) AS wk FROM w JOIN g USING (season, week, fr)
WHERE pid IS NOT NULL GROUP BY ALL;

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
    LEFT JOIN gl_dressed d USING (pid, fr, season)
    WHERE (r.status IN ('ACT', 'INA') AND (r.season < 2013 OR coalesce(w.wk, 99) >= 3))
       OR (d.pid IS NOT NULL AND (r.season < 2013 OR d.wk >= 3))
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
        missing = [y for y in range(WEEKLY_FIRST, WEEKLY_LAST + 1) if not (RAW / f"weekly_roster_{y}.csv").exists()]
        if missing:
            raise SystemExit(f"weekly rosters missing in {RAW} ({missing[0]}...): run python -m nflq.download")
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


def code_then(fr: str, season: int) -> str:
    """Team abbreviation as it was in a given season, for answer details: the 2001 Rams are STL,
    the 2015 Raiders OAK, the 2016 Chargers SD (franchise codes elsewhere stay current)."""
    if fr == "LA" and 1995 <= season <= 2015:
        return "STL"
    if fr == "LAC" and season <= 2016:
        return "SD"
    if fr == "LV" and 1995 <= season <= 2019:
        return "OAK"
    if fr == "TEN" and season <= 1996:
        return "HOU"
    if fr == "IND" and season <= 1983:
        return "BAL"
    return fr


def stint(fr: str, seasons: list[int]) -> str:
    """"OAK 2015-18", "OAK 2018-19, LV 2020": a franchise's seasons under the codes of the time."""
    by_code: dict[str, list[int]] = {}
    for s in sorted(set(seasons)):
        by_code.setdefault(code_then(fr, s), []).append(s)
    return ", ".join(f"{c} {fmt_years(ss)}" for c, ss in by_code.items())


def full_then(fr: str, season: int) -> str:
    """Full team name as it was in a given season: "St. Louis Rams" (2001), "Houston Oilers" (1990)."""
    city = TEAMS[fr][0]
    if fr == "LA" and 1995 <= season <= 2015:
        city = "St. Louis"
    elif fr == "LAC" and season <= 2016:
        city = "San Diego"
    elif fr == "LV":
        city = "Los Angeles" if 1982 <= season <= 1994 else "Oakland" if season <= 2019 else city
    elif fr == "TEN" and season <= 1998:
        city = "Houston" if season <= 1996 else city
    elif fr == "IND" and season <= 1983:
        city = "Baltimore"
    elif fr == "ARI" and season <= 1993:
        city = "St. Louis" if season <= 1987 else "Phoenix"
    nick = nick_then(fr, season)
    if fr == "WAS" and nick == "Football Team":
        return "Washington Football Team"
    return f"{city} {nick}"


def nick_then(fr: str, season: int) -> str:
    """Team nickname as it was in a given season (for answer details)."""
    if fr == "TEN" and season <= 1998:
        return "Oilers"
    if fr == "WAS":
        return "Redskins" if season <= 2019 else ("Football Team" if season <= 2021 else "Commanders")
    return team_nick(fr)

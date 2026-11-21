"""Shared helpers and scratch tables for the statistics, play-by-play, games and coach families.

Not a family module (registers nothing). Scratch tables are created once per
connection with CREATE TEMP TABLE IF NOT EXISTS, so several families reuse one
play-by-play scan.

Scoping conventions used by every family built on these tables:
  * "Regular season and playoffs" unless a prompt says otherwise; the note says
    which, with the season range the data covers.
  * pbp / stats_* miss three regular-season games of 1999-2000 (core.MISSING_STATS_GAMES),
    so questions built on them say SINCE ("since 2001") and filter
    season >= FIRST_COMPLETE_STATS_SEASON. Questions built only on games (starters,
    results, coaches) are complete from 1999, and so are playoff-only questions.
  * A player-to-player question built on pbp is unscoped only when every game of the
    anchor's career is in the data (stats_complete); otherwise the prompt says SINCE
    and only plays from FIRST_COMPLETE_STATS_SEASON count.
  * 2026 is in progress: "led the league / the team in a season" questions stop
    at the last finished season. Any other note whose span includes the current
    season says how far the data goes ("2001 through Week 11 of 2026", to_now),
    computed from the games table, never a literal week.
  * Franchises are named for the era: prompts use team_prompt ("Washington" for a
    span that includes the Redskins / Football Team years), details use team_then
    ("2012 Redskins", "vs Football Team").
  * Prompts about one named player use anchor_name, which adds "Sr." or a short
    qualifier when the name is shared (see anchor_name).
"""
from __future__ import annotations

import csv
import math
import re
from typing import Any, Iterable

from ..core import CURRENT_SEASON, DATA, FIRST_COMPLETE_STATS_SEASON, FIRST_STATS_SEASON, MISSING_STATS_GAMES, Ctx, norm_name
from ..membership import nick_then
from ..teams import TEAMS, team_nick

LAST_FULL_SEASON = CURRENT_SEASON - 1
FRANCHISES = sorted(TEAMS)
# Scope phrase and season range of every question built on pbp / stats_* (complete data only).
SINCE = f"since {FIRST_COMPLETE_STATS_SEASON}"
STATS_SPAN_FULL = f"{FIRST_COMPLETE_STATS_SEASON}-{LAST_FULL_SEASON}"


# ---------------------------------------------------------------------------
# Formatting
# ---------------------------------------------------------------------------


def num(x: float | int) -> str:
    """1964 -> "1,964"; 4.5 -> "4.5"; 4.0 -> "4"."""
    if isinstance(x, float) and not x.is_integer():
        return f"{x:,.1f}"
    return f"{int(x):,}"


def plural(n: float | int, word: str, many: str | None = None) -> str:
    return f"{num(n)} {word if n == 1 else (many or word + 's')}"


def span(a: int, b: int) -> str:
    """2003, 2006 -> "2003-06"; 1999, 2012 -> "1999-2012"; 2004, 2004 -> "2004"."""
    if a == b:
        return str(a)
    if a // 100 == b // 100:
        return f"{a}-{b % 100:02d}"
    return f"{a}-{b}"


def years_list(seasons: Iterable[int], limit: int = 4) -> str:
    """[2004, 2006, 2007] -> "2004, 2006, 2007"; long lists are counted."""
    s = sorted(set(seasons))
    if len(s) <= limit:
        return ", ".join(str(x) for x in s)
    return f"{len(s)}x, {s[0]}-{s[-1] % 100:02d}" if s[0] // 100 == s[-1] // 100 else f"{len(s)}x, {s[0]}-{s[-1]}"


def runs(seasons: Iterable[int]) -> list[tuple[int, int]]:
    """[2003, 2004, 2005, 2011] -> [(2003, 2005), (2011, 2011)]."""
    s = sorted(set(seasons))
    out: list[list[int]] = []
    for x in s:
        if out and x == out[-1][1] + 1:
            out[-1][1] = x
        else:
            out.append([x, x])
    return [(a, b) for a, b in out]


def seasons_text(seasons: Iterable[int], max_runs: int = 3) -> str:
    """Seasons without hiding gaps: [1999, 2000, 2001, 2018, 2019] -> "1999-2001, 2018-19".

    More than max_runs separate stretches are counted instead: "13 seasons, 2001-21".
    """
    r = runs(seasons)
    if len(r) <= max_runs:
        return ", ".join(span(a, b) for a, b in r)
    n = sum(b - a + 1 for a, b in r)
    return f"{n} seasons, {span(r[0][0], r[-1][1])}"


def roman(n: int) -> str:
    out = ""
    for v, r in [(50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")]:
        while n >= v:
            out += r
            n -= v
    return out


def sb_name(season: int) -> str:
    """Super Bowl played after `season`: 1999 -> "SB XXXIV", 2015 -> "SB 50"."""
    n = season - 1965
    return "SB 50" if n == 50 else f"SB {roman(n)}"


def sal(n: float, ref: float = 1.0, lo: float = 0.3, hi: float = 6.0) -> float:
    """Salience from a count: sqrt-scaled around ref (n == ref -> 1.0)."""
    if ref <= 0:
        return 1.0
    return round(max(lo, min(hi, math.sqrt(max(n, 0.0) / ref))), 3)


def margin_sal(value: float, threshold: float, lo: float = 0.6, hi: float = 3.0) -> float:
    """Salience for "reached threshold": 1.0 at the threshold, growing with the margin."""
    if threshold <= 0:
        return 1.0
    return round(max(lo, min(hi, (value / threshold) ** 3)), 3)


def recency_sal(season: int, lo: float = 0.5, hi: float = 2.0) -> float:
    """Recent seasons are easier to recall."""
    t = (season - FIRST_STATS_SEASON) / max(1, LAST_FULL_SEASON - FIRST_STATS_SEASON)
    return round(lo + (hi - lo) * max(0.0, min(1.0, t)), 3)


def sentence(text: str) -> str:
    """End a prompt with one period ("... sacked by Joey Porter Sr." keeps its abbreviation's)."""
    return text if text.endswith(".") else text + "."


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


# ---------------------------------------------------------------------------
# How far the data goes in the season in progress
# ---------------------------------------------------------------------------


def data_week(ctx: Ctx) -> int | None:
    """Last week of CURRENT_SEASON with a finished game in `games` (None before Week 1)."""
    if not hasattr(ctx, "_data_week"):
        r = ctx.q("SELECT max(week) AS w FROM games WHERE season = ?", [CURRENT_SEASON])
        ctx._data_week = r[0]["w"] if r else None
    return ctx._data_week


def to_now(ctx: Ctx, first: int) -> str:
    """Season span from `first` to the last data in the current season:
    "1999 through Week 11 of 2026" (or "1999-2025" before the current season starts)."""
    w = data_week(ctx)
    if w is None:
        return span(first, CURRENT_SEASON - 1) if first < CURRENT_SEASON else str(first)
    if first >= CURRENT_SEASON:
        return f"{CURRENT_SEASON} through Week {w}"
    return f"{first} through Week {w} of {CURRENT_SEASON}"


def season_span(ctx: Ctx, a: int, b: int) -> str:
    """a-b, saying how far the data goes when b is the current season."""
    if b >= CURRENT_SEASON:
        return to_now(ctx, a)
    return f"{a}-{b}" if a != b else str(a)


def stats_span(ctx: Ctx) -> str:
    """Span of every question built on pbp / stats_*: "2001 through Week 11 of 2026"."""
    return to_now(ctx, FIRST_COMPLETE_STATS_SEASON)


# ---------------------------------------------------------------------------
# Franchise names for an era
# ---------------------------------------------------------------------------


def team_then(fr: str, a: int, b: int | None = None) -> str:
    """Nickname for a season (or a span of seasons) in details: "Redskins" in 2012,
    "Football Team" in 2021; a span across Washington's names gives "Washington"."""
    b = a if b is None else b
    n1, n2 = nick_then(fr, a), nick_then(fr, b)
    if n1 == n2:
        return n1
    return "Washington" if fr == "WAS" else team_nick(fr)


def team_prompt(fr: str, first: int, last: int = CURRENT_SEASON) -> str:
    """Franchise as named in a prompt covering seasons first..last: "the Steelers", and
    "Washington" when the span includes the Redskins / Football Team years."""
    nick = team_then(fr, first, last)
    return nick if nick == "Washington" else f"the {nick}"


# ---------------------------------------------------------------------------
# Names of anchor players in prompts
# ---------------------------------------------------------------------------

# A same-name player with at least this fame z (data/fame/players.csv, log10 annual pageviews)
# makes a name ambiguous enough to qualify in a prompt.
AMBIGUOUS_FAME_Z = 3.6
# Fathers whose same-name son ("Jr." / "II") also played in the NFL, checked by hand. A "Jr." in
# the players table is not proof: Darrell Jackson Jr. (Jets, 2026) is Dexter Jackson's nephew,
# not the Seahawks receiver's son, and Jason Taylor II's father is not the Dolphins' Jason Taylor.
VERIFIED_FATHERS = {"antoine winfield", "asante samuel", "joey porter", "marvin harrison", "patrick surtain",
                    "frank gore", "kellen winslow", "michael pittman", "mark ingram"}

_POS_WORD = {
    "QB": "quarterback", "RB": "running back", "FB": "fullback", "HB": "running back", "WR": "wide receiver",
    "TE": "tight end", "T": "offensive tackle", "OT": "offensive tackle", "G": "guard", "OG": "guard",
    "C": "center", "OL": "offensive lineman", "DE": "defensive end", "DT": "defensive tackle",
    "NT": "nose tackle", "DL": "defensive lineman", "LB": "linebacker", "OLB": "linebacker",
    "ILB": "linebacker", "MLB": "linebacker", "CB": "cornerback", "DB": "defensive back", "S": "safety",
    "FS": "safety", "SS": "safety", "SAF": "safety", "K": "kicker", "P": "punter", "LS": "long snapper",
}
_GEN = re.compile(r"\s+(Jr\.?|Sr\.?|II|III|IV|V)$")


def _fame_z() -> dict[str, float]:
    path = DATA / "fame" / "players.csv"
    out: dict[str, float] = {}
    if path.exists():
        with path.open(encoding="utf-8") as f:
            for r in csv.DictReader(f):
                try:
                    out[r["pid"]] = float(r["z"])
                except (KeyError, TypeError, ValueError):
                    pass
    return out


def fame_z(ctx: Ctx, pid: str) -> float | None:
    if not hasattr(ctx, "_fame_z"):
        ctx._fame_z = _fame_z()
    return ctx._fame_z.get(pid)


def _by_norm(ctx: Ctx) -> dict[str, list[str]]:
    if not hasattr(ctx, "_by_norm"):
        d: dict[str, list[str]] = {}
        for p, r in ctx.players.items():
            d.setdefault(norm_name(r["name"] or ""), []).append(p)
        ctx._by_norm = d
    return ctx._by_norm


def main_team(ctx: Ctx, pid: str) -> tuple[str, int, int] | None:
    """(franchise, first season, last season) of the team a player played the most games for
    (stats_week, 1999+), falling back to roster seasons."""
    if not hasattr(ctx, "_main_team"):
        rows = ctx.q("""
            SELECT pid, fr, count(*) AS n, min(season) AS a, max(season) AS b FROM stats_week
            WHERE pid IS NOT NULL AND fr IS NOT NULL GROUP BY ALL
        """)
        rost = ctx.q("""
            SELECT pid, fr, count(*) AS n, min(season) AS a, max(season) AS b FROM rosters
            WHERE pid IS NOT NULL GROUP BY ALL
        """)
        best: dict[str, tuple] = {}
        for src, rs in ((1, rows), (0, rost)):
            for r in rs:
                key = (src, r["n"], -r["a"], r["fr"])
                if r["pid"] not in best or key > best[r["pid"]][0]:
                    best[r["pid"]] = (key, (r["fr"], r["a"], r["b"]))
        ctx._main_team = {p: v[1] for p, v in best.items()}
    return ctx._main_team.get(pid)


def main_pos(ctx: Ctx, pid: str) -> str:
    """Position he is listed at most often on depth charts (rosters.depth_pos), else players.pos."""
    if not hasattr(ctx, "_main_pos"):
        rows = ctx.q("""
            SELECT pid, depth_pos, count(*) AS n FROM rosters
            WHERE pid IS NOT NULL AND depth_pos IS NOT NULL GROUP BY ALL
        """)
        best: dict[str, tuple[int, str]] = {}
        for r in rows:
            if r["pid"] not in best or (r["n"], r["depth_pos"]) > best[r["pid"]]:
                best[r["pid"]] = (r["n"], r["depth_pos"])
        ctx._main_pos = {p: v[1] for p, v in best.items()}
    return (ctx._main_pos.get(pid) or ctx.players[pid].get("pos") or "").upper()


def qualifier(ctx: Ctx, pid: str) -> str:
    """"Chiefs defensive tackle": position and the team he played the most games for."""
    pos = _POS_WORD.get(main_pos(ctx, pid), "player")
    mt = main_team(ctx, pid)
    return f"{team_then(mt[0], mt[1], mt[2])} {pos}" if mt else pos


def anchor_name(ctx: Ctx, pid: str) -> str:
    """Name of the player a prompt is about, made unambiguous.

    * A father whose son of the same name is in the players table gets "Sr."
      ("Antoine Winfield Sr."): the son has a later rookie season and a "Jr." / "II"
      suffix, and the pair is in VERIFIED_FATHERS.
    * Otherwise, when another player with the same normalised name has fame z of at
      least AMBIGUOUS_FAME_Z, a short parenthetical: "Chris Jones (Chiefs defensive
      tackle)" - position plus the team he played the most games for, named for the era.
    Names come from ctx.name, so display-name overrides apply.
    """
    nm = ctx.name(pid)
    if _GEN.search(nm):  # already "Jr." / "Sr." / "III": unambiguous as written
        return nm
    me = ctx.players[pid]
    others = [o for o in _by_norm(ctx).get(norm_name(me["name"] or ""), []) if o != pid]
    if not others:
        return nm
    if norm_name(me["name"] or "") in VERIFIED_FATHERS:
        for o in others:
            on = ctx.players[o]["name"] or ""
            if re.search(r"\s(Jr\.?|II)$", on) and (ctx.players[o]["rookie"] or 0) > (me["rookie"] or 0):
                return f"{nm} Sr."
    if any((fame_z(ctx, o) or 0.0) >= AMBIGUOUS_FAME_Z for o in others):
        return f"{nm} ({qualifier(ctx, pid)})"
    return nm


def qualified_anchors(ctx: Ctx, pids: Iterable[str]) -> list[tuple[str, str]]:
    """[(plain name, prompt name)] for the anchors anchor_name changes (for review)."""
    out = []
    for p in sorted(set(pids), key=lambda x: ctx.name(x)):
        a = anchor_name(ctx, p)
        if a != ctx.name(p):
            out.append((ctx.name(p), a))
    return out


# ---------------------------------------------------------------------------
# Player helpers
# ---------------------------------------------------------------------------


def known(ctx: Ctx, pid: str | None) -> bool:
    return bool(pid) and pid in ctx.players


def full_career(ctx: Ctx, pid: str) -> bool:
    """True when the player's whole NFL career is inside the games table (debut 1999 or later).

    For questions built only on `games` (starters, results). Questions built on pbp / stats_*
    use stats_complete instead.
    """
    r = ctx.players.get(pid)
    return bool(r) and r["rookie"] is not None and r["rookie"] >= FIRST_STATS_SEASON and r["rookie"] != 1974


def stats_complete(ctx: Ctx, pid: str) -> bool:
    """True when every game of the player's career is in pbp / stats_*.

    That is: first season FIRST_COMPLETE_STATS_SEASON or later, or first season 1999/2000
    and never with a team in one of the team-seasons of the MISSING_STATS_GAMES (1999 Rams
    and Ravens; 2000 Chargers, Chiefs, Bills and Dolphins), by any roster listing (any
    status, so a player cut before the game still counts as affected) or any stats_week row
    for that team and season. Anyone who played in a missing game was on one of its two
    teams that season, so for a complete player every play he was part of is present, and
    a question anchored on him is exact without a scope phrase whoever the other player is.
    """
    if not full_career(ctx, pid):
        return False
    if ctx.players[pid]["rookie"] >= FIRST_COMPLETE_STATS_SEASON:
        return True
    return pid not in gap_players(ctx)


def gap_players(ctx: Ctx) -> set[str]:
    """pids with a roster listing or a stats_week row for a team-season of a missing game."""
    cached = getattr(ctx, "_gap_pids", None)
    if cached is None:
        ensure(ctx, "x_gap_players")
        cached = {r[0] for r in ctx.con.execute("SELECT pid FROM x_gap_players").fetchall()}
        ctx._gap_pids = cached
    return cached


def short(ctx: Ctx, pid: str) -> str:
    """Last name for details: "22 TD catches from Brady"."""
    r = ctx.players[pid]
    ln = r.get("last_name") or r["name"].split()[-1]
    return ln


# ---------------------------------------------------------------------------
# Scratch tables
# ---------------------------------------------------------------------------

_BUILDERS: dict[str, Any] = {}


def table(name: str):
    """Register a scratch-table builder under its table name."""

    def wrap(fn):
        _BUILDERS[name] = fn
        return fn

    return wrap


def ensure(ctx: Ctx, *names: str) -> None:
    """Create the named scratch tables (and what they depend on) once per connection."""
    have = {r[0] for r in ctx.con.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_type = 'LOCAL TEMPORARY'"
    ).fetchall()}
    for name in names:
        if name in have:
            continue
        _BUILDERS[name](ctx)
        have.add(name)


@table("x_gap_players")
def _x_gap_players(ctx: Ctx) -> None:
    """Players of the team-seasons whose games are missing from pbp / stats_* (see stats_complete).

    Also checks the gap itself: every game missing from pbp must be one of MISSING_STATS_GAMES,
    from before FIRST_COMPLETE_STATS_SEASON, and a regular-season game (playoff-only questions
    rely on that). Fewer missing games (a fixed source) is fine: the rules stay exact.
    """
    ids = ", ".join(f"'{g}'" for g in MISSING_STATS_GAMES)
    missing = ctx.q("""
        SELECT game_id, season, game_type FROM games
        WHERE game_id NOT IN (SELECT DISTINCT game_id FROM pbp)
           OR game_id NOT IN (SELECT DISTINCT game_id FROM stats_week WHERE game_id IS NOT NULL)
    """)
    for g in missing:
        assert g["game_id"] in MISSING_STATS_GAMES, f"{g['game_id']} is missing from play-by-play: update core.MISSING_STATS_GAMES"
        assert g["season"] < FIRST_COMPLETE_STATS_SEASON and g["game_type"] == "REG", g
    ctx.con.execute(f"""
        CREATE TEMP TABLE IF NOT EXISTS x_gap_team_seasons AS
        SELECT season, home_fr AS fr FROM games WHERE game_id IN ({ids})
        UNION SELECT season, away_fr FROM games WHERE game_id IN ({ids})
    """)
    assert ctx.con.execute("SELECT count(*) FROM x_gap_team_seasons").fetchone()[0] == 2 * len(MISSING_STATS_GAMES)
    ctx.con.execute("""
        CREATE TEMP TABLE IF NOT EXISTS x_gap_players AS
        SELECT DISTINCT r.pid FROM rosters r JOIN x_gap_team_seasons g USING (season, fr) WHERE r.pid IS NOT NULL
        UNION
        SELECT DISTINCT s.pid FROM stats_week s JOIN x_gap_team_seasons g USING (season, fr) WHERE s.pid IS NOT NULL
    """)


@table("x_tdp")
def _x_tdp(ctx: Ctx) -> None:
    """Passing touchdowns, regular season and playoffs, 1999+. One row per TD play.

    passer = passer_player_id, scorer = td_player_id (the receiver, or the lateral
    receiver on hook-and-ladder plays, matching official receiving-TD credit).
    Two-point conversions are not pass_touchdown plays. Verified to equal
    stats_season passing_tds and receiving_tds per player-season.
    """
    ctx.con.execute("""
        CREATE TEMP TABLE IF NOT EXISTS x_tdp AS
        SELECT season, season_type, week, game_id, play_id,
               pid(passer_player_id) AS passer, pid(td_player_id) AS scorer,
               fr(posteam, season) AS off, fr(defteam, season) AS def,
               yards_gained AS yds
        FROM pbp
        WHERE pass_touchdown = 1 AND passer_player_id IS NOT NULL AND td_player_id IS NOT NULL
    """)


@table("x_int")
def _x_int(ctx: Ctx) -> None:
    """Interceptions (not on two-point tries), regular season and playoffs, 1999+.

    ret_td is 1 when the interceptor's team scored on the return (td_team = defteam).
    Verified to equal stats_season def_interceptions / passing_interceptions.
    """
    ctx.con.execute("""
        CREATE TEMP TABLE IF NOT EXISTS x_int AS
        SELECT season, season_type, week, game_id, play_id,
               pid(passer_player_id) AS passer, pid(interception_player_id) AS picker,
               pid(td_player_id) AS scorer,
               CASE WHEN return_touchdown = 1 AND td_team = defteam THEN 1 ELSE 0 END AS ret_td,
               fr(posteam, season) AS off, fr(defteam, season) AS def
        FROM pbp
        WHERE interception = 1 AND coalesce(two_point_attempt, 0) = 0
          AND passer_player_id IS NOT NULL AND interception_player_id IS NOT NULL
    """)


@table("x_sack")
def _x_sack(ctx: Ctx) -> None:
    """Sack credits: one row per credited defender, w = 1.0 or 0.5 (half sacks).

    Regular season and playoffs, 1999+. Verified to equal stats_season def_sacks.
    Team (uncredited) sacks are dropped. qb is NULL on one 2001 play whose passer id is missing.
    """
    ctx.con.execute("""
        CREATE TEMP TABLE IF NOT EXISTS x_sack AS
        WITH s AS (
            SELECT season, season_type, week, game_id, play_id, pid(passer_player_id) AS qb,
                   pid(sack_player_id) AS s1, pid(half_sack_1_player_id) AS h1,
                   pid(half_sack_2_player_id) AS h2, fr(defteam, season) AS def
            FROM pbp WHERE sack = 1
        )
        SELECT season, season_type, week, game_id, play_id, qb, s1 AS who, 1.0 AS w, def FROM s WHERE s1 IS NOT NULL
        UNION ALL SELECT season, season_type, week, game_id, play_id, qb, h1, 0.5, def FROM s WHERE h1 IS NOT NULL
        UNION ALL SELECT season, season_type, week, game_id, play_id, qb, h2, 0.5, def FROM s WHERE h2 IS NOT NULL
    """)


@table("x_td")
def _x_td(ctx: Ctx) -> None:
    """Every touchdown play (offense, defense, special teams), regular season and playoffs, 1999+.

    kind:
      pass      receiving TD (scorer caught it, or took a lateral after the catch)
      rush      rushing TD
      int_ret   interception return
      kick_ret  kickoff return by the returner (kickoff posteam = receiving team)
      punt_ret  punt return by the returner (punt posteam = punting team; blocked punts excluded)
      fum_ret   defensive / special-teams fumble return or recovery in the end zone
      blocked   blocked punt or field goal, or a missed field goal, returned for a TD
      own_fum   offense recovered its own fumble in the end zone
      other
    team = the scoring franchise.  yds = yards_gained (offense) / return_yards (returns).
    Two-point tries are excluded.
    """
    ctx.con.execute("""
        CREATE TEMP TABLE IF NOT EXISTS x_td AS
        WITH t AS (
            SELECT season, season_type, week, game_id, play_id, pid(td_player_id) AS scorer,
                   pid(passer_player_id) AS passer, pid(kickoff_returner_player_id) AS kr,
                   pid(punt_returner_player_id) AS pr, pass_touchdown, rush_touchdown, interception,
                   fumble, kickoff_attempt, punt_attempt, field_goal_attempt, coalesce(punt_blocked, 0) AS punt_blocked,
                   td_team, posteam, defteam, yards_gained, return_yards, "desc" AS d
            FROM pbp
            WHERE touchdown = 1 AND td_player_id IS NOT NULL AND coalesce(two_point_attempt, 0) = 0
        )
        SELECT season, season_type, week, game_id, play_id, scorer, passer,
               CASE WHEN pass_touchdown = 1 THEN 'pass'
                    WHEN rush_touchdown = 1 THEN 'rush'
                    WHEN interception = 1 AND td_team = defteam THEN 'int_ret'
                    WHEN kickoff_attempt = 1 AND td_team = posteam AND scorer = kr THEN 'kick_ret'
                    WHEN punt_attempt = 1 AND td_team <> posteam AND punt_blocked = 0 AND scorer = pr THEN 'punt_ret'
                    WHEN punt_attempt = 1 AND td_team <> posteam AND punt_blocked = 1 THEN 'blocked'
                    WHEN field_goal_attempt = 1 AND td_team <> posteam THEN 'blocked'
                    WHEN fumble = 1 AND kickoff_attempt = 0 AND punt_attempt = 0 AND td_team = defteam THEN 'fum_ret'
                    WHEN fumble = 1 AND kickoff_attempt = 1 AND td_team <> posteam THEN 'fum_ret'
                    WHEN fumble = 1 AND punt_attempt = 1 AND td_team = posteam THEN 'fum_ret'
                    WHEN fumble = 1 AND td_team = posteam THEN 'own_fum'
                    ELSE 'other' END AS kind,
               fr(td_team, season) AS team, fr(posteam, season) AS off, fr(defteam, season) AS def,
               CASE WHEN pass_touchdown = 1 OR rush_touchdown = 1 THEN yards_gained
                    ELSE coalesce(return_yards, yards_gained) END AS yds, d
        FROM t
    """)


@table("x_qb_start")
def _x_qb_start(ctx: Ctx) -> None:
    """Starting quarterback per (game_id, fr), derived from play-by-play.

    games.home_qb_id / away_qb_id are NOT reliable starters: they disagree with
    the play-by-play in ~110 games (e.g. 2024: Bryce Young, Jayden Daniels and
    Anthony Richardson starts credited to Dalton, Mariota and Flacco; Week 17
    games where a starter played one series credited to the backup).
    Rule:
      X = the quarterback on the team's first play that names a quarterback as
          passer (incl. sacks and scrambles) or rusher; "quarterback" = listed QB
          on that season's roster for the franchise, or QB in players.
      Y = the source's quarterback.
      starter = Y when X is missing, or when X differs from Y, Y also has a
                quarterback play in X's first drive, and X's first play was a
                designed run or X had more than two quarterback plays in the game
                (X was a gadget / package quarterback: Taysom Hill on Drew Brees
                starts, Seneca Wallace in 2009, Jeff Driskel in 2022);
                otherwise X (including starters hurt on their first series, e.g.
                Carson Palmer in the 2005 playoffs).
    Checked by hand against every one of the 12 games where the gadget rule fires.
    """
    ctx.con.execute("""
        CREATE TEMP TABLE IF NOT EXISTS x_qb_start AS
        WITH d AS (
            SELECT p.game_id, p.season, p.play_id, p.drive, fr(p.posteam, p.season) AS fr,
                   pid(coalesce(p.passer_id, p.passer_player_id, p.rusher_player_id)) AS q,
                   (p.passer_id IS NOT NULL OR p.passer_player_id IS NOT NULL) AS dropback
            FROM pbp p
            WHERE (p.passer_id IS NOT NULL OR p.passer_player_id IS NOT NULL OR p.rusher_player_id IS NOT NULL)
              AND coalesce(p.two_point_attempt, 0) = 0 AND p.posteam IS NOT NULL
        ), qp AS (
            SELECT DISTINCT d.game_id, d.fr, d.play_id, d.drive, d.q, d.dropback
            FROM d LEFT JOIN rosters r ON r.season = d.season AND r.fr = d.fr AND r.pid = d.q
            JOIN players pl ON pl.pid = d.q
            WHERE r.pos = 'QB' OR pl.pos = 'QB'
        ), fq AS (
            SELECT game_id, fr, arg_min(q, play_id) AS x, arg_min(drive, play_id) AS x_drive,
                   arg_min(dropback, play_id) AS x_dropback
            FROM qp GROUP BY ALL
        ), nplays AS (
            SELECT game_id, fr, q, count(*) AS n FROM qp GROUP BY ALL
        ), src AS (
            SELECT game_id, home_fr AS fr, home_qb_pid AS y FROM games
            UNION ALL SELECT game_id, away_fr, away_qb_pid FROM games
        )
        SELECT src.game_id, src.fr, src.y AS source_qb, fq.x AS first_qb,
               CASE WHEN fq.x IS NULL THEN src.y
                    WHEN fq.x <> src.y AND EXISTS (
                        SELECT 1 FROM qp WHERE qp.game_id = src.game_id AND qp.fr = src.fr
                                           AND qp.q = src.y AND qp.drive = fq.x_drive)
                         AND (NOT fq.x_dropback OR n.n > 2) THEN src.y
                    ELSE fq.x END AS qb
        FROM src LEFT JOIN fq ON fq.game_id = src.game_id AND fq.fr = src.fr
        LEFT JOIN nplays n ON n.game_id = src.game_id AND n.fr = src.fr AND n.q = fq.x
    """)


@table("x_starts")
def _x_starts(ctx: Ctx) -> None:
    """One row per (game, team): starting QB, coach, opponent, result. 1999+, REG and playoffs.

    res: 'W', 'L' or 'T'.  playoff: game_type <> 'REG'.
    qb / opp_qb come from x_qb_start; coach from x_coach_games (games.csv with known gaps patched);
    coach2 / opp_coach2 = the absent head coach credited with an acting coach's game (else NULL).
    """
    ensure(ctx, "x_coach_games", "x_qb_start")
    ctx.con.execute("""
        CREATE TEMP TABLE IF NOT EXISTS x_starts AS
        WITH s AS (
            SELECT game_id, season, week, game_type, gameday, weekday, home_fr AS fr, away_fr AS opp,
                   home_score AS pts, away_score AS opp_pts, 'home' AS side, location
            FROM games
            UNION ALL
            SELECT game_id, season, week, game_type, gameday, weekday, away_fr, home_fr,
                   away_score, home_score, 'away', location
            FROM games
        )
        SELECT s.*, q.qb, oq.qb AS opp_qb, game_type <> 'REG' AS playoff,
               CASE WHEN pts > opp_pts THEN 'W' WHEN pts < opp_pts THEN 'L' ELSE 'T' END AS res,
               c.coach, oc.coach AS opp_coach, c.credited AS coach2, oc.credited AS opp_coach2
        FROM s
        LEFT JOIN x_qb_start q ON q.game_id = s.game_id AND q.fr = s.fr
        LEFT JOIN x_qb_start oq ON oq.game_id = s.game_id AND oq.fr = s.opp
        LEFT JOIN x_coach_games c ON c.game_id = s.game_id AND c.fr = s.fr
        LEFT JOIN x_coach_games oc ON oc.game_id = s.game_id AND oc.fr = s.opp
    """)


@table("x_coach_games")
def _x_coach_games(ctx: Ctx) -> None:
    """(game_id, fr, coach_id, coach name, credited) with the interim / acting gaps of games.csv
    patched. credited = the absent head coach the league credits, on acting-coach games only."""
    from ..coaches import coach_game_rows, credited_coach_rows

    cred = {(g, fr): cid for g, fr, cid, _ in credited_coach_rows(ctx)}
    rows = [(g, fr, cid, nm, cred.get((g, fr))) for g, fr, cid, nm in coach_game_rows(ctx)]
    ctx.con.execute("CREATE TEMP TABLE IF NOT EXISTS x_coach_games "
                    "(game_id VARCHAR, fr VARCHAR, coach VARCHAR, coach_name VARCHAR, credited VARCHAR)")
    ctx.con.executemany("INSERT INTO x_coach_games VALUES (?, ?, ?, ?, ?)", rows)


@table("x_pts")
def _x_pts(ctx: Ctx) -> None:
    """Player-team-season regular-season totals from stats_week (splits traded players by team).

    The season_stats.OFFICIAL_SEASON_TOTALS corrections are applied too (each corrected
    season was spent with one team, which is asserted).
    """
    ctx.con.execute("""
        CREATE TEMP TABLE IF NOT EXISTS x_pts AS
        SELECT pid, fr, season, count(*) AS games,
               sum(completions) AS completions, sum(attempts) AS attempts,
               sum(passing_yards) AS passing_yards, sum(passing_tds) AS passing_tds,
               sum(passing_interceptions) AS passing_interceptions,
               sum(carries) AS carries, sum(rushing_yards) AS rushing_yards, sum(rushing_tds) AS rushing_tds,
               sum(receptions) AS receptions, sum(receiving_yards) AS receiving_yards,
               sum(receiving_tds) AS receiving_tds, sum(def_sacks) AS def_sacks,
               sum(def_interceptions) AS def_interceptions, sum(def_tackles_solo) AS def_tackles_solo,
               sum(fg_made) AS fg_made, sum(fg_att) AS fg_att
        FROM stats_week
        WHERE season_type = 'REG' AND pid IS NOT NULL AND fr IS NOT NULL
        GROUP BY pid, fr, season
    """)
    from .season_stats import official_corrections

    for pid, season, col, have, official in official_corrections(ctx):
        got = ctx.con.execute(f"SELECT {col} FROM x_pts WHERE pid = ? AND season = ?", [pid, season]).fetchall()
        assert len(got) == 1 and float(got[0][0]) in (float(have), float(official)), (pid, season, col, got)
        ctx.con.execute(f"UPDATE x_pts SET {col} = ? WHERE pid = ? AND season = ?", [official, pid, season])

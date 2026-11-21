"""Core of the question pipeline: the shared database, ids, and the family API.

Everything a question family needs is here:

    from nflq.core import Answer, QuestionDraft, family
    from nflq.teams import TEAMS, team_nick

    @family("first-overall-picks")
    def gen(ctx):
        rows = ctx.q("SELECT pid, season, fr FROM draft WHERE pick = 1 AND pid IS NOT NULL")
        yield QuestionDraft(
            id="first-overall-picks",
            prompt="Name a player taken first overall in the NFL Draft since 1980.",
            note="1980-2026 drafts",
            family="first-overall-picks",
            category="draft",
            answers=[Answer(r["pid"], f"{r['season']}, {team_nick(r['fr'])}") for r in rows],
            base_quality=90,
        )

Data lives in a DuckDB file built once from the nflverse downloads (see
build_db). Families get it through `ctx.con` / `ctx.q`.

TABLES (all team columns named `fr` hold a current-franchise abbreviation,
see nflq.teams; `pid` is the stable player id used everywhere in the game):

  players      one row per player active 1974-2026
               pid, gsis_id, name, first_name, last_name, pos, pos_group, college,
               rookie (1974 means "1974 or earlier"), last, draft_year, draft_round,
               draft_pick, draft_fr, pfr_id, birth_date, height, weight
  rosters      one row per (season, fr, player), 1980-2026. pid is NULL for most
               pre-1991 rows (no player id in the source) - use season >= 2000 for
               anything that must be complete.
               season, fr, pid, name, pos, depth_pos, jersey (NULL when unknown;
               reliable from 1996), status (best status that season: ACT > RES/INA > DEV > CUT ...),
               team_code (raw source code)
  draft        every pick 1980-2026.  pid is NULL when the pick never appeared in the NFL.
               season, round, pick, fr, pid, name, pos, category, side, college, hof,
               allpro, probowls, seasons_started, w_av, car_av, dr_av, games, pass_yards,
               pass_tds, pass_ints, rush_yards, rush_tds, receptions, rec_yards, rec_tds,
               def_solo_tackles, def_ints, def_sacks, last_season ("to")
  games        every game 1999-2026 (REG, WC, DIV, CON, SB), finished games only.
               all nflverse games.csv columns plus home_fr, away_fr, home_qb_pid,
               away_qb_pid, winner_fr (NULL on ties), loser_fr
  stats_season regular-season totals per player-season, 1999-2026 (nflverse stats_player_reg)
  stats_post   postseason totals per player-season, 1999-2025
  stats_week   per player-game, 1999-2026, REG and POST (season_type)
               all three: every nflverse stat column plus pid, fr (team that season/game),
               and for stats_week opp_fr
  combine      2000-2026 combine results: all columns plus pid (NULL if never in NFL)
  snaps        per player-game snap counts 2012-2026: all columns plus pid, fr
  pbp          play-by-play 1999-2026 (view over parquet, ~370 columns). Player id
               columns hold raw gsis ids: wrap them in pid(), e.g. pid(passer_player_id).
               Team columns (posteam, defteam, home_team...) are raw codes: wrap in
               fr(code, season).
  trades       nflverse trades.csv (2002+) as-is

MACROS: pid(gsis_id) -> player id;  fr(team_code, season) -> franchise.

COVERAGE RULES (answer sets must be exactly right, so prompts must say what
the data covers):
  * stats / games / pbp start with the 1999 season -> say "since 1999" (or a
    later year) in the prompt or note, and never claim career or all-time totals
    for a player who debuted before 1999.
  * rosters are complete with ids from 2000 -> team membership questions say
    "since 2000" (or later).
  * draft data starts in 1980.
  * the current season (2026) is in progress.
"""
from __future__ import annotations

import importlib
import os
import pkgutil
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator

import duckdb

from .teams import FR_MACRO_SQL, TEAMS

REPO = Path(__file__).resolve().parents[2]
CACHE = Path(os.environ.get("NFL_CACHE_DIR", REPO / ".cache" / "nfl"))
RAW = CACHE / "raw"
DB_PATH = CACHE / "nfl.duckdb"
DATA = REPO / "data"

FIRST_STATS_SEASON = 1999
CURRENT_SEASON = 2026

CATEGORIES = {"draft", "stats", "teams", "connections", "college", "awards", "games", "coaches"}
ENTITY_TYPES = {"player", "team", "coach", "college"}

PID_MACRO_SQL = (
    "CREATE OR REPLACE MACRO pid(g) AS CASE "
    "WHEN g IS NULL OR g = '' THEN NULL "
    "WHEN g LIKE '00-00%' THEN ltrim(substr(g, 6), '0') "
    "ELSE g END"
)


def pid_of(gsis_id: str | None) -> str | None:
    """Python twin of the pid() SQL macro."""
    if not gsis_id:
        return None
    if gsis_id.startswith("00-00"):
        return gsis_id[5:].lstrip("0")
    return gsis_id


def slugify(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------


def _csv(pattern: str, **opts: Any) -> str:
    extra = "".join(f", {k}={v}" for k, v in opts.items())
    return f"read_csv_auto('{RAW / pattern}', union_by_name=true, sample_size=-1{extra})"


def build_db(force: bool = False) -> Path:
    """Materialise the nflverse downloads into one DuckDB file (takes a minute or two)."""
    if DB_PATH.exists() and not force:
        return DB_PATH
    if not (RAW / "players.csv").exists():
        raise SystemExit(f"nflverse data not found in {RAW}. Run: python -m nflq.download")
    tmp = DB_PATH.with_suffix(".building")
    tmp.unlink(missing_ok=True)
    con = duckdb.connect(str(tmp))
    con.execute(PID_MACRO_SQL)
    con.execute(FR_MACRO_SQL)

    con.execute(f"""
        CREATE TABLE players AS
        SELECT pid(gsis_id) AS pid, gsis_id, display_name AS name, first_name, last_name,
               position AS pos, position_group AS pos_group, college_name AS college,
               CAST(rookie_season AS INT) AS rookie, CAST(last_season AS INT) AS last,
               CAST(draft_year AS INT) AS draft_year, CAST(draft_round AS INT) AS draft_round,
               CAST(draft_pick AS INT) AS draft_pick, fr(draft_team, CAST(draft_year AS INT)) AS draft_fr,
               pfr_id, esb_id, espn_id, birth_date, CAST(height AS INT) AS height, CAST(weight AS INT) AS weight
        FROM {_csv('players.csv', all_varchar='true')}
    """)
    assert con.execute("SELECT count(*) = count(DISTINCT pid) FROM players").fetchone()[0], "pid collision"

    # Rosters: several rows per player-team-season in recent years (weekly status); keep the best.
    con.execute(f"""
        CREATE TABLE rosters AS
        WITH raw AS (
            SELECT CAST(season AS INT) AS season, team AS team_code, fr(team, CAST(season AS INT)) AS fr,
                   pid(gsis_id) AS pid, full_name AS name, position AS pos, depth_chart_position AS depth_pos,
                   NULLIF(TRY_CAST(jersey_number AS INT), 0) AS jersey, status
            FROM {_csv('roster_*.csv', all_varchar='true')}
            WHERE CAST(season AS INT) >= 1980
        ), ranked AS (
            SELECT *, CASE status WHEN 'ACT' THEN 0 WHEN 'RES' THEN 1 WHEN 'INA' THEN 1 WHEN 'DEV' THEN 3
                                  WHEN 'CUT' THEN 4 ELSE 2 END AS status_rank
            FROM raw WHERE fr IS NOT NULL
        )
        SELECT season, fr, pid, any_value(name ORDER BY status_rank) AS name,
               any_value(pos ORDER BY status_rank) AS pos, any_value(depth_pos ORDER BY status_rank) AS depth_pos,
               max(jersey) AS jersey, any_value(status ORDER BY status_rank) AS status,
               any_value(team_code) AS team_code
        FROM ranked
        GROUP BY season, fr, pid, CASE WHEN pid IS NULL THEN name END
    """)

    con.execute(f"""
        CREATE TABLE draft AS
        WITH d AS (
            SELECT * FROM {_csv('draft_picks.csv')}
        )
        SELECT d.season, d.round, d.pick, fr(d.team, d.season) AS fr,
               COALESCE(p1.pid, p2.pid, p3.pid) AS pid,
               d.pfr_player_name AS name, d.position AS pos, d.category, d.side, d.college,
               COALESCE(d.hof, false) AS hof, d.allpro, d.probowls, d.seasons_started, d.w_av, d.car_av, d.dr_av,
               d.games, d.pass_completions, d.pass_attempts, d.pass_yards, d.pass_tds, d.pass_ints,
               d.rush_atts, d.rush_yards, d.rush_tds, d.receptions, d.rec_yards, d.rec_tds,
               d.def_solo_tackles, d.def_ints, d.def_sacks, d."to" AS last_season, d.pfr_player_id AS pfr_id
        FROM d
        LEFT JOIN players p1 ON p1.gsis_id = d.gsis_id
        LEFT JOIN players p2 ON p2.esb_id = d.gsis_id AND d.gsis_id <> ''
        LEFT JOIN players p3 ON p3.pfr_id = d.pfr_player_id AND d.pfr_player_id <> ''
    """)

    con.execute(f"""
        CREATE TABLE games AS
        SELECT g.*, fr(home_team, season) AS home_fr, fr(away_team, season) AS away_fr,
               pid(home_qb_id) AS home_qb_pid, pid(away_qb_id) AS away_qb_pid,
               CASE WHEN home_score > away_score THEN fr(home_team, season)
                    WHEN away_score > home_score THEN fr(away_team, season) END AS winner_fr,
               CASE WHEN home_score > away_score THEN fr(away_team, season)
                    WHEN away_score > home_score THEN fr(home_team, season) END AS loser_fr
        FROM {_csv('games.csv')} g
        WHERE home_score IS NOT NULL
    """)

    con.execute(f"""
        CREATE TABLE stats_season AS
        SELECT pid(player_id) AS pid, fr(recent_team, season) AS fr, s.*
        FROM {_csv('stats_player_reg_*.csv')} s
    """)
    con.execute(f"""
        CREATE TABLE stats_post AS
        SELECT pid(player_id) AS pid, fr(recent_team, season) AS fr, s.*
        FROM {_csv('stats_player_post_*.csv')} s
    """)
    con.execute(f"""
        CREATE TABLE stats_week AS
        SELECT pid(player_id) AS pid, fr(team, season) AS fr, fr(opponent_team, season) AS opp_fr, s.*
        FROM {_csv('stats_player_week_*.csv')} s
    """)
    con.execute(f"""
        CREATE TABLE combine AS
        SELECT p.pid, c.* FROM {_csv('combine.csv')} c
        LEFT JOIN players p ON p.pfr_id = c.pfr_id AND c.pfr_id <> ''
    """)
    con.execute(f"""
        CREATE TABLE snaps AS
        SELECT p.pid, fr(s.team, s.season) AS fr, s.*
        FROM {_csv('snap_counts_*.csv')} s
        LEFT JOIN players p ON p.pfr_id = s.pfr_player_id AND s.pfr_player_id <> ''
    """)
    con.execute(f"CREATE TABLE trades AS SELECT * FROM {_csv('trades.csv')}")
    con.close()
    tmp.replace(DB_PATH)
    return DB_PATH


def connect() -> duckdb.DuckDBPyConnection:
    """In-memory connection with the shared database attached read-only.

    Safe to use from several processes at once. Create any scratch tables you
    like; they live in memory.
    """
    build_db()
    con = duckdb.connect()
    con.execute(f"ATTACH '{DB_PATH}' AS nfl (READ_ONLY)")
    for (name,) in con.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_catalog = 'nfl'"
    ).fetchall():
        con.execute(f'CREATE VIEW "{name}" AS SELECT * FROM nfl.main."{name}"')
    con.execute(
        f"CREATE VIEW pbp AS SELECT * FROM read_parquet('{RAW / 'play_by_play_*.parquet'}', union_by_name=true)"
    )
    con.execute(PID_MACRO_SQL)
    con.execute(FR_MACRO_SQL)
    return con


# ---------------------------------------------------------------------------
# Question drafts and the family registry
# ---------------------------------------------------------------------------


@dataclass
class Answer:
    """One accepted answer.

    id        entity id: a player pid, a franchise abbreviation, a coach slug or a college slug
    detail    short proof shown after answering: "1,964 yds in 2012", "2011-2014", "Pick 199, 2000"
    salience  how strongly this answer is tied to THIS category, relative to the
              other answers (1.0 = neutral). The build multiplies the entity's
              web-fame prior by it, so the player with 90 TD catches from a QB
              outranks an equally famous player with 1. Keep it within ~0.25 .. 6.
    """

    id: str
    detail: str = ""
    salience: float = 1.0


@dataclass
class QuestionDraft:
    id: str  # stable, unique slug: "<family>" or "<family>:<param>[:<param>]"
    prompt: str  # "Name a ... ." - imperative, one sentence, ends with a period
    family: str
    category: str  # one of CATEGORIES
    answers: list[Answer]
    note: str = ""  # scope shown under the prompt: "Regular season, 1999-2026"
    entity_type: str = "player"  # one of ENTITY_TYPES
    base_quality: int = 60  # 0..100: how good this question is as a daily-game question, before shape adjustments

    def __post_init__(self) -> None:
        assert self.category in CATEGORIES, self.category
        assert self.entity_type in ENTITY_TYPES, self.entity_type
        assert re.fullmatch(r"[a-z0-9][a-z0-9:._-]*", self.id), self.id


FamilyFn = Callable[["Ctx"], Iterable[QuestionDraft]]
FAMILIES: dict[str, FamilyFn] = {}


def family(key: str) -> Callable[[FamilyFn], FamilyFn]:
    """Register a generator. One module may register several families."""

    def wrap(fn: FamilyFn) -> FamilyFn:
        assert key not in FAMILIES, f"duplicate family {key}"
        FAMILIES[key] = fn
        return fn

    return wrap


def load_families() -> dict[str, FamilyFn]:
    """Import every module in nflq.families so their @family functions register."""
    from . import families as pkg

    for mod in pkgutil.iter_modules(pkg.__path__):
        importlib.import_module(f"{pkg.__name__}.{mod.name}")
    return FAMILIES


# ---------------------------------------------------------------------------
# Name resolution (for curated lists that arrive as names)
# ---------------------------------------------------------------------------

_SUFFIX = re.compile(r"\b(jr|sr|ii|iii|iv|v)\b\.?", re.I)


def norm_name(name: str) -> str:
    name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    name = _SUFFIX.sub("", name)
    return re.sub(r"[^a-z]+", " ", name).strip()


_POS_GROUPS = {
    "QB": "QB", "RB": "RB", "FB": "RB", "HB": "RB", "WR": "WR", "TE": "TE",
    "OT": "OL", "T": "OL", "G": "OL", "C": "OL", "OL": "OL", "OG": "OL",
    "DE": "DL", "DT": "DL", "NT": "DL", "DL": "DL",
    "LB": "LB", "OLB": "LB", "ILB": "LB", "MLB": "LB",
    "CB": "DB", "S": "DB", "FS": "DB", "SS": "DB", "SAF": "DB", "DB": "DB",
    "K": "SPEC", "P": "SPEC", "LS": "SPEC",
}


def pos_group(pos: str | None) -> str | None:
    return _POS_GROUPS.get((pos or "").upper())


class Resolver:
    """Find a player's pid from a name plus optional hints.

    find("Adrian Peterson", pos="RB", year=2012) -> "25394"
    Returns None when nobody matches, or when several players match and the
    hints cannot separate them (pass strict=False to take the longest career).
    """

    def __init__(self, con: duckdb.DuckDBPyConnection) -> None:
        self.by_name: dict[str, list[dict[str, Any]]] = {}
        cols = ["pid", "name", "pos", "pos_group", "rookie", "last", "college", "draft_year"]
        for row in con.execute(f"SELECT {', '.join(cols)} FROM players").fetchall():
            rec = dict(zip(cols, row))
            self.by_name.setdefault(norm_name(rec["name"]), []).append(rec)

    def candidates(self, name: str) -> list[dict[str, Any]]:
        return list(self.by_name.get(norm_name(name), []))

    def find(
        self,
        name: str,
        pos: str | None = None,
        year: int | None = None,
        college: str | None = None,
        strict: bool = True,
    ) -> str | None:
        cands = self.candidates(name)
        if not cands:
            return None
        if year is not None:
            # rookie 1974 means "1974 or earlier"
            hit = [c for c in cands if (c["rookie"] <= year or c["rookie"] == 1974 and year < 1974) and year <= c["last"]]
            near = hit or [c for c in cands if c["rookie"] - 1 <= year <= c["last"] + 1]
            cands = near or cands
        if pos is not None and len(cands) > 1:
            grp = pos_group(pos) or pos
            hit = [c for c in cands if c["pos_group"] == grp or pos_group(c["pos"]) == grp]
            cands = hit or cands
        if college is not None and len(cands) > 1:
            want = norm_name(college)
            hit = [c for c in cands if c["college"] and want in norm_name(c["college"])]
            cands = hit or cands
        if len(cands) == 1:
            return cands[0]["pid"]
        if strict:
            return None
        return max(cands, key=lambda c: c["last"] - c["rookie"])["pid"]


# ---------------------------------------------------------------------------
# Context handed to every family
# ---------------------------------------------------------------------------


@dataclass
class Ctx:
    con: duckdb.DuckDBPyConnection
    _resolver: Resolver | None = field(default=None, repr=False)
    _players: dict[str, dict[str, Any]] | None = field(default=None, repr=False)

    def q(self, sql: str, params: list[Any] | None = None) -> list[dict[str, Any]]:
        """Run SQL and return rows as dicts."""
        cur = self.con.execute(sql, params or [])
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]

    @property
    def resolver(self) -> Resolver:
        if self._resolver is None:
            self._resolver = Resolver(self.con)
        return self._resolver

    @property
    def players(self) -> dict[str, dict[str, Any]]:
        """pid -> player row (name, pos, pos_group, rookie, last, college, ...)."""
        if self._players is None:
            self._players = {r["pid"]: r for r in self.q("SELECT * FROM players")}
        return self._players

    def name(self, pid: str) -> str:
        return self.players[pid]["name"]

    @property
    def teams(self) -> dict[str, tuple[str, str, str, str, list[str]]]:
        return TEAMS


def make_ctx() -> Ctx:
    return Ctx(con=connect())


def run_families(ctx: Ctx, only: Iterable[str] | None = None) -> Iterator[QuestionDraft]:
    fams = load_families()
    keys = list(only) if only else sorted(fams)
    for key in keys:
        yield from fams[key](ctx)

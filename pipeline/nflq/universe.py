"""Entity universes: every player, team, coach and college an answer can name.

Rows follow src/lib/types.ts (PlayerUniverseFile / SimpleUniverseFile). Built in memory by
`build_universes`; nflq.build writes them and uses them for referential integrity.
"""
from __future__ import annotations

import csv
import json
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Any

from . import fame_table as fm
from . import superbowls as sbm
from .core import RAW, REPO, Ctx, display_names, norm_name
from .teams import TEAMS

LEGENDS_PATH = REPO / "pipeline" / "curated" / "legends.json"
LEGEND_COACHES_PATH = REPO / "pipeline" / "curated" / "legend_coaches.json"
PLAYER_COLS = ["id", "name", "pos", "from", "to", "fame", "alt"]
SIMPLE_COLS = ["id", "name", "sub", "fame", "alt"]

_SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "v"}
ALT_FAME_MARGIN = 0.5  # see draft_name_alts


def log(msg: str) -> None:
    print(msg, file=sys.stderr)


# ---------------------------------------------------------------------------
# Names
# ---------------------------------------------------------------------------


def clean_name(name: str) -> str:
    """'Kenneth Murray, Jr.' -> 'Kenneth Murray Jr.';  'Mahomes, Patrick' -> 'Patrick Mahomes'."""
    name = re.sub(r"\s+", " ", (name or "").strip())
    if "," in name:
        head, _, tail = name.partition(",")
        tail = tail.strip()
        if tail.lower().rstrip(".") in _SUFFIXES:
            name = f"{head.strip()} {tail}"
        elif tail:
            name = f"{tail} {head.strip()}"
        else:
            name = head.strip()
    return name


def _strip_suffix(text: str) -> str:
    toks = [t for t in text.split() if t.lower().rstrip(".") not in _SUFFIXES]
    return " ".join(toks)


def auto_alts(display: str, raw: dict[str, str] | None) -> list[str]:
    """Cheap alternate names from the nflverse name fields.

    * the name the player is usually called when nflverse displays another one
      ("Mike Vick" -> "Michael Vick" from football_name / common_first_name)
    * the generational suffix when the display name drops it ("Ted Ginn" -> "Ted Ginn Jr.")
    Legal first names ("Thomas Brady") are deliberately not added: they are noise in suggestions.
    """
    if not raw:
        return []
    last = (raw.get("last_name") or "").strip()
    if not last:
        return []
    shown = norm_name(display)
    out: list[str] = []
    for key in ("football_name", "common_first_name"):
        first = _strip_suffix(raw.get(key) or "").strip()
        if first:
            out.append(f"{first} {last}")
    suffix = (raw.get("suffix") or "").strip()
    if not suffix:  # "Ted Jr." in common_first_name
        tail = [t for t in (raw.get("common_first_name") or "").split() if t.lower().rstrip(".") in _SUFFIXES]
        suffix = tail[0] if tail else ""
    if suffix.lower().rstrip(".") in _SUFFIXES and suffix.lower() not in display.lower():
        out.append(f"{display} {suffix}")
    seen = {display.lower()}
    alts = []
    for a in out:
        a = re.sub(r"\s+", " ", a).strip()
        # a suffix variant is useful even though it normalises the same; others must differ
        if a.lower() in seen or (norm_name(a) == shown and not a.lower().startswith(display.lower() + " ")):
            continue
        seen.add(a.lower())
        alts.append(a)
    return alts


def raw_player_names() -> dict[str, dict[str, str]]:
    """pid -> nflverse name fields straight from players.csv (not all are in the players table)."""
    path = RAW / "players.csv"
    if not path.exists():
        return {}
    out: dict[str, dict[str, str]] = {}
    with path.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            g = row.get("gsis_id") or ""
            pid = g[5:].lstrip("0") if g.startswith("00-00") else g
            if pid:
                out[pid] = {k: row.get(k) or "" for k in
                            ("first_name", "last_name", "football_name", "common_first_name", "suffix")}
    return out


# ---------------------------------------------------------------------------
# Legends (pre-1974 players curated by hand)
# ---------------------------------------------------------------------------


def load_legends(path: Path | None = None) -> list[dict[str, Any]]:
    path = path or LEGENDS_PATH
    if not path.exists():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise SystemExit(f"{path}: invalid JSON: {e}")
    out, seen = [], set()
    for i, e in enumerate(raw if isinstance(raw, list) else []):
        ok = (isinstance(e, dict) and isinstance(e.get("id"), str) and re.fullmatch(r"x-[a-z0-9-]+", e["id"])
              and isinstance(e.get("name"), str) and e["name"].strip()
              and isinstance(e.get("from"), int) and isinstance(e.get("to"), int))
        if not ok:
            log(f"legends: skipping malformed entry #{i}: {e!r}"[:200])
            continue
        if e["id"] in seen:
            log(f"legends: duplicate id {e['id']} skipped")
            continue
        seen.add(e["id"])
        out.append(e)
    return out


# ---------------------------------------------------------------------------
# Optional modules from the families engineers
# ---------------------------------------------------------------------------


def optional_module(name: str):
    try:
        return __import__(f"nflq.{name}", fromlist=["_"])
    except ImportError:
        return None


@dataclass
class Universe:
    entity_type: str
    rows: list[list[Any]]
    fame: fm.FameTable
    names: dict[str, str] = field(default_factory=dict)

    @cached_property
    def ids(self) -> frozenset[str]:
        return frozenset(r[0] for r in self.rows)


def _sort_rows(rows: list[list[Any]], fame_col: int) -> list[list[Any]]:
    """Most famous first (search suggestions), ties by id: deterministic."""
    return sorted(rows, key=lambda r: (-r[fame_col], r[0]))


def build_players(ctx: Ctx, legends: list[dict[str, Any]]) -> Universe:
    table = fm.player_fame(ctx.con, legends)
    aliases = fm.read_aliases()
    raw_names = raw_player_names()
    rows: list[list[Any]] = []
    names: dict[str, str] = {}
    overrides = display_names()
    players = ctx.q("SELECT pid, name, pos, rookie, last FROM players ORDER BY pid")
    shown = {p["pid"]: overrides.get(p["pid"]) or clean_name(p["name"]) for p in players}
    extra = draft_name_alts(ctx, shown, table)
    for p in players:
        pid = p["pid"]
        name = shown[pid]
        alts = auto_alts(name, raw_names.get(pid))
        # the nflverse display name an override replaced, then aliases, then draft-table spellings
        for a in [clean_name(p["name"])] + aliases.get(pid, []) + extra.get(pid, []):
            a = clean_name(a)
            if a and a.lower() != name.lower() and a.lower() not in {x.lower() for x in alts}:
                alts.append(a)
        z = table.get(pid)
        rows.append([pid, name, p["pos"] or "", int(p["rookie"]), int(p["last"]), fm.fame_to_score(z), alts])
        names[pid] = name
    known = set(names)
    for leg in legends:
        if leg["id"] in known:
            log(f"legends: {leg['id']} collides with an existing player id; skipped")
            continue
        name = clean_name(leg["name"])
        alts = [clean_name(a) for a in aliases.get(leg["id"], []) + list(leg.get("alt") or []) if a]
        alts = sorted({a for a in alts if a.lower() != name.lower()}, key=str.lower)
        z = table.get(leg["id"])
        rows.append([leg["id"], name, str(leg.get("pos") or ""), int(leg["from"]), int(leg["to"]),
                     fm.fame_to_score(z), alts])
        names[leg["id"]] = name
    return Universe("player", _sort_rows(rows, 5), table, names)


def _key(name: str) -> str:
    """Search key: "D.J. Moore" == "DJ Moore" == "Dj Moore Jr."."""
    return norm_name(name).replace(" ", "")


def draft_name_alts(ctx: Ctx, shown: dict[str, str], fame: fm.FameTable) -> dict[str, list[str]]:
    """pid -> the name(s) the draft table (Pro Football Reference) uses, when they differ.

    Ravens WR "Pat Johnson" was drafted as "Patrick Johnson"; Jordan Morris as "Jordan Bernstine".
    A spelling is skipped when it is another player's display name and that player is clearly
    more famous (z at least ALT_FAME_MARGIN higher): "Chris Paul" stays the other Chris Paul's,
    not an alternate for Pooh Paul Jr. Near-equals keep it: both are found, most famous first
    ("Patrick Johnson": the Eagles DE, then the Ravens WR).
    """
    by_key: dict[str, list[str]] = {}
    for pid, name in shown.items():
        by_key.setdefault(_key(name), []).append(pid)
    out: dict[str, list[str]] = {}
    for r in ctx.q("SELECT DISTINCT pid, name FROM draft WHERE pid IS NOT NULL AND name IS NOT NULL ORDER BY pid, name"):
        pid, alt = r["pid"], clean_name(r["name"])
        if pid not in shown or not alt or _key(alt) == _key(shown[pid]):
            continue
        z = fame.get(pid)
        if any(o != pid and fame.get(o) >= z + ALT_FAME_MARGIN for o in by_key.get(_key(alt), [])):
            continue
        out.setdefault(pid, []).append(alt)
    return out


def build_teams() -> Universe:
    table = fm.team_fame()
    rows = []
    for abbr, (city, nick, conf, div, alts) in TEAMS.items():
        rows.append([abbr, f"{city} {nick}", f"{conf} {div}", fm.fame_to_score(table.get(abbr)), list(alts)])
    return Universe("team", _sort_rows(rows, 3), table, {r[0]: r[1] for r in rows})


def _simple(entity: str, entries: list[tuple], fallback: dict[str, float], csv_name: str | None) -> Universe:
    web = fm.read_z_csv(fm.FAME_DIR / csv_name, "id") if csv_name else {}
    table = fm.merge(web, fallback)
    rows, seen = [], set()
    for ident, name, sub, alts in entries:
        if ident in seen:
            log(f"{entity} universe: duplicate id {ident} skipped")
            continue
        seen.add(ident)
        z = table.z.setdefault(ident, fallback.get(ident, 4.0))
        rows.append([ident, clean_name(name), sub or "", fm.fame_to_score(z), [a for a in (alts or []) if a]])
    return Universe(entity, _sort_rows(rows, 3), table, {r[0]: r[1] for r in rows})


def build_coaches(ctx: Ctx) -> Universe | None:
    mod = optional_module("coaches")
    if mod is None:
        return None
    entries = list(mod.coach_universe(ctx))
    games: Counter[str] = Counter()
    wins: Counter[str] = Counter()
    for r in ctx.q("SELECT home_coach, away_coach, home_score, away_score FROM games"):
        for side, other, coach in (("home_score", "away_score", r["home_coach"]),
                                   ("away_score", "home_score", r["away_coach"])):
            if not coach:
                continue
            cid = mod.coach_id(coach)
            games[cid] += 1
            if (r[side] or 0) > (r[other] or 0):
                wins[cid] += 1
    fallback = {e[0]: fm.onfield_coach_z(games[e[0]], wins[e[0]]) for e in entries}
    # Super Bowl head coaches from before the games table (Lombardi, Noll, Walsh ...): ids follow
    # the same slug rule, so a coach in both sources (Vermeil, Parcells, Reeves) keeps his 1999+ row.
    known = {e[0] for e in entries}
    curated_z = json.loads(LEGEND_COACHES_PATH.read_text(encoding="utf-8"))["z"]
    sb_games: Counter[str] = Counter()
    sb_wins: Counter[str] = Counter()
    for g in sbm.super_bowls():
        sb_games[mod.coach_id(g.winner_coach)] += 1
        sb_games[mod.coach_id(g.loser_coach)] += 1
        sb_wins[mod.coach_id(g.winner_coach)] += 1
    for cid, name, sub, alts in sbm.sb_coach_entries():
        assert mod.coach_id(name) == cid, (cid, name)
        if cid not in known:
            entries.append((cid, name, sub, alts))
            fallback[cid] = float(curated_z.get(cid, fm.super_bowl_coach_z(sb_games[cid], sb_wins[cid])))
    # ... and a coach whose Super Bowls came before 1999 says so next to his 1999+ seasons
    # ("Head coach, 1999 (NO); Super Bowl XX (Bears)").
    early = sbm.sb_coach_entries(before=1999)
    entries = [(cid, name, f"{sub}; {early[cid]}" if cid in known and cid in early else sub, alts)
               for cid, name, sub, alts in entries]
    return _simple("coach", entries, fallback, "coaches.csv")


def build_colleges(ctx: Ctx) -> Universe | None:
    mod = optional_module("colleges")
    if mod is None:
        return None
    entries = list(mod.college_universe(ctx))
    picks: Counter[str] = Counter()
    for r in ctx.q("SELECT college, count(*) AS n FROM draft WHERE college IS NOT NULL GROUP BY 1"):
        cid = mod.college_id(r["college"])
        if cid:
            picks[cid] += r["n"]
    fallback = {e[0]: fm.onfield_college_z(picks[e[0]]) for e in entries}
    return _simple("college", entries, fallback, "colleges.csv")


def build_seasons() -> Universe:
    """Every NFL season as an answer ("2016"). Fame fades with age (fame_table.season_z)."""
    entries = sbm.season_entries()
    return _simple("season", entries, {e[0]: fm.season_z(int(e[0])) for e in entries}, None)


def build_superbowls() -> Universe:
    """Every Super Bowl as an answer ("Super Bowl LI"). Fame fades with age (fame_table.super_bowl_z)."""
    last = sbm.super_bowls()[-1].n
    return _simple("superbowl", sbm.superbowl_entries(),
                   {g.id: fm.super_bowl_z(last - g.n) for g in sbm.super_bowls()}, None)


def build_universes(ctx: Ctx) -> dict[str, Universe]:
    out = {"player": build_players(ctx, load_legends()), "team": build_teams(),
           "season": build_seasons(), "superbowl": build_superbowls()}
    for key, fn in (("coach", build_coaches), ("college", build_colleges)):
        u = fn(ctx)
        if u is None:
            log(f"nflq.{'coaches' if key == 'coach' else 'colleges'} not present: skipping {key} universe")
        else:
            out[key] = u
    return out


def universe_file(u: Universe, version: str) -> dict[str, Any]:
    cols = PLAYER_COLS if u.entity_type == "player" else SIMPLE_COLS
    return {"version": version, "cols": cols, "rows": u.rows}


FILE_NAMES = {"player": "players", "team": "teams", "coach": "coaches", "college": "colleges",
              "season": "seasons", "superbowl": "superbowls"}

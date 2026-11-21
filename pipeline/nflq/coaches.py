"""Head coaches: stable ids, the coach universe, and per-game coach attribution.

Source: games.home_coach / games.away_coach (nflverse games.csv), 1999-2026.

Data repairs applied here (the rest of the pipeline should go through these
functions rather than reading the raw columns):
  * Spelling: games.csv writes Jerry Rosburg (Broncos interim, 2022) as "Jay Rosburg".
  * Two people share the name "Jim Mora": Jim L. Mora (Colts 1998-2001, Saints
    1986-96) and his son Jim E. Mora (Falcons 2004-06, Seahawks 2009). The data
    only has the bare name; the franchise and season tell them apart.
  * Missing interim coaches: for some seasons games.csv lists the coach who
    started the season for every game. INTERIM_PATCHES reassigns those games
    (only while the source still shows the fired coach, so an upstream fix
    is not applied twice).
"""
from __future__ import annotations

from typing import Any

from .core import Ctx, slugify

# Spelling variants in the source -> canonical display name.
RENAMES: dict[str, str] = {
    "Jay Rosburg": "Jerry Rosburg",
}

# Canonical display names for people who need disambiguation, keyed by id.
DISPLAY: dict[str, str] = {
    "jim-mora-sr": "Jim Mora Sr.",
    "jim-mora-jr": "Jim Mora Jr.",
}

ALTS: dict[str, list[str]] = {
    "jim-mora-sr": ["Jim Mora", "Jim L. Mora"],
    "jim-mora-jr": ["Jim Mora", "Jim E. Mora"],
    "jerry-rosburg": ["Jay Rosburg"],
}

# (franchise, season, first week of the interim, coach shown by the source, interim coach)
INTERIM_PATCHES: list[tuple[str, int, int, str, str]] = [
    ("MIA", 2015, 6, "Joe Philbin", "Dan Campbell"),  # Philbin fired after Week 4 (bye in Week 5)
    ("TEN", 2015, 9, "Ken Whisenhunt", "Mike Mularkey"),  # Whisenhunt fired after Week 8 (1-6)
    ("NYJ", 2024, 6, "Robert Saleh", "Jeff Ulbrich"),  # Saleh fired after Week 5 (2-3)
    ("NO", 2024, 10, "Dennis Allen", "Darren Rizzi"),  # Allen fired after Week 9 (2-7)
    ("CHI", 2024, 14, "Matt Eberflus", "Thomas Brown"),  # Eberflus fired after Thanksgiving (Week 13)
    ("TEN", 2025, 7, "Brian Callahan", "Mike McCoy"),  # Callahan fired after Week 6 (1-5)
    ("NYG", 2025, 11, "Brian Daboll", "Mike Kafka"),  # Daboll fired after Week 10 (2-8)
]


def coach_id(name: str, fr: str | None = None, season: int | None = None) -> str:
    """Stable coach id (slug of the canonical full name).

    coach_id("Bill Belichick") -> "bill-belichick"
    coach_id("Jay Rosburg")    -> "jerry-rosburg"
    coach_id("Jim Mora", fr="IND") -> "jim-mora-sr"; any other Jim Mora -> "jim-mora-jr".
    The optional franchise / season only matter for the two Jim Moras; "Jim Mora Sr."
    and "Jim Mora Jr." resolve without them.
    """
    name = RENAMES.get(name.strip(), name.strip())
    s = slugify(name)
    if s in ("jim-mora-sr", "jim-l-mora"):
        return "jim-mora-sr"
    if s in ("jim-mora-jr", "jim-e-mora"):
        return "jim-mora-jr"
    if s == "jim-mora":
        if fr in ("IND", "NO") or (season is not None and season <= 2001):
            return "jim-mora-sr"
        return "jim-mora-jr"
    return s


def coach_game_rows(ctx: Ctx) -> list[tuple[str, str, str, str]]:
    """[(game_id, franchise, coach id, coach display name)] for both teams of every game."""
    rows = ctx.q("""
        SELECT game_id, season, week, home_fr AS fr, home_coach AS coach FROM games
        UNION ALL
        SELECT game_id, season, week, away_fr, away_coach FROM games
    """)
    patches = {(f, s): (w, old, new) for f, s, w, old, new in INTERIM_PATCHES}
    out = []
    for r in rows:
        name = r["coach"]
        if not name:
            continue
        p = patches.get((r["fr"], r["season"]))
        if p and r["week"] >= p[0] and name == p[1]:
            name = p[2]
        cid = coach_id(name, r["fr"], r["season"])
        out.append((r["game_id"], r["fr"], cid, DISPLAY.get(cid, RENAMES.get(name, name))))
    return out


def coach_names(ctx: Ctx) -> dict[str, str]:
    """coach id -> display name."""
    return {cid: nm for _, _, cid, nm in coach_game_rows(ctx)}


def coach_universe(ctx: Ctx) -> list[tuple[str, str, str, list[str]]]:
    """[(id, display name, subtitle, alternate names)] for every head coach of a 1999+ game.

    Subtitle: "Head coach, 2000-2023 (NE)"; franchises in the order the coach
    first led them. Seasons are those in the data (1999+).
    """
    rows = coach_game_rows(ctx)
    seasons = {r["game_id"]: r["season"] for r in ctx.q("SELECT game_id, season FROM games")}
    info: dict[str, dict[str, Any]] = {}
    for gid, fr, cid, nm in rows:
        s = seasons[gid]
        d = info.setdefault(cid, {"name": nm, "a": s, "b": s, "teams": {}})
        d["a"], d["b"] = min(d["a"], s), max(d["b"], s)
        d["teams"][fr] = min(d["teams"].get(fr, s), s)
    out = []
    for cid, d in sorted(info.items()):
        yrs = str(d["a"]) if d["a"] == d["b"] else f"{d['a']}-{d['b']}"
        teams = ", ".join(sorted(d["teams"], key=lambda t: (d["teams"][t], t)))
        out.append((cid, d["name"], f"Head coach, {yrs} ({teams})", list(ALTS.get(cid, []))))
    return out

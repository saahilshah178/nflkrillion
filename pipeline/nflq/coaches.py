"""Head coaches: stable ids, the coach universe, and per-game coach attribution.

Source: games.home_coach / games.away_coach (nflverse games.csv), 1999-2026.

Data repairs applied here (the rest of the pipeline should go through these
functions rather than reading the raw columns):
  * Spelling: games.csv writes Jerry Rosburg (Broncos interim, 2022) as "Jay Rosburg".
  * Two people share the name "Jim Mora": Jim L. Mora (Colts 1998-2001, Saints
    1986-96) and his son Jim E. Mora (Falcons 2004-06, Seahawks 2009). The data
    only has the bare name; the franchise and season tell them apart.
  * Missing interim and acting coaches: for some seasons games.csv lists the
    coach who started the season for every game, including games another coach
    ran (a firing, a leave of absence, an illness, a COVID-19 absence).
    INTERIM_PATCHES (firings) and ACTING_PATCHES (absences) reassign those games,
    by franchise, season and a first and last week (only while the source still
    shows the coach it replaces, so an upstream fix is not applied twice). It also corrects four firings the source
    dates wrongly (2000 Redskins, Cardinals and Lions; 2007 Falcons).

"Head coach" here means the coach who ran the team on game day: interim and
acting head coaches count for the games they coached. For an absence the league
still credits the result to the absent head coach (credited_coach_rows), so the
coach questions accept him for those games too. Audit of every in-season change
since 1999: see the comments on INTERIM_PATCHES and ACTING_PATCHES.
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

# (franchise, season, first week, last week (None = rest of the season, playoffs included),
#  coach shown by the source, coach who actually ran the team). Weeks are games.week (playoff
#  games continue the numbering: the 2020 Wild Card round is week 18).
#
# Audited against the source, game by game, for every in-season change since 1999. The source is
# right (no patch) for: CIN 2000 Coslet -> LeBeau; MIN 2001 Green -> Tice;
# ATL 2003 Reeves -> Phillips; CLE 2004 Davis -> Robiskie; MIA 2004 Wannstedt -> Bates; DET 2005
# Mariucci -> Jauron; STL 2005 Martz (illness) -> Vitt; STL 2008
# Linehan -> Haslett; OAK 2008 Kiffin -> Cable; SF 2008 Nolan -> Singletary; BUF 2009 Jauron ->
# Fewell; DAL 2010 W. Phillips -> Garrett; DEN 2010 McDaniels -> Studesville; MIN 2010 Childress
# -> Frazier; SF 2010 Singletary -> Tomsula; JAX 2011 Del Rio -> Tucker; KC 2011 Haley -> Crennel;
# MIA 2011 Sparano -> Bowles; NO 2012 Kromer (Payton suspended for the season) then Vitt (back
# from his own six-game suspension); HOU 2013 Kubiak -> W. Phillips (fired, Weeks 15-17); OAK 2014
# Allen -> Sparano; PHI 2015 Kelly -> Shurmur; BUF 2016 Ryan -> Lynn; JAX 2016 Bradley ->
# Marrone; NYG 2017 McAdoo -> Spagnuolo; CLE 2018 Jackson -> G. Williams (Kitchens was never
# head coach that season); GB 2018 McCarthy -> Philbin; WAS 2019 J. Gruden -> Callahan; ATL 2020
# Quinn -> Morris; DET 2020 Patricia -> Bevell; HOU 2020 O'Brien -> Crennel; JAX 2021 Meyer ->
# Bevell; LV 2021 J. Gruden -> Bisaccia; CAR 2022 Rhule -> Wilks; DEN 2022 Hackett -> Rosburg;
# IND 2022 Reich -> Saturday; CAR 2023 Reich -> Tabor; LAC 2023 Staley -> G. Smith; LV 2023
# McDaniels -> Pierce. No change in 2026 through the data's last week (checked November 2026).
# Not patched: Jim Harbaugh (LAC 2024 Week 6) left for part of the first quarter and came back.
INTERIM_PATCHES: list[tuple[str, int, int, int | None, str, str]] = [
    # The source dates four changes wrongly (records checked: Turner 7-6 / Robiskie 1-2,
    # Tobin 2-5 / McGinnis 1-8, Ross 5-4 / Moeller 4-3, Petrino 3-10 / Emmitt Thomas 1-2).
    ("WAS", 2000, 4, 14, "Terry Robiskie", "Norv Turner"),  # Turner fired Dec 4 after Week 14
    ("ARI", 2000, 9, 10, "Vince Tobin", "Dave McGinnis"),  # Tobin fired Oct 23 after Week 8 (2-5)
    ("DET", 2000, 9, 10, "Gary Moeller", "Bobby Ross"),  # Ross resigned Nov 13 after Week 10 (5-4)
    ("ATL", 2007, 14, 14, "Emmitt Thomas", "Bobby Petrino"),  # Petrino quit Dec 11, after the Week 14 MNF game
    # Firings the source does not show
    ("MIA", 2015, 6, None, "Joe Philbin", "Dan Campbell"),  # Philbin fired after Week 4 (bye in Week 5)
    ("TEN", 2015, 9, None, "Ken Whisenhunt", "Mike Mularkey"),  # Whisenhunt fired after Week 8 (1-6)
    ("CAR", 2019, 14, None, "Ron Rivera", "Perry Fewell"),  # Rivera fired Dec 3 after Week 13 (5-7)
    ("NYJ", 2024, 6, None, "Robert Saleh", "Jeff Ulbrich"),  # Saleh fired after Week 5 (2-3)
    ("NO", 2024, 10, None, "Dennis Allen", "Darren Rizzi"),  # Allen fired after Week 9 (2-7)
    ("CHI", 2024, 14, None, "Matt Eberflus", "Thomas Brown"),  # Eberflus fired after Thanksgiving (Week 13)
    ("TEN", 2025, 7, None, "Brian Callahan", "Mike McCoy"),  # Callahan fired after Week 6 (1-5)
    ("NYG", 2025, 11, None, "Brian Daboll", "Mike Kafka"),  # Daboll fired after Week 10 (2-8)
]

# Games an acting head coach ran while the head coach was absent (leave, illness, COVID-19), same
# shape as INTERIM_PATCHES. The league still credits these games to the absent head coach, so the
# coach questions accept both: the acting coach ran the team, the head coach owns the record.
ACTING_PATCHES: list[tuple[str, int, int, int | None, str, str]] = [
    # Leaves of absence and illness
    ("IND", 2005, 16, 16, "Tony Dungy", "Jim Caldwell"),  # Dungy away after his son's death (at SEA)
    ("IND", 2012, 5, 16, "Chuck Pagano", "Bruce Arians"),  # Pagano's leukemia treatment; back for Week 17
    ("HOU", 2013, 10, 10, "Gary Kubiak", "Wade Phillips"),  # Kubiak's mini-stroke (at ARI)
    ("DEN", 2013, 10, 13, "John Fox", "Jack Del Rio"),  # Fox's heart surgery; back for Week 14
    ("DEN", 2016, 6, 6, "Gary Kubiak", "Joe DeCamillis"),  # Kubiak's migraine (at SD)
    ("MIN", 2016, 13, 13, "Mike Zimmer", "Mike Priefer"),  # Zimmer's eye surgery (vs DAL)
    # COVID-19 absences
    ("DET", 2020, 16, 16, "Darrell Bevell", "Robert Prince"),  # Bevell (interim) close contact (vs TB)
    ("CLE", 2020, 18, 18, "Kevin Stefanski", "Mike Priefer"),  # Wild Card round at PIT
    ("ARI", 2021, 6, 6, "Kliff Kingsbury", "Vance Joseph"),  # at CLE; Joseph acting, with Jeff Rodgers
    ("CHI", 2021, 8, 8, "Matt Nagy", "Chris Tabor"),  # vs SF
    ("DAL", 2021, 13, 13, "Mike McCarthy", "Dan Quinn"),  # at NO
    ("CLE", 2021, 15, 15, "Kevin Stefanski", "Mike Priefer"),  # vs LV
    ("NO", 2021, 15, 15, "Sean Payton", "Dennis Allen"),  # at TB
    ("NYJ", 2021, 16, 16, "Robert Saleh", "Ron Middleton"),  # vs JAX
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


def _patched(ctx: Ctx) -> list[tuple[dict[str, Any], str, str | None]]:
    """[(game row, coach who ran the team, absent head coach still credited or None)]."""
    rows = ctx.q("""
        SELECT game_id, season, week, home_fr AS fr, home_coach AS coach FROM games
        UNION ALL
        SELECT game_id, season, week, away_fr, away_coach FROM games
    """)
    patches: dict[tuple[str, int], list[tuple[int, int | None, str, str, bool]]] = {}
    for plist, acting in ((INTERIM_PATCHES, False), (ACTING_PATCHES, True)):
        for f, s, w1, w2, old, new in plist:
            patches.setdefault((f, s), []).append((w1, w2, old, new, acting))
    out = []
    for r in rows:
        name, credited = r["coach"], None
        if not name:
            continue
        for w1, w2, old, new, acting in patches.get((r["fr"], r["season"]), []):
            if w1 <= r["week"] and (w2 is None or r["week"] <= w2) and name == old:
                name, credited = new, (old if acting else None)
                break
        out.append((r, name, credited))
    return out


def _ident(name: str, fr: str, season: int) -> tuple[str, str]:
    cid = coach_id(name, fr, season)
    return cid, DISPLAY.get(cid, RENAMES.get(name, name))


def coach_game_rows(ctx: Ctx) -> list[tuple[str, str, str, str]]:
    """[(game_id, franchise, coach id, coach display name)] for both teams of every game:
    the coach who ran the team that day (interim and acting coaches included)."""
    return [(r["game_id"], r["fr"], *_ident(name, r["fr"], r["season"])) for r, name, _ in _patched(ctx)]


def credited_coach_rows(ctx: Ctx) -> list[tuple[str, str, str, str]]:
    """[(game_id, franchise, coach id, display name)] for the games of ACTING_PATCHES: the absent
    head coach the league credits with the result."""
    return [(r["game_id"], r["fr"], *_ident(cred, r["fr"], r["season"]))
            for r, _, cred in _patched(ctx) if cred]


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

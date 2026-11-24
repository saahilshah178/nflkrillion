"""Every Super Bowl (curated table) and the two answer universes built around it.

The games table starts in 1999, so Super Bowl history comes from
pipeline/curated/super_bowls.json (60 games, I-LX; see its `source` and `verification`).

    from nflq.superbowls import super_bowls
    for g in super_bowls(): g.n, g.title, g.season, g.winner, g.loser, g.winner_pts ...

Entity ids:
    superbowl  "sb-51"  (name "Super Bowl LI")
    season     "2016"   (the NFL season; its Super Bowl is played early the next year)
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from functools import lru_cache

from .core import CURRENT_SEASON, REPO, slugify

PATH = REPO / "pipeline" / "curated" / "super_bowls.json"
FIRST_SB_SEASON = 1966
FIRST_SEASON = 1920  # the season universe starts with the league's first season


@dataclass(frozen=True)
class SuperBowl:
    n: int
    numeral: str  # "LI"; Super Bowl 50 is "50"
    date: date
    season: int
    winner: str  # current-franchise code
    loser: str
    winner_name: str  # team name at the time: "St. Louis Rams"
    loser_name: str
    winner_pts: int
    loser_pts: int
    overtime: bool
    venue: str  # stadium name at the time
    stadium: str  # the stadium under its current / last name
    city: str  # "Pasadena, California"
    metro: str  # "Los Angeles"
    state: str
    mvps: tuple[tuple[str, str, bool], ...]  # (name, position, on the losing team); two for Super Bowl XII
    winner_coach: str
    loser_coach: str

    @property
    def id(self) -> str:
        return sb_id(self.n)

    @property
    def title(self) -> str:
        return f"Super Bowl {self.numeral}"

    @property
    def short(self) -> str:
        return f"SB {self.numeral}"

    @property
    def margin(self) -> int:
        return self.winner_pts - self.loser_pts

    @property
    def teams(self) -> tuple[str, str]:
        return (self.winner, self.loser)

    def nick(self, fr: str) -> str:
        """Nickname at the time of the franchise `fr` in this game: "Redskins", "Colts"."""
        name = self.winner_name if fr == self.winner else self.loser_name
        return name.rsplit(" ", 1)[1]

    @property
    def score_line(self) -> str:
        """"Patriots 34, Falcons 28 (OT)"."""
        return (f"{self.nick(self.winner)} {self.winner_pts}, {self.nick(self.loser)} {self.loser_pts}"
                + (" (OT)" if self.overtime else ""))

    @property
    def date_text(self) -> str:
        """"Feb 5, 2017"."""
        return f"{self.date.strftime('%b')} {self.date.day}, {self.date.year}"


def sb_id(n: int) -> str:
    return f"sb-{n}"


@lru_cache(maxsize=1)
def super_bowls() -> tuple[SuperBowl, ...]:
    raw = json.loads(PATH.read_text(encoding="utf-8"))["games"]
    out = []
    for g in raw:
        out.append(SuperBowl(
            n=g["n"], numeral=g["numeral"], date=date.fromisoformat(g["date"]), season=g["season"],
            winner=g["winner"], loser=g["loser"], winner_name=g["winner_name"], loser_name=g["loser_name"],
            winner_pts=g["winner_pts"], loser_pts=g["loser_pts"], overtime=bool(g["overtime"]),
            venue=g["venue"], stadium=g["stadium"], city=g["city"], metro=g["metro"], state=g["state"],
            mvps=tuple((m["name"], m["pos"], bool(m.get("losing_team"))) for m in g["mvp"]),
            winner_coach=g["winner_coach"], loser_coach=g["loser_coach"],
        ))
    assert [g.n for g in out] == list(range(1, len(out) + 1)), "super_bowls.json: games must be I..N in order"
    assert all(g.season == FIRST_SB_SEASON + g.n - 1 for g in out), "one Super Bowl per season from 1966"
    assert all(g.winner_pts > g.loser_pts and g.winner != g.loser for g in out)
    return tuple(out)


def by_season() -> dict[int, SuperBowl]:
    return {g.season: g for g in super_bowls()}


def last_sb_season() -> int:
    return super_bowls()[-1].season


def numerals(ns: list[int] | tuple[int, ...]) -> str:
    """[36, 38, 39] -> "XXXVI, XXXVIII, XXXIX"."""
    games = super_bowls()
    return ", ".join(games[n - 1].numeral for n in sorted(ns))


# ---------------------------------------------------------------------------
# Universes
# ---------------------------------------------------------------------------


def superbowl_entries() -> list[tuple[str, str, str, list[str]]]:
    """[(id, name, subtitle, alternate names)]: "Super Bowl LI" / "Feb 5, 2017 · Patriots 34, Falcons 28 (OT)".

    Alternates carry the other ways to type the game: its number in digits and the calendar
    year it was played in ("Super Bowl 51", "2017 Super Bowl"). Answer search matches these
    universes on the number alone (src/lib/client/search-core.ts, exact mode).
    """
    out = []
    for g in super_bowls():
        alts = [f"{g.date.year} Super Bowl"]
        alts.insert(0, f"Super Bowl {g.n}" if g.numeral != str(g.n) else "Super Bowl L")
        out.append((g.id, g.title, f"{g.date_text} · {g.score_line}", alts))
    return out


def season_entries() -> list[tuple[str, str, str, list[str]]]:
    """[(id, name, subtitle, alternate names)] for every season FIRST_SEASON..CURRENT_SEASON."""
    sb = by_season()
    out = []
    for y in range(FIRST_SEASON, CURRENT_SEASON + 1):
        sub = f"{y} season"
        if y in sb:
            sub += f" · {sb[y].title}"
        out.append((str(y), str(y), sub, []))
    return out


def sb_coach_entries(before: int | None = None):
    """[(id, name, subtitle, alternates)] for every Super Bowl head coach, for the coach universe.

    nflq.coaches only knows the head coaches of 1999+ games; the build adds the ones missing
    there (Lombardi, Noll, Walsh ...) from this list. Ids are slugs of the name, the same rule
    nflq.coaches.coach_id applies to every coach in this table.

    With `before`, only Super Bowls of seasons before that year count and the result is
    {id: "Super Bowl XX (Bears)"}: what the games table cannot say about a coach it knows.
    """
    info: dict[str, dict] = {}
    for g in super_bowls():
        if before is not None and g.season >= before:
            continue
        for name, fr in ((g.winner_coach, g.winner), (g.loser_coach, g.loser)):
            d = info.setdefault(slugify(name), {"name": name, "games": [], "teams": []})
            d["games"].append(g.n)
            if g.nick(fr) not in d["teams"]:
                d["teams"].append(g.nick(fr))
    out = []
    short: dict[str, str] = {}
    for cid, d in sorted(info.items()):
        word = "Super Bowl" if len(d["games"]) == 1 else "Super Bowls"
        short[cid] = f"{word} {numerals(d['games'])} ({', '.join(d['teams'])})"
        out.append((cid, d["name"], f"Head coach, {short[cid]}", []))
    return short if before is not None else out

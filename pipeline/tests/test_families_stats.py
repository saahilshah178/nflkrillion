"""Fact checks for the statistics, play-by-play, games and coach families.

Run from pipeline/:
    NFL_CACHE_DIR=/path/to/nfl-cache python -m pytest tests/test_families_stats.py -q

Needs the nflverse cache (DuckDB file + play-by-play parquet); skipped without it.
"""
from __future__ import annotations

import os
import re
from functools import lru_cache

import pytest

from nflq import core

pytestmark = pytest.mark.skipif(not core.DB_PATH.exists(), reason="nflverse cache not available (set NFL_CACHE_DIR)")

MY_FAMILIES = [
    "td-from-qb", "td-to-receiver", "td-from-both-qbs", "intercepted-qb", "sacked-qb", "pick-six-of-qb",
    "threw-int-to", "sacked-by", "td-feats", "non-qb-td-pass", "long-field-goals", "big-game-tds",
    "season-feat", "career-since-1999", "league-leader", "team-season-feat", "team-leader", "team-td-pass",
    "game-feat", "rookie-season", "age-feat", "qb-started-for", "qb-playoff-start-for", "qb-franchises",
    "qb-playoffs", "qb-beat-qb-playoffs", "qb-thanksgiving", "team-results", "coach-of", "coach-playoffs",
    "coach-career", "coach-beat-coach-playoffs",
]


@pytest.fixture(scope="module")
def ctx():
    return core.make_ctx()


@lru_cache(maxsize=None)
def _drafts(key: str):
    c = _CTX[0]
    return {d.id: d for d in core.load_families()[key](c)}


_CTX: list = []


@pytest.fixture(scope="module", autouse=True)
def _bind(ctx):
    _CTX[:] = [ctx]
    yield
    _drafts.cache_clear()


def q(qid: str):
    fam = qid.split(":")[0]
    return _drafts(fam)[qid]


def pid(ctx, name: str, pos: str | None = None) -> str:
    p = ctx.resolver.find(name, pos=pos, strict=False)
    assert p, name
    return p


def names(ctx, draft) -> set[str]:
    return {ctx.players[a.id]["name"] for a in draft.answers}


def detail(draft, answer_id: str) -> str:
    return next(a.detail for a in draft.answers if a.id == answer_id)


# ---------------------------------------------------------------------------
# Structure
# ---------------------------------------------------------------------------


def test_every_family_is_well_formed(ctx):
    fams = core.load_families()
    seen: set[str] = set()
    teams = set(ctx.teams)
    from nflq.coaches import coach_universe

    coaches = {c[0] for c in coach_universe(ctx)}
    for key in MY_FAMILIES:
        assert key in fams, key
        drafts = list(fams[key](ctx))
        assert drafts, key
        for d in drafts:
            assert d.id not in seen, d.id
            seen.add(d.id)
            assert d.family == key and (d.id == key or d.id.startswith(key + ":")), d.id
            assert d.prompt.endswith(".") and d.prompt.startswith("Name "), d.prompt
            assert d.note, d.id
            assert 0 <= d.base_quality <= 100
            ids = [a.id for a in d.answers]
            assert len(ids) == len(set(ids)), d.id
            for a in d.answers:
                assert 0.25 <= a.salience <= 6.0, (d.id, a)
                if d.entity_type == "player":
                    assert a.id in ctx.players, (d.id, a.id)
                elif d.entity_type == "team":
                    assert a.id in teams, (d.id, a.id)
                elif d.entity_type == "coach":
                    assert a.id in coaches, (d.id, a.id)
    assert len(seen) > 1000


# ---------------------------------------------------------------------------
# Play-by-play aggregates agree with the official season totals
# ---------------------------------------------------------------------------


def test_pbp_aggregates_match_season_stats(ctx):
    from nflq.families._common import ensure

    ensure(ctx, "x_tdp", "x_int", "x_sack")
    checks = [
        ("SELECT passer AS pid, season, count(*) AS n FROM x_tdp WHERE season_type = 'REG' GROUP BY ALL", "passing_tds"),
        ("SELECT scorer AS pid, season, count(*) AS n FROM x_tdp WHERE season_type = 'REG' GROUP BY ALL", "receiving_tds"),
        ("SELECT picker AS pid, season, count(*) AS n FROM x_int WHERE season_type = 'REG' GROUP BY ALL", "def_interceptions"),
        ("SELECT passer AS pid, season, count(*) AS n FROM x_int WHERE season_type = 'REG' GROUP BY ALL", "passing_interceptions"),
        ("SELECT who AS pid, season, sum(w) AS n FROM x_sack WHERE season_type = 'REG' GROUP BY ALL", "def_sacks"),
    ]
    for sql, col in checks:
        bad = ctx.q(f"""
            WITH a AS ({sql}),
                 b AS (SELECT pid, season, sum({col}) AS n FROM stats_season
                       WHERE pid IS NOT NULL GROUP BY ALL HAVING sum({col}) > 0)
            SELECT count(*) AS bad FROM a FULL JOIN b USING (pid, season) WHERE a.n IS DISTINCT FROM b.n
        """)[0]["bad"]
        assert bad == 0, col


# ---------------------------------------------------------------------------
# Connections
# ---------------------------------------------------------------------------


def test_brady_td_targets(ctx):
    brady = pid(ctx, "Tom Brady", "QB")
    d = q(f"td-from-qb:{brady}")
    # career fully covered: rookie 2000 with the Patriots, never on a team of a missing game
    assert d.prompt == "Name a player who caught a touchdown pass from Tom Brady."
    assert len(d.answers) == 98  # same set as before the 2001 rescope
    top = sorted(d.answers, key=lambda a: -a.salience)[:5]
    assert {ctx.players[a.id]["name"] for a in top} == {
        "Rob Gronkowski", "Julian Edelman", "Randy Moss", "Wes Welker", "Mike Evans"}
    gronk = pid(ctx, "Rob Gronkowski")
    assert detail(d, gronk) == "105 TD catches from Brady"  # 90 regular season + 15 playoffs
    assert len(d.answers) > 80


def test_peyton_manning_scoped_since_2001(ctx):
    pm = pid(ctx, "Peyton Manning", "QB")
    d = q(f"td-from-qb:{pm}")
    assert d.prompt.endswith("since 2001.")
    assert d.note.startswith("Regular season and playoffs, 2001-")
    assert {"Marvin Harrison", "Reggie Wayne", "Demaryius Thomas", "Wes Welker"} <= names(ctx, d)


def test_defense_vs_brady(ctx):
    brady = pid(ctx, "Tom Brady", "QB")
    assert pid(ctx, "Darrelle Revis") in {a.id for a in q(f"intercepted-qb:{brady}").answers}
    sk = q(f"sacked-qb:{brady}")
    assert "half sacks count" in sk.note
    assert pid(ctx, "Von Miller") in {a.id for a in sk.answers}


def test_trick_plays(ctx):
    d = q("non-qb-td-pass")
    n = names(ctx, d)
    assert {"Trey Burton", "LaDainian Tomlinson", "Antwaan Randle El"} <= n
    assert "Tom Brady" not in n and "Peyton Manning" not in n


def test_philly_special(ctx):
    scored = names(ctx, q("big-game-tds:sb:scored"))
    passed = names(ctx, q("big-game-tds:sb:passed"))
    assert "Nick Foles" in scored and "Trey Burton" in passed
    assert {"Tom Brady", "Patrick Mahomes", "Kurt Warner"} <= passed


def test_long_field_goals(ctx):
    d = q("long-field-goals:62")
    assert {"Matt Prater", "Brett Maher", "Sebastian Janikowski", "David Akers"} <= names(ctx, d)


# ---------------------------------------------------------------------------
# Season and game stats
# ---------------------------------------------------------------------------


def test_known_seasons(ctx):
    cj = pid(ctx, "Calvin Johnson", "WR")
    assert detail(q("season-feat:rec-yds:1600"), cj).startswith("1,964 yds in 2012")
    pm = pid(ctx, "Peyton Manning", "QB")
    assert detail(q("season-feat:pass-td:40"), pm).startswith("55 TD passes in 2013")
    strahan = pid(ctx, "Michael Strahan")
    assert detail(q("season-feat:sacks:17"), strahan).startswith("22.5 sacks in 2001")


def test_2000_yard_rushers(ctx):
    d = q("season-feat:rush-yds:2000")
    assert names(ctx, d) == {"Jamal Lewis", "Chris Johnson", "Adrian Peterson", "Derrick Henry", "Saquon Barkley"}


def test_league_leaders(ctx):
    d = q("league-leader:rush-yds")
    ap = pid(ctx, "Adrian Peterson", "RB")
    assert detail(d, ap) == "3x: 2008, 2012, 2015"
    assert "2026" not in d.note


def test_team_specific(ctx):
    d = q("team-season-feat:rush-yds:1000:pit")
    assert {"Jerome Bettis", "Willie Parker", "Le'Veon Bell", "Rashard Mendenhall", "Najee Harris"} <= names(ctx, d)
    d = q("team-leader:rec-yds:det")
    assert "Calvin Johnson" in names(ctx, d)
    assert "Browns" in q("team-td-pass:cle").prompt


def test_single_games(ctx):
    d = q("game-feat:rec-yds:200")
    cj = pid(ctx, "Calvin Johnson", "WR")
    assert detail(d, cj).startswith("329 rec yds vs Cowboys, 2013")
    assert "Nick Foles" in names(ctx, q("game-feat:pass-td:6"))


def test_rookies(ctx):
    rush = names(ctx, q("rookie-season:rush-yds:1000"))
    assert {"Clinton Portis", "Ezekiel Elliott", "Saquon Barkley"} <= rush
    assert "Edgerrin James" not in rush  # 1999 rookie season is before complete data
    assert {"Justin Herbert", "Andrew Luck"} <= names(ctx, q("rookie-season:pass-yds:3500"))


# ---------------------------------------------------------------------------
# Games
# ---------------------------------------------------------------------------


def test_browns_starting_quarterbacks(ctx):
    d = q("qb-started-for:cle")
    n = names(ctx, d)
    assert len(d.answers) >= 40
    assert {"Tim Couch", "Ty Detmer", "Spergon Wynn", "Brady Quinn", "Johnny Manziel", "Connor Shaw",
            "Baker Mayfield", "Deshaun Watson", "Joe Flacco", "Jeff Driskel", "Dorian Thompson-Robinson"} <= n
    assert "Tom Brady" not in n


def test_super_bowl_winners(ctx):
    d = q("team-results:won-sb")
    assert {a.id for a in d.answers} == {"LA", "BAL", "NE", "TB", "PIT", "IND", "NYG", "NO", "GB", "SEA", "DEN", "PHI", "KC"}
    assert detail(d, "NE").count("SB") == 6
    qbs = names(ctx, q("qb-playoffs:won-sb"))
    assert {"Kurt Warner", "Trent Dilfer", "Tom Brady", "Brad Johnson", "Ben Roethlisberger", "Peyton Manning",
            "Eli Manning", "Drew Brees", "Aaron Rodgers", "Joe Flacco", "Russell Wilson", "Nick Foles",
            "Patrick Mahomes", "Matthew Stafford", "Jalen Hurts"} <= qbs
    assert "Dan Marino" not in qbs


def test_playoff_matchups(ctx):
    brady = pid(ctx, "Tom Brady", "QB")
    d = q(f"qb-beat-qb-playoffs:beat:{brady}")
    n = names(ctx, d)
    assert {"Peyton Manning", "Eli Manning", "Joe Flacco", "Jake Plummer", "Mark Sanchez", "Nick Foles"} <= n
    assert "Patrick Mahomes" not in n  # Brady won both of their playoff meetings


def test_thanksgiving(ctx):
    assert {"Matthew Stafford", "Joey Harrington", "Jared Goff"} <= names(ctx, q("qb-thanksgiving:started:det"))
    assert {"Tony Romo", "Dak Prescott", "Troy Aikman"} <= names(ctx, q("qb-thanksgiving:started:dal"))


# ---------------------------------------------------------------------------
# Coaches
# ---------------------------------------------------------------------------


def test_coach_ids():
    from nflq.coaches import coach_id

    assert coach_id("Bill Belichick") == "bill-belichick"
    assert coach_id("Jay Rosburg") == "jerry-rosburg"
    assert coach_id("Jim Mora", "IND", 2000) == "jim-mora-sr"
    assert coach_id("Jim Mora", "ATL", 2005) == "jim-mora-jr"
    assert coach_id("Jim Mora Sr.") == "jim-mora-sr"
    assert re.fullmatch(r"[a-z0-9-]+", coach_id("Kevin O'Connell"))


def test_coach_universe(ctx):
    from nflq.coaches import coach_universe

    uni = {c[0]: c for c in coach_universe(ctx)}
    assert uni["bill-belichick"][1:3] == ("Bill Belichick", "Head coach, 2000-2023 (NE)")
    assert {"jim-mora-sr", "jim-mora-jr", "jerry-rosburg", "dan-campbell"} <= set(uni)
    assert "jay-rosburg" not in uni and "jim-mora" not in uni
    for cid, name, sub, alts in uni.values():
        assert isinstance(alts, list) and sub.startswith("Head coach, ")


def test_coaches_by_franchise(ctx):
    assert {a.id for a in q("coach-of:ne").answers} == {"pete-carroll", "bill-belichick", "jerod-mayo", "mike-vrabel"}
    mia = {a.id for a in q("coach-of:mia").answers}
    assert {"dan-campbell", "jimmy-johnson", "nick-saban", "todd-bowles", "jim-bates"} <= mia  # interims count
    assert "jim-mora-sr" in {a.id for a in q("coach-of:ind").answers}
    assert "jim-mora-jr" in {a.id for a in q("coach-of:atl").answers}
    won = {a.id for a in q("coach-playoffs:won-sb").answers}
    assert {"dick-vermeil", "brian-billick", "bill-belichick", "jon-gruden", "bill-cowher", "tony-dungy",
            "tom-coughlin", "mike-tomlin", "sean-payton", "mike-mccarthy", "john-harbaugh", "pete-carroll",
            "gary-kubiak", "doug-pederson", "andy-reid", "bruce-arians", "sean-mcvay", "nick-sirianni"} <= won


def test_starters_come_from_play_by_play(ctx):
    """games.csv credits some starts to the wrong quarterback; x_qb_start repairs them."""
    d = q("qb-started-for:ne")
    brady, jimmy = pid(ctx, "Tom Brady", "QB"), pid(ctx, "Jimmy Garoppolo", "QB")
    assert detail(d, brady) == "324 starts, 2001-19"  # 283 regular season + 41 playoff
    assert detail(d, jimmy).startswith("2 starts")  # 2016 Weeks 1-2; Brady started 2014 Week 17
    from nflq.families._common import ensure

    ensure(ctx, "x_qb_start")
    got = {r["game_id"]: r["qb"] for r in ctx.q("SELECT game_id, qb FROM x_qb_start WHERE fr IN ('CAR', 'PHI', 'NO')")}
    assert ctx.name(got["2024_10_NYG_CAR"]) == "Bryce Young"  # source says Andy Dalton
    assert ctx.name(got["2024_17_DAL_PHI"]) == "Kenny Pickett"  # Hurts was out with a concussion
    assert ctx.name(got["2020_08_NO_CHI"]) == "Drew Brees"  # Taysom Hill's first-drive gadget snap


# ---------------------------------------------------------------------------
# Coverage: pbp / stats_* miss three regular-season games of 1999-2000
# ---------------------------------------------------------------------------

# Families built on pbp / stats_* (every prompt scoped from FIRST_COMPLETE_STATS_SEASON), except
# big-game-tds (playoff games only, all present from 1999) and the games-only age-feat question.
STATS_FAMILIES = [
    "td-feats", "non-qb-td-pass", "long-field-goals", "season-feat", "career-since-1999", "league-leader",
    "team-season-feat", "team-leader", "team-td-pass", "game-feat", "rookie-season", "age-feat",
]
CONNECTION_FAMILIES = [
    "td-from-qb", "td-to-receiver", "td-from-both-qbs", "intercepted-qb", "sacked-qb", "pick-six-of-qb",
    "threw-int-to", "sacked-by",
]
GAMES_ONLY = {"age-feat:qb-start-under-22"}
EARLY = re.compile(r"\b(1999|2000)\b")


def test_missing_games_are_the_documented_ones(ctx):
    from nflq.families._common import ensure

    ensure(ctx, "x_gap_players")  # asserts every game missing from pbp / stats_week is documented
    missing = {r["game_id"] for r in ctx.q(
        "SELECT game_id FROM games WHERE game_id NOT IN (SELECT DISTINCT game_id FROM pbp)")}
    assert missing <= set(core.MISSING_STATS_GAMES)
    assert core.FIRST_COMPLETE_STATS_SEASON == 2001
    rows = ctx.q("SELECT season, fr FROM x_gap_team_seasons ORDER BY season, fr")
    assert [(r["season"], r["fr"]) for r in rows] == [
        (1999, "BAL"), (1999, "LA"), (2000, "BUF"), (2000, "KC"), (2000, "LAC"), (2000, "MIA")]
    # big-game-tds keeps 1999 because no playoff game is missing
    assert not ctx.q(f"SELECT 1 FROM games WHERE game_type <> 'REG' AND game_id IN {tuple(core.MISSING_STATS_GAMES)}")


def test_no_stats_question_claims_1999_or_2000(ctx):
    from nflq.families._common import stats_complete

    fams = core.load_families()
    for key in STATS_FAMILIES:
        for d in fams[key](ctx):
            if d.id in GAMES_ONLY:
                assert "since 1999" in d.prompt  # games table only: complete from 1999
                continue
            assert not EARLY.search(d.prompt) and not EARLY.search(d.note), (d.id, d.prompt, d.note)
            assert "since 2001" in d.prompt and "2001-" in d.note, (d.id, d.prompt, d.note)
    for key in CONNECTION_FAMILIES:
        for d in fams[key](ctx):
            anchors = d.id.split(":")[1:]
            assert not EARLY.search(d.prompt), d.id
            if all(stats_complete(ctx, a) for a in anchors):
                # unscoped, and the note's span may start in 1999/2000: every play is present
                assert "since" not in d.prompt, d.id
            else:
                assert d.prompt.endswith(" since 2001."), d.id
                assert not EARLY.search(d.note), (d.id, d.note)
    for d in fams["big-game-tds"](ctx):  # playoff-only exception
        assert d.prompt.endswith("since the 1999 season."), d.id


def test_kurt_warner_1999_no_longer_counts(ctx):
    """Warner's 1999 season (41 TD passes, 4,353 yards officially) misses Week 1 in the data."""
    warner = pid(ctx, "Kurt Warner", "QB")
    fams = core.load_families()
    for key in STATS_FAMILIES + CONNECTION_FAMILIES:
        for d in fams[key](ctx):
            if d.id in GAMES_ONLY:
                continue
            assert "since 1999" not in d.prompt, d.id
            for a in d.answers:
                if a.id == warner:
                    assert not EARLY.search(a.detail), (d.id, a.detail)
    assert warner not in {a.id for a in q("season-feat:pass-td:40").answers}
    assert detail(q("season-feat:pass-yds:4500"), warner) == "4,830 yds in 2001 (2x)"  # and 2008
    assert q(f"td-from-qb:{warner}").prompt.endswith("since 2001.")


def test_rams_and_chiefs_players_are_not_fully_covered(ctx):
    """Debuting in 1999/2000 is not enough when a team-season of a missing game is involved."""
    from nflq.families._common import ensure, stats_complete

    germaine = pid(ctx, "Joe Germaine", "QB")  # 1999 Rams rookie
    assert ctx.players[germaine]["rookie"] == 1999 and not stats_complete(ctx, germaine)
    ensure(ctx, "x_gap_players")
    for season, fr in [(1999, "LA"), (2000, "KC")]:
        early = ctx.q("""
            SELECT DISTINCT r.pid FROM rosters r JOIN players p USING (pid)
            WHERE r.season = ? AND r.fr = ? AND p.rookie IN (1999, 2000)
        """, [season, fr])
        assert early, (season, fr)
        assert not any(stats_complete(ctx, r["pid"]) for r in early), (season, fr)
    holt = pid(ctx, "Torry Holt", "WR")  # 1999 Rams rookie
    assert q(f"td-to-receiver:{holt}").prompt.endswith("since 2001.")
    assert stats_complete(ctx, pid(ctx, "Donovan McNabb", "QB"))  # 1999 Eagles: complete


def test_official_season_corrections(ctx):
    merriman, dumervil = pid(ctx, "Shawne Merriman"), pid(ctx, "Elvis Dumervil")
    d = q("season-feat:sacks:17")
    assert detail(d, merriman) == "17 sacks in 2006"
    assert pid(ctx, "Joey Porter", "LB") in {a.id for a in d.answers}
    assert detail(q("league-leader:sacks"), dumervil).startswith("17 sacks in 2009")
    assert detail(q("season-feat:sacks:15"), pid(ctx, "Jared Allen", "DE")) == "22 sacks in 2011 (2x)"
    assert detail(q("season-feat:rec-yds:1400"), pid(ctx, "Anquan Boldin")) == "1,402 yds in 2005"
    assert detail(q("season-feat:pass-yds:5000"), pid(ctx, "Matthew Stafford", "QB")) == "5,038 yds in 2011"
    assert detail(q("game-feat:pass-yds:450"), pid(ctx, "Matthew Stafford", "QB")).endswith("(3x)")

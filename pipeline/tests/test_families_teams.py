"""Known-fact checks for the roster, jersey, draft, college and combine families.

Run from pipeline/:  NFL_CACHE_DIR=/home/user/nfl-cache python -m pytest tests/test_families_teams.py -q
Skipped when the nflverse DuckDB file is not available.
"""
from __future__ import annotations

import re

import pytest

from nflq import core
from nflq.colleges import college_id, college_universe, player_schools

pytestmark = pytest.mark.skipif(not core.DB_PATH.exists(), reason="nflverse DuckDB cache not built")

MY_FAMILIES = [
    "played-both", "team-position", "sb-roster", "notable-team-roster", "one-team-career", "journeyman",
    "team-jersey", "position-jersey",
    "first-round-team", "first-round-year", "first-round-position", "top-picks", "first-round-college",
    "late-round-stars", "mr-irrelevant",
    "college-players", "college-position", "college-producers",
    "combine-feats", "team-top10-picks",
]

# Players whose names are shared, pinned by id.
AP_VIKINGS = "25394"      # Adrian Peterson, MIN RB
AP_BEARS = "21306"        # Adrian Peterson, CHI RB 2002-09
JOSH_ALLEN_QB = "34857"
MIKE_WILLIAMS_LAC = "33536"
MIKE_WILLIAMS_TB = "27702"
MIKE_WILLIAMS_DET = "23452"
ANTONIO_BROWN = "27793"   # the Steelers WR (another Antonio Brown played for BUF/WAS 2003-05)


@pytest.fixture(scope="module")
def ctx():
    return core.make_ctx()


@pytest.fixture(scope="module")
def bank(ctx):
    fams = core.load_families()
    out = {}
    for key in MY_FAMILIES:
        for d in fams[key](ctx):
            assert d.id not in out, f"duplicate id {d.id}"
            out[d.id] = d
    return out


@pytest.fixture(scope="module")
def pid(ctx):
    by_name: dict[str, list[str]] = {}
    for p, row in ctx.players.items():
        by_name.setdefault(row["name"], []).append(p)

    def find(name: str) -> str:
        """The player of that name with the longest career (the famous one for every name used here)."""
        ids = by_name.get(name, [])
        assert ids, f"unknown player {name!r}"
        return max(ids, key=lambda p: ctx.players[p]["last"] - ctx.players[p]["rookie"])

    return find


def ids(bank, qid):
    assert qid in bank, f"question {qid} not generated"
    return {a.id for a in bank[qid].answers}


def has(bank, qid, *answer_ids):
    got = ids(bank, qid)
    for a in answer_ids:
        assert a in got, f"{a} missing from {qid}"


def lacks(bank, qid, *answer_ids):
    got = ids(bank, qid)
    for a in answer_ids:
        assert a not in got, f"{a} wrongly in {qid}"


# ---------------------------------------------------------------------------
# Shape of the whole output
# ---------------------------------------------------------------------------


def test_shape(bank, ctx):
    colleges = {c[0] for c in college_universe(ctx)}
    for d in bank.values():
        assert d.prompt.startswith("Name ") and d.prompt.endswith("."), d.prompt
        assert d.note, d.id
        assert d.family in MY_FAMILIES and d.id.split(":")[0] == d.family
        answer_ids = [a.id for a in d.answers]
        assert len(answer_ids) == len(set(answer_ids)), f"duplicate answers in {d.id}"
        assert len(answer_ids) <= 800, d.id
        for a in d.answers:
            assert 0.25 <= a.salience <= 6, (d.id, a)
            if d.entity_type == "player":
                assert a.id in ctx.players, (d.id, a.id)
            else:
                assert d.entity_type == "college" and a.id in colleges, (d.id, a.id)
        assert "Commanders" not in d.prompt and "Redskins" not in d.prompt, d.prompt


def test_counts(bank):
    from collections import Counter
    per_family = Counter(d.family for d in bank.values())
    for key in MY_FAMILIES:
        assert per_family[key] >= 1, key
    assert per_family["played-both"] == 496
    assert len(bank) > 3000


# ---------------------------------------------------------------------------
# Played for both
# ---------------------------------------------------------------------------


def test_played_both(bank, pid):
    has(bank, "played-both:dal:phi", pid("Terrell Owens"), pid("DeMarco Murray"), pid("Jason Peters"))
    lacks(bank, "played-both:dal:phi", pid("Brian Dawkins"), pid("Jason Witten"), pid("DeSean Jackson"))
    has(bank, "played-both:ne:tb", pid("Tom Brady"), pid("Rob Gronkowski"), ANTONIO_BROWN)
    # Mid-season moves after 2016, when the season roster keeps only the last team.
    has(bank, "played-both:car:sf", pid("Christian McCaffrey"))
    has(bank, "played-both:lv:nyj", pid("Davante Adams"))
    has(bank, "played-both:dal:lv", pid("Amari Cooper"))
    # Amari Cooper re-signed with the Raiders in 2025 but retired before the season.
    lv = [a for a in bank["played-both:dal:lv"].answers if a.id == pid("Amari Cooper")][0]
    assert "OAK 2015-18" in lv.detail and "2025" not in lv.detail  # details use the codes of the time
    # Darnell Dockett signed with the 49ers in 2015 and tore an ACL in camp.
    lacks(bank, "played-both:ari:sf", pid("Darnell Dockett"))
    # Same-name players stay apart.
    lacks(bank, "played-both:chi:min", AP_VIKINGS, AP_BEARS)
    has(bank, "played-both:ari:min", AP_VIKINGS)
    has(bank, "played-both:lac:nyj", MIKE_WILLIAMS_LAC, pid("LaDainian Tomlinson"))
    has(bank, "played-both:buf:tb", MIKE_WILLIAMS_TB)
    lacks(bank, "played-both:buf:tb", MIKE_WILLIAMS_LAC, JOSH_ALLEN_QB)
    has(bank, "played-both:lv:ten", MIKE_WILLIAMS_DET, pid("Randy Moss"))
    # Relocations: one franchise each.
    has(bank, "played-both:la:ne", pid("Brandin Cooks"))
    lacks(bank, "played-both:la:ne", pid("Kurt Warner"))  # Warner: Rams 1998-2003 then NYG, ARI


# ---------------------------------------------------------------------------
# The "played for" rule: reserve-list-only seasons (audit, defect A)
# ---------------------------------------------------------------------------


def test_reserve_only_seasons_do_not_count(bank, ctx, pid):
    from nflq.membership import membership
    m = membership(ctx)
    # Never played for Houston: on reserve (PUP, then IR) all of 2002, the Texans' first season.
    assert "HOU" not in m.teams_of(pid("Tony Boselli"))
    lacks(bank, "played-both:hou:jax", pid("Tony Boselli"))
    # Brady Quinn's 2013 Jets and Rams rows are reserve rows with no game and no game-day active week.
    assert set(m.teams_of(pid("Brady Quinn"))) == {"CLE", "DEN", "KC"}
    lacks(bank, "journeyman:qb:5", pid("Brady Quinn"))
    # Robert Edwards spent 2000 on New England's reserve list (knee injury in 1999), then played for Miami in 2002.
    assert m.teams_of(pid("Robert Edwards")) == {"MIA": [2002]}
    lacks(bank, "played-both:mia:ne", pid("Robert Edwards"))
    assert m.teams_of(pid("Eric Crouch")) == {}  # left the Rams' camp in 2002
    assert "JAX" not in m.teams_of(pid("Carnell Lake"))  # 2000 on injured reserve
    assert "DEN" not in m.teams_of(pid("Dale Carter"))  # suspended for 2000
    lacks(bank, "played-both:bal:den", pid("Dale Carter"))
    # Jersey questions only see counted seasons: no number for a season on reserve.
    assert not [r for r in m.rows if r["pid"] == pid("Tony Boselli") and r["fr"] == "HOU"]


def test_reserve_after_playing_still_counts(bank, ctx, pid):
    from nflq.membership import membership
    m = membership(ctx)
    # Active weeks 1-4 of 2007 (game-day active list), then injured reserve; no stat ever recorded.
    assert m.teams_of(pid("Luke Petitgout"))["TB"] == [2007]
    has(bank, "played-both:nyg:tb", pid("Luke Petitgout"))
    assert 2005 in m.teams_of(pid("Flozell Adams"))["DAL"]  # five games, then injured reserve
    assert 2008 in m.teams_of(pid("Brady Quinn"))["CLE"]  # three starts, then injured reserve
    # Mid-season moves: every team counts (2010: Patriots, Vikings, Titans; 2013: Cardinals, then Steelers).
    assert {f for f, ss in m.teams_of(pid("Randy Moss")).items() if 2010 in ss} == {"NE", "MIN", "TEN"}
    has(bank, "played-both:min:ten", pid("Randy Moss"))
    assert 2013 in m.teams_of("25392")["ARI"]  # Levi Brown
    # Released mid-season, but on the game-day active list first (Jaguars, then Rams in 2007).
    assert m.teams_of(pid("Todd Bouman"))["JAX"][0] == 2007 and m.teams_of(pid("Todd Bouman"))["LA"] == [2007]


def test_rule_notes_match(bank):
    for d in bank.values():
        if d.family in ("played-both", "team-position", "sb-roster", "notable-team-roster", "one-team-career",
                        "journeyman", "team-jersey", "position-jersey", "college-players", "college-position"):
            assert "injured reserve" in d.note and "practice" in d.note.lower(), (d.id, d.note)
            assert "in-season roster" not in d.note, d.id


def test_texans_start_2002(ctx):
    from nflq.membership import membership
    m = membership(ctx)
    assert min(r["season"] for r in m.rows if r["fr"] == "HOU") == 2002


def test_stale_offseason_rows_ignored(ctx, pid):
    from nflq.membership import membership
    m = membership(ctx)
    assert m.teams_of(pid("Johnny Manziel")) == {"CLE": [2014, 2015]}  # released March 2016
    assert "DEN" not in m.teams_of(pid("Owen Daniels")) or m.teams_of(pid("Owen Daniels"))["DEN"] == [2015]
    assert m.teams_of(pid("Randy Moss"))["TEN"] == [2010]  # NE -> MIN -> TEN in 2010


# ---------------------------------------------------------------------------
# Team seasons, positions, careers
# ---------------------------------------------------------------------------


def test_team_seasons(bank, pid):
    has(bank, "sb-roster:2013:sea", pid("Russell Wilson"), pid("Marshawn Lynch"), pid("Richard Sherman"))
    lacks(bank, "sb-roster:2013:sea", pid("Peyton Manning"))
    has(bank, "sb-roster:2013:den", pid("Peyton Manning"))
    has(bank, "sb-roster:2001:la", pid("Kurt Warner"), pid("Marshall Faulk"))
    has(bank, "sb-roster:2002:lv", pid("Rich Gannon"), pid("Jerry Rice"))
    assert bank["sb-roster:2001:ne"].prompt == "Name a player on the 2001 Patriots, who won Super Bowl XXXVI."
    assert "Super Bowl 50" in bank["sb-roster:2015:den"].prompt
    has(bank, "notable-team-roster:2007:ne", pid("Tom Brady"), pid("Randy Moss"), pid("Wes Welker"))
    has(bank, "notable-team-roster:2008:det", pid("Calvin Johnson"), pid("Dan Orlovsky"))
    lacks(bank, "notable-team-roster:2008:det", pid("Matthew Stafford"))
    has(bank, "notable-team-roster:2017:cle", pid("DeShone Kizer"), pid("Joe Thomas"))
    lacks(bank, "notable-team-roster:2017:cle", pid("Baker Mayfield"))


def test_team_position(bank, pid):
    has(bank, "team-position:cle:qb:since2000", pid("Baker Mayfield"), pid("Tim Couch"), pid("Johnny Manziel"),
        pid("Brandon Weeden"), pid("Jake Delhomme"))
    lacks(bank, "team-position:cle:qb:since2000", pid("Joe Thomas"))
    has(bank, "team-position:hou:qb:2000s", pid("David Carr"), pid("Matt Schaub"))
    has(bank, "team-position:gb:wr:2010s", pid("Davante Adams"), pid("Jordy Nelson"), pid("Randall Cobb"))
    lacks(bank, "team-position:gb:wr:2010s", pid("Aaron Rodgers"), pid("Brett Favre"))
    assert bank["team-position:was:qb:since2000"].prompt.startswith("Name a quarterback who played for Washington")


def test_careers(bank, pid):
    has(bank, "one-team-career:10", pid("Ben Roethlisberger"), pid("Larry Fitzgerald"), pid("Eli Manning"))
    lacks(bank, "one-team-career:10", pid("Tom Brady"), pid("Peyton Manning"), pid("Ray Lewis"))  # TB / debuted 1990s
    has(bank, "journeyman:qb:7", pid("Ryan Fitzpatrick"), pid("Josh McCown"), pid("Josh Johnson"))
    lacks(bank, "journeyman:qb:7", JOSH_ALLEN_QB)


# ---------------------------------------------------------------------------
# Jerseys
# ---------------------------------------------------------------------------


def test_jerseys(bank, pid):
    has(bank, "position-jersey:qb:7", pid("Ben Roethlisberger"), pid("C.J. Stroud"), pid("Colin Kaepernick"))
    lacks(bank, "position-jersey:qb:7", pid("John Elway"), pid("Tom Brady"))
    # Dobbs wore 9 for Arizona in 2023 before a mid-season trade; the season roster only lists
    # his last team, so the number comes from play-by-play.
    has(bank, "position-jersey:qb:9", pid("Joshua Dobbs"), pid("Drew Brees"), pid("Matthew Stafford"))
    for d in bank.values():
        if d.family == "team-jersey":
            assert re.fullmatch(r"team-jersey:[a-z]+:\d+", d.id)
            assert len(d.answers) >= 8


# ---------------------------------------------------------------------------
# Draft
# ---------------------------------------------------------------------------


def test_draft(bank, pid):
    has(bank, "first-round-year:2011", pid("Cam Newton"), pid("Von Miller"), pid("J.J. Watt"), pid("Julio Jones"))
    lacks(bank, "first-round-year:2011", pid("Andy Dalton"), pid("Colin Kaepernick"))
    has(bank, "late-round-stars:probowl:r6plus", pid("Tom Brady"), pid("Brock Purdy"), ANTONIO_BROWN)
    lacks(bank, "late-round-stars:probowl:r6plus", pid("Peyton Manning"), pid("Richard Sherman"))  # Sherman: round 5
    has(bank, "late-round-stars:probowl:r5plus", pid("Richard Sherman"))
    has(bank, "late-round-stars:hof:r3plus", pid("Terrell Davis"), pid("Shannon Sharpe"))
    has(bank, "mr-irrelevant", pid("Brock Purdy"))
    lacks(bank, "mr-irrelevant", pid("Tom Brady"))
    has(bank, "first-round-team:ind:1980s", pid("John Elway"))  # Baltimore Colts pick, 1983
    has(bank, "top-picks:pick2", pid("Lawrence Taylor"), pid("Ryan Leaf"))
    has(bank, "first-round-position:qb:1990s", pid("Peyton Manning"), pid("Ryan Leaf"))
    assert "Titans or Houston Oilers" in bank["first-round-team:ten:since1980"].prompt
    assert bank["team-top10-picks:ten"].prompt == "Name a player the Titans or Houston Oilers drafted in the top 10 since 1980."
    assert bank["team-top10-picks:was"].prompt == "Name a player Washington drafted in the top 10 since 1980."
    for d in bank.values():  # Oilers picks (1980-96) are in scope: the prompt must name both
        if d.category == "draft" and re.search(r":ten(:|$)", d.id) and not d.id.endswith(("2000s", "2010s", "2020s", "since2000",
                                                                          "since2010")):
            assert "Titans or Houston Oilers" in d.prompt, d.id
    # Draft rows missing a pid in the source are linked by name when unambiguous (Chad Brown 1993 r2).
    has(bank, "late-round-stars:probowl:r2", "1887")


def _answer(bank, qid, answer_id):
    hit = [a for a in bank[qid].answers if a.id == answer_id]
    assert hit, f"{answer_id} missing from {qid}"
    return hit[0]


def test_draft_day_trades(bank, ctx, pid):
    from nflq.families.draft_picks import NOT_RIGHTS_TRADES, RIGHTS_TRADES, rights_trade_candidates
    # every pick the data flags has been reviewed by hand
    assert set(rights_trade_candidates(ctx)) == set(RIGHTS_TRADES) | set(NOT_RIGHTS_TRADES)
    eli, rivers = pid("Eli Manning"), pid("Philip Rivers")
    a = _answer(bank, "first-round-team:nyg:since1980", eli)
    assert a.detail == "No. 1, 2004; picked by the Chargers, traded to the Giants" and a.salience >= 1
    a = _answer(bank, "first-round-team:nyg:since1980", rivers)
    assert a.detail == "No. 4, 2004; traded to the Chargers on draft day" and a.salience < 0.5
    a = _answer(bank, "first-round-team:lac:since1980", rivers)
    assert a.detail == "No. 4, 2004; picked by the Giants, traded to the Chargers" and a.salience >= 1
    a = _answer(bank, "first-round-team:lac:since1980", eli)
    assert a.detail == "No. 1, 2004; traded to the Giants on draft day" and a.salience < 0.5
    has(bank, "first-round-team:nyg:2000s", eli, rivers)
    has(bank, "team-top10-picks:nyg", eli, rivers)
    has(bank, "team-top10-picks:lac", eli, rivers)
    has(bank, "college-producers:team-r1:nyg:since1980", "ole-miss", "nc-state")
    assert "Eli Manning (Chargers to Giants, 2004)" in bank["first-round-team:nyg:since1980"].note
    # Elway: picked by the (Baltimore) Colts, traded to Denver a week later; Chris Hinton went the other way.
    elway = pid("John Elway")
    has(bank, "first-round-team:ind:1980s", elway)
    assert _answer(bank, "first-round-team:ind:1980s", elway).salience < 0.5
    assert _answer(bank, "first-round-team:den:since1980", elway).detail == \
        "No. 1, 1983; picked by the Colts, traded to the Broncos"
    has(bank, "team-top10-picks:den", elway, pid("Chris Hinton"))
    has(bank, "team-top10-picks:la", pid("Jim Everett"))  # Oilers pick, 1986
    has(bank, "team-top10-picks:sea", pid("Kelly Stouffer"))  # Cardinals pick, 1987
    has(bank, "first-round-team:det:1990s", pid("Kelvin Pritchett"))  # Cowboys pick, 1991
    lacks(bank, "first-round-team:lv:1980s", pid("Bo Jackson"))  # re-entered the draft: not a trade
    lacks(bank, "first-round-team:no:1980s", pid("Bruce Clark"))  # CFL first, rights traded in 1982
    # year- and position-based questions are unaffected
    assert _answer(bank, "first-round-year:2004", eli).detail == "No. 1, 2004, Chargers"


def test_first_round_college(bank, pid):
    has(bank, "first-round-college:alabama:since1980", pid("Julio Jones"), pid("Bryce Young"))
    lacks(bank, "first-round-college:miami-fl:since1980", pid("Ben Roethlisberger"))


# ---------------------------------------------------------------------------
# College
# ---------------------------------------------------------------------------


def test_college_ids():
    assert college_id("Southern California") == college_id("USC") == "usc"
    assert college_id("Mississippi") == college_id("Ole Miss") == "ole-miss"
    assert college_id("Pitt") == college_id("Pittsburgh") == "pittsburgh"
    assert college_id("Louisiana State") == college_id("LSU") == "lsu"
    assert college_id("Miami (FL)") == college_id("Miami") == "miami-fl"
    assert college_id("Miami (OH)") == college_id("Miami (Ohio)") == "miami-ohio"
    assert college_id("N.C. State") == college_id("North Carolina St.") == college_id("North Carolina State") == "nc-state"
    assert college_id("Brigham Young") == "byu"
    assert college_id("Texas Christian") == "tcu"
    assert college_id("Central Florida") == college_id("UCF") == "ucf"
    assert college_id("Mississippi Valley State University") == college_id("Miss. Valley St.")
    assert college_id("Wyoming; Reedley") == "wyoming"
    assert college_id("Boston Col.") == "boston-college" != college_id("Boston Univ.")
    assert college_id("Ohio St.") == "ohio-state"
    assert college_id("Texas-El Paso") == "utep"
    assert college_id("Ala-Birmingham") == "uab"
    assert college_id("Tennessee-Chattanooga") == college_id("Chattanooga")
    assert college_id(None) is None and college_id("") is None and college_id("None") is None
    assert player_schools("LSU; Ohio State") == ["lsu", "ohio-state"]
    assert player_schools("Auburn; Blinn College; Florida")[0] == "auburn"


def test_college_universe(ctx):
    uni = {c[0]: c for c in college_universe(ctx)}
    cid, name, sub, alts = uni["ohio-state"]
    assert name == "Ohio State" and sub.endswith("NFL players since 1974") and "OSU" in alts
    assert uni["usc"][1] == "USC" and "Southern California" in uni["usc"][3]
    assert all(re.fullmatch(r"[a-z0-9-]+", c) for c in uni)


def test_college_players(bank, pid):
    has(bank, "college-players:alabama", pid("Jalen Hurts"), pid("Julio Jones"), pid("Derrick Henry"))
    lacks(bank, "college-players:alabama", pid("Joe Burrow"))
    has(bank, "college-players:ohio-state", pid("Joe Burrow"), pid("C.J. Stroud"))  # Burrow transferred to LSU
    has(bank, "college-players:lsu", pid("Joe Burrow"))
    has(bank, "college-players:miami-ohio", pid("Ben Roethlisberger"))
    lacks(bank, "college-players:miami-fl", pid("Ben Roethlisberger"))
    has(bank, "college-players:miami-fl", pid("Ray Lewis"), pid("Ed Reed"))
    has(bank, "college-players:usc", pid("Matt Leinart"), pid("Troy Polamalu"))
    has(bank, "college-players:ole-miss", pid("Eli Manning"), pid("DK Metcalf"))
    has(bank, "college-players:wyoming", JOSH_ALLEN_QB)
    has(bank, "college-position:usc:qb", pid("Matt Leinart"), pid("Carson Palmer"))
    lacks(bank, "college-position:usc:qb", pid("Troy Polamalu"))


def test_college_producers(bank):
    has(bank, "college-producers:pick1", "oklahoma", "usc", "lsu", "alabama", "auburn", "georgia", "miami-fl")
    lacks(bank, "college-producers:pick1", "notre-dame", "miami-ohio")
    has(bank, "college-producers:r1-qb:since1980", "miami-ohio", "wyoming", "stanford")


# ---------------------------------------------------------------------------
# Combine
# ---------------------------------------------------------------------------


def test_combine(bank, pid):
    has(bank, "combine-feats:forty:4.35", pid("John Ross"), pid("Xavier Worthy"), pid("Brandin Echols"))
    lacks(bank, "combine-feats:forty:4.35", pid("Tyreek Hill"), pid("Deion Sanders"))
    has(bank, "combine-feats:forty:qb:4.60", pid("Michael Vick"))
    for d in bank.values():
        if d.family == "combine-feats":
            assert "since 2000" in d.prompt


# ---------------------------------------------------------------------------
# Names
# ---------------------------------------------------------------------------


def test_display_names(ctx):
    from nflq import universe
    vick = "20245"
    assert ctx.name(vick) == "Michael Vick"
    u = universe.build_players(ctx, universe.load_legends())
    rows = {r[0]: r for r in u.rows}
    assert rows[vick][1] == "Michael Vick" and "Mike Vick" in rows[vick][6]
    assert rows["27145"][1] == "Pat McAfee" and "Patrick McAfee" in rows["27145"][6]
    # draft-table spelling as a search alternate (Ravens WR drafted as "Patrick Johnson")
    assert rows["8598"][1] == "Pat Johnson" and "Patrick Johnson" in rows["8598"][6]
    assert rows["28997"][1] == "Jordan Morris" and "Jordan Bernstine" in rows["28997"][6]
    # ... but not when it is a clearly more famous player's name: the draft table's "Todd Collins" for
    # Todd F. Collins (LB) stays the quarterback's
    lb = [r for r in u.rows if r[1] == "Todd F. Collins"]
    assert lb and "Todd Collins" not in lb[0][6]
    for pid_, row in rows.items():
        names = {row[1].lower()}
        for alt in row[6]:
            assert alt.lower() not in names, (pid_, alt)
            names.add(alt.lower())


def test_era_names_in_details(ctx):
    fams = core.load_families()
    teams = {d.id: d for d in fams["season-playoff-teams"](ctx)}
    det = {a.id: a.detail for a in teams["season-playoff-teams:2001"].answers}
    assert det["LA"] == "Lost in the Super Bowl (as the St. Louis Rams)"
    assert det["NE"] == "Won the Super Bowl"
    det = {a.id: a.detail for a in teams["season-playoff-teams:2007"].answers}
    assert det["WAS"].endswith("(as the Washington Redskins)") and det["LAC"].endswith("(as the San Diego Chargers)")

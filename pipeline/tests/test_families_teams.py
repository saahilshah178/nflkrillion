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
    "combine-feats",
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
    assert "LV 2015-18" in lv.detail and "2025" not in lv.detail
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
    # Draft rows missing a pid in the source are linked by name when unambiguous (Chad Brown 1993 r2).
    has(bank, "late-round-stars:probowl:r2", "1887")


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
    has(bank, "combine-feats:forty:qb:4.60", pid("Mike Vick"))
    for d in bank.values():
        if d.family == "combine-feats":
            assert "since 2000" in d.prompt

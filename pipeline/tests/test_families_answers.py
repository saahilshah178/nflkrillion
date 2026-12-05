"""Team-answer families against facts every fan can check.

Run: cd pipeline && NFL_CACHE_DIR=~/nfl-cache python -m pytest tests/test_families_answers.py
"""
from __future__ import annotations

import pytest

from nflq import quality as ql
from nflq.build import build_question
from nflq.core import Answer, QuestionDraft
from nflq.families import team_answers as ta
from nflq.teams import TEAMS
from nflq.universe import build_superbowls, build_teams

BRADY, FITZ, MAHOMES, HENRY = "19596", "23682", "33873", "32764"


@pytest.fixture(scope="module")
def drafts(ctx):
    out = {}
    for fn in (ta.player_teams, ta.qb_playoff_opponents, ta.team_playoff_opponents, ta.big_game_opponents,
               ta.team_had, ta.draft_teams, ta.team_runs):
        for d in fn(ctx):
            assert d.id not in out, d.id
            out[d.id] = d
    return out


def ids(drafts, qid):
    return {a.id for a in drafts[qid].answers}


def test_shapes(drafts):
    assert len(drafts) > 300
    for d in drafts.values():
        assert d.entity_type == "team", d.id
        assert d.prompt.startswith("Name ") and d.prompt.endswith("."), d.id
        assert d.note and all(a.detail for a in d.answers), d.id
        got = [a.id for a in d.answers]
        assert len(got) == len(set(got)), d.id
        assert set(got) <= set(TEAMS), d.id
        assert all(0.2 <= a.salience <= 6 for a in d.answers), d.id


def test_player_teams(drafts):
    assert ids(drafts, f"player-teams:{FITZ}") == {"LA", "CIN", "BUF", "TEN", "HOU", "NYJ", "TB", "MIA", "WAS"}
    d = drafts[f"player-teams:{FITZ}"]
    assert d.anchor == FITZ and d.prompt == "Name a team Ryan Fitzpatrick played for."
    assert f"player-teams:{BRADY}" not in drafts  # two teams


def test_playoff_opponents(drafts):
    assert ids(drafts, f"qb-playoff-opponents:lost-to:{BRADY}") == {"DEN", "IND", "NYG", "BAL", "NYJ", "PHI", "TEN", "LA", "DAL"}
    beat = ids(drafts, f"qb-playoff-opponents:beat:{BRADY}")
    assert {"LV", "LA", "CAR", "PHI", "SEA", "ATL", "KC", "GB", "NO"} <= beat and "NYG" not in beat
    ne = ids(drafts, "team-playoff-opponents:beat:ne")
    assert {"LV", "PIT", "LA", "CAR", "IND", "PHI", "SEA", "ATL"} <= ne
    assert "GB" not in ne and "NO" not in ne  # Brady beat those two with the Buccaneers


def test_stat_questions(drafts):
    assert ids(drafts, "team-had:pass-yds:5000") == {"NO", "DEN", "NE", "DET", "KC", "TB", "PIT", "LAC"}


def test_draft_questions(drafts):
    assert {"CLE", "CIN", "HOU", "CAR", "JAX"} <= ids(drafts, "draft-teams:pick1:since2000")
    assert not {"NE", "PIT", "GB"} & ids(drafts, "draft-teams:pick1:since2000")


def test_runs(drafts):
    assert {"CLE", "BUF", "NYJ", "DET"} <= ids(drafts, "team-runs:playoff-drought:8")
    assert not {"NE", "GB", "PIT", "BAL"} & ids(drafts, "team-runs:playoff-drought:6")


def test_streaks():
    assert ta._streaks({2001, 2002, 2003, 2007}, 1999, 2008, True) == [(2001, 2003), (2007, 2007)]
    assert ta._streaks({2001, 2002, 2003, 2007}, 1999, 2008, False) == [(1999, 2000), (2004, 2006), (2008, 2008)]
    assert ta._streaks(set(), 2002, 2004, False) == [(2002, 2004)]


def test_small_universe_quality_and_difficulty():
    teams = build_teams()
    nine = QuestionDraft(id="t:nine", prompt="Name a team.", family="t", category="games", entity_type="team",
                         answers=[Answer(t, "x") for t in sorted(TEAMS)[:9]], base_quality=80)
    b = build_question(nine, teams)
    assert b.q["quality"] >= 72, b.reasons  # nine teams is a full question, not a "small list"
    five = QuestionDraft(id="t:five", prompt="Name a team.", family="t", category="games", entity_type="team",
                         answers=[Answer(t, "x") for t in sorted(TEAMS)[:5]], base_quality=80)
    assert build_question(five, teams).q["quality"] < b.q["quality"]
    # the same shape rates lower as a player list
    sh = ql.Shape(n=9, famous=6.0, deep=1, top_share=0.2)
    assert ql.quality(80, sh, small=True)[0] > ql.quality(80, sh)[0]
    # Super Bowl answers are one step harder than the same shape elsewhere
    assert ql.difficulty(ql.Shape(n=10, famous=5.0, deep=2, top_share=0.2), "superbowl") == 3
    assert ql.difficulty(ql.Shape(n=10, famous=5.0, deep=2, top_share=0.2), "team") == 2


def test_super_bowl_fame_fades_with_age():
    b = build_superbowls()
    assert b.fame.get("sb-60") > b.fame.get("sb-40") > b.fame.get("sb-10")
    assert len(b.rows) == 60


def test_no_family_asks_for_a_season():
    """Season and year answers were retired: no registered family and no universe for them."""
    from nflq.core import ENTITY_TYPES, load_families
    from nflq.universe import FILE_NAMES

    assert "season" not in ENTITY_TYPES and "season" not in FILE_NAMES
    retired = {"sb-seasons", "team-playoff-seasons", "team-record-seasons", "player-seasons",
               "qb-playoff-seasons", "league-seasons", "draft-years"}
    assert not retired & set(load_families())

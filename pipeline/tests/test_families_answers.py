"""Team-answer and season-answer families against facts every fan can check.

Run: cd pipeline && NFL_CACHE_DIR=~/nfl-cache python -m pytest tests/test_families_answers.py
"""
from __future__ import annotations

import re

import pytest

from nflq import quality as ql
from nflq.build import build_question
from nflq.core import CURRENT_SEASON, Answer, QuestionDraft
from nflq.families import season_answers as sa
from nflq.families import team_answers as ta
from nflq.teams import TEAMS
from nflq.universe import build_seasons, build_superbowls, build_teams

BRADY, FITZ, MAHOMES, HENRY = "19596", "23682", "33873", "32764"


@pytest.fixture(scope="module")
def drafts(ctx):
    out = {}
    for fn in (ta.player_teams, ta.qb_playoff_opponents, ta.team_playoff_opponents, ta.big_game_opponents,
               ta.team_had, ta.draft_teams, ta.team_runs, sa.team_playoff_seasons, sa.team_record_seasons,
               sa.player_seasons, sa.qb_playoff_seasons, sa.league_seasons, sa.draft_years):
        for d in fn(ctx):
            assert d.id not in out, d.id
            out[d.id] = d
    return out


def ids(drafts, qid):
    return {a.id for a in drafts[qid].answers}


def test_shapes(drafts):
    assert len(drafts) > 500
    for d in drafts.values():
        assert d.entity_type in ("team", "season"), d.id
        assert d.prompt.startswith("Name ") and d.prompt.endswith("."), d.id
        assert d.note and all(a.detail for a in d.answers), d.id
        got = [a.id for a in d.answers]
        assert len(got) == len(set(got)), d.id
        if d.entity_type == "team":
            assert set(got) <= set(TEAMS), d.id
        else:
            assert all(re.fullmatch(r"(19|20)\d\d", i) and int(i) <= CURRENT_SEASON for i in got), d.id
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
    assert ids(drafts, "league-seasons:rush-yds:1800") >= {"2003", "2009", "2012", "2020", "2024"}
    assert "2010" not in ids(drafts, "league-seasons:rush-yds:1800")
    assert ids(drafts, "league-seasons:pass-yds:5000") >= {"2008", "2011", "2013", "2018", "2021"}
    assert ids(drafts, f"player-seasons:pass-yds:4500:{BRADY}") == {"2007", "2011", "2012", "2015", "2017", "2020", "2021", "2022"}
    d = drafts[f"player-seasons:pass-yds:4500:{BRADY}"]
    assert "since" not in d.prompt and d.note == "Regular season, 2000-2022"
    # Peyton Manning's career began in 1998, outside the data: scoped
    manning = next(d for d in drafts.values() if d.id.startswith("player-seasons:pass-yds:") and d.anchor == "10346")
    assert "since 2001" in manning.prompt and all(int(a.id) >= 2001 for a in manning.answers)


def test_draft_questions(drafts):
    assert ids(drafts, "draft-years:qb-1-2:since1980") == {"1993", "1998", "1999", "2012", "2015", "2016", "2021", "2023", "2024"}
    assert ids(drafts, "draft-years:non-qb-first:since1990") >= {"2000", "2006", "2008", "2013", "2014", "2017", "2022"}
    assert {"CLE", "CIN", "HOU", "CAR", "JAX"} <= ids(drafts, "draft-teams:pick1:since2000")
    assert not {"NE", "PIT", "GB"} & ids(drafts, "draft-teams:pick1:since2000")


def test_runs_and_seasons(drafts):
    assert {"CLE", "BUF", "NYJ", "DET"} <= ids(drafts, "team-runs:playoff-drought:8")
    assert not {"NE", "GB", "PIT", "BAL"} & ids(drafts, "team-runs:playoff-drought:6")
    ne = ids(drafts, "team-playoff-seasons:ne")
    assert {"2001", "2003", "2004", "2007", "2011", "2014", "2016", "2018", "2021", "2025"} <= ne
    assert not {"1999", "2000", "2002", "2008", "2020", "2022", "2023", "2024"} & ne
    assert f"qb-playoff-seasons:{BRADY}" in drafts and len(drafts[f"qb-playoff-seasons:{BRADY}"].answers) == 20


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
    assert ql.difficulty(ql.Shape(n=10, famous=5.0, deep=2, top_share=0.2), "season") == 2


def test_season_and_super_bowl_fame_fades_with_age():
    s, b = build_seasons(), build_superbowls()
    assert s.fame.get(str(CURRENT_SEASON - 1)) > s.fame.get("2005") > s.fame.get("1985") > s.fame.get("1968")
    assert b.fame.get("sb-60") > b.fame.get("sb-40") > b.fame.get("sb-10")
    assert len(s.rows) == CURRENT_SEASON - 1920 + 1 and len(b.rows) == 60

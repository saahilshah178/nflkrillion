"""The curated Super Bowl table against the league database and the other curated lists.

Run: cd pipeline && NFL_CACHE_DIR=~/nfl-cache python -m pytest tests/test_superbowls.py
"""
from __future__ import annotations

import re

import pytest

from nflq import superbowls as sbm
from nflq.coaches import coach_id
from nflq.core import CURRENT_SEASON, norm_name
from nflq.families import curated as cur
from nflq.families import sb_history as sbh
from nflq.families._common import ensure
from nflq.teams import TEAMS


def test_table_shape():
    games = sbm.super_bowls()
    assert len(games) == 60 and games[0].title == "Super Bowl I" and games[49].title == "Super Bowl 50"
    assert games[-1].season == CURRENT_SEASON - 1, "add the latest Super Bowl to curated/super_bowls.json"
    for g in games:
        assert g.winner in TEAMS and g.loser in TEAMS
        assert g.date.year == g.season + 1 and g.date.month in (1, 2)
        assert 1 <= len(g.mvps) <= 2 and all(p in {"QB", "RB", "WR", "LB", "S", "DE", "DT", "CB", "KR"} for _, p, _ in g.mvps)
        assert g.city.endswith(g.state) and g.metro and g.venue and g.stadium
    assert [g.n for g in games if g.overtime] == [51, 58]
    assert [g.n for g in games if len(g.mvps) == 2] == [12]
    assert [g.n for g in games if any(lost for _, _, lost in g.mvps)] == [5]


def test_known_totals():
    """Counts every fan can check: titles and appearances by franchise."""
    wins = {t: sum(g.winner == t for g in sbm.super_bowls()) for t in TEAMS}
    played = {t: sum(t in g.teams for g in sbm.super_bowls()) for t in TEAMS}
    assert {t: n for t, n in wins.items() if n >= 4} == {"NE": 6, "PIT": 6, "SF": 5, "DAL": 5, "KC": 4, "GB": 4, "NYG": 4}
    assert sum(wins.values()) == 60 and sum(1 for n in wins.values() if n) == 20
    assert played["NE"] == 12 and played["DEN"] == 8 and played["MIN"] == 4 and played["BUF"] == 4
    assert sorted(t for t, n in played.items() if n == 0) == ["CLE", "DET", "HOU", "JAX"]


def test_universe_entries():
    sbs = sbm.superbowl_entries()
    assert len({e[0] for e in sbs}) == 60
    by_id = {e[0]: e for e in sbs}
    assert by_id["sb-51"][1:] == ("Super Bowl LI", "Feb 5, 2017 · Patriots 34, Falcons 28 (OT)",
                                  ["Super Bowl 51", "2017 Super Bowl"])
    assert by_id["sb-50"][1] == "Super Bowl 50" and "Super Bowl L" in by_id["sb-50"][3]
    assert by_id["sb-3"][2] == "Jan 12, 1969 · Jets 16, Colts 7"
    seasons = sbm.season_entries()
    assert seasons[0][0] == "1920" and seasons[-1][0] == str(CURRENT_SEASON)
    assert dict((e[0], e[2]) for e in seasons)["1966"] == "1966 season · Super Bowl I"
    # search keys must not collide: numbers 1-60, numerals, and calendar years 1967+
    keys = [k for e in sbs for k in re.findall(r"[a-z0-9]+", " ".join([e[1]] + e[3]).lower())
            if k not in ("super", "bowl")]
    assert len(keys) == len(set(keys)), "two Super Bowls share a search key"


def test_against_games_table(ctx):
    """1999 onwards the games table has every Super Bowl: date, teams, score, overtime, coaches."""
    ensure(ctx, "x_coach_games")
    rows = ctx.q("""
        SELECT g.season, g.gameday, g.winner_fr, g.loser_fr, g.overtime,
               greatest(g.home_score, g.away_score) AS wp, least(g.home_score, g.away_score) AS lp,
               w.coach AS wc, l.coach AS lc
        FROM games g
        JOIN x_coach_games w ON w.game_id = g.game_id AND w.fr = g.winner_fr
        JOIN x_coach_games l ON l.game_id = g.game_id AND l.fr = g.loser_fr
        WHERE g.game_type = 'SB' ORDER BY g.season
    """)
    by_season = sbm.by_season()
    assert len(rows) == CURRENT_SEASON - 1999
    for r in rows:
        g = by_season[r["season"]]
        assert (g.date, g.winner, g.loser, g.winner_pts, g.loser_pts) == (
            r["gameday"], r["winner_fr"], r["loser_fr"], r["wp"], r["lp"]), g.title
        assert g.overtime == bool(r["overtime"]), g.title
        assert (coach_id(g.winner_coach), coach_id(g.loser_coach)) == (r["wc"], r["lc"]), g.title


def test_mvps_match_curated_list():
    """Game by game, the MVPs here are the people in curated/lists/super-bowl-mvp.json."""
    spec = next(s for s in cur.load_list_files() if s["id"] == "super-bowl-mvp")
    by_numeral = {g.numeral: g for g in sbm.super_bowls()}
    listed: dict[int, set[str]] = {}
    for e in spec["answers"]:
        found = sbh._NUMERALS.findall(e["detail"])
        assert found, e
        for nums, team in found:
            for numeral in nums.split(", "):
                g = by_numeral[numeral]
                assert sbh.team_matches(g, g.winner, team) or sbh.team_matches(g, g.loser, team), (e["name"], numeral)
                listed.setdefault(g.n, set()).add(norm_name(e["name"]))
    for g in sbm.super_bowls():
        assert listed.get(g.n) == {norm_name(n) for n, _, _ in g.mvps}, g.title


def test_quarterbacks_cover_every_game(ctx):
    starts = sbh.qb_starts(ctx)  # asserts one winning and one losing starter per game, teams matching
    assert sum(len(v) for v in starts.values()) == 120
    brady = ctx.resolver.find("Tom Brady", pos="QB", year=2010)
    assert [(g.n, w) for g, w in starts[brady]] == [
        (36, True), (38, True), (39, True), (42, False), (46, False), (49, True), (51, True), (52, False),
        (53, True), (55, True)]
    # 1999 onwards: the same starters as the play-by-play
    ensure(ctx, "x_starts")
    rows = ctx.q("SELECT season, qb, res FROM x_starts WHERE game_type = 'SB'")
    got = {(g.season, pid, w) for pid, rs in starts.items() for g, w in rs if g.season >= 1999}
    assert got == {(r["season"], r["qb"], r["res"] == "W") for r in rows}


def test_coach_ids_and_legends(ctx):
    from nflq.universe import build_coaches

    u = build_coaches(ctx)
    for g in sbm.super_bowls():
        for name in (g.winner_coach, g.loser_coach):
            assert coach_id(name) in u.ids, name
    rows = {r[0]: r for r in u.rows}
    assert rows["vince-lombardi"][2] == "Head coach, Super Bowls I, II (Packers)"
    assert rows["mike-ditka"][2].endswith("; Super Bowl XX (Bears)")
    assert rows["bill-belichick"][2].startswith("Head coach, 2000-") and "Super Bowl" not in rows["bill-belichick"][2]


@pytest.fixture(scope="module")
def drafts(ctx):
    out = {}
    for fn in (sbh.sb_teams, sbh.sb_opponents, sbh.sb_games, sbh.sb_seasons, sbh.sb_coaches):
        for d in fn(ctx):
            out[d.id] = d
    return out


def test_questions(drafts):
    ids = lambda qid: {a.id for a in drafts[qid].answers}  # noqa: E731
    assert len(ids("sb-teams:won")) == 20 and len(ids("sb-teams:never-won")) == 12
    assert ids("sb-teams:won") | ids("sb-teams:never-won") == set(TEAMS)
    assert ids("sb-teams:lost-never-won") == {"MIN", "BUF", "CIN", "ATL", "CAR", "TEN", "LAC", "ARI"}
    assert ids("sb-teams:won:1980s") == {"PIT", "LV", "SF", "WAS", "CHI", "NYG"}
    assert ids("sb-opponents:faced:ne") == {"CHI", "GB", "LA", "CAR", "PHI", "NYG", "SEA", "ATL"}
    assert ids("sb-games:margin-3") == {f"sb-{n}" for n in (5, 25, 36, 38, 39, 42, 47, 56, 57, 58)}
    assert ids("sb-games:mvp-defense") == {f"sb-{n}" for n in (5, 7, 12, 20, 30, 35, 37, 48, 50)}
    assert ids("sb-games:site:new-orleans") == {f"sb-{n}" for n in (4, 6, 9, 12, 15, 20, 24, 31, 36, 47, 59)}
    assert ids("sb-seasons:won:ne") == {"2001", "2003", "2004", "2014", "2016", "2018"}
    assert ids("sb-coaches:won-2") >= {"chuck-noll", "bill-belichick", "bill-walsh", "joe-gibbs", "andy-reid",
                                        "vince-lombardi", "don-shula", "tom-landry", "tom-coughlin"}
    assert "bud-grant" in ids("sb-coaches:never-won") and "bud-grant" not in ids("sb-coaches:won")
    for d in drafts.values():
        assert d.category == "superbowl" and d.prompt.startswith("Name ") and d.prompt.endswith(".")
        assert all(a.detail for a in d.answers), d.id

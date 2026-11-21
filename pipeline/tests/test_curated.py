"""Tests for curated lists. Run: cd pipeline && NFL_CACHE_DIR=/home/user/nfl-cache python -m pytest tests/test_curated.py"""
from __future__ import annotations

import re

import pytest

from nflq.core import CATEGORIES, make_ctx, slugify
from nflq.families import curated as cur


@pytest.fixture(scope="module")
def ctx():
    return make_ctx()


@pytest.fixture(scope="module")
def drafts(ctx):
    legends = cur._legend_index(cur.load_legends())
    return {s["id"]: (s, cur.build_draft(ctx, s, legends)) for s in cur.load_list_files()}


def test_lists_resolve(drafts):
    assert len(drafts) >= 15
    for lid, (spec, d) in drafts.items():
        assert (cur.LISTS_DIR / f"{lid}.json").exists(), f"{lid}: id must match file name"
        assert len(d.answers) == len(spec["answers"]), lid
        assert d.prompt.startswith("Name ") and d.prompt.endswith("."), lid
        assert spec["category"] in CATEGORIES, lid
        assert spec["note"] and spec["as_of"] and spec["verification"], lid
        ids = [a.id for a in d.answers]
        assert len(ids) == len(set(ids)), f"duplicate people in {lid}"
        names = [e["name"] for e in spec["answers"]]
        assert len(names) == len(set(names)), f"duplicate names in {lid}"
        for e in spec["answers"]:
            assert e["detail"], (lid, e["name"])
            assert 0.25 <= e["salience"] <= 6, (lid, e["name"])


def test_resolution_respects_year_hints(ctx, drafts):
    """Every players-table answer's career covers its year hint (guards against same-name mix-ups)."""
    for lid, (spec, d) in drafts.items():
        for e, a in zip(spec["answers"], d.answers):
            if a.id.startswith("x-"):
                continue
            assert cur._covers(ctx.players[a.id], e["year"]), (lid, e["name"], a.id)


def test_legends_well_formed(ctx):
    legends = cur.load_legends()
    ids = [lg["id"] for lg in legends]
    assert len(ids) == len(set(ids))
    for lg in legends:
        assert lg["id"] == "x-" + slugify(lg["name"]), lg
        assert lg["from"] <= lg["to"] < 1974, lg
        # A legend must not duplicate someone already in the players table (rookie 1974 = "1974 or earlier").
        for c in ctx.resolver.candidates(lg["name"]):
            assert not (c["rookie"] == 1974 and c["last"] >= lg["from"]), (lg, c)


def test_legends_all_used():
    used = {e["name"] for s in cur.load_list_files() for e in s["answers"]}
    for lg in cur.load_legends():
        assert lg["name"] in used, f"unused legend {lg['id']}"


def _spec(drafts, lid):
    if lid not in drafts:
        pytest.skip(f"list {lid} not delivered")
    return drafts[lid][0]


def _names(drafts, lid):
    return {e["name"]: e for e in _spec(drafts, lid)["answers"]}


def _main(detail: str) -> str:
    """Detail without the 'Nx: ' prefix and the '; shared in ...' suffix."""
    return detail.split("; shared in")[0].split(": ", 1)[-1]


YEAR = r"\b(?:19|20)\d\d\b"
ROMAN = r"\b(?:[IVXLC]+|50)\b"
OLDER = "Older listings:"


@pytest.mark.parametrize("lid,awards,first,last", [
    ("ap-mvp", 71, 1957, 2025),  # 69 seasons + shared 1997 and 2003
    ("ap-opoy", 54, 1972, 2025),
    ("ap-dpoy", 55, 1971, 2025),
    ("ap-oroy", 59, 1967, 2025),
    ("ap-droy", 60, 1967, 2025),  # 59 seasons + shared 1980
    ("ap-comeback", 29, 1998, 2025),  # 28 seasons + shared 2005
])
def test_award_counts(drafts, lid, awards, first, last):
    spec = _spec(drafts, lid)
    # "Older listings:" entries are accepted alternates for disputed seasons (AP MVP 1958-60), not extra awards.
    years = [int(y) for e in spec["answers"] if not e["detail"].startswith(OLDER)
             for y in re.findall(YEAR, _main(e["detail"]))]
    assert len(years) == awards
    assert set(years) == set(range(first, last + 1)), "every season covered"


@pytest.mark.parametrize("lid,expected", [
    ("super-bowl-mvp", 61),  # 60 games + Super Bowl XII co-MVPs
    ("super-bowl-winning-qb", 60),
    ("super-bowl-losing-qb", 60),
])
def test_super_bowl_counts(drafts, lid, expected):
    spec = _spec(drafts, lid)
    games = [g for e in spec["answers"] for g in re.findall(ROMAN, _main(e["detail"]))]
    assert len(games) == expected
    assert len(set(games)) == 60


def test_known_facts_mvp(drafts):
    names = _names(drafts, "ap-mvp")
    assert "Lawrence Taylor" in names and "Jerry Rice" not in names
    assert "2025" in names["Matthew Stafford"]["detail"] and "2024" in names["Josh Allen"]["detail"]
    assert len(re.findall(YEAR, _main(names["Peyton Manning"]["detail"]))) == 5
    assert len(re.findall(YEAR, _main(names["Aaron Rodgers"]["detail"]))) == 4
    # 1963 went to Y.A. Tittle, not Unitas (Unitas: 1959, 1964, 1967).
    assert names["Y.A. Tittle"]["detail"].startswith("1963")
    assert re.findall(YEAR, _main(names["Johnny Unitas"]["detail"])) == ["1959", "1964", "1967"]
    # 1958-60: the AP's current winners and the older NFL listings are both accepted.
    assert "1958" in names["Jim Brown"]["detail"] and "1960" in names["Norm Van Brocklin"]["detail"]
    for alt, year in (("Gino Marchetti", "1958"), ("Charlie Conerly", "1959"), ("Joe Schmidt", "1960")):
        assert names[alt]["detail"].startswith(f"{OLDER} {year}") and names[alt]["salience"] <= 0.5
    assert sum(not e["detail"].startswith(OLDER) for e in names.values()) == 51


def test_known_facts_super_bowl(drafts):
    mvp = _names(drafts, "super-bowl-mvp")
    brady = mvp["Tom Brady"]["detail"]
    assert brady.startswith("5x") and all(sb in brady for sb in ("XXXVI", "XXXVIII", "XLIX", "LI", "LV"))
    assert {"Harvey Martin", "Randy White", "Kenneth Walker III", "Jalen Hurts"} <= set(mvp)
    win = _names(drafts, "super-bowl-winning-qb")
    lose = _names(drafts, "super-bowl-losing-qb")
    assert win["Tom Brady"]["detail"].startswith("7x")
    assert "Johnny Unitas" in win and "Earl Morrall" not in win and "Earl Morrall" in lose
    assert "Sam Darnold" in win and "Drake Maye" in lose
    assert lose["Jim Kelly"]["detail"].startswith("4x")


def test_known_facts_awards(drafts):
    assert "Jaxon Smith-Njigba" in _names(drafts, "ap-opoy")
    dpoy = _names(drafts, "ap-dpoy")
    assert len(re.findall(YEAR, dpoy["Lawrence Taylor"]["detail"])) == 3 and "Myles Garrett" in dpoy
    assert {"Buddy Curry", "Al Richardson", "Carson Schwesinger"} <= set(_names(drafts, "ap-droy"))
    assert "Tetairoa McMillan" in _names(drafts, "ap-oroy")
    cb = _names(drafts, "ap-comeback")
    assert {"Tedy Bruschi", "Steve Smith Sr.", "Christian McCaffrey"} <= set(cb)
    assert cb["Joe Burrow"]["detail"].startswith("2021, 2024")


def _seasons(drafts, lid):
    return sum(e["detail"].count(" in ") for e in _spec(drafts, lid)["answers"])


def test_known_facts_seasons(drafts):
    assert _seasons(drafts, "rush-2000-season") == 9
    assert _seasons(drafts, "pass-5000-season") == 15
    assert _seasons(drafts, "pass-40td-season") == 23
    assert _seasons(drafts, "sacks-20-season") == 14
    assert _seasons(drafts, "rec-1700-season") == 16
    assert "23 sacks in 2025" in _names(drafts, "sacks-20-season")["Myles Garrett"]["detail"]
    assert "Torry Holt" not in _names(drafts, "rec-1700-season")  # 1,696 in 2003
    assert "1,725 rec yds in 2019" in _names(drafts, "rec-1700-season")["Michael Thomas"]["detail"]
    td40 = _names(drafts, "pass-40td-season")
    assert "40 TD passes in 2020" in td40["Tom Brady"]["detail"] and "43 TD passes in 2021" in td40["Tom Brady"]["detail"]
    assert "41 TD passes in 2021" in td40["Matthew Stafford"]["detail"]


def test_known_facts_careers(drafts):
    assert len(_names(drafts, "career-10000-rush-yds")) == 32
    assert len(_names(drafts, "career-100-rush-tds")) == 10
    assert len(_names(drafts, "career-1000-receptions")) == 18
    assert "Barry Sanders" not in _names(drafts, "career-100-rush-tds")  # 99
    assert "Warren Moon" not in _names(drafts, "career-50000-pass-yds")  # 49,325
    assert "Hines Ward" in _names(drafts, "career-1000-receptions")  # exactly 1,000
    assert {"Steve Largent", "Tim Brown"} <= set(_names(drafts, "career-100-rec-tds"))  # exactly 100
    assert "Philip Rivers" in _names(drafts, "career-400-td-passes")
    assert "Matthew Stafford" in _names(drafts, "career-400-td-passes")  # 400th on 9 Nov 2025
    assert {"Davante Adams", "DeAndre Hopkins"} <= set(_names(drafts, "career-1000-receptions"))  # 17th, 18th in 2025
    assert {"Mike Evans", "Davante Adams"} <= set(_names(drafts, "career-100-rec-tds"))
    assert len(_names(drafts, "career-100-rec-tds")) == 12 and len(_names(drafts, "career-400-td-passes")) == 9
    assert len(_names(drafts, "career-50000-pass-yds")) == 12


@pytest.mark.parametrize("lid,col,threshold,since", [
    ("rush-2000-season", "rushing_yards", 2000, 1999),
    ("sacks-20-season", "def_sacks", 20, 1999),
    ("rec-1700-season", "receiving_yards", 1700, 1999),
    ("pass-5000-season", "passing_yards", 5000, 1999),
    ("pass-40td-season", "passing_tds", 40, 1999),
])
def test_season_lists_cover_database(ctx, drafts, lid, col, threshold, since):
    """Everyone the database shows reaching the mark in 1999-2025 is on the list."""
    _spec(drafts, lid)
    ids = {a.id for a in drafts[lid][1].answers}
    rows = ctx.q(f"SELECT DISTINCT pid FROM stats_season WHERE season BETWEEN ? AND 2025 AND {col} >= ? "
                 "AND pid IS NOT NULL", [since, threshold])
    assert {r["pid"] for r in rows} <= ids

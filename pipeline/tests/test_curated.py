"""Tests for curated lists. Run: cd pipeline && NFL_CACHE_DIR=/home/user/nfl-cache python -m pytest tests/test_curated.py"""
from __future__ import annotations

import pytest

from nflq.core import make_ctx
from nflq.families import curated as cur


@pytest.fixture(scope="module")
def ctx():
    return make_ctx()


@pytest.fixture(scope="module")
def drafts(ctx):
    legends = cur._legend_index(cur.load_legends())
    return {s["id"]: (s, cur.build_draft(ctx, s, legends)) for s in cur.load_list_files()}


def test_lists_resolve(drafts):
    for lid, (spec, d) in drafts.items():
        assert len(d.answers) == len(spec["answers"]), lid
        assert d.prompt.endswith(".") and spec["sources"], lid
        ids = [a.id for a in d.answers]
        assert len(ids) == len(set(ids)), f"duplicate people in {lid}"


def _names(drafts, lid):
    if lid not in drafts:
        pytest.skip(f"list {lid} not delivered")
    return {e["name"]: e for e in drafts[lid][0]["answers"]}


def test_known_facts_mvp(drafts):
    names = _names(drafts, "ap-mvp")
    assert "Lawrence Taylor" in names and "Jerry Rice" not in names

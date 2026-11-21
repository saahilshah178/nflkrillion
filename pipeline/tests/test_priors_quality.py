"""Unit tests: priors, difficulty, quality, hard limits, names. No database needed."""
from __future__ import annotations

import pytest

from nflq import priors as pr
from nflq import quality as ql
from nflq.build import Built, build_question, check_draft, shard_plan
from nflq.core import Answer, QuestionDraft, _college_ok, _first_ok
from nflq.fame_table import FameTable, fame_to_score, onfield_player_z, soft_cap
from nflq.universe import Universe, auto_alts, clean_name


def test_priors_sum_floor_and_order():
    zs = [7.0, 6.0, 5.0, 3.0, 1.5]
    p = pr.priors(zs, [1.0] * 5)
    assert all(isinstance(v, int) and v >= 1 for v in p)
    assert abs(sum(p) - 1_000_000) <= len(p)
    assert p == sorted(p, reverse=True)
    # one z unit is a factor 10 ** ALPHA
    assert p[0] / p[1] == pytest.approx(10 ** pr.ALPHA, rel=1e-3)


def test_priors_floor_of_one_for_extreme_tail():
    p = pr.priors([7.5] + [1.0] * 10, [6.0] + [0.2] * 10)
    assert p[1:] == [1] * 10
    assert sum(p) <= 1_000_000 + 11


def test_salience_is_clamped():
    assert pr.clamp_salience(1000) == pr.SALIENCE_MAX
    assert pr.clamp_salience(0) == pr.SALIENCE_MIN
    assert pr.clamp_salience(float("nan")) == 1.0
    a = pr.priors([5.0, 5.0], [1000.0, 1.0])
    assert a[0] / a[1] == pytest.approx(pr.SALIENCE_MAX, rel=1e-3)


def test_priors_no_overflow():
    p = pr.priors([400.0, 399.0], [1, 1])
    assert sum(p) == pytest.approx(1_000_000, abs=2)


def _shape(zs, sal=None):
    sal = sal or [1.0] * len(zs)
    ppm = pr.priors(zs, sal)
    order = sorted(range(len(zs)), key=lambda k: -ppm[k])
    return ql.shape([zs[k] for k in order], [sal[k] for k in order], [ppm[k] / 1e6 for k in order])


def test_difficulty_scale():
    assert ql.difficulty(_shape([7.0] * 10 + [3.0] * 20)) == 1
    assert ql.difficulty(_shape([6.5] * 5 + [3.0] * 20)) == 2
    assert ql.difficulty(_shape([6.5] * 2 + [3.0] * 20)) == 3
    assert ql.difficulty(_shape([6.3] + [3.0] * 20)) == 4
    assert ql.difficulty(_shape([4.0] * 20)) == 5
    # a big answer set makes it one step easier
    assert ql.difficulty(_shape([6.5] * 2 + [3.0] * 250)) == 2


def test_quality_rules():
    good = _shape([6.8, 6.8, 6.7, 6.6, 6.5] + [4.5] * 10 + [3.0] * 30)
    q, why = ql.quality(80, good)
    assert q == 80 and not why
    few = _shape([7.0, 6.5, 6.0, 4.0, 3.0, 2.5])
    assert ql.quality(80, few)[0] < 70
    no_famous = _shape([4.5] * 40)
    assert ql.quality(80, no_famous)[0] <= 65
    no_tail = _shape([6.8] * 12)  # all equally famous: nobody can go long
    assert ql.quality(80, no_tail)[0] < 80
    dominated = _shape([7.5] + [4.0] * 20)
    assert dominated.top_share > 0.7
    assert ql.quality(80, dominated)[0] <= 55
    huge = _shape([7.0] * 10 + [3.0] * 900)
    assert ql.quality(80, huge)[0] < 80
    assert 0 <= ql.quality(5, dominated)[0] <= 100


def test_deep_counts_ties_as_not_more_common():
    sh = ql.shape([5] * 10, [1] * 10, [0.1] * 10)
    assert sh.deep == 0  # all tied: nothing is strictly more common


def _uni(ids, z=5.0):
    return {"player": Universe("player", [[i, i, "QB", 2000, 2001, 50, []] for i in ids],
                               FameTable({i: z for i in ids}, set()))}


def _draft(ids, prompt="Name a player.", qid="t:1", et="player"):
    return QuestionDraft(id=qid, prompt=prompt, family="t", category="draft", entity_type=et,
                         answers=[Answer(i, f"d{i}") for i in ids])


def test_hard_limits():
    u = _uni([str(i) for i in range(2000)])
    assert check_draft(_draft([str(i) for i in range(10)]), u) is None
    assert "answers" in check_draft(_draft(["1", "2", "3", "4"]), u)
    assert "answers" in check_draft(_draft([str(i) for i in range(1501)]), u)
    assert "duplicate" in check_draft(_draft(["1", "1", "2", "3", "4", "5"]), u)
    assert "unknown" in check_draft(_draft(["1", "2", "3", "4", "nope"]), u)
    assert "prompt" in check_draft(_draft([str(i) for i in range(10)], prompt="  "), u)
    assert "universe" in check_draft(_draft([str(i) for i in range(10)], et="coach"), u)


def test_build_question_sorted_and_deterministic():
    ids = [str(i) for i in range(30)]
    u = _uni(ids)["player"]
    u.fame.z.update({"3": 7.0, "17": 6.0})
    d = QuestionDraft(id="t:1", prompt="Name a player.", family="t", category="draft",
                      answers=[Answer(i, f"d{i}", salience=1.0) for i in ids])
    b1: Built = build_question(d, u)
    b2: Built = build_question(d, u)
    assert b1.q == b2.q
    ans = b1.q["answers"]
    assert [a[0] for a in ans[:2]] == ["3", "17"]
    assert [a[1] for a in ans] == sorted((a[1] for a in ans), reverse=True)
    tied = [a[0] for a in ans if a[1] == ans[-1][1]]
    assert tied == sorted(tied)  # ties broken by id
    assert list(b1.q) == ["id", "prompt", "note", "family", "category", "entityType", "difficulty", "quality", "answers"]


def test_shard_plan_stable():
    ids = [f"q:{i:04d}" for i in range(380)]
    count, plan = shard_plan(list(reversed(ids)))
    assert count == 3
    sizes = [sum(1 for v in plan.values() if v == s) for s in range(count)]
    assert all(100 <= s <= 150 for s in sizes)
    assert plan == shard_plan(ids)[1]
    assert [plan[i] for i in sorted(ids)] == sorted(plan[i] for i in ids)  # contiguous by sorted id


def test_fame_mapping_monotonic():
    zs = [1.0 + 0.05 * i for i in range(140)]
    scores = [fame_to_score(z) for z in zs]
    assert scores == sorted(scores) and scores[-1] == 99 and scores[0] == 0
    caps = [soft_cap(z) for z in zs]
    assert all(b > a for a, b in zip(caps[60:], caps[61:]))


def test_onfield_z_monotonic_in_accomplishment():
    base = {"pos_group": "WR", "rookie": 2010, "last": 2015, "av": 10, "games": 60, "pb": 0}
    z0 = onfield_player_z(base)
    assert onfield_player_z({**base, "av": 40}) > z0
    assert onfield_player_z({**base, "pb": 3}) > z0
    assert onfield_player_z({**base, "hof": True}) > z0
    assert onfield_player_z({**base, "pos_group": "QB"}) > onfield_player_z({**base, "pos_group": "OL"})
    star = {"pos_group": "QB", "rookie": 2000, "last": 2022, "av": 184, "pb": 15, "ap": 3, "games": 335,
            "starts": 333, "pstarts": 48, "pgames": 48, "pick": 199, "rnd": 6}
    camp = {"pos_group": "WR", "rookie": 2019, "last": 2019, "games": 0}
    assert 6.8 <= onfield_player_z(star) <= 7.4
    assert onfield_player_z(camp) <= 2.5
    assert onfield_player_z({**camp, "pick": 1, "rnd": 1}) >= 5.5  # draft-night floor


def test_names():
    assert clean_name("Kenneth Murray, Jr.") == "Kenneth Murray Jr."
    assert clean_name("Mahomes, Patrick") == "Patrick Mahomes"
    assert clean_name("  Tom   Brady ") == "Tom Brady"
    raw = {"first_name": "Michael", "last_name": "Vick", "football_name": "Michael", "common_first_name": "Michael",
           "suffix": ""}
    assert auto_alts("Mike Vick", raw) == ["Michael Vick"]
    raw = {"first_name": "Theodore", "last_name": "Ginn", "football_name": "Ted", "common_first_name": "Ted Jr.",
           "suffix": ""}
    assert auto_alts("Ted Ginn", raw) == ["Ted Ginn Jr."]
    raw = {"first_name": "Thomas", "last_name": "Brady", "football_name": "Tom", "common_first_name": "Tom",
           "suffix": ""}
    assert auto_alts("Tom Brady", raw) == []


def test_draft_name_matching_helpers():
    assert _first_ok("jimbo", "jim") and _first_ok("jake", "jacob") and _first_ok("jonathan", "johnathan")
    assert not _first_ok("kevin", "tony")
    assert _college_ok("Southern Miss", "Southern Mississippi")
    assert _college_ok("Fresno St.", "Fresno State; Hinds CC")
    assert _college_ok("North Carolina St.", "N.C. State")
    assert _college_ok("Texas A&M", "UCLA") is False
    assert _college_ok(None, "UCLA") is None

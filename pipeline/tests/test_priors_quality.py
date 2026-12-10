"""Unit tests: priors, difficulty, quality, hard limits, names. No database needed."""
from __future__ import annotations

import pytest

from nflq import priors as pr
from nflq import quality as ql
from nflq.build import Built, build_question, check_draft, shard_plan
from nflq.core import Answer, QuestionDraft, _college_ok, _first_ok
from nflq import fame_table as fm
from nflq.fame_table import FameTable, fame_to_score, onfield_player_z, play_z, soft_cap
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
    assert a[0] / a[1] == pytest.approx(pr.SALIENCE_MAX ** pr.SALIENCE_POWER, rel=1e-3)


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
    assert q == 83 and why == ["+3 45 answers"]  # a long list earns the bonus
    mid = _shape([6.8, 6.8, 6.7, 6.6, 6.5] + [4.5] * 10 + [3.0] * 20)
    assert ql.quality(80, mid) == (80, [])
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
    assert ql.quality(80, huge)[0] > 80  # many ways to be right is a feature
    short = _shape([6.8, 6.7, 6.6, 6.5] + [4.5] * 6 + [3.0] * 5)
    assert ql.quality(80, short)[0] < 80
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
    u = _uni([str(i) for i in range(ql.MAX_ANSWERS + 10)])
    ok = [str(i) for i in range(ql.MIN_ANSWERS)]
    assert check_draft(_draft(ok), u) is None
    assert check_draft(_draft([str(i) for i in range(ql.MAX_ANSWERS)]), u) is None
    # "Name a team that has won the Super Bowl in the 2020s" has five answers: too few to go deep
    assert "answers" in check_draft(_draft(ok[:-1]), u)
    assert "answers" in check_draft(_draft(["1", "2", "3", "4"]), u)
    assert "answers" in check_draft(_draft([str(i) for i in range(ql.MAX_ANSWERS + 1)]), u)
    assert "duplicate" in check_draft(_draft(ok + ["1"]), u)
    assert "unknown" in check_draft(_draft(ok + ["nope"]), u)
    assert "prompt" in check_draft(_draft(ok, prompt="  "), u)
    assert "universe" in check_draft(_draft(ok, et="coach"), u)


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
    assert list(b1.q) == ["id", "prompt", "note", "family", "category", "entityType", "difficulty", "quality", "answers",
                          "hailMary"]
    assert b1.q["hailMary"] is None  # 30 answers: far too few for a Hail Mary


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


# ---------------------------------------------------------------------------
# Playing fame (E1): discount web fame the on-field record cannot explain
# ---------------------------------------------------------------------------


def test_play_z_untouched_when_web_fame_matches_field():
    for z, zf in [(6.7, 6.7), (6.4, 6.7), (5.0, 4.6), (4.0, 3.5), (6.2, 6.2 - fm.PLAY_MARGIN)]:
        assert play_z(z, zf) == z
    assert play_z(6.0, None) == 6.0
    assert play_z(6.0, float("nan")) == 6.0


def test_play_z_asymmetric_and_monotonic():
    zf = 4.5
    zs = [3.0 + 0.05 * i for i in range(80)]
    out = [play_z(z, zf) for z in zs]
    # never raises fame, never reorders players with the same on-field record
    assert all(p <= z + 1e-12 for p, z in zip(out, zs))
    assert all(b >= a for a, b in zip(out, out[1:]))
    # below the line: untouched, however far below
    assert all(p == z for p, z in zip(out, zs) if z <= zf + fm.PLAY_MARGIN)
    # above it: exactly lam of the excess is removed
    z = 6.5
    assert play_z(z, zf) == pytest.approx(z - fm.PLAY_LAMBDA * (z - zf - fm.PLAY_MARGIN))
    # more excess (weaker on-field record) -> lower or equal playing fame
    fields = [3.0 + 0.1 * i for i in range(40)]
    ps = [play_z(6.0, f) for f in fields]
    assert all(b >= a for a, b in zip(ps, ps[1:]))


def test_play_z_coaches_harder_pre1999_hof_softer():
    z, zf = 6.0, 4.8
    plain = play_z(z, zf)
    coach = play_z(z, zf, coach=True)
    assert coach < plain < z
    assert coach == pytest.approx(min(z, zf + fm.COACH_MARGIN))
    legend = play_z(z, zf, hof_pre1999=1.0)
    assert plain < legend <= z
    assert play_z(6.0, 5.2, hof_pre1999=1.0) == 6.0  # a Montana-sized gap is left alone


def test_fame_table_prior_z_and_search_fame(tmp_path, monkeypatch):
    (tmp_path / "players.csv").write_text(
        "pid,z,z_field,coach,hof_pre1999,measured,views12,views_all,sitelinks,qid,title\n"
        "1,6.0,4.7,1,0.00,1,,,,,\n"       # player turned head coach
        "2,6.6,4.8,0,1.00,1,,,,,\n"       # pre-1999 Hall of Famer, off-field fame
        "3,6.7,6.3,0,0.00,1,,,,,\n"       # star: untouched
        "4,5.0,,0,0.00,1,,,,,\n",         # no z_field: untouched
        encoding="utf-8")
    monkeypatch.setattr(fm, "FAME_DIR", tmp_path)
    monkeypatch.setattr(fm, "player_features", lambda con: {})
    t = fm.player_fame(None)
    assert t.get("1") == 6.0 and t.prior_z("1") == pytest.approx(4.7 + fm.COACH_MARGIN)
    assert t.prior_z("2") == pytest.approx(6.6 - fm.PLAY_LAMBDA * (6.6 - 4.8 - fm.PLAY_MARGIN - fm.PLAY_MARGIN_PRE1999_HOF))
    assert t.prior_z("3") == 6.7 and t.prior_z("4") == 5.0
    assert t.prior_z("nobody", 2.5) == 2.5
    assert set(t.play) == {"1", "2"}


def test_build_question_uses_playing_fame():
    ids = [str(i) for i in range(12)]
    u = _uni(ids, z=4.0)["player"]
    u.fame.z.update({"coach": 6.0, "te": 6.2})
    u.fame.play["coach"] = 4.95
    u.rows += [["coach", "coach", "LB", 1997, 2010, 80, []], ["te", "te", "TE", 2010, 2021, 85, []]]
    u.__dict__.pop("ids", None)
    d = QuestionDraft(id="t:2", prompt="Name a player.", family="t", category="connections",
                      answers=[Answer("coach", "10 TDs", salience=1.6), Answer("te", "105 TDs", salience=5.1)]
                      + [Answer(i, "1 TD", salience=0.5) for i in ids])
    ans = build_question(d, u).q["answers"]
    assert ans[0][0] == "te"
    # with whole-person fame the coach would be worth 10 ** (0.9 * 1.05) times more
    share = {a[0]: a[1] for a in ans}
    w_te, w_c = 10 ** (pr.ALPHA * 6.2) * 5.1 ** pr.SALIENCE_POWER, 10 ** (pr.ALPHA * 4.95) * 1.6 ** pr.SALIENCE_POWER
    assert share["te"] / share["coach"] == pytest.approx(w_te / w_c, rel=1e-3)


# ---------------------------------------------------------------------------
# Rebalanced prior (E2)
# ---------------------------------------------------------------------------


def test_salience_power_counts_more_than_before():
    # families set salience ~ sqrt(count): 30 catches vs 1 catch
    many, one = (30 / 4) ** 0.5, (1 / 4) ** 0.5
    p = pr.priors([5.0, 5.0], [many, one])
    assert p[0] / p[1] == pytest.approx((many / one) ** pr.SALIENCE_POWER, rel=1e-3)
    assert pr.SALIENCE_POWER > 1
    # a 30-catch receiver beats a 1-catch one who is a full z unit (10x pageviews) better known
    p = pr.priors([5.0, 6.0], [many, one])
    assert p[0] > p[1]
    # ...but not one who is 1.5 z units better known: fame still matters
    p = pr.priors([5.0, 6.5], [many, one])
    assert p[0] < p[1]


def test_prior_concentration_guard():
    # shaped like "caught a TD pass from Tom Brady": the iconic, highest-volume answer leads
    # without swallowing the question
    zs = [6.2, 5.91, 5.76, 6.0, 5.56, 5.6, 5.3, 5.2] + [4.6] * 90
    sal = [5.12, 3.16, 3.2, 1.66, 3.0, 3.08, 2.24, 1.9] + [1.0] * 90
    p = pr.priors(zs, sal)
    assert p.index(max(p)) == 0
    assert 0.3 < max(p) / sum(p) < 0.5


# ---------------------------------------------------------------------------
# Anchor fame (F) and the small-list top-share rule
# ---------------------------------------------------------------------------


def _anchored_family(anchor_zs):
    """A small synthetic family: one question per anchor, all with the same famous answer set."""
    zs = [6.7, 6.6, 6.5, 6.5, 6.4, 6.3, 6.2, 6.1, 6.0, 5.9] + [4.8] * 10 + [3.5] * 20
    ids = [f"p{i}" for i in range(len(zs))]
    u = Universe("player", [[i, i, "QB", 2005, 2015, 50, []] for i in ids],
                 FameTable(dict(zip(ids, zs)), set()))
    for k, az in enumerate(anchor_zs):
        aid = f"anchor{k}"
        u.fame.z[aid] = az
        u.rows.append([aid, aid, "DE", 2005, 2015, fame_to_score(az), []])
    drafts = [QuestionDraft(id=f"sacked-by:anchor{k}", prompt="Name a player who was sacked by X.",
                            family="sacked-by", category="connections", base_quality=82,
                            answers=[Answer(i, "", salience=1.0) for i in ids], anchor=f"anchor{k}")
              for k in range(len(anchor_zs))]
    return u, drafts


def test_anchor_quality_and_difficulty():
    anchors = [6.5, 5.0, 4.8, 4.5, 4.0]
    u, drafts = _anchored_family(anchors)
    plain = build_question(QuestionDraft(id="x", prompt="p", family="t", category="connections", base_quality=82,
                                         answers=drafts[0].answers), u)
    built = [build_question(d, u, anchor_z=u.fame.get(d.anchor)) for d in drafts]
    q = [b.q["quality"] for b in built]
    dif = [b.q["difficulty"] for b in built]
    assert plain.q["difficulty"] == 1 and plain.q["quality"] >= 75
    assert q[0] == q[1] == plain.q["quality"]  # well-known anchors: no change
    assert q[2] == plain.q["quality"] - 3       # fame 63
    assert q[3] == plain.q["quality"] - 8       # fame 58
    assert q[4] < ql.DAILY_MIN_QUALITY          # fame 50: never daily
    assert q == sorted(q, reverse=True)
    assert dif == [1, 1, 2, 3, 4]
    assert any("anchor" in r for r in built[4].reasons)


def test_anchor_thresholds_match_fame_scale():
    assert fame_to_score(ql.ANCHOR_Z_KNOWN) == 65
    assert fame_to_score(ql.ANCHOR_Z_OBSCURE) == 60
    assert fame_to_score(ql.ANCHOR_Z_UNKNOWN) == 55
    assert ql.anchor_difficulty(None) == 1


def test_unknown_anchor_rejected():
    u = _uni([str(i) for i in range(ql.MIN_ANSWERS)])
    d = _draft([str(i) for i in range(ql.MIN_ANSWERS)])
    d.anchor = "nobody"
    assert "anchor" in check_draft(d, u)
    d.anchor = "3"
    assert check_draft(d, u) is None


def test_small_famous_lists_top_share():
    small = ql.Shape(n=9, famous=6.0, deep=6, top_share=0.40)
    big = ql.Shape(n=40, famous=6.0, deep=6, top_share=0.40)
    assert ql.quality(85, small)[0] == 85 - 12  # only the "9 answers" step
    assert ql.quality(85, big)[0] == 85 + 3 - 5
    assert ql.quality(85, ql.Shape(n=9, famous=6.0, deep=6, top_share=0.48))[0] == 85 - 12 - 5
    assert ql.quality(85, ql.Shape(n=9, famous=6.0, deep=6, top_share=0.6))[0] == 85 - 12 - 12


def test_hail_mary_only_for_big_lists():
    ids = [f"p{i}" for i in range(ql.HAIL_MARY_MIN_ANSWERS - 1)]
    shares = [1 / len(ids)] * len(ids)
    assert ql.hail_mary("q", ids, shares) is None


def test_hail_mary_is_a_long_shot_and_deterministic():
    n = 2000
    ids = [f"p{i:04d}" for i in range(n)]
    raw = [1 / (i + 1) for i in range(n)]  # a few big names, a long tail
    total = sum(raw)
    shares = [x / total for x in raw]
    hm = ql.hail_mary("big:q", ids, shares)
    r = dict(zip(ids, ql.rarities(shares)))[hm]
    lo, hi = ql.HAIL_MARY_BAND
    assert lo <= r < hi
    assert ql.hail_mary("big:q", ids, shares) == hm
    # different questions draw independently
    assert len({ql.hail_mary(f"big:{k}", ids, shares) for k in range(20)}) > 10


def test_rarities_share_ties():
    assert ql.rarities([0.5, 0.25, 0.25]) == [0.0, 0.5, 0.5]

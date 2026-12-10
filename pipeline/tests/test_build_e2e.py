"""End-to-end: build into a temp dir with stub coach/college modules, legends and fame CSVs,
then check determinism, id stability, validation and that validation catches corruption.
Needs the database (NFL_CACHE_DIR); skipped otherwise."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from nflq import build as nb
from nflq import core, fame_table as fame, quality as ql, universe
from nflq.core import Answer, QuestionDraft
from nflq.validate import validate

FAMS = ["first-overall-picks", "qb-started-for", "team-top10-picks", "season-playoff-teams"]
COACHES = [("bill-belichick", "Bill Belichick", "Head coach", []), ("andy-reid", "Andy Reid", "Head coach", []),
           ("sean-payton", "Sean Payton", "Head coach", []), ("mike-tomlin", "Mike Tomlin", "Head coach", []),
           ("john-harbaugh", "John Harbaugh", "Head coach", []), ("pete-carroll", "Pete Carroll", "Head coach", []),
           ("chris-palmer", "Chris Palmer", "Head coach", [])]


def _stub_modules(monkeypatch):
    """Swap the coach and college universes for small fixed ones (the real modules stay importable)."""
    from nflq import coaches, colleges

    monkeypatch.setattr(coaches, "coach_universe", lambda ctx: COACHES)
    monkeypatch.setattr(colleges, "college_universe",
                        lambda ctx: [("michigan", "Michigan", "Big Ten", []), ("alabama", "Alabama", "SEC", ["Bama"])])


@pytest.fixture()
def env(tmp_path, monkeypatch, ctx):
    """Fame CSVs + legends in tmp, stub modules, a coach family, and a family with a bad id."""
    fame_dir = tmp_path / "fame"
    fame_dir.mkdir()
    (fame_dir / "players.csv").write_text(
        "pid,z,measured,views12,views_all,sitelinks,qid,title\n"
        "3550,6.9,1,,,,,\n"            # Jim Covert: web says famous -> overrides on-field
        "x-jim-brown,6.6,1,,,,,\n"
        "19596,notanumber,1,,,,,\n",   # unparsable -> falls back
        encoding="utf-8")
    (fame_dir / "teams.csv").write_text("id,z\nJAX,7.5\n", encoding="utf-8")
    (fame_dir / "coaches.csv").write_text("id,z\nbill-belichick,6.5\n", encoding="utf-8")
    (fame_dir / "aliases.json").write_text(json.dumps({"19596": ["TB12"], "x-jim-brown": ["Jimmy Brown"]}))
    legends = tmp_path / "legends.json"
    legends.write_text(json.dumps([
        {"id": "x-jim-brown", "name": "Jim Brown", "pos": "RB", "from": 1957, "to": 1965},
        {"id": "x-johnny-unitas", "name": "Johnny Unitas", "pos": "QB", "from": 1956, "to": 1973, "z": 6.1},
        {"id": "bad id", "name": "Nope", "from": 1950, "to": 1951},
    ]))
    monkeypatch.setattr(fame, "FAME_DIR", fame_dir)
    monkeypatch.setattr(universe, "LEGENDS_PATH", legends)
    # These families exercise the build with short lists (a coach list of 7, 32 teams); the real
    # floor of 50 answers is tested in test_answer_floor_and_hail_mary.
    monkeypatch.setattr(ql, "MIN_ANSWERS", 5)
    _stub_modules(monkeypatch)

    @core.family("test-legend-coaches")
    def _coaches(c):
        yield QuestionDraft(id="test-legend-coaches", prompt="Name a head coach.", family="test-legend-coaches",
                            category="coaches", entity_type="coach", base_quality=80,
                            answers=[Answer(cid, "") for cid, *_ in COACHES])
        yield QuestionDraft(id="test-legends:qb", prompt="Name a legend.", family="test-legend-coaches",
                            category="awards", base_quality=80,
                            answers=[Answer(p, "") for p in ["x-jim-brown", "x-johnny-unitas", "19596", "10346", "3550", "104"]])
        yield QuestionDraft(id="test-unknown", prompt="Name someone.", family="test-legend-coaches",
                            category="awards", answers=[Answer(p) for p in ["19596", "10346", "3550", "104", "nobody-xyz"]])
        # identical answer set to first-overall-picks, lower quality -> dropped
        rows = c.q("SELECT pid FROM draft WHERE pick = 1 AND pid IS NOT NULL")
        yield QuestionDraft(id="test-dupe-set", prompt="Name a top pick.", family="test-legend-coaches",
                            category="draft", base_quality=10, answers=[Answer(r["pid"]) for r in rows])

    core.load_families()
    yield tmp_path
    core.FAMILIES.pop("test-legend-coaches", None)


def _build(out: Path, **kw) -> int:
    return nb.build(out, only=FAMS + ["test-legend-coaches"], **kw)


def _files(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*.json"))}


def test_full_build(env, capsys):
    out = env / "out"
    assert _build(out) == 0
    first = _files(out)
    # rebuild in place: byte-identical, generatedAt included
    assert _build(out) == 0
    assert _files(out) == first
    # fresh dir: only generatedAt may differ
    out2 = env / "out2"
    assert _build(out2) == 0
    a, b = _files(out), _files(out2)
    assert a.keys() == b.keys()
    for k in a:
        if k != "bank/manifest.json":
            assert a[k] == b[k], k
    ma, mb = json.loads(a["bank/manifest.json"]), json.loads(b["bank/manifest.json"])
    ma.pop("generatedAt"), mb.pop("generatedAt")
    assert ma == mb

    man = json.loads(a["bank/manifest.json"])
    ids = [e["id"] for e in man["questions"]]
    assert "test-unknown" not in ids  # unknown entity id -> rejected
    assert "test-dupe-set" not in ids and "first-overall-picks" in ids  # identical set -> lower quality dropped
    assert "qb-started-for:dal" in ids  # stable ids from the family
    assert set(json.loads(a["universe/coaches.json"])["cols"]) == {"id", "name", "sub", "fame", "alt"}
    assert {r[0] for r in json.loads(a["universe/colleges.json"])["rows"]} == {"michigan", "alabama"}

    players = {r[0]: r for r in json.loads(a["universe/players.json"])["rows"]}
    assert players["x-jim-brown"][1:5] == ["Jim Brown", "RB", 1957, 1965]
    assert "Jimmy Brown" in players["x-jim-brown"][6]
    assert "bad id" not in players
    assert players["19596"][6] == ["TB12"]
    assert players["3550"][5] > players["104"][5] - 20  # Covert boosted by web fame
    teams = {r[0]: r for r in json.loads(a["universe/teams.json"])["rows"]}
    assert teams["JAX"][3] == 99  # web fame overrides the fallback
    coaches = {r[0]: r for r in json.loads(a["universe/coaches.json"])["rows"]}
    assert coaches["bill-belichick"][3] > coaches["chris-palmer"][3]

    shard = {q["id"]: q for n in range(man["shardCount"])
             for q in json.loads(a[f"bank/shards/{n}.json"])["questions"]}
    legends_q = shard["test-legends:qb"]
    assert {x[0] for x in legends_q["answers"]} >= {"x-jim-brown", "x-johnny-unitas"}
    assert shard["test-legend-coaches"]["answers"][0][0] == "bill-belichick"
    assert shard["qb-started-for:dal"]["answers"][0][0] in {"33077", "21678", "104"}
    assert validate(out, quiet=True) == 0


def _corrupt(tmp: Path, src: Path, fn) -> Path:
    dst = tmp / f"bad{len(list(tmp.iterdir()))}"
    shutil.copytree(src, dst)
    fn(dst)
    return dst


def test_validation_catches_corruption(env):
    out = env / "out"
    assert _build(out, validate=False) == 0
    assert validate(out, quiet=True) == 0
    bad = env / "bad"
    bad.mkdir()

    def edit_shard(fn):
        def go(root):
            p = root / "bank" / "shards" / "0.json"
            data = json.loads(p.read_text())
            fn(data["questions"])
            p.write_text(json.dumps(data))
        return go

    def edit_manifest(fn):
        def go(root):
            p = root / "bank" / "manifest.json"
            data = json.loads(p.read_text())
            fn(data)
            p.write_text(json.dumps(data))
        return go

    cases = [
        edit_shard(lambda qs: qs[0]["answers"].reverse()),                       # sort order
        edit_shard(lambda qs: qs[0]["answers"].__setitem__(0, ["zzz", qs[0]["answers"][0][1], ""])),  # unknown id
        edit_shard(lambda qs: qs[0]["answers"][0].__setitem__(1, 5_000_000)),    # prior sum
        edit_shard(lambda qs: qs[0].__setitem__("difficulty", 7)),               # schema
        edit_manifest(lambda m: m["questions"][0].__setitem__("answers", [])),   # answer leak
        edit_manifest(lambda m: m["questions"][0].__setitem__("n", 999)),        # manifest mismatch
        edit_manifest(lambda m: m.__setitem__("shardCount", 3)),                 # missing shards
        lambda root: (root / "universe" / "players.json").write_text(
            (root / "universe" / "players.json").read_text().replace('"Tom Brady"', '"Brady, Tom"')),
    ]
    for case in cases:
        assert validate(_corrupt(bad, out, case), quiet=True, use_db=False) == 1


def test_duplicate_question_id_is_an_error(env, monkeypatch):
    @core.family("test-dup-a")
    def _a(c):
        yield QuestionDraft(id="test-same", prompt="Name a QB.", family="test-dup-a", category="games",
                            answers=[Answer(p) for p in ["19596", "10346", "3550", "104", "27939"]])

    @core.family("test-dup-b")
    def _b(c):
        yield QuestionDraft(id="test-same", prompt="Name a QB!", family="test-dup-b", category="games",
                            answers=[Answer(p) for p in ["19596", "10346", "3550", "104", "36442"]])

    try:
        out = env / "dup"
        assert nb.build(out, only=["test-dup-a", "test-dup-b"]) == 1
        assert not (out / "bank" / "manifest.json").exists()
    finally:
        core.FAMILIES.pop("test-dup-a", None)
        core.FAMILIES.pop("test-dup-b", None)


def test_answer_floor_and_hail_mary(env, monkeypatch):
    """With the real floor a 49-answer list is dropped; a list of 1,000+ gets one Hail Mary, which
    a rebuild keeps while it is still an answer."""
    monkeypatch.setattr(ql, "MIN_ANSWERS", 50)

    @core.family("test-floor")
    def _floor(c):
        picks = [r["pid"] for r in c.q("SELECT DISTINCT pid FROM draft WHERE round = 1 AND season >= 1980 "
                                       "AND pid IS NOT NULL ORDER BY pid")]
        assert len(picks) >= ql.HAIL_MARY_MIN_ANSWERS
        yield QuestionDraft(id="test-floor:49", prompt="Name a first-round pick.", family="test-floor",
                            category="draft", answers=[Answer(p) for p in picks[:49]])
        yield QuestionDraft(id="test-floor:50", prompt="Name a first-round pick.", family="test-floor",
                            category="draft", answers=[Answer(p) for p in picks[49:99]])
        yield QuestionDraft(id="test-floor:all", prompt="Name a first-round pick.", family="test-floor",
                            category="draft", answers=[Answer(p) for p in picks])

    try:
        out = env / "floor"
        assert nb.build(out, only=["test-floor"]) == 0
        man = json.loads((out / "bank" / "manifest.json").read_text())
        assert [e["id"] for e in man["questions"]] == ["test-floor:50", "test-floor:all"]
        shard = {q["id"]: q for n in range(man["shardCount"])
                 for q in json.loads((out / "bank" / "shards" / f"{n}.json").read_text())["questions"]}
        assert shard["test-floor:50"]["hailMary"] is None
        hm = shard["test-floor:all"]["hailMary"]
        assert hm in {a[0] for a in shard["test-floor:all"]["answers"]}
        # a rebuild keeps the Hail Mary already in the bank, even if the draw would now differ
        other = next(a[0] for a in shard["test-floor:all"]["answers"] if a[0] != hm)
        p = out / "bank" / "shards" / f"{next(e['shard'] for e in man['questions'] if e['id'] == 'test-floor:all')}.json"
        p.write_text(p.read_text().replace(f'"hailMary":"{hm}"', f'"hailMary":"{other}"'))
        assert nb.build(out, only=["test-floor"]) == 0
        again = {q["id"]: q for n in range(man["shardCount"])
                 for q in json.loads((out / "bank" / "shards" / f"{n}.json").read_text())["questions"]}
        assert again["test-floor:all"]["hailMary"] == other
        assert validate(out, quiet=True, use_db=False) == 0
    finally:
        core.FAMILIES.pop("test-floor", None)


def test_player_ids_follow_gsis_rule(ctx):
    rows = ctx.q("SELECT pid, gsis_id FROM players")
    for r in rows:
        assert r["pid"] == core.pid_of(r["gsis_id"])
    assert ctx.players["19596"]["name"] == "Tom Brady"


def test_draft_first_round_fully_matched(ctx):
    missing = ctx.q("SELECT season, pick, name FROM draft WHERE round = 1 AND pid IS NULL AND coalesce(games, 0) > 0")
    if missing and not core.match_draft_pids(ctx.con):
        pytest.fail(f"unmatched first-round picks: {missing}")
    fixes = core.match_draft_pids(ctx.con)  # empty on a rebuilt database, the fixes on an old one
    have = {(r["season"], r["pick"]) for r in ctx.q("SELECT season, pick FROM draft WHERE pid IS NOT NULL")}
    unmatched = ctx.q("SELECT season, pick, name FROM draft WHERE coalesce(games, 0) > 0 AND pid IS NULL")
    assert [r for r in unmatched if (r["season"], r["pick"]) not in fixes and (r["season"], r["pick"]) not in have] == []
    covert = fixes.get((1983, 6)) or ctx.q("SELECT pid FROM draft WHERE season = 1983 AND pick = 6")[0]["pid"]
    assert covert == "3550"

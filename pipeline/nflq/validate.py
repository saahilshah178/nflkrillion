"""Validate the generated bank and universe files. Exit code 1 on any failure.

    python -m nflq.validate                 # data/
    python -m nflq.validate --out /tmp/x    # another output root
    python -m nflq.validate --no-db         # skip ground-truth checks against the database

Checks: exact JSON shapes (src/lib/types.ts), referential integrity of every answer id,
priors (>= 1, sum ~1,000,000, sorted descending), manifest <-> shard consistency, no answers
in the manifest, clean display names, and ground-truth spot checks per family. A spot check
whose question is not in the bank (family not registered) is skipped, not failed.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Callable

from .core import CATEGORIES, CURRENT_SEASON, DATA, ENTITY_TYPES, FIRST_COMPLETE_STATS_SEASON

PLAYER_COLS = ["id", "name", "pos", "from", "to", "fame", "alt"]
SIMPLE_COLS = ["id", "name", "sub", "fame", "alt"]
ENTRY_KEYS = ["id", "shard", "family", "category", "entityType", "difficulty", "quality", "n"]
QUESTION_KEYS = ["id", "prompt", "note", "family", "category", "entityType", "difficulty", "quality", "answers"]
FILES = {"player": "players", "team": "teams", "coach": "coaches", "college": "colleges",
         "season": "seasons", "superbowl": "superbowls"}
QID = re.compile(r"[a-z0-9][a-z0-9:._-]*")


class Report:
    def __init__(self) -> None:
        self.errors: list[str] = []
        self.skipped: list[str] = []
        self.passed = 0

    def fail(self, msg: str) -> None:
        if len(self.errors) < 200:
            self.errors.append(msg)
        elif len(self.errors) == 200:
            self.errors.append("... more errors suppressed")

    def check(self, cond: bool, msg: str) -> bool:
        if not cond:
            self.fail(msg)
        return cond


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _load(path: Path, rep: Report) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        rep.fail(f"missing {path}")
    except json.JSONDecodeError as e:
        rep.fail(f"{path}: invalid JSON ({e})")
    return None


# ---------------------------------------------------------------------------
# Universe files
# ---------------------------------------------------------------------------


def check_universe(path: Path, kind: str, rep: Report) -> dict[str, list[Any]]:
    data = _load(path, rep)
    if data is None:
        return {}
    cols = PLAYER_COLS if kind == "player" else SIMPLE_COLS
    if not rep.check(isinstance(data, dict) and sorted(data) == ["cols", "rows", "version"],
                     f"{path.name}: keys must be version, cols, rows"):
        return {}
    rep.check(isinstance(data["version"], str) and data["version"], f"{path.name}: version")
    rep.check(data["cols"] == cols, f"{path.name}: cols {data['cols']} != {cols}")
    rows: dict[str, list[Any]] = {}
    for r in data["rows"]:
        tag = f"{path.name} row {r[:2] if isinstance(r, list) else r!r}"
        if not rep.check(isinstance(r, list) and len(r) == len(cols), f"{tag}: needs {len(cols)} columns"):
            continue
        ident, name = r[0], r[1]
        ok = isinstance(ident, str) and ident and isinstance(name, str) and name.strip() == name and name
        rep.check(ok, f"{tag}: id and name must be non-empty strings")
        rep.check(ident not in rows, f"{tag}: duplicate id")
        rep.check("," not in name and "  " not in name, f"{tag}: unclean display name {name!r}")
        fame = r[5] if kind == "player" else r[3]
        rep.check(_is_int(fame) and 0 <= fame <= 99, f"{tag}: fame {fame!r} not 0-99")
        alt = r[-1]
        rep.check(isinstance(alt, list) and all(isinstance(a, str) and a for a in alt), f"{tag}: alt")
        if kind == "player":
            rep.check(isinstance(r[2], str), f"{tag}: pos")
            rep.check(_is_int(r[3]) and _is_int(r[4]) and 1900 < r[3] <= r[4] < 2100, f"{tag}: from/to {r[3:5]}")
            rep.check(ident.startswith("x-") or re.fullmatch(r"[0-9]+|[A-Z]{3}[0-9]{6}", ident) is not None,
                      f"{tag}: unexpected player id format")
        else:
            rep.check(isinstance(r[2], str), f"{tag}: sub")
        rows[ident] = r
    return rows


# ---------------------------------------------------------------------------
# Bank
# ---------------------------------------------------------------------------


def check_bank(out: Path, universes: dict[str, dict[str, list[Any]]], rep: Report) -> dict[str, dict[str, Any]]:
    bank = out / "bank"
    man = _load(bank / "manifest.json", rep)
    if man is None:
        return {}
    if not rep.check(isinstance(man, dict) and sorted(man) == ["generatedAt", "questions", "shardCount", "version"],
                     "manifest: keys must be version, generatedAt, shardCount, questions"):
        return {}
    rep.check(isinstance(man["version"], str) and man["version"], "manifest: version")
    rep.check(isinstance(man["generatedAt"], str)
              and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?Z", man["generatedAt"]) is not None,
              "manifest: generatedAt must be an ISO UTC timestamp")
    count = man["shardCount"]
    if not rep.check(_is_int(count) and count >= 1, "manifest: shardCount"):
        return {}
    entries: dict[str, dict[str, Any]] = {}
    for e in man["questions"]:
        if not rep.check(isinstance(e, dict) and list(e) == ENTRY_KEYS,
                         f"manifest entry {e.get('id') if isinstance(e, dict) else e!r}: keys must be {ENTRY_KEYS} "
                         "(nothing else, so no answers leak)"):
            continue
        rep.check(e["id"] not in entries, f"manifest: duplicate id {e['id']}")
        rep.check(_is_int(e["shard"]) and 0 <= e["shard"] < count, f"manifest {e['id']}: shard {e['shard']}")
        entries[e["id"]] = e
    rep.check(list(entries) == sorted(entries), "manifest: questions not sorted by id")

    on_disk = sorted((bank / "shards").glob("*.json"))
    rep.check([p.name for p in on_disk] == sorted(f"{i}.json" for i in range(count)),
              f"shards on disk {[p.name for p in on_disk]} != 0..{count - 1}")
    questions: dict[str, dict[str, Any]] = {}
    for n in range(count):
        shard = _load(bank / "shards" / f"{n}.json", rep)
        if shard is None:
            continue
        if not rep.check(isinstance(shard, dict) and list(shard) == ["questions"], f"shard {n}: keys"):
            continue
        for q in shard["questions"]:
            qid = q.get("id") if isinstance(q, dict) else None
            if not rep.check(isinstance(q, dict) and list(q) == QUESTION_KEYS, f"shard {n} {qid}: keys must be {QUESTION_KEYS}"):
                continue
            rep.check(qid not in questions, f"question {qid} appears in two shards")
            check_question(q, universes, rep)
            questions[qid] = q
            e = entries.get(qid)
            if rep.check(e is not None, f"question {qid} (shard {n}) missing from manifest") and e:
                rep.check(e["shard"] == n, f"manifest {qid}: shard {e['shard']} but found in {n}")
                for k in ("family", "category", "entityType", "difficulty", "quality"):
                    rep.check(e[k] == q[k], f"manifest {qid}: {k} {e[k]!r} != {q[k]!r}")
                rep.check(e["n"] == len(q["answers"]), f"manifest {qid}: n {e['n']} != {len(q['answers'])}")
    for qid in entries:
        rep.check(qid in questions, f"manifest {qid}: not in any shard")
    return questions


def check_question(q: dict[str, Any], universes: dict[str, dict[str, list[Any]]], rep: Report) -> None:
    qid = q["id"]
    rep.check(isinstance(qid, str) and QID.fullmatch(qid) is not None, f"{qid}: bad id")
    rep.check(isinstance(q["prompt"], str) and q["prompt"].strip() and q["prompt"][-1] in ".?",
              f"{qid}: prompt must be a sentence")
    rep.check(isinstance(q["note"], str), f"{qid}: note")
    rep.check(isinstance(q["family"], str) and q["family"], f"{qid}: family")
    rep.check(q["category"] in CATEGORIES, f"{qid}: category {q['category']!r}")
    rep.check(q["entityType"] in ENTITY_TYPES, f"{qid}: entityType {q['entityType']!r}")
    rep.check(q["difficulty"] in (1, 2, 3, 4, 5) and _is_int(q["difficulty"]), f"{qid}: difficulty")
    rep.check(_is_int(q["quality"]) and 0 <= q["quality"] <= 100, f"{qid}: quality")
    ans = q["answers"]
    if not rep.check(isinstance(ans, list) and 5 <= len(ans) <= 1500, f"{qid}: needs 5-1500 answers"):
        return
    uni = universes.get(q["entityType"])
    rep.check(uni is not None, f"{qid}: no {q['entityType']} universe file")
    seen: set[str] = set()
    total = 0
    prev = None
    for a in ans:
        if not rep.check(isinstance(a, list) and len(a) == 3 and isinstance(a[0], str) and _is_int(a[1])
                         and isinstance(a[2], str), f"{qid}: answer {a!r} must be [id, int, str]"):
            return
        ident, prior, _ = a
        rep.check(ident not in seen, f"{qid}: duplicate answer {ident}")
        seen.add(ident)
        rep.check(prior >= 1, f"{qid}: prior {prior} < 1 for {ident}")
        if prev is not None:
            rep.check(prior <= prev, f"{qid}: answers not sorted by prior at {ident}")
        prev = prior
        total += prior
        if uni is not None:
            rep.check(ident in uni, f"{qid}: answer {ident} not in {FILES[q['entityType']]}.json")
    rep.check(abs(total - 1_000_000) <= len(ans), f"{qid}: priors sum to {total}")


# ---------------------------------------------------------------------------
# Ground truth spot checks
# ---------------------------------------------------------------------------

# (question id, must include, must exclude). Skipped when the question is not in the bank.
PEYTON, BRADY, BURROW, CAM, ELI, BO = "10346", "19596", "36442", "27939", "22803", "JAC631960"
DAK, ROMO, AIKMAN, GRONK, MOSS, EDELMAN = "33077", "21678", "104", "27656", "11754", "27150"
WELKER, RODGERS, FAVRE, BLEDSOE, COVERT = "22427", "23459", "5106", "1361", "3550"
WARNER = "17200"
MEMBERSHIP: list[tuple[str, list[str], list[str]]] = [
    ("first-overall-picks", [PEYTON, BURROW, CAM, ELI, BO, AIKMAN, BLEDSOE], [BRADY, RODGERS, FAVRE]),
    ("team-top10-picks:cin", [BURROW], [PEYTON]),
    ("team-top10-picks:chi", [COVERT], [BRADY]),
    ("team-top10-picks:ne", [BLEDSOE], [BRADY]),
    ("qb-started-for:dal", [DAK, ROMO, AIKMAN], [BRADY, PEYTON]),
    ("qb-started-for:ne", [BRADY, BLEDSOE], [PEYTON, DAK]),
    ("qb-started-for:gb", [RODGERS, FAVRE], [BRADY]),
    ("qb-starts:dal", [DAK, ROMO], [BRADY]),
    ("td-from-qb:19596", [GRONK, MOSS, EDELMAN, WELKER], [BRADY, PEYTON]),
    # stats are scoped from 2001 (1999-2000 miss whole games): Warner's 1999 is out of scope
    ("season-feat:pass-td:40", [PEYTON, BRADY, RODGERS], [WARNER]),
    ("season-playoff-teams:2007", ["NE", "NYG", "GB", "IND"], ["MIA"]),
    ("season-playoff-teams:2019", ["KC", "SF", "BAL"], ["PIT"]),
    # team, season, Super Bowl and coach answers
    ("sb-teams:won", ["NE", "PIT", "KC", "NYJ", "NO", "IND", "LV", "SEA"], ["MIN", "BUF", "CLE", "DET"]),
    ("sb-teams:never-won", ["MIN", "BUF", "CLE", "DET", "JAX", "HOU", "CIN", "ATL", "CAR", "TEN", "LAC", "ARI"],
     ["NE", "SEA", "NO"]),
    ("sb-games:margin-3", ["sb-5", "sb-25", "sb-36", "sb-42", "sb-58"], ["sb-51", "sb-20", "sb-49"]),
    ("sb-games:played:ne", ["sb-20", "sb-31", "sb-36", "sb-51", "sb-60"], ["sb-50", "sb-54"]),
    ("sb-games:qb:19596", ["sb-36", "sb-42", "sb-55"], ["sb-20", "sb-31", "sb-60"]),
    ("sb-seasons:played:ne", ["1985", "1996", "2001", "2007", "2016", "2025"], ["2000", "2019"]),
    ("sb-coaches:won", ["bill-belichick", "vince-lombardi", "chuck-noll", "andy-reid", "mike-macdonald"],
     ["bud-grant", "marv-levy", "dan-reeves", "kyle-shanahan"]),
    ("team-playoff-seasons:ne", ["2001", "2018", "2025"], ["2000", "2002", "2008", "2020"]),
    ("player-teams:23682", ["LA", "CIN", "BUF", "TEN", "HOU", "NYJ", "TB", "MIA", "WAS"], ["NE", "DAL"]),
    ("draft-teams:pick1:since2000", ["CLE", "CIN", "HOU", "LA", "CAR", "JAX", "CHI"], ["NE", "PIT", "GB"]),
    ("league-seasons:rush-yds:1800", ["2003", "2009", "2012", "2020", "2024"], ["2010", "2015"]),
    ("draft-years:qb-1-2:since1980", ["1998", "2012", "2021", "2024"], ["2018", "2020"]),
    ("player-seasons:pass-yds:4500:19596", ["2007", "2011", "2021"], ["2008", "2016"]),
    ("qb-playoff-opponents:lost-to:19596", ["DEN", "NYG", "BAL", "NYJ", "PHI", "TEN", "LA", "DAL", "IND"], ["KC", "PIT"]),
]
# (question id, top answer must be one of these): priors must put the household names first
TOP_ANSWER: list[tuple[str, list[str]]] = [
    ("qb-started-for:dal", [DAK, ROMO, AIKMAN]),
    ("qb-started-for:ne", [BRADY]),
    ("first-overall-picks", [PEYTON, CAM, ELI, BURROW, AIKMAN, "33106"]),
]
# (question id, SQL returning the exact answer set) for families whose definition is one query
EXACT: list[tuple[str, str]] = [
    ("first-overall-picks", "SELECT pid FROM draft WHERE pick = 1 AND pid IS NOT NULL"),
    ("team-top10-picks:chi", "SELECT pid FROM draft WHERE pick <= 10 AND fr = 'CHI' AND pid IS NOT NULL"),
    ("season-playoff-teams:2015", "SELECT home_fr FROM games WHERE season = 2015 AND game_type <> 'REG' "
                                  "UNION SELECT away_fr FROM games WHERE season = 2015 AND game_type <> 'REG'"),
    ("season-feat:pass-td:40", "SELECT pid FROM stats_season WHERE pid IS NOT NULL AND passing_tds >= 40 "
                               f"AND season >= {FIRST_COMPLETE_STATS_SEASON}"),
    ("draft-teams:pick1:since2000", "SELECT DISTINCT fr FROM draft WHERE pick = 1 AND season >= 2000"),
    ("team-playoff-seasons:kc", "SELECT DISTINCT CAST(season AS VARCHAR) FROM games WHERE game_type <> 'REG' "
                                f"AND season < {CURRENT_SEASON} AND 'KC' IN (home_fr, away_fr)"),
    ("draft-years:qb-first:since1980", "SELECT CAST(season AS VARCHAR) FROM draft WHERE pick = 1 AND pos = 'QB'"),
]
UNIVERSE_ROWS: list[tuple[str, str, list[Any]]] = [
    ("player", BRADY, ["Tom Brady", "QB", 2000, 2022]),
    ("player", PEYTON, ["Peyton Manning", "QB", 1998, 2015]),
    ("player", "36441", ["Kenneth Murray Jr."]),  # source has "Kenneth Murray, Jr."
    ("team", "NE", ["New England Patriots", "AFC East"]),
    ("team", "LV", ["Las Vegas Raiders", "AFC West"]),
    ("season", "2016", ["2016", "2016 season · Super Bowl LI"]),
    ("season", "1958", ["1958", "1958 season"]),
    ("superbowl", "sb-51", ["Super Bowl LI", "Feb 5, 2017 · Patriots 34, Falcons 28 (OT)"]),
    ("superbowl", "sb-50", ["Super Bowl 50", "Feb 7, 2016 · Broncos 24, Panthers 10"]),
    ("coach", "vince-lombardi", ["Vince Lombardi", "Head coach, Super Bowls I, II (Packers)"]),
]


def spot_checks(questions: dict[str, dict[str, Any]], universes: dict[str, dict[str, list[Any]]],
                rep: Report, ctx=None) -> None:
    def run(name: str, qid: str, fn: Callable[[dict[str, Any]], None]) -> None:
        q = questions.get(qid)
        if q is None:
            rep.skipped.append(f"{name} {qid}")
            return
        before = len(rep.errors)
        fn(q)
        rep.passed += len(rep.errors) == before

    for qid, inc, exc in MEMBERSHIP:
        def mem(q, inc=inc, exc=exc, qid=qid):
            ids = {a[0] for a in q["answers"]}
            for i in inc:
                rep.check(i in ids, f"spot check {qid}: {i} should be an answer")
            for i in exc:
                rep.check(i not in ids, f"spot check {qid}: {i} must not be an answer")
        run("membership", qid, mem)
    for qid, tops in TOP_ANSWER:
        run("top answer", qid, lambda q, tops=tops, qid=qid: rep.check(
            q["answers"][0][0] in tops, f"spot check {qid}: top prior is {q['answers'][0][0]}, expected one of {tops}"))
    if ctx is not None:
        for qid, sql in EXACT:
            def exact(q, sql=sql, qid=qid):
                want = {r[0] for r in ctx.con.execute(sql).fetchall()}
                got = {a[0] for a in q["answers"]}
                rep.check(got == want, f"spot check {qid}: answer set differs from database "
                                       f"(missing {sorted(want - got)[:5]}, extra {sorted(got - want)[:5]})")
            run("exact", qid, exact)
    else:
        rep.skipped.extend(f"exact {qid} (no db)" for qid, _ in EXACT)
    for kind, ident, want in UNIVERSE_ROWS:
        rows = universes.get(kind, {})
        r = rows.get(ident)
        if rep.check(r is not None, f"universe {kind} {ident} missing"):
            rep.check(r[1:1 + len(want)] == want, f"universe {kind} {ident}: {r[1:1 + len(want)]} != {want}")
            rep.passed += 1


# ---------------------------------------------------------------------------


def validate(out: Path = DATA, ctx=None, use_db: bool = True, quiet: bool = False) -> int:
    rep = Report()
    universes: dict[str, dict[str, list[Any]]] = {}
    uni_dir = out / "universe"
    for kind, name in FILES.items():
        path = uni_dir / f"{name}.json"
        if path.exists() or kind in ("player", "team", "season", "superbowl"):
            universes[kind] = check_universe(path, kind, rep)
    versions = set()
    for name in FILES.values():
        p = uni_dir / f"{name}.json"
        if p.exists():
            try:
                versions.add(json.loads(p.read_text(encoding="utf-8")).get("version"))
            except (json.JSONDecodeError, AttributeError):
                pass
    questions = check_bank(out, universes, rep)
    try:
        versions.add(json.loads((out / "bank" / "manifest.json").read_text(encoding="utf-8")).get("version"))
    except (OSError, json.JSONDecodeError, AttributeError):
        pass
    rep.check(len(versions) <= 1, f"bank and universe versions differ: {sorted(map(str, versions))}")
    if use_db and ctx is None:
        try:
            from .core import make_ctx
            ctx = make_ctx()
        except BaseException as e:  # noqa: BLE001 - the database is optional here
            rep.skipped.append(f"database unavailable ({e})")
    spot_checks(questions, universes, rep, ctx if use_db else None)

    if not quiet:
        print(f"\nvalidation: {len(questions)} questions, "
              + ", ".join(f"{len(v)} {FILES[k]}" for k, v in universes.items())
              + f"; spot checks passed {rep.passed}, skipped {len(rep.skipped)}")
        for s in rep.skipped:
            print(f"  skipped: {s}")
        for e in rep.errors:
            print(f"  FAIL: {e}")
        print("validation " + ("FAILED" if rep.errors else "passed"))
    return 1 if rep.errors else 0


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=DATA)
    ap.add_argument("--no-db", action="store_true")
    args = ap.parse_args()
    sys.exit(validate(args.out, use_db=not args.no_db))


if __name__ == "__main__":
    main()

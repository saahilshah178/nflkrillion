"""Build the question bank and the entity universe from every registered family.

    python -m nflq.build                      # all families -> data/bank, data/universe
    python -m nflq.build --only qb-started-for first-overall-picks
    python -m nflq.build --out /tmp/golong    # write somewhere else (tests)
    python -m nflq.build --skip-broken        # drop a family that raises instead of failing

Stages: universes (players + legends, teams, coaches, colleges, Super Bowls, each with fame z) ->
run families -> hard checks -> priors -> difficulty / quality -> duplicate ids (error) and
identical answer sets (keep the better question) -> shards + manifest -> validation.

Output is deterministic: the same database, families and fame files give byte-identical
files. `version` is a hash of the content; `generatedAt` only changes when the content does.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
import time
import traceback
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import priors as pr
from . import quality as ql
from .core import DATA, QuestionDraft, load_families, make_ctx
from .universe import FILE_NAMES, Universe, build_universes, universe_file

SHARD_TARGET = 140  # max questions per shard; large banks land at ~100-140


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def dumps(obj: Any) -> str:
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False)


@dataclass
class Built:
    q: dict[str, Any]  # BankQuestion
    reasons: list[str]  # quality adjustments
    famous: float
    deep: int
    top_share: float
    answer_set: frozenset[str]
    anchor: str | None = None


# ---------------------------------------------------------------------------
# Per-question processing
# ---------------------------------------------------------------------------


def check_draft(d: QuestionDraft, universes: dict[str, Universe]) -> str | None:
    """Reason to reject the draft, or None."""
    if not (d.prompt or "").strip():
        return "empty prompt"
    n = len(d.answers)
    if n < ql.MIN_ANSWERS:
        return f"{n} answers (< {ql.MIN_ANSWERS})"
    if n > ql.MAX_ANSWERS:
        return f"{n} answers (> {ql.MAX_ANSWERS})"
    ids = [a.id for a in d.answers]
    dup = sorted(k for k, c in Counter(ids).items() if c > 1)
    if dup:
        return f"duplicate answer ids {dup[:5]}"
    u = universes.get(d.entity_type)
    if u is None:
        return f"no {d.entity_type} universe (module missing)"
    known = u.ids
    unknown = sorted(i for i in ids if i not in known)
    if unknown:
        return f"{len(unknown)} unknown {d.entity_type} ids {unknown[:5]}"
    if d.anchor is not None and ("player" not in universes or d.anchor not in universes["player"].ids):
        return f"unknown anchor player {d.anchor}"
    return None


def build_question(d: QuestionDraft, u: Universe, anchor_z: float | None = None) -> Built:
    """Priors, difficulty and quality for one checked draft. Answers are weighted by playing fame
    (`FameTable.prior_z`); `anchor_z` is the whole-person fame of the draft's anchor player."""
    ids = [a.id for a in d.answers]
    zs = [u.fame.prior_z(i) for i in ids]
    sal = [pr.clamp_salience(a.salience) for a in d.answers]
    ppm = pr.priors(zs, sal)
    order = sorted(range(len(ids)), key=lambda k: (-ppm[k], ids[k]))
    answers = [[ids[k], ppm[k], str(d.answers[k].detail or "")] for k in order]
    shares = [ppm[k] / 1_000_000 for k in order]
    sh = ql.shape([zs[k] for k in order], [sal[k] for k in order], shares, anchor_z)
    qual, reasons = ql.quality(int(d.base_quality), sh, small=d.entity_type in ql.SMALL_UNIVERSES)
    q = {
        "id": d.id,
        "prompt": d.prompt.strip(),
        "note": (d.note or "").strip(),
        "family": d.family,
        "category": d.category,
        "entityType": d.entity_type,
        "difficulty": ql.difficulty(sh, d.entity_type),
        "quality": qual,
        "answers": answers,
        "hailMary": ql.hail_mary(d.id, [a[0] for a in answers], shares),
    }
    return Built(q, reasons, sh.famous, sh.deep, sh.top_share, frozenset(ids), d.anchor)


# ---------------------------------------------------------------------------
# Families
# ---------------------------------------------------------------------------


def run_all(ctx, only: list[str] | None, skip_broken: bool) -> tuple[list[QuestionDraft], list[str]]:
    fams = load_families()
    keys = only or sorted(fams)
    missing = [k for k in keys if k not in fams]
    if missing:
        raise SystemExit(f"unknown families: {missing}. Known: {sorted(fams)}")
    drafts: list[QuestionDraft] = []
    errors: list[str] = []
    for key in keys:
        t0 = time.time()
        try:
            got = list(fams[key](ctx))
        except Exception:
            msg = f"family {key} raised:\n{traceback.format_exc()}"
            if not skip_broken:
                errors.append(msg)
            log(msg)
            continue
        for d in got:
            if d.family != key:
                log(f"note: {d.id} registered under {key} but says family={d.family!r}")
        log(f"  {key:<32} {len(got):>5} drafts  {time.time() - t0:5.1f}s")
        drafts.extend(got)
    return drafts, errors


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------


def shard_plan(ids: list[str]) -> tuple[int, dict[str, int]]:
    """Contiguous chunks of the sorted ids, as even as possible, ~SHARD_TARGET each."""
    ids = sorted(ids)
    count = max(1, math.ceil(len(ids) / SHARD_TARGET))
    per = max(1, math.ceil(len(ids) / count))
    return count, {qid: i // per for i, qid in enumerate(ids)}


def _content_version(parts: list[str]) -> str:
    h = hashlib.sha256()
    for p in parts:
        h.update(p.encode())
        h.update(b"\0")
    return "b" + h.hexdigest()[:12]


def _previous_manifest(bank_dir: Path) -> dict[str, Any] | None:
    try:
        return json.loads((bank_dir / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _previous_hail_marys(bank_dir: Path) -> dict[str, str]:
    """question id -> Hail Mary answer of the bank already in `bank_dir` (empty when there is none)."""
    manifest = _previous_manifest(bank_dir)
    out: dict[str, str] = {}
    for n in range(int((manifest or {}).get("shardCount", 0))):
        try:
            shard = json.loads((bank_dir / "shards" / f"{n}.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        for q in shard.get("questions", []):
            if isinstance(q.get("hailMary"), str):
                out[q["id"]] = q["hailMary"]
    return out


def keep_hail_marys(questions: list[dict[str, Any]], previous: dict[str, str]) -> int:
    """A question keeps the Hail Mary it had in the previous build while that is still one of its
    answers, so a rebuild never moves it under players' feet. Returns how many were kept."""
    kept = 0
    for q in questions:
        old = previous.get(q["id"])
        if q["hailMary"] is not None and old is not None and old != q["hailMary"] \
                and any(a[0] == old for a in q["answers"]):
            q["hailMary"] = old
            kept += 1
    return kept


def _previous_prompts(bank_dir: Path, manifest: dict[str, Any] | None) -> dict[str, str]:
    out: dict[str, str] = {}
    if not manifest:
        return out
    for n in range(int(manifest.get("shardCount", 0))):
        try:
            shard = json.loads((bank_dir / "shards" / f"{n}.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        for q in shard.get("questions", []):
            out[q.get("id")] = q.get("prompt")
    return out


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.read_text(encoding="utf-8") == text:
        return
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def write_outputs(out: Path, questions: list[dict[str, Any]], universes: dict[str, Universe]) -> dict[str, Any]:
    bank_dir, uni_dir = out / "bank", out / "universe"
    shard_count, shard_of = shard_plan([q["id"] for q in questions])
    by_id = {q["id"]: q for q in questions}
    shards: list[list[dict[str, Any]]] = [[] for _ in range(shard_count)]
    for qid in sorted(by_id):
        shards[shard_of[qid]].append(by_id[qid])
    entries = [
        {"id": qid, "shard": shard_of[qid], "family": by_id[qid]["family"], "category": by_id[qid]["category"],
         "entityType": by_id[qid]["entityType"], "difficulty": by_id[qid]["difficulty"],
         "quality": by_id[qid]["quality"], "n": len(by_id[qid]["answers"])}
        for qid in sorted(by_id)
    ]
    shard_text = [dumps({"questions": s}) for s in shards]
    uni_rows = {k: dumps(universes[k].rows) for k in sorted(universes)}
    version = _content_version(shard_text + [dumps(entries)] + [f"{k}={v}" for k, v in uni_rows.items()])

    prev = _previous_manifest(bank_dir)
    if prev and prev.get("version") == version and isinstance(prev.get("generatedAt"), str):
        generated = prev["generatedAt"]
    elif os.environ.get("SOURCE_DATE_EPOCH"):
        generated = datetime.fromtimestamp(int(os.environ["SOURCE_DATE_EPOCH"]), timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ")
    else:
        generated = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # report what changed since the previous build (answer counts are keyed by question id)
    if prev:
        old_prompts = _previous_prompts(bank_dir, prev)
        removed = sorted(set(old_prompts) - set(by_id))
        added = sorted(set(by_id) - set(old_prompts))
        changed = sorted(i for i in set(old_prompts) & set(by_id) if old_prompts[i] != by_id[i]["prompt"])
        log(f"vs previous build: +{len(added)} questions, -{len(removed)} removed, {len(changed)} prompts changed")
        for i in removed[:15]:
            log(f"  removed: {i}")
        for i in changed[:15]:
            log(f"  prompt changed: {i}: {old_prompts[i]!r} -> {by_id[i]['prompt']!r}")

    for n, text in enumerate(shard_text):
        _write(bank_dir / "shards" / f"{n}.json", text)
    for stale in (bank_dir / "shards").glob("*.json"):
        if not stale.stem.isdigit() or int(stale.stem) >= shard_count:
            stale.unlink()
    manifest = {"version": version, "generatedAt": generated, "shardCount": shard_count, "questions": entries}
    _write(bank_dir / "manifest.json", dumps(manifest))
    for key, u in sorted(universes.items()):
        _write(uni_dir / f"{FILE_NAMES[key]}.json", dumps(universe_file(u, version)))
    for key, name in FILE_NAMES.items():
        if key not in universes and (uni_dir / f"{name}.json").exists():
            (uni_dir / f"{name}.json").unlink()
            log(f"removed stale {name}.json (no {key} universe this build)")
    return manifest


# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------


def summary(questions: list[dict[str, Any]], rejected: list[tuple[str, str]], dropped: list[tuple[str, str]]) -> str:
    lines: list[str] = []

    def table(title: str, counter: Counter, order: list | None = None) -> None:
        lines.append(f"\n{title}")
        for k in order or sorted(counter):
            if counter.get(k):
                lines.append(f"  {str(k):<34} {counter[k]:>6}")

    by_fam: dict[str, list[dict]] = defaultdict(list)
    for q in questions:
        by_fam[q["family"]].append(q)
    lines.append("\nfamily                              questions  daily  avg-q  difficulty 1/2/3/4/5")
    for fam in sorted(by_fam):
        qs = by_fam[fam]
        d = Counter(q["difficulty"] for q in qs)
        lines.append(f"  {fam:<34} {len(qs):>6} {sum(q['quality'] >= ql.DAILY_MIN_QUALITY for q in qs):>6} "
                     f"{sum(q['quality'] for q in qs) / len(qs):>6.1f}  "
                     + "/".join(str(d.get(i, 0)) for i in range(1, 6)))
    table("category", Counter(q["category"] for q in questions))
    table("entity type", Counter(q["entityType"] for q in questions))
    table("difficulty", Counter(q["difficulty"] for q in questions), [1, 2, 3, 4, 5])
    bands = ["90-100", "80-89", "70-79", "60-69", "50-59", "<50"]

    def band(v: int) -> str:
        return bands[0] if v >= 90 else bands[1] if v >= 80 else bands[2] if v >= 70 else \
            bands[3] if v >= 60 else bands[4] if v >= 50 else bands[5]

    table("quality", Counter(band(q["quality"]) for q in questions), bands)
    daily = [q for q in questions if q["quality"] >= ql.DAILY_MIN_QUALITY]
    lines.append(f"\nquestions: {len(questions)}   daily-eligible (quality >= {ql.DAILY_MIN_QUALITY}): {len(daily)}   "
                 f"daily by difficulty: " + " ".join(
                     f"{i}:{sum(q['difficulty'] == i for q in daily)}" for i in range(1, 6)))
    lines.append(f"rejected drafts: {len(rejected)}   dropped as identical answer sets: {len(dropped)}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def build(out: Path = DATA, only: list[str] | None = None, skip_broken: bool = False,
          verbose: bool = False, validate: bool = True) -> int:
    t0 = time.time()
    ctx = make_ctx()
    log("universes ...")
    universes = build_universes(ctx)
    for k, u in universes.items():
        log(f"  {k:<8} {len(u.rows):>6} rows ({len(u.fame.measured & u.ids)} with web fame)")
    log("families ...")
    drafts, errors = run_all(ctx, only, skip_broken)

    # duplicate question ids are a build error: production answer counts are keyed by them
    ids = Counter(d.id for d in drafts)
    for qid, c in sorted(ids.items()):
        if c > 1:
            fams = sorted({d.family for d in drafts if d.id == qid})
            errors.append(f"duplicate question id {qid} ({c}x, families {fams})")

    rejected: list[tuple[str, str]] = []
    built: list[Built] = []
    for d in drafts:
        if ids[d.id] > 1:
            continue
        why = check_draft(d, universes)
        if why:
            rejected.append((d.id, why))
            continue
        anchor_z = universes["player"].fame.get(d.anchor) if d.anchor is not None else None
        built.append(build_question(d, universes[d.entity_type], anchor_z))

    # identical answer sets: keep the better question (quality, then id). Among a few dozen teams
    # or Super Bowls two unrelated questions can share an answer set by chance (two quarterbacks
    # who beat the same six teams), so there only questions of one family about the same anchor
    # count as the same question.
    groups: dict[tuple, list[Built]] = defaultdict(list)
    for b in built:
        key: tuple = (b.q["entityType"], b.answer_set)
        if b.q["entityType"] in ql.SMALL_UNIVERSES:
            key += (b.q["family"], b.anchor)
        groups[key].append(b)
    keep: list[Built] = []
    dropped: list[tuple[str, str]] = []
    for g in groups.values():
        g.sort(key=lambda b: (-b.q["quality"], b.q["id"]))
        keep.append(g[0])
        dropped.extend((b.q["id"], f"same answers as {g[0].q['id']}") for b in g[1:])

    short = [qid for qid, why in rejected if why.endswith(f"(< {ql.MIN_ANSWERS})")]
    by_family = Counter(qid.split(":", 1)[0] for qid in short)
    if short:
        log(f"rejected {len(short)} drafts with fewer than {ql.MIN_ANSWERS} answers: "
            + ", ".join(f"{f} {c}" for f, c in sorted(by_family.items())))
    for qid, why in sorted(rejected):
        if verbose or not why.endswith(f"(< {ql.MIN_ANSWERS})"):
            log(f"rejected {qid}: {why}")
    for qid, why in sorted(dropped):
        log(f"dropped {qid}: {why}")
    if verbose:
        for b in sorted(keep, key=lambda b: b.q["id"]):
            log(f"  {b.q['id']:<40} n={len(b.q['answers']):<4} d{b.q['difficulty']} q{b.q['quality']:<3} "
                f"F={b.famous:.1f} D={b.deep} top={b.top_share:.2f} {'; '.join(b.reasons)}")

    if errors:
        for e in errors:
            log(f"ERROR {e}")
        log(f"build failed with {len(errors)} error(s); nothing written")
        return 1
    questions = [b.q for b in sorted(keep, key=lambda b: b.q["id"])]
    kept = keep_hail_marys(questions, _previous_hail_marys(out / "bank"))
    if kept:
        log(f"kept {kept} Hail Mary answer(s) from the previous build")
    if not questions:
        log("no questions survived; nothing written")
        return 1
    manifest = write_outputs(out, questions, universes)
    print(summary(questions, rejected, dropped))
    print(f"\nwrote {out / 'bank'} ({manifest['shardCount']} shards, version {manifest['version']}) and "
          f"{out / 'universe'} in {time.time() - t0:.0f}s")
    if validate:
        from .validate import validate as run_validation

        return run_validation(out, ctx=ctx)
    return 0


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", nargs="*", help="build only these families")
    ap.add_argument("--out", type=Path, default=DATA, help="output root (default: data/)")
    ap.add_argument("--skip-broken", action="store_true", help="drop families that raise instead of failing")
    ap.add_argument("-v", "--verbose", action="store_true", help="log every question's shape and quality")
    ap.add_argument("--no-validate", action="store_true")
    args = ap.parse_args()
    sys.exit(build(args.out, args.only, args.skip_broken, args.verbose, not args.no_validate))


if __name__ == "__main__":
    main()

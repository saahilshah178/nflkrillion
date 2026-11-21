"""NFL Scouting Combine questions, 2000-2026 combines.

Family
  combine-feats   sub-4.35 forties, 35+ bench reps, 42-inch verticals, positional speed ...

Only official combine results (the nflverse/PFR combine table, no pro days),
and only players who went on to play in the NFL (in the player universe).
combine.pid is joined on the PFR id, which is missing for some players who did
play (Brandin Echols, 4.34 in 2021); those rows are looked up by name, combine
year and school. A question whose scope still holds a feat by a player who may
be in the universe but could not be linked is skipped.
"""
from __future__ import annotations

from typing import Any, Callable

from ..colleges import college_id, player_schools
from ..core import Answer, Ctx, QuestionDraft, family
from ..membership import clamp, grp_of

NOTE = "Official NFL Scouting Combine results, 2000-2026 combines; players who went on to play in the NFL."


def combine_rows(ctx: Ctx) -> list[dict[str, Any]]:
    cache = getattr(ctx, "_gl_combine", None)
    if cache is not None:
        return cache
    cache = ctx.q("""
        SELECT season, pid, player_name AS name, pos, school, ht, wt, forty, bench, vertical,
               broad_jump, cone, shuttle
        FROM combine ORDER BY season
    """)
    linked = {r["pid"] for r in cache if r["pid"]}
    for r in cache:
        p = (r["pos"] or "").upper()
        r["grp"] = "OL" if p in ("OL", "OT", "OG") else ("DB" if p == "SAF" else ("DL" if p in ("EDGE", "DL") else grp_of(p)))
        r["unlinked"] = False
        if r["pid"] is None:
            cid = college_id(r["school"])
            near = [c for c in ctx.resolver.candidates(r["name"])
                    if c["pid"] not in linked and c["rookie"] is not None and c["rookie"] != 1974
                    and r["season"] <= c["rookie"] <= r["season"] + 2]
            cands = [c for c in near if not c["college"] or not cid or cid in player_schools(c["college"])]
            if not cands and len(near) == 1 and r["grp"] and grp_of(near[0]["pos"]) == r["grp"]:
                # The combine table has some wrong schools (Chris Colmer "Boise State" for N.C. State):
                # a unique same-name, same-position rookie of that class is the same player.
                cands = near
            if len(cands) == 1:
                r["pid"] = cands[0]["pid"]
                linked.add(r["pid"])
            elif near:
                r["unlinked"] = True
    ctx._gl_combine = cache  # type: ignore[attr-defined]
    return cache


def _ft_in(inches: float) -> str:
    i = int(round(inches))
    return f"{i // 12}'{i % 12}\""


@family("combine-feats")
def combine_feats(ctx: Ctx):
    rows = combine_rows(ctx)

    def emit(qid: str, prompt: str, test: Callable[[dict[str, Any]], bool], detail: Callable[[dict[str, Any]], str],
             sal: Callable[[dict[str, Any]], float], quality: int, note: str = NOTE):
        hits = [r for r in rows if test(r)]
        if any(r["unlinked"] for r in hits):
            return
        best: dict[str, dict[str, Any]] = {}
        for r in hits:
            if r["pid"] and r["pid"] not in best:
                best[r["pid"]] = r
        answers = [Answer(pid, detail(r), sal(r)) for pid, r in best.items()]
        if 8 <= len(answers) <= 800:
            yield QuestionDraft(id=f"combine-feats:{qid}", prompt=prompt, note=note, family="combine-feats",
                                category="draft", answers=answers, base_quality=quality)

    def forty_d(r):
        return f"{r['forty']:.2f} forty, {r['season']}"

    def fast(lim, grp=None):
        return lambda r: r["forty"] is not None and r["forty"] < lim and (grp is None or r["grp"] == grp)

    yield from emit("forty:4.35", "Name a player who ran a 40-yard dash under 4.35 seconds at the NFL Combine since 2000.",
                    fast(4.35), forty_d, lambda r: clamp(1 + (4.35 - r["forty"]) * 12), 82)
    yield from emit("forty:4.30", "Name a player who ran a 40-yard dash of 4.29 or faster at the NFL Combine since 2000.",
                    fast(4.295), forty_d, lambda r: clamp(1 + (4.30 - r["forty"]) * 15), 80)
    for grp, lim, word, q in (("QB", 4.6, "quarterback", 80), ("RB", 4.4, "running back", 70),
                              ("WR", 4.35, "wide receiver", 70), ("TE", 4.55, "tight end", 66),
                              ("OL", 5.0, "offensive lineman", 66), ("DL", 4.7, "defensive lineman", 64),
                              ("LB", 4.5, "linebacker", 64), ("DB", 4.35, "defensive back", 64)):
        art = "an" if word[0] in "aeiou" else "a"
        shown = f"{lim:.2f}"
        shown = shown[:-1] if shown.endswith("0") else shown  # 5.00 -> 5.0, 4.35 stays
        yield from emit(f"forty:{grp.lower()}:{lim:.2f}",
                        f"Name {art} {word} who ran a 40-yard dash under {shown} seconds at the NFL Combine since 2000.",
                        fast(lim, grp), forty_d, lambda r, lim=lim: clamp(1 + (lim - r["forty"]) * 10), q,
                        NOTE + " Position as listed at the combine.")
    yield from emit("bench:35", "Name a player who did 35 or more bench-press reps at the NFL Combine since 2000.",
                    lambda r: (r["bench"] or 0) >= 35, lambda r: f"{r['bench']} reps, {r['season']}",
                    lambda r: clamp(1 + (r["bench"] - 35) * 0.25), 74, NOTE + " 225-pound bench press.")
    yield from emit("bench:38", "Name a player who did 38 or more bench-press reps at the NFL Combine since 2000.",
                    lambda r: (r["bench"] or 0) >= 38, lambda r: f"{r['bench']} reps, {r['season']}",
                    lambda r: clamp(1 + (r["bench"] - 38) * 0.3), 72, NOTE + " 225-pound bench press.")
    yield from emit("vertical:42", "Name a player who had a vertical jump of 42 inches or more at the NFL Combine since 2000.",
                    lambda r: (r["vertical"] or 0) >= 42, lambda r: f"{r['vertical']:g}\" vertical, {r['season']}",
                    lambda r: clamp(1 + (r["vertical"] - 42) * 0.4), 72)
    yield from emit("broad:132", "Name a player who broad-jumped 11 feet or more at the NFL Combine since 2000.",
                    lambda r: (r["broad_jump"] or 0) >= 132,
                    lambda r: f"{_ft_in(r['broad_jump'])} broad jump, {r['season']}",
                    lambda r: clamp(1 + (r["broad_jump"] - 132) * 0.2), 70)
    yield from emit("cone:6.6", "Name a player who ran the three-cone drill in under 6.6 seconds at the NFL Combine since 2000.",
                    lambda r: r["cone"] is not None and r["cone"] < 6.6,
                    lambda r: f"{r['cone']:.2f} three-cone, {r['season']}",
                    lambda r: clamp(1 + (6.6 - r["cone"]) * 8), 60)
    yield from emit("weight:340", "Name a player who weighed in at 340 pounds or more at the NFL Combine since 2000.",
                    lambda r: (r["wt"] or 0) >= 340, lambda r: f"{r['wt']} lbs, {r['season']}",
                    lambda r: clamp(1 + (r["wt"] - 340) * 0.05), 64)

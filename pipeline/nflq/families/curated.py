"""Curated all-time lists (awards, honors, milestones) researched from published sources.

Data lives in pipeline/curated/lists/*.json; players who retired before the
players table starts (1974) live in pipeline/curated/legends.json.
"""
from __future__ import annotations

import json
from pathlib import Path

from ..core import Answer, Ctx, QuestionDraft, family, norm_name

CURATED_DIR = Path(__file__).resolve().parents[2] / "curated"
LISTS_DIR = CURATED_DIR / "lists"
LEGENDS_PATH = CURATED_DIR / "legends.json"


def load_legends() -> list[dict]:
    return json.loads(LEGENDS_PATH.read_text()) if LEGENDS_PATH.exists() else []


def _legend_index(legends: list[dict]) -> dict[str, list[dict]]:
    idx: dict[str, list[dict]] = {}
    for lg in legends:
        idx.setdefault(norm_name(lg["name"]), []).append(lg)
    return idx


def resolve_entry(ctx: Ctx, legends: dict[str, list[dict]], list_id: str, entry: dict) -> str:
    name = entry["name"]
    where = f"curated list '{list_id}', entry '{name}'"
    if entry.get("id"):  # explicit override (a pid or legend id)
        return entry["id"]
    year = entry.get("year")
    lg = legends.get(norm_name(name), [])
    if len(lg) > 1 and entry.get("pos"):
        lg = [x for x in lg if x.get("pos") == entry["pos"]] or lg
    if year is not None:
        # A legend whose career covers the hinted season wins over a same-name modern player.
        lg_year = [x for x in lg if x["from"] <= year <= x["to"]]
        if len(lg_year) == 1:
            return lg_year[0]["id"]
    pid = ctx.resolver.find(name, pos=entry.get("pos"), year=year, college=entry.get("college"))
    if pid:
        if year is not None and not _covers(ctx.players[pid], year):
            # Resolver.find falls back to any same-name player when the year matches nobody.
            p = ctx.players[pid]
            raise ValueError(f"{where}: only match is {pid} ({p['pos']} {p['rookie']}-{p['last']}), "
                             f"whose career does not include {year}; add a legend or fix the year hint")
        return pid
    cands = ctx.resolver.candidates(name)
    if len(cands) > 1:
        opts = ", ".join(f"{c['pid']} ({c['pos']} {c['rookie']}-{c['last']})" for c in cands)
        raise ValueError(f"{where}: ambiguous among {opts}; fix pos/year hints")
    if len(lg) == 1:
        return lg[0]["id"]
    if len(lg) > 1:
        raise ValueError(f"{where}: ambiguous among legends {[x['id'] for x in lg]}")
    raise ValueError(f"{where}: not found in players table or legends.json")


def _covers(player: dict, year: int) -> bool:
    """Whether a players-table career includes `year` (rookie 1974 means 1974 or earlier)."""
    first = -10_000 if player["rookie"] == 1974 else player["rookie"]
    return first <= year <= player["last"]


def load_list_files() -> list[dict]:
    return [json.loads(p.read_text()) for p in sorted(LISTS_DIR.glob("*.json"))]


def build_draft(ctx: Ctx, spec: dict, legends: dict[str, list[dict]]) -> QuestionDraft:
    answers: list[Answer] = []
    seen: dict[str, str] = {}
    for entry in spec["answers"]:
        aid = resolve_entry(ctx, legends, spec["id"], entry)
        if aid in seen:
            raise ValueError(f"curated list '{spec['id']}': '{entry['name']}' duplicates '{seen[aid]}' (id {aid})")
        seen[aid] = entry["name"]
        answers.append(Answer(aid, entry.get("detail", ""), float(entry.get("salience", 1.0))))
    return QuestionDraft(
        id=f"curated:{spec['id']}",
        prompt=spec["prompt"],
        note=spec.get("note", ""),
        family="curated",
        category=spec["category"],
        answers=answers,
        entity_type="player",
        base_quality=int(spec.get("base_quality", 80)),
    )


@family("curated")
def curated(ctx: Ctx):
    legends = _legend_index(load_legends())
    for spec in load_list_files():
        yield build_draft(ctx, spec, legends)

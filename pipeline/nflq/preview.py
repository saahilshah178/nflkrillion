"""Print the questions a family generates.

    python -m nflq.preview first-overall-picks        # one family
    python -m nflq.preview first-overall-picks -n 40  # show more answers
    python -m nflq.preview --list                     # every registered family
"""
from __future__ import annotations

import argparse

from .core import load_families, make_ctx


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("family", nargs="*")
    ap.add_argument("-n", type=int, default=12, help="answers to show per question")
    ap.add_argument("--max", type=int, default=8, help="questions to show per family")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()
    fams = load_families()
    if args.list or not args.family:
        print("\n".join(sorted(fams)))
        return
    ctx = make_ctx()
    for key in args.family:
        drafts = list(fams[key](ctx))
        print(f"== {key}: {len(drafts)} question(s)")
        for d in drafts[: args.max]:
            print(f"\n[{d.id}] {d.prompt}\n  note: {d.note or '-'} | {d.category} | {d.entity_type} | "
                  f"base_quality {d.base_quality} | {len(d.answers)} answers")
            top = sorted(d.answers, key=lambda a: -a.salience)[: args.n]
            for a in top:
                name = ctx.players[a.id]["name"] if d.entity_type == "player" and a.id in ctx.players else a.id
                print(f"    {name:<28} {a.detail:<34} salience {a.salience:.2f}")


if __name__ == "__main__":
    main()

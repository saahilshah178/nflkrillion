"""Top-of-the-draft questions. Also the reference example for writing a family."""
from __future__ import annotations

from ..core import Answer, Ctx, QuestionDraft, family
from ..teams import team_nick


@family("first-overall-picks")
def first_overall(ctx: Ctx):
    rows = ctx.q(
        "SELECT pid, season, fr FROM draft WHERE pick = 1 AND pid IS NOT NULL ORDER BY season"
    )
    yield QuestionDraft(
        id="first-overall-picks",
        prompt="Name a player taken first overall in the NFL Draft since 1980.",
        note="1980-2026 drafts",
        family="first-overall-picks",
        category="draft",
        answers=[Answer(r["pid"], f"{r['season']}, {team_nick(r['fr'])}") for r in rows],
        base_quality=92,
    )

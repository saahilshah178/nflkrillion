"""Head coach questions (entity type "coach"), 1999-2026.

Coach attribution per game comes from nflq.coaches (games.csv home_coach /
away_coach with spelling fixes, the two Jim Moras split, and missing interim
coaches patched in). Interim head coaches count as head coaches.
"""
from __future__ import annotations

from collections import defaultdict

from ..coaches import coach_names
from ..core import Answer, Ctx, QuestionDraft, family
from ..teams import team_nick
from ._common import FRANCHISES, LAST_FULL_SEASON, ensure, plural, sal, sb_name, span

ALL_NOTE = "Regular season and playoffs, 1999-2026; interim head coaches count"
PO_NOTE = f"Playoffs after the 1999-{LAST_FULL_SEASON} seasons; interim head coaches count"


def _rows(ctx: Ctx, where: str = "TRUE") -> list[dict]:
    ensure(ctx, "x_starts")
    return ctx.q(f"SELECT fr, opp, season, game_type, playoff, res, coach, opp_coach FROM x_starts WHERE {where} ORDER BY gameday")


def _by(rows: list[dict], key: str = "coach") -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        if r[key]:
            out[r[key]].append(r)
    return out


def _wl(rs: list[dict]) -> str:
    w = sum(r["res"] == "W" for r in rs)
    l = sum(r["res"] == "L" for r in rs)
    t = sum(r["res"] == "T" for r in rs)
    return f"{w}-{l}" + (f"-{t}" if t else "")


@family("coach-of")
def coach_of(ctx: Ctx):
    rows = _rows(ctx)
    by_team: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_team[r["fr"]].append(r)
    for fr in FRANCHISES:
        by = _by(by_team[fr])
        yield QuestionDraft(
            id=f"coach-of:{fr.lower()}",
            prompt=f"Name a head coach of the {team_nick(fr)} since 1999.",
            note=ALL_NOTE,
            family="coach-of",
            category="coaches",
            entity_type="coach",
            answers=[Answer(c, f"{span(rs[0]['season'], rs[-1]['season'])}, {_wl(rs)}", sal(len(rs), 48, lo=0.35))
                     for c, rs in by.items()],
            base_quality=86,
        )


@family("coach-playoffs")
def coach_playoffs(ctx: Ctx):
    rows = _rows(ctx, "playoff")
    specs = [
        ("coached", lambda r: True, "Name a head coach who coached a playoff game since the 1999 season.", 74),
        ("won", lambda r: r["res"] == "W", "Name a head coach who won a playoff game since the 1999 season.", 80),
        ("ccg", lambda r: r["game_type"] == "CON",
         "Name a head coach who coached in a conference championship game since the 1999 season.", 82),
        ("sb", lambda r: r["game_type"] == "SB", "Name a head coach who coached in a Super Bowl since the 1999 season.", 86),
        ("won-sb", lambda r: r["game_type"] == "SB" and r["res"] == "W",
         "Name a head coach who won a Super Bowl since the 1999 season.", 90),
        ("lost-sb", lambda r: r["game_type"] == "SB" and r["res"] == "L",
         "Name a head coach who lost a Super Bowl since the 1999 season.", 84),
    ]
    for key, pred, prompt, q in specs:
        by = _by([r for r in rows if pred(r)])
        answers = []
        for c, rs in by.items():
            if key in ("sb", "won-sb", "lost-sb"):
                d = ", ".join(f"{sb_name(r['season'])} ({team_nick(r['fr'])})" for r in rs[:3]) + (
                    f" +{len(rs) - 3}" if len(rs) > 3 else "")
            elif key == "ccg":
                d = f"{plural(len(rs), 'title game')}, {_wl(rs)}"
            else:
                d = f"{_wl(rs)} in the playoffs"
            answers.append(Answer(c, d, sal(len(rs), 2)))
        yield QuestionDraft(
            id=f"coach-playoffs:{key}", prompt=prompt, note=PO_NOTE, family="coach-playoffs",
            category="coaches", entity_type="coach", answers=answers, base_quality=q,
        )


@family("coach-career")
def coach_career(ctx: Ctx):
    rows = _rows(ctx)
    by = _by(rows)
    # Several franchises.
    for thr, q in [(2, 76), (3, 80)]:
        answers = []
        for c, rs in by.items():
            first: dict[str, int] = {}
            for r in rs:
                first.setdefault(r["fr"], r["season"])
            if len(first) >= thr:
                answers.append(Answer(c, ", ".join(sorted(first, key=lambda t: first[t])), sal(len(first), thr)))
        yield QuestionDraft(
            id=f"coach-career:franchises:{thr}",
            prompt=f"Name a head coach who has led {'two' if thr == 2 else 'three'} or more franchises since 1999.",
            note=ALL_NOTE,
            family="coach-career", category="coaches", entity_type="coach",
            answers=answers, base_quality=q,
        )
    # Regular-season wins since 1999.
    for thr, q in [(100, 82), (150, 84)]:
        answers = []
        for c, rs in by.items():
            reg = [r for r in rs if not r["playoff"]]
            w = sum(r["res"] == "W" for r in reg)
            if w >= thr:
                answers.append(Answer(c, f"{_wl(reg)} in the regular season", sal(w, thr)))
        yield QuestionDraft(
            id=f"coach-career:reg-wins:{thr}",
            prompt=f"Name a head coach with {thr} or more regular-season wins since 1999.",
            note="Regular season, 1999-2026; wins before 1999 do not count",
            family="coach-career", category="coaches", entity_type="coach",
            answers=answers, base_quality=q,
        )
    # Ten or more seasons with one franchise.
    answers = []
    for c, rs in by.items():
        seasons: dict[str, set[int]] = defaultdict(set)
        for r in rs:
            seasons[r["fr"]].add(r["season"])
        best = max(seasons, key=lambda t: len(seasons[t]))
        if len(seasons[best]) >= 10:
            ss = seasons[best]
            answers.append(Answer(c, f"{len(ss)} seasons with the {team_nick(best)}, {span(min(ss), max(ss))}",
                                  sal(len(ss), 10)))
    yield QuestionDraft(
        id="coach-career:one-team-seasons:10",
        prompt="Name a head coach who coached 10 or more seasons for one franchise since 1999.",
        note=ALL_NOTE + "; a season counts if he coached at least one game in it",
        family="coach-career", category="coaches", entity_type="coach",
        answers=answers, base_quality=80,
    )


@family("coach-beat-coach-playoffs")
def coach_beat_coach_playoffs(ctx: Ctx):
    rows = _rows(ctx, "playoff")
    names = coach_names(ctx)
    beat: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        if r["res"] == "W" and r["opp_coach"]:
            beat[r["opp_coach"]].append(r)
    for victim, rs in beat.items():
        by = _by(rs)
        if len(by) < 5:
            continue
        answers = [Answer(c, ", ".join(f"{g['season']} {'CCG' if g['game_type'] == 'CON' else g['game_type']}" for g in gs[:3])
                          + (f" +{len(gs) - 3}" if len(gs) > 3 else ""), sal(len(gs), 1))
                   for c, gs in by.items()]
        yield QuestionDraft(
            id=f"coach-beat-coach-playoffs:{victim}",
            prompt=f"Name a head coach who beat {names[victim]} in a playoff game since the 1999 season.",
            note=PO_NOTE,
            family="coach-beat-coach-playoffs", category="coaches", entity_type="coach",
            answers=answers, base_quality=80 if len(rs) >= 8 else 72,
        )

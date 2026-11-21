"""Draft questions, 1980-2026 drafts.

Families
  first-round-team      first-round picks of a franchise, since 1980 and by decade
  first-round-year      every first-round pick of one draft
  first-round-position  first-round picks at a position, since 1980 and by decade
  top-picks             No. 2 / No. 3 overall picks, top-5 and top-10 picks by decade
  first-round-college   first-round picks out of one school
  late-round-stars      Pro Bowl / All-Pro / Hall of Fame players by draft round
  mr-irrelevant         the last pick of each draft

Only picks that appear in the player universe (draft.pid not NULL) can be
answers. A pick with no pid who nevertheless played (games > 0), or who has the
honour a question asks about, would make an answer set incomplete; questions
whose scope contains such a pick are skipped until the link is fixed
(see _complete()).
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Callable, Iterable

from ..colleges import college_id, college_name, player_schools
from ..core import Answer, Ctx, QuestionDraft, family
from ..membership import GROUPS, clamp, grp_of, nick_then
from ..teams import TEAMS, team_nick

DECADES: dict[str, tuple[int, int, str]] = {
    "1980s": (1980, 1989, "in the 1980s"),
    "1990s": (1990, 1999, "in the 1990s"),
    "2000s": (2000, 2009, "in the 2000s"),
    "2010s": (2010, 2019, "in the 2010s"),
    "2020s": (2020, 2026, "in the 2020s"),
}
ALL = ("since1980", (1980, 2026, "since 1980"))

_ORD = {1: "first", 2: "second", 3: "third", 4: "fourth", 5: "fifth", 6: "sixth", 7: "seventh",
        8: "eighth", 9: "ninth", 10: "10th", 11: "11th", 12: "12th"}


def draft_rows(ctx: Ctx) -> list[dict[str, Any]]:
    """Draft rows with a position group, canonical college and a best-effort pid.

    draft.pid is NULL for picks that never played and for some who did. For the
    latter we look the name up in the players table, accepting a unique match
    whose rookie season is 0-3 years after the draft. Rows still without pid get
    `unlinked` = True when the players table holds someone of that name (the
    answer set could then be missing a selectable player); a name the players
    table does not know cannot be picked in the game, so it cannot be missed.
    """
    cache = getattr(ctx, "_gl_draft", None)
    if cache is not None:
        return cache
    cache = ctx.q("""
        SELECT season, round, pick, fr, pid, name, pos, college, hof,
               coalesce(probowls, 0) AS probowls, coalesce(allpro, 0) AS allpro,
               coalesce(games, 0) AS games, w_av, last_season
        FROM draft ORDER BY season, pick
    """)
    linked = {r["pid"] for r in cache if r["pid"]}
    for r in cache:
        r["grp"] = _draft_grp(r["pos"])
        r["cid"] = college_id(r["college"])
        r["unlinked"] = False
        if r["pid"] is None and (r["games"] > 0 or r["probowls"] > 0 or r["hof"]):
            cands = [c for c in ctx.resolver.candidates(r["name"])
                     if c["pid"] not in linked and c["rookie"] is not None and c["rookie"] != 1974
                     and r["season"] <= c["rookie"] <= r["season"] + 3
                     and (not c["college"] or not r["cid"] or r["cid"] in player_schools(c["college"]))]
            if len(cands) > 1 and r["last_season"]:
                cands = [c for c in cands if abs((c["last"] or 0) - r["last_season"]) <= 1]
            if len(cands) > 1 and r["grp"]:
                cands = [c for c in cands if grp_of(c["pos"]) == r["grp"] or c["pos_group"] == r["grp"]]
            if len(cands) == 1:
                r["pid"] = cands[0]["pid"]
                linked.add(r["pid"])
            elif len(cands) > 1 or any(
                c["pid"] not in linked and (c["rookie"] or 0) <= r["season"] + 3 and (c["last"] or 0) >= r["season"]
                and (not r["last_season"] or abs((c["last"] or 0) - r["last_season"]) <= 1)
                for c in ctx.resolver.candidates(r["name"])
            ):
                r["unlinked"] = True
    ctx._gl_draft = cache  # type: ignore[attr-defined]
    return cache


def _draft_grp(pos: str | None) -> str | None:
    p = (pos or "").upper()
    if p in ("OL", "OT", "OG"):
        return "OL"
    if p == "LS":
        return None
    return grp_of(p)


def _complete(rows: Iterable[dict[str, Any]], honour: Callable[[dict[str, Any]], bool] | None = None) -> bool:
    """False when a pick in scope could be a missing answer: it played (or, for honour
    questions, holds the honour) but could not be linked to a player id."""
    for r in rows:
        if r["unlinked"] and (honour(r) if honour is not None else r["games"] > 0):
            return False
    return True


def draft_team(fr: str, lo: int) -> str:
    """Prompt name of a drafting franchise, true for every draft from `lo`."""
    if fr == "WAS":
        return "Washington"
    if fr == "TEN" and lo < 1997:
        return "the Titans or Houston Oilers"
    return f"the {team_nick(fr)}"


# ---------------------------------------------------------------------------
# First-round picks traded before they played for the team that picked them
# ---------------------------------------------------------------------------
#
# In questions about a TEAM's picks ("Name a player the Giants drafted in the first round") such a
# player counts for both teams: fans say the Giants drafted Eli Manning. The team that picked him
# keeps him with a low salience; the team he started his career with gets him at full salience.
# Year- and position-based questions are unaffected. Candidates come from the data
# (rights_trade_candidates); every candidate is reviewed here, and a test checks that none is
# left unreviewed.

# (draft season, overall pick) -> (team he started with, how he got there, as shown to players)
RIGHTS_TRADES: dict[tuple[int, int], tuple[str, str]] = {
    (1983, 1): ("DEN", "traded to the Broncos a week after the draft"),  # John Elway, May 2, 1983
    (1983, 4): ("IND", "traded to the Colts in the John Elway trade"),  # Chris Hinton
    (1984, 7): ("DEN", "traded to the Broncos after holding out"),  # Ricky Hunley, October 1984
    (1986, 3): ("LA", "traded to the Rams after holding out"),  # Jim Everett, September 1986
    (1987, 2): ("BUF", "traded to the Bills after holding out"),  # Cornelius Bennett, Oct. 1987
    (1987, 6): ("SEA", "traded to the Seahawks after a year-long holdout"),  # Kelly Stouffer, 1988
    (1988, 26): ("NO", "traded to the Saints before his rookie season"),  # Ted Gregory
    (1991, 20): ("DET", "traded to the Lions on draft day"),  # Kelvin Pritchett
    (2004, 1): ("NYG", "traded to the Giants on draft day"),  # Eli Manning
    (2004, 4): ("LAC", "traded to the Chargers on draft day"),  # Philip Rivers
}
# Candidates that are not draft trades: the player's rights moved for another reason.
NOT_RIGHTS_TRADES: dict[tuple[int, int], str] = {
    (1980, 4): "Bruce Clark: played two CFL seasons; the Packers traded his rights to the Saints in 1982",
    (1984, 6): "Mossy Cade: played in the USFL; the Chargers traded his rights to the Packers in 1985",
    (1986, 1): "Bo Jackson: never signed with the Buccaneers; re-entered the 1987 draft",
    (1999, 29): "Dimitrius Underwood: left the Vikings' camp and was released, not traded",
}
SELECTING_TEAM_SALIENCE = 0.3


def rights_trade_candidates(ctx: Ctx) -> dict[tuple[int, int], tuple[str, str]]:
    """First-round picks whose first NFL season (first season on any in-season roster) has no
    roster row for the team that picked them but has one for another team.

    Returns {(season, pick): (picking team, team of the first season)}. Roster rows before 1991
    mostly lack a pid, so those are matched by name within three seasons of the draft.
    """
    rows = ctx.q("""
        WITH d AS (SELECT season, pick, fr, pid, name FROM draft WHERE round = 1 AND pid IS NOT NULL AND fr IS NOT NULL),
        r AS (
            SELECT r.season, r.fr, d.pid, r.status FROM rosters r
            JOIN d ON r.pid = d.pid OR (r.pid IS NULL AND r.name = d.name AND r.season BETWEEN d.season AND d.season + 2)
        ),
        f AS (SELECT pid, min(season) AS fs FROM r WHERE status IN ('ACT', 'INA', 'RES') GROUP BY pid)
        SELECT d.season, d.pick, d.fr AS sel,
               list(DISTINCT r.fr ORDER BY r.fr) FILTER (WHERE r.status IN ('ACT', 'INA', 'RES')) AS first_teams,
               bool_or(r.fr = d.fr) AS with_sel
        FROM d JOIN f USING (pid) JOIN r ON r.pid = d.pid AND r.season = f.fs
        GROUP BY ALL
    """)
    return {(r["season"], r["pick"]): (r["sel"], r["first_teams"][0]) for r in rows
            if not r["with_sel"] and len(r["first_teams"] or []) == 1}


def rights_trades(ctx: Ctx) -> dict[tuple[int, int], tuple[str, str, str]]:
    """{(season, pick): (picking team, team he started with, how)} for the reviewed cases the data confirms."""
    cache = getattr(ctx, "_gl_rights", None)
    if cache is not None:
        return cache
    found = rights_trade_candidates(ctx)
    cache = {}
    for key, (sel, first) in found.items():
        if key in RIGHTS_TRADES and RIGHTS_TRADES[key][0] == first:
            cache[key] = (sel, first, RIGHTS_TRADES[key][1])
    ctx._gl_rights = cache  # type: ignore[attr-defined]
    return cache


def traded_pick_detail(r: dict[str, Any], sel: str, acq: str, how: str, for_team: str) -> str:
    """Detail for a traded pick, from the point of view of `for_team` (the picking or the acquiring team)."""
    head = f"No. {r['pick']}, {r['season']}"
    if for_team == sel:
        return f"{head}; {how}"
    return f"{head}; picked by the {nick_then(sel, r['season'])}, traded to the {nick_then(acq, r['season'])}"


def team_pick_rows(ctx: Ctx, rows: Iterable[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Draft rows grouped by team for team-based questions: a traded pick (rights_trades) is listed
    under the picking team with `traded` = (sel, acq, how) and again, as a copy, under the team he
    started with. Other rows are listed under their team with `traded` = None."""
    trades = rights_trades(ctx)
    out: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        if not r["fr"]:
            continue
        t = trades.get((r["season"], r["pick"])) if r["round"] == 1 else None
        out[r["fr"]].append({**r, "traded": t})
        if t:
            out[t[1]].append({**r, "fr": t[1], "traded": t})
    for lst in out.values():
        lst.sort(key=lambda r: (r["season"], r["pick"]))
    return out


def team_pick_answer(r: dict[str, Any], detail: str, salience: float) -> Answer:
    """Answer for a row from team_pick_rows: low salience for the team that traded the pick away."""
    t = r.get("traded")
    if t is None:
        return Answer(r["pid"], detail, salience)
    sel, acq, how = t
    if r["fr"] == sel:
        return Answer(r["pid"], traded_pick_detail(r, sel, acq, how, sel), SELECTING_TEAM_SALIENCE)
    return Answer(r["pid"], traded_pick_detail(r, sel, acq, how, acq), salience)


def traded_picks_note(ctx: Ctx, scope: Iterable[dict[str, Any]]) -> str:
    """Note sentence naming the traded picks in a team question's scope ("" when there are none)."""
    seen, bits = set(), []
    for r in scope:
        t = r.get("traded")
        if t and r["pid"] and r["pid"] not in seen:
            seen.add(r["pid"])
            bits.append(f"{ctx.name(r['pid'])} ({nick_then(t[0], r['season'])} to {nick_then(t[1], r['season'])}, "
                        f"{r['season']})")
    if not bits:
        return ""
    return (" A pick traded away before he ever played for the team that drafted him counts for both teams: "
            + ", ".join(bits) + ".")


def _pick_detail(r: dict[str, Any], team: bool = True) -> str:
    s = f"No. {r['pick']}, {r['season']}" if r["round"] == 1 else f"Round {r['round']}, pick {r['pick']}, {r['season']}"
    return f"{s}, {nick_then(r['fr'], r['season'])}" if team and r["fr"] else s


def _pick_salience(r: dict[str, Any]) -> float:
    return clamp(1.6 - r["pick"] / 40, 0.5, 2.0)


NOTE_R1 = "Drafts {lo}-{hi}."


# ---------------------------------------------------------------------------


@family("first-round-team")
def first_round_team(ctx: Ctx):
    rows = [r for r in draft_rows(ctx) if r["round"] == 1 and r["fr"]]
    by_team = team_pick_rows(ctx, rows)
    for fr in sorted(TEAMS):
        for key, (lo, hi, phrase) in [ALL, *DECADES.items()]:
            scope = [r for r in by_team[fr] if lo <= r["season"] <= hi]
            answers = [team_pick_answer(r, _pick_detail(r, team=False), _pick_salience(r)) for r in scope if r["pid"]]
            if len(answers) < 8 or not _complete(scope):
                continue
            note = (NOTE_R1.format(lo=lo, hi=hi) + " Picks the team made itself, including after trading up."
                    + traded_picks_note(ctx, scope))
            yield QuestionDraft(
                id=f"first-round-team:{fr.lower()}:{key}",
                prompt=f"Name a player {draft_team(fr, lo)} drafted in the first round {phrase}.",
                note=note,
                family="first-round-team",
                category="draft",
                answers=answers,
                base_quality=74 if key == "since1980" else 62,
            )


@family("first-round-year")
def first_round_year(ctx: Ctx):
    by_year: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for r in draft_rows(ctx):
        if r["round"] == 1:
            by_year[r["season"]].append(r)
    for year, scope in sorted(by_year.items()):
        if not _complete(scope):
            continue
        answers = [Answer(r["pid"], _pick_detail(r), _pick_salience(r)) for r in scope if r["pid"]]
        q = 72 if year >= 2000 else 64
        yield QuestionDraft(
            id=f"first-round-year:{year}",
            prompt=f"Name a player taken in the first round of the {year} NFL Draft.",
            note="Any first-round pick who went on to play in the NFL.",
            family="first-round-year",
            category="draft",
            answers=answers,
            base_quality=q,
        )


_R1_POS_Q = {"QB": 80, "RB": 66, "WR": 66, "TE": 58, "OL": 52, "DL": 56, "LB": 56, "DB": 56, "KP": 50}


@family("first-round-position")
def first_round_position(ctx: Ctx):
    rows = [r for r in draft_rows(ctx) if r["round"] == 1 and r["grp"]]
    for grp, (sing, _plural) in GROUPS.items():
        for key, (lo, hi, phrase) in [ALL, *DECADES.items()]:
            scope = [r for r in rows if r["grp"] == grp and lo <= r["season"] <= hi]
            answers = [Answer(r["pid"], _pick_detail(r), _pick_salience(r)) for r in scope if r["pid"]]
            if not 8 <= len(answers) <= 800 or not _complete(scope):
                continue
            art = "an" if sing[0] in "aeiou" else "a"
            yield QuestionDraft(
                id=f"first-round-position:{grp.lower()}:{key}",
                prompt=f"Name {art} {sing} drafted in the first round {phrase}.",
                note=f"Drafts {lo}-{hi}. Position as listed at the draft.",
                family="first-round-position",
                category="draft",
                answers=answers,
                base_quality=_R1_POS_Q[grp] - (0 if key == "since1980" else 6),
            )


@family("top-picks")
def top_picks(ctx: Ctx):
    rows = draft_rows(ctx)
    for n, word in ((2, "second"), (3, "third")):
        scope = [r for r in rows if r["pick"] == n]
        if _complete(scope):
            yield QuestionDraft(
                id=f"top-picks:pick{n}",
                prompt=f"Name a player taken No. {n} overall in the NFL Draft since 1980.",
                note="Drafts 1980-2026.",
                family="top-picks",
                category="draft",
                answers=[Answer(r["pid"], f"{r['season']}, {nick_then(r['fr'], r['season'])}") for r in scope if r["pid"]],
                base_quality=84 if n == 2 else 76,
            )
    for top in (5, 10):
        for key, (lo, hi, phrase) in DECADES.items():
            scope = [r for r in rows if r["pick"] <= top and lo <= r["season"] <= hi]
            if not _complete(scope):
                continue
            yield QuestionDraft(
                id=f"top-picks:top{top}:{key}",
                prompt=f"Name a player taken in the top {top} of the NFL Draft {phrase}.",
                note=f"Picks 1-{top}, drafts {lo}-{hi}.",
                family="top-picks",
                category="draft",
                answers=[Answer(r["pid"], _pick_detail(r), _pick_salience(r)) for r in scope if r["pid"]],
                base_quality=76 if top == 5 else 70,
            )


@family("first-round-college")
def first_round_college(ctx: Ctx):
    rows = [r for r in draft_rows(ctx) if r["round"] == 1 and r["cid"]]
    by_school: dict[str, list[dict[str, Any]]] = defaultdict(list)
    names: dict[str, str] = {}
    for r in rows:
        by_school[r["cid"]].append(r)
        names[r["cid"]] = college_name(r["college"]) or r["college"]
    for cid, all_rows in sorted(by_school.items()):
        for key, lo, hi, phrase in (("since1980", 1980, 2026, "since 1980"), ("since2000", 2000, 2026, "since 2000"),
                                    ("since2010", 2010, 2026, "since 2010")):
            scope = [r for r in all_rows if lo <= r["season"] <= hi]
            answers = [Answer(r["pid"], _pick_detail(r), _pick_salience(r)) for r in scope if r["pid"]]
            if not 8 <= len(answers) <= 800 or not _complete(scope):
                continue
            if key != "since1980" and len(answers) == len([r for r in all_rows if r["pid"]]):
                continue  # same set as the wider question
            q = min(78, 56 + len(answers) // 3)
            yield QuestionDraft(
                id=f"first-round-college:{cid}:{key}",
                prompt=f"Name a first-round NFL Draft pick out of {names[cid]} {phrase}.",
                note=f"Drafts {lo}-{hi}; school as listed at the draft.",
                family="first-round-college",
                category="draft",
                answers=answers,
                base_quality=q,
            )


# ---------------------------------------------------------------------------
# Late-round stars (draft career columns: only drafted players, so every prompt says "drafted")
# ---------------------------------------------------------------------------


def _pb_detail(r: dict[str, Any], what: str) -> str:
    n = r[what]
    label = {"probowls": "Pro Bowl", "allpro": "All-Pro"}[what]
    return f"{_pick_detail(r)}; {n}x {label}"


@family("late-round-stars")
def late_round_stars(ctx: Ctx):
    rows = draft_rows(ctx)
    note = "Drafts 1980-2026 (12 rounds through 1992, 7-8 after). Pro Bowl and All-Pro selections per Pro Football Reference."

    def emit(qid: str, prompt: str, scope: list[dict[str, Any]], honour: Callable[[dict[str, Any]], bool],
             detail: Callable[[dict[str, Any]], str], sal: Callable[[dict[str, Any]], float], q: int,
             extra_note: str = ""):
        hits = [r for r in scope if honour(r)]
        if not _complete(scope, honour):
            return None
        answers = [Answer(r["pid"], detail(r), sal(r)) for r in hits if r["pid"]]
        if not 8 <= len(answers) <= 800:
            return None
        return QuestionDraft(id=qid, prompt=prompt, note=(extra_note or note), family="late-round-stars",
                             category="draft", answers=answers, base_quality=q)

    def pb(r):
        return r["probowls"] > 0

    def ap(r):
        return r["allpro"] > 0

    def hof(r):
        return bool(r["hof"])

    def pb_d(r):
        return _pb_detail(r, "probowls")

    def ap_d(r):
        return _pb_detail(r, "allpro")

    def hof_d(r):
        return _pick_detail(r)

    def pb_s(r):
        return clamp(0.5 + 0.35 * r["probowls"])

    def ap_s(r):
        return clamp(0.6 + 0.5 * r["allpro"])

    out: list[QuestionDraft | None] = []
    for rnd in (3, 4, 5, 6, 7):
        scope = [r for r in rows if r["round"] >= rnd]
        out.append(emit(f"late-round-stars:probowl:r{rnd}plus",
                        f"Name a Pro Bowler who was drafted in round {rnd} or later since 1980.",
                        scope, pb, pb_d, pb_s, {3: 66, 4: 70, 5: 78, 6: 80, 7: 82}[rnd]))
    for rnd in (2, 3, 4, 5, 6, 7):
        scope = [r for r in rows if r["round"] == rnd]
        out.append(emit(f"late-round-stars:probowl:r{rnd}",
                        f"Name a Pro Bowler who was a {_ORD[rnd]}-round draft pick since 1980.",
                        scope, pb, pb_d, pb_s, 70 if rnd >= 5 else 64))
    for rnd in (2, 3, 4, 5):
        scope = [r for r in rows if r["round"] >= rnd]
        out.append(emit(f"late-round-stars:allpro:r{rnd}plus",
                        f"Name a first-team All-Pro who was drafted in round {rnd} or later since 1980.",
                        scope, ap, ap_d, ap_s, {2: 66, 3: 70, 4: 74, 5: 78}[rnd]))
    hof_note = "Drafts 1980-2026; Pro Football Hall of Fame members as of the current data."
    out.append(emit("late-round-stars:hof:r1", "Name a Hall of Famer who was a first-round pick since 1980.",
                    [r for r in rows if r["round"] == 1], hof, hof_d, lambda r: 1.0, 78, hof_note))
    out.append(emit("late-round-stars:hof:r2plus", "Name a Hall of Famer who was drafted after the first round since 1980.",
                    [r for r in rows if r["round"] >= 2], hof, hof_d, lambda r: 1.0, 84, hof_note))
    out.append(emit("late-round-stars:hof:r3plus", "Name a Hall of Famer who was drafted in round 3 or later since 1980.",
                    [r for r in rows if r["round"] >= 3], hof, hof_d, lambda r: 1.0, 84, hof_note))
    # By position: Pro Bowlers from beyond the round where the position usually goes.
    for grp, rnd, q in (("QB", 2, 84), ("QB", 3, 84), ("RB", 3, 74), ("RB", 5, 76), ("WR", 3, 72),
                        ("WR", 5, 76), ("TE", 3, 70), ("OL", 4, 60), ("DL", 4, 64), ("LB", 4, 64),
                        ("DB", 4, 64), ("DB", 6, 68), ("KP", 1, 60)):
        sing = GROUPS[grp][0]
        scope = [r for r in rows if r["grp"] == grp and r["round"] >= rnd]
        if grp == "KP":
            prompt = "Name a Pro Bowl kicker or punter who was drafted since 1980."
        else:
            art = "an" if sing[0] in "aeiou" else "a"
            prompt = f"Name {art} {sing} drafted in round {rnd} or later since 1980 who made a Pro Bowl."
        out.append(emit(f"late-round-stars:probowl:{grp.lower()}:r{rnd}plus", prompt, scope, pb, pb_d, pb_s, q,
                        note + " Position as listed at the draft."))
    # By drafting team: Pro Bowlers a team found in round 3 or later.
    for fr in sorted(TEAMS):
        scope = [r for r in rows if r["fr"] == fr and r["round"] >= 3]
        out.append(emit(f"late-round-stars:probowl:{fr.lower()}:r3plus",
                        f"Name a player {draft_team(fr, 1980)} drafted in round 3 or later since 1980 who made a Pro Bowl.",
                        scope, pb, pb_d, pb_s, 64, note + " Pro Bowls with any team count."))
    yield from (d for d in out if d is not None)


@family("mr-irrelevant")
def mr_irrelevant(ctx: Ctx):
    rows = draft_rows(ctx)
    last: dict[int, dict[str, Any]] = {}
    for r in rows:
        if r["season"] not in last or r["pick"] > last[r["season"]]["pick"]:
            last[r["season"]] = r
    scope = list(last.values())
    if not _complete(scope):
        return
    yield QuestionDraft(
        id="mr-irrelevant",
        prompt="Name a player who was \"Mr. Irrelevant\", the last pick of an NFL Draft, since 1980.",
        note="Drafts 1980-2026; only picks who went on to play in the NFL.",
        family="mr-irrelevant",
        category="draft",
        answers=[Answer(r["pid"], f"Pick {r['pick']}, {r['season']}, {nick_then(r['fr'], r['season'])}")
                 for r in scope if r["pid"]],
        base_quality=74,
    )

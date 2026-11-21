"""Exactly defined play feats from play-by-play (2001 to date, regular season and playoffs).

Long touchdowns, return and defensive touchdowns, trick-play passes, long field
goals, and touchdowns in Super Bowls and conference championship games.

Play-by-play misses three regular-season games of 1999-2000 (core.MISSING_STATS_GAMES),
so everything that includes the regular season starts at FIRST_COMPLETE_STATS_SEASON.
big-game-tds covers only Super Bowls and conference title games, all of which are
present from 1999 (checked when x_gap_players is built), so it keeps "since the 1999 season".
"""
from __future__ import annotations

from collections import defaultdict

from ..core import FIRST_COMPLETE_STATS_SEASON, FIRST_STATS_SEASON, Answer, Ctx, QuestionDraft, family
from ._common import LAST_FULL_SEASON, SINCE, ensure, known, plural, sal, sb_name, span, stats_span

FIRST = FIRST_COMPLETE_STATS_SEASON

_DL = {"DE", "DT", "NT", "DL"}


def _note(ctx: Ctx) -> str:
    return f"Regular season and playoffs, {stats_span(ctx)}"
_OL = {"T", "G", "C", "OT", "OG", "OL"}
_LB = {"LB", "OLB", "ILB", "MLB"}


def _group(ctx: Ctx, rows, key="pid") -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        if known(ctx, r[key]):
            out[r[key]].append(r)
    return out


def _count_detail(rows: list[dict], what: str, many: str | None = None) -> str:
    seasons = [r["season"] for r in rows]
    if len(rows) == 1:
        return f"{seasons[0]}"
    return f"{plural(len(rows), what, many)}, {span(min(seasons), max(seasons))}"


@family("td-feats")
def td_feats(ctx: Ctx):
    """Long touchdowns and special / defensive touchdowns."""
    ensure(ctx, "x_td")
    specs = [
        # id, prompt, sql filter, detail word, base quality
        ("td-feats:rec-90", f"Name a player who caught a touchdown pass of 90 or more yards {SINCE}.",
         "kind = 'pass' AND yds >= 90", "yd TD catch", 80),
        ("td-feats:rush-80", f"Name a player who scored on a run of 80 or more yards {SINCE}.",
         "kind = 'rush' AND yds >= 80", "yd TD run", 80),
        ("td-feats:rush-90", f"Name a player who scored on a run of 90 or more yards {SINCE}.",
         "kind = 'rush' AND yds >= 90", "yd TD run", 82),
        ("td-feats:int-ret-100", f"Name a player who returned an interception 100 or more yards for a touchdown {SINCE}.",
         "kind = 'int_ret' AND yds >= 100", "yd return", 74),
        ("td-feats:blocked-or-missed-kick", f"Name a player who returned a blocked kick or a missed field goal for a touchdown {SINCE}.",
         "kind = 'blocked'", "", 58),
    ]
    for qid, prompt, cond, word, q in specs:
        rows = ctx.q(f"SELECT scorer AS pid, season, yds FROM x_td WHERE season >= {FIRST} AND {cond} ORDER BY yds DESC")
        by = _group(ctx, rows)
        yield QuestionDraft(
            id=qid, prompt=prompt, note=_note(ctx), family="td-feats", category="stats",
            answers=[
                Answer(p, (f"{int(rs[0]['yds'])} {word}, {rs[0]['season']}" if word else _count_detail(rs, "TD"))
                       + (f" (+{len(rs) - 1} more)" if word and len(rs) > 1 else ""),
                       sal(len(rs), 1))
                for p, rs in by.items()
            ],
            base_quality=q,
        )

    # Return touchdowns by count.
    for kind, label, many_thr, q1, q2 in [("kick_ret", "kickoff", 3, 70, 74), ("punt_ret", "punt", 3, 70, 74)]:
        rows = ctx.q(f"SELECT scorer AS pid, season, yds FROM x_td WHERE season >= {FIRST} AND kind = '{kind}'")
        by = _group(ctx, rows)
        yield QuestionDraft(
            id=f"td-feats:{kind.replace('_', '-')}",
            prompt=f"Name a player who returned a {label} for a touchdown {SINCE}.",
            note=_note(ctx), family="td-feats", category="stats",
            answers=[Answer(p, _count_detail(rs, f"{label} return TD"), sal(len(rs), 1)) for p, rs in by.items()],
            base_quality=q1,
        )
        yield QuestionDraft(
            id=f"td-feats:{kind.replace('_', '-')}:{many_thr}",
            prompt=f"Name a player with {many_thr} or more {label} return touchdowns {SINCE}.",
            note=_note(ctx), family="td-feats", category="stats",
            answers=[Answer(p, _count_detail(rs, f"{label} return TD"), sal(len(rs), many_thr))
                     for p, rs in by.items() if len(rs) >= many_thr],
            base_quality=q2,
        )
    # Both kinds of return TD.
    rows = ctx.q(f"SELECT scorer AS pid, kind, season FROM x_td WHERE season >= {FIRST} AND kind IN ('kick_ret', 'punt_ret')")
    kinds: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for r in rows:
        if known(ctx, r["pid"]):
            kinds[r["pid"]][r["kind"]] += 1
    yield QuestionDraft(
        id="td-feats:kick-and-punt-ret",
        prompt=f"Name a player who has returned both a kickoff and a punt for a touchdown {SINCE}.",
        note=_note(ctx), family="td-feats", category="stats",
        answers=[Answer(p, f"{k['kick_ret']} KR, {k['punt_ret']} PR TDs", sal(k["kick_ret"] + k["punt_ret"], 3))
                 for p, k in kinds.items() if k["kick_ret"] and k["punt_ret"]],
        base_quality=76,
    )

    # Pick-sixes.
    rows = ctx.q(f"SELECT scorer AS pid, season FROM x_td WHERE season >= {FIRST} AND kind = 'int_ret'")
    by = _group(ctx, rows)
    for thr, q in [(3, 74), (5, 78)]:
        yield QuestionDraft(
            id=f"td-feats:pick-six:{thr}",
            prompt=f"Name a player who has returned {thr} or more interceptions for touchdowns {SINCE}.",
            note=_note(ctx), family="td-feats", category="stats",
            answers=[Answer(p, _count_detail(rs, "pick-six", "pick-sixes"), sal(len(rs), thr))
                     for p, rs in by.items() if len(rs) >= thr],
            base_quality=q,
        )

    # Touchdowns by linemen: position on that season's roster of the scoring team.
    rows = ctx.q(f"""
        SELECT t.scorer AS pid, t.season, t.kind, upper(r.pos) AS pos
        FROM x_td t JOIN rosters r ON r.season = t.season AND r.fr = t.team AND r.pid = t.scorer
        WHERE t.season >= {FIRST}
    """)
    kind_word = {"pass": "TD catch", "rush": "TD run", "int_ret": "pick-six", "fum_ret": "fumble return TD",
                 "own_fum": "fumble recovery TD", "blocked": "blocked-kick TD", "kick_ret": "kick return TD",
                 "punt_ret": "punt return TD", "other": "TD"}

    def detail(rs):
        if len(rs) == 1:
            return f"{kind_word[rs[0]['kind']]}, {rs[0]['season']}"
        return _count_detail(rs, "TD")

    for key, poss, label, q in [("dl", _DL, "a defensive lineman", 74), ("ol", _OL, "an offensive lineman", 72)]:
        by = _group(ctx, [r for r in rows if r["pos"] in poss])
        yield QuestionDraft(
            id=f"td-feats:{key}-td",
            prompt=f"Name {label} who scored a touchdown {SINCE}.",
            note=_note(ctx) + "; position as listed on that season's roster",
            family="td-feats", category="stats",
            answers=[Answer(p, detail(rs), sal(len(rs), 1)) for p, rs in by.items()],
            base_quality=q,
        )

    # Thrown, caught and run for a touchdown.
    yield _pass_rec_rush(ctx)


def _pass_rec_rush(ctx: Ctx) -> QuestionDraft:
    rows = ctx.q(f"""
        SELECT p AS pid, sum(tp) AS tp, sum(tc) AS tc, sum(tr) AS tr FROM (
            SELECT passer AS p, 1 AS tp, 0 AS tc, 0 AS tr FROM x_td WHERE kind = 'pass' AND season >= {FIRST}
            UNION ALL SELECT scorer, 0, 1, 0 FROM x_td WHERE kind = 'pass' AND season >= {FIRST}
            UNION ALL SELECT scorer, 0, 0, 1 FROM x_td WHERE kind = 'rush' AND season >= {FIRST}
        ) GROUP BY p HAVING sum(tp) > 0 AND sum(tc) > 0 AND sum(tr) > 0
    """)
    return QuestionDraft(
        id="td-feats:pass-rec-rush",
        prompt=f"Name a player who has thrown, caught and run for a touchdown {SINCE}.",
        note=_note(ctx),
        family="td-feats", category="stats",
        answers=[Answer(r["pid"], f"{r['tp']} pass, {r['tc']} rec, {r['tr']} rush TDs",
                        sal(min(r["tp"], r["tc"], r["tr"]), 1))
                 for r in rows if known(ctx, r["pid"])],
        base_quality=80,
    )


@family("non-qb-td-pass")
def non_qb_td_pass(ctx: Ctx):
    ensure(ctx, "x_tdp")
    # Position on that season's roster of the passing team; plays by a listed QB never count.
    rows = ctx.q(f"""
        SELECT t.passer AS pid, t.season
        FROM x_tdp t JOIN rosters r ON r.season = t.season AND r.fr = t.off AND r.pid = t.passer
        WHERE upper(r.pos) <> 'QB' AND t.season >= {FIRST}
    """)
    by = _group(ctx, rows)
    answers = [Answer(p, _count_detail(rs, "TD pass", "TD passes"), sal(len(rs), 1)) for p, rs in by.items()]
    yield QuestionDraft(
        id="non-qb-td-pass",
        prompt=f"Name a non-quarterback who has thrown a touchdown pass {SINCE}.",
        note=_note(ctx) + "; position as listed on that season's roster",
        family="non-qb-td-pass", category="stats",
        answers=answers,
        base_quality=84,
    )


@family("long-field-goals")
def long_field_goals(ctx: Ctx):
    rows = ctx.q(f"""
        SELECT pid(kicker_player_id) AS pid, season, kick_distance AS dist, season_type
        FROM pbp
        WHERE field_goal_attempt = 1 AND field_goal_result = 'made' AND kick_distance >= 55 AND season >= {FIRST}
    """)
    by = _group(ctx, rows)
    for thr, q in [(58, 74), (60, 80), (62, 78)]:
        ans = []
        for p, rs in by.items():
            hits = [r for r in rs if r["dist"] >= thr]
            if not hits:
                continue
            best = max(hits, key=lambda r: r["dist"])
            more = f", {len(hits)} total" if len(hits) > 1 else ""
            ans.append(Answer(p, f"{int(best['dist'])} yds in {best['season']}{more}", sal(len(hits), 1)))
        yield QuestionDraft(
            id=f"long-field-goals:{thr}",
            prompt=f"Name a kicker who made a field goal of {thr} or more yards {SINCE}.",
            note=_note(ctx),
            family="long-field-goals", category="stats",
            answers=ans,
            base_quality=q,
        )


_ROUND = {"SB": "a Super Bowl", "CON": "a conference championship game"}


@family("big-game-tds")
def big_game_tds(ctx: Ctx):
    """Touchdowns in Super Bowls and conference championship games, 1999 season on.

    Playoff games only, and every playoff game is in the play-by-play from 1999
    (x_gap_players asserts the missing games are regular-season), so this keeps 1999.
    """
    ensure(ctx, "x_td", "x_gap_players")
    for gt, label in _ROUND.items():
        rows = ctx.q(f"""
            SELECT t.scorer AS pid, t.passer, t.kind, g.season, t.team
            FROM x_td t JOIN games g USING (game_id) WHERE g.game_type = '{gt}'
        """)
        seasons = f"{FIRST_STATS_SEASON}-{LAST_FULL_SEASON}"
        note = (f"Super Bowls after the {seasons} seasons" if gt == "SB"
                else f"AFC and NFC Championship Games after the {seasons} seasons")

        def games_detail(rs, what, many, verb):
            seasons = sorted({r["season"] for r in rs})
            head = plural(len(rs), what, many)
            # The games listed / counted are those with at least one of these touchdowns,
            # not every one he played in ("21 TD passes in 9 Super Bowls" read as 9 appearances).
            if gt == "SB":
                if len(seasons) <= 3:
                    return f"{head}: " + ", ".join(sb_name(x) for x in seasons)
                return f"{head}; {verb} in {len(seasons)} Super Bowls"
            if len(seasons) <= 3:
                return f"{head}: " + ", ".join(str(x) for x in seasons) + (" season" if len(seasons) == 1 else " seasons")
            return f"{head}; {verb} in {len(seasons)} title games"

        by = _group(ctx, rows)
        yield QuestionDraft(
            id=f"big-game-tds:{gt.lower()}:scored",
            prompt=f"Name a player who scored a touchdown in {label} since the {FIRST_STATS_SEASON} season.",
            note=note,
            family="big-game-tds", category="games",
            answers=[Answer(p, games_detail(rs, "TD", None, "scored"), sal(len(rs), 1)) for p, rs in by.items()],
            base_quality=88 if gt == "SB" else 78,
        )
        by = _group(ctx, [dict(r, pid=r["passer"]) for r in rows if r["kind"] == "pass"])
        yield QuestionDraft(
            id=f"big-game-tds:{gt.lower()}:passed",
            prompt=f"Name a player who threw a touchdown pass in {label} since the {FIRST_STATS_SEASON} season.",
            note=note,
            family="big-game-tds", category="games",
            answers=[Answer(p, games_detail(rs, "TD pass", "TD passes", "threw at least one"), sal(len(rs), 1)) for p, rs in by.items()],
            base_quality=86 if gt == "SB" else 76,
        )

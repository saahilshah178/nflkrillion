"""Questions whose answer is a team: who a player suited up for, who a quarterback or a
franchise met in the playoffs, who a star had his biggest games against, which teams have
had a 1,500-yard rusher, which teams have held the first pick.

Coverage follows the rules in nflq.core:
  * "played for" is nflq.membership (2000 on), so player-teams only asks about careers that
    began in 2000 or later.
  * playoff questions use x_starts (games table, complete from 1999).
  * single-game and season totals use stats_week / x_pts from FIRST_COMPLETE_STATS_SEASON;
    a question about one player drops "since 2001" only when his whole career is in the data
    (_common.stats_complete).
  * draft questions use the draft table: the team that made the pick.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any

from ..core import CURRENT_SEASON, FIRST_COMPLETE_STATS_SEASON, FIRST_STATS_SEASON, Answer, Ctx, QuestionDraft, family
from ..membership import membership, stint
from ..teams import TEAMS
from ._common import (FRANCHISES, LAST_FULL_SEASON, SINCE, anchor_name, ensure, fame_z, full_career, known,
                      margin_sal, num, plural, sal, sb_name, stats_complete, stats_span, team_prompt, team_then,
                      to_now)
from .draft_picks import draft_rows
from .game_stats import _not_official

FIRST = FIRST_COMPLETE_STATS_SEASON
PO_NOTE = f"Playoffs after the 1999-{LAST_FULL_SEASON} seasons"
_ROUND = {"WC": "Wild Card", "DIV": "Divisional", "CON": "Conf. Championship"}
_WORD = {2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight"}

# Anchor players must be at least this well known (fame z, log10 annual pageviews): below it the
# build would rate the question out of the daily game anyway (quality.ANCHOR_Z_*).
MIN_ANCHOR_Z = 4.7


def _active(ctx: Ctx, pid: str) -> bool:
    return (ctx.players[pid]["last"] or 0) >= CURRENT_SEASON


def _star(ctx: Ctx, pid: str, z: float = MIN_ANCHOR_Z) -> bool:
    return known(ctx, pid) and (fame_z(ctx, pid) or 0.0) >= z


def _round(r: dict[str, Any]) -> str:
    return sb_name(r["season"]) if r["game_type"] == "SB" else f"{r['season']} {_ROUND[r['game_type']]}"


def _games(rs: list[dict[str, Any]], limit: int = 3) -> str:
    rs = sorted(rs, key=lambda r: r["gameday"])
    return ", ".join(_round(r) for r in rs[:limit]) + (f" +{len(rs) - limit}" if len(rs) > limit else "")


# ---------------------------------------------------------------------------
# The teams of one player
# ---------------------------------------------------------------------------


@family("player-teams")
def player_teams(ctx: Ctx):
    """Name a team <player> has played for (careers that began in 2000 or later, five or more teams)."""
    m = membership(ctx)
    early = {r["pid"] for r in ctx.q("SELECT DISTINCT pid FROM rosters WHERE season < 2000 AND pid IS NOT NULL")}
    for pid in sorted(m.by_player):
        teams = m.by_player[pid]
        if len(teams) < 5 or pid in early or not _star(ctx, pid):
            continue
        rookie = ctx.players[pid]["rookie"]
        if rookie is None or rookie < 2000:
            continue
        verb = "has played for" if _active(ctx, pid) else "played for"
        yield QuestionDraft(
            id=f"player-teams:{pid}",
            prompt=f"Name a team {anchor_name(ctx, pid)} {verb}.",
            note=(f"{rookie}-{max(max(s) for s in teams.values())} seasons; a team counts with a game played or a "
                  "game-day roster spot, not the practice squad or injured reserve alone"),
            family="player-teams",
            category="teams",
            entity_type="team",
            anchor=pid,
            answers=[Answer(fr, stint(fr, ss), sal(len(ss), 2, lo=0.5)) for fr, ss in teams.items()],
            base_quality=86,
        )


# ---------------------------------------------------------------------------
# Playoff opponents
# ---------------------------------------------------------------------------


def _playoff_rows(ctx: Ctx) -> list[dict[str, Any]]:
    ensure(ctx, "x_starts")
    return ctx.q("SELECT * FROM x_starts WHERE playoff AND res IN ('W', 'L') ORDER BY gameday")


def _opp_answers(rs: list[dict[str, Any]]) -> list[Answer]:
    by: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rs:
        by[r["opp"]].append(r)
    return [Answer(opp, _games(gs), sal(len(gs), 1)) for opp, gs in by.items()]


@family("qb-playoff-opponents")
def qb_playoff_opponents(ctx: Ctx):
    """Teams a starting quarterback beat, or was beaten by, in the playoffs."""
    by_qb: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in _playoff_rows(ctx):
        if known(ctx, r["qb"]):
            by_qb[r["qb"]].append(r)
    for qb in sorted(by_qb):
        if not _star(ctx, qb):
            continue
        rs = by_qb[qb]
        whole = full_career(ctx, qb)
        scope = "" if whole else " since the 1999 season"
        name = anchor_name(ctx, qb)
        active = _active(ctx, qb)
        note = PO_NOTE + "; games he started at quarterback"
        for key, res, prompt, quality in (
            ("beat", "W", f"Name a team {name} {'has beaten' if active else 'beat'} in the playoffs{scope}.", 86),
            ("lost-to", "L", f"Name a team that {'has beaten' if active else 'beat'} {name} in the playoffs{scope}.", 84),
        ):
            answers = _opp_answers([r for r in rs if r["res"] == res])
            if len(answers) >= 5:
                yield QuestionDraft(
                    id=f"qb-playoff-opponents:{key}:{qb}", prompt=prompt, note=note,
                    family="qb-playoff-opponents", category="games", entity_type="team", anchor=qb,
                    answers=answers, base_quality=quality)


@family("team-playoff-opponents")
def team_playoff_opponents(ctx: Ctx):
    """Teams a franchise has beaten, or been knocked out by, in the playoffs since 1999."""
    by_team: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in _playoff_rows(ctx):
        by_team[r["fr"]].append(r)
    for fr in FRANCHISES:
        team = team_prompt(fr, FIRST_STATS_SEASON)
        have = "has" if team == "Washington" else "have"
        for key, res, prompt, quality in (
            ("beat", "W", f"Name a team {team} {have} beaten in the playoffs since the 1999 season.", 80),
            ("lost-to", "L", f"Name a team that has knocked {team} out of the playoffs since the 1999 season.", 80),
        ):
            answers = _opp_answers([r for r in by_team[fr] if r["res"] == res])
            if len(answers) >= 5:
                yield QuestionDraft(
                    id=f"team-playoff-opponents:{key}:{fr.lower()}", prompt=prompt, note=PO_NOTE,
                    family="team-playoff-opponents", category="games", entity_type="team",
                    answers=answers, base_quality=quality)


# ---------------------------------------------------------------------------
# A star's big games, by opponent
# ---------------------------------------------------------------------------

# key, stats_week column, thresholds (highest first), (active, retired) verb phrases, unit, star z
VS_SPECS: list[tuple[str, str, list[float], tuple[str, str], str, float]] = [
    ("pass-yds", "passing_yards", [400, 350], ("has thrown for {n} or more yards against", "threw for {n} or more yards against"), "pass yds", 5.6),
    ("pass-td", "passing_tds", [5, 4], ("has thrown {w} or more touchdown passes against", "threw {w} or more touchdown passes against"), "TD passes", 5.6),
    ("rush-yds", "rushing_yards", [150, 125], ("has rushed for {n} or more yards against", "rushed for {n} or more yards against"), "rush yds", 5.4),
    ("rec-yds", "receiving_yards", [150, 125], ("has had {n} or more receiving yards against", "had {n} or more receiving yards against"), "rec yds", 5.4),
    ("rush-td", "rushing_tds", [3], ("has run for {w} or more touchdowns against", "ran for {w} or more touchdowns against"), "rush TDs", 5.4),
    ("sacks", "def_sacks", [3, 2], ("has had {w} or more sacks against", "had {w} or more sacks against"), "sacks", 5.4),
]
VS_MIN_TEAMS = 6


@family("big-game-opponents")
def big_game_opponents(ctx: Ctx):
    """Name a team <star> has thrown for 400 yards against in a game (regular season and playoffs)."""
    skip = _not_official(ctx)
    for key, col, thresholds, verbs, unit, min_z in VS_SPECS:
        rows = ctx.q(f"""
            SELECT pid, season, season_type, opp_fr, game_id, {col} AS v FROM stats_week
            WHERE pid IS NOT NULL AND opp_fr IS NOT NULL AND {col} >= {min(thresholds)}
        """)
        by: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for r in rows:
            if _star(ctx, r["pid"], min_z) and (key, r["pid"], r["game_id"]) not in skip:
                by[r["pid"]].append(r)
        for pid in sorted(by):
            # every game counts when his whole career is in the data; otherwise only complete seasons
            whole = stats_complete(ctx, pid)
            games = by[pid] if whole else [r for r in by[pid] if r["season"] >= FIRST]
            for thr in thresholds:
                rs = [r for r in games if float(r["v"]) >= thr]
                teams: dict[str, list[dict[str, Any]]] = defaultdict(list)
                for r in rs:
                    teams[r["opp_fr"]].append(r)
                if len(teams) >= VS_MIN_TEAMS:
                    break
            else:
                continue
            p = ctx.players[pid]
            active = _active(ctx, pid)
            phrase = verbs[0 if active else 1].format(n=num(thr), w=_WORD.get(int(thr), str(int(thr))))
            if whole:
                span = to_now(ctx, p["rookie"]) if active else f"{p['rookie']}-{p['last']}"
            else:
                span = stats_span(ctx) if active else f"{FIRST}-{p['last']}"
            answers = []
            for opp, gs in teams.items():
                best = max(gs, key=lambda r: (float(r["v"]), r["season"]))
                v = float(best["v"])
                d = (f"{num(int(v) if v.is_integer() else v)} {unit} in {best['season']}"
                     + (" (playoffs)" if best["season_type"] == "POST" else "")
                     + (f", {len(gs)} such games" if len(gs) > 1 else ""))
                answers.append(Answer(opp, d, round(min(6.0, margin_sal(v, thr) * (1 + 0.3 * (len(gs) - 1))), 3)))
            yield QuestionDraft(
                id=f"big-game-opponents:{key}:{int(thr)}:{pid}",
                prompt=f"Name a team {anchor_name(ctx, pid)} {phrase} in a game{'' if whole else ' ' + SINCE}.",
                note=f"Regular season and playoffs, {span}",
                family="big-game-opponents",
                category="stats",
                entity_type="team",
                anchor=pid,
                answers=answers,
                base_quality=82,
            )


# ---------------------------------------------------------------------------
# Teams that have had a player-season
# ---------------------------------------------------------------------------

# key, x_pts column, threshold, what the team has had, unit, base quality
HAD_SPECS = [
    ("pass-yds", "passing_yards", 4800, "a 4,800-yard passer", "pass yds", 84),
    ("pass-yds", "passing_yards", 5000, "a 5,000-yard passer", "pass yds", 86),
    ("pass-td", "passing_tds", 40, "a quarterback throw 40 or more touchdown passes in a season", "TD passes", 86),
    ("rush-yds", "rushing_yards", 1700, "a 1,700-yard rusher", "rush yds", 86),
    ("rec-yds", "receiving_yards", 1600, "a 1,600-yard receiver", "rec yds", 86),
    ("rec", "receptions", 120, "a player catch 120 or more passes in a season", "catches", 80),
    ("rush-td", "rushing_tds", 17, "a player run for 17 or more touchdowns in a season", "rush TDs", 82),
    ("rec-td", "receiving_tds", 15, "a player catch 15 or more touchdown passes in a season", "TD catches", 82),
    ("sacks", "def_sacks", 18, "a player with 18 or more sacks in a season", "sacks", 84),
    ("def-int", "def_interceptions", 9, "a player with nine or more interceptions in a season", "INTs", 80),
]


@family("team-had")
def team_had(ctx: Ctx):
    """Name a team that has had a 1,500-yard rusher since 2001 (only games for that team count)."""
    ensure(ctx, "x_pts")
    for key, col, thr, what, unit, quality in HAD_SPECS:
        rows = ctx.q(f"SELECT pid, fr, season, {col} AS v FROM x_pts WHERE season >= {FIRST} AND {col} >= {thr}")
        by: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for r in rows:
            if known(ctx, r["pid"]):
                by[r["fr"]].append(r)
        answers = []
        for fr, rs in by.items():
            best = max(rs, key=lambda r: (float(r["v"]), r["season"]))
            v = float(best["v"])
            d = (f"{ctx.name(best['pid'])}, {num(int(v) if v.is_integer() else v)} {unit} in {best['season']}"
                 + (f" ({len(rs)} such seasons)" if len(rs) > 1 else ""))
            answers.append(Answer(fr, d, round(min(6.0, margin_sal(v, thr) * (1 + 0.25 * (len(rs) - 1))), 3)))
        yield QuestionDraft(
            id=f"team-had:{key}:{thr}",
            prompt=f"Name a team that has had {what} {SINCE}.",
            note=f"Regular season, {stats_span(ctx)}; only games for that team count",
            family="team-had",
            category="stats",
            entity_type="team",
            answers=answers,
            base_quality=quality,
        )


# ---------------------------------------------------------------------------
# The draft, by team
# ---------------------------------------------------------------------------


@family("draft-teams")
def draft_teams(ctx: Ctx):
    """Name a team that has made the first overall pick since 2000 (the team that made the pick)."""
    rows = [r for r in draft_rows(ctx) if r["fr"]]

    def q(key: str, prompt: str, lo: int, scope: list[dict[str, Any]], quality: int):
        by: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for r in scope:
            by[r["fr"]].append(r)
        answers = []
        for fr, rs in by.items():
            rs = sorted(rs, key=lambda r: -r["season"])
            d = ", ".join(f"{r['name']} ({r['season']}, pick {r['pick']})" for r in rs[:2]) + (
                f" +{len(rs) - 2}" if len(rs) > 2 else "")
            answers.append(Answer(fr, d, sal(len(rs), 1) * (1.3 if rs[0]["season"] >= CURRENT_SEASON - 4 else 1.0)))
        return QuestionDraft(
            id=f"draft-teams:{key}", prompt=prompt,
            note=f"Drafts {lo}-{CURRENT_SEASON}; the team that made the pick, whatever trades followed",
            family="draft-teams", category="draft", entity_type="team", answers=answers, base_quality=quality)

    def since(lo: int) -> list[dict[str, Any]]:
        return [r for r in rows if r["season"] >= lo]

    yield q("pick1:since2000", "Name a team that has made the first overall pick in the NFL Draft since 2000.",
            2000, [r for r in since(2000) if r["pick"] == 1], 88)
    yield q("top3:since2015", "Name a team that has made a top-three pick in the NFL Draft since 2015.",
            2015, [r for r in since(2015) if r["pick"] <= 3], 84)
    yield q("qb-top5:since2000", "Name a team that has drafted a quarterback in the top five since 2000.",
            2000, [r for r in since(2000) if r["pick"] <= 5 and r["grp"] == "QB"], 86)
    yield q("qb-top3:since2010", "Name a team that has drafted a quarterback in the top three since 2010.",
            2010, [r for r in since(2010) if r["pick"] <= 3 and r["grp"] == "QB"], 84)
    yield q("rb-r1:since2015", "Name a team that has drafted a running back in the first round since 2015.",
            2015, [r for r in since(2015) if r["round"] == 1 and r["grp"] == "RB"], 82)
    yield q("wr-top10:since2010", "Name a team that has drafted a wide receiver in the top 10 since 2010.",
            2010, [r for r in since(2010) if r["pick"] <= 10 and r["grp"] == "WR"], 82)
    yield q("te-r1:since2000", "Name a team that has drafted a tight end in the first round since 2000.",
            2000, [r for r in since(2000) if r["round"] == 1 and r["grp"] == "TE"], 80)
    yield q("k-p:since2010", "Name a team that has drafted a kicker or punter in the first four rounds since 2010.",
            2010, [r for r in since(2010) if r["round"] <= 4 and r["grp"] == "KP"], 74)

    # Teams that have NOT taken a first-round quarterback.
    for lo in (2018,):
        took = {r["fr"] for r in since(lo) if r["round"] == 1 and r["grp"] == "QB"}
        last: dict[str, dict[str, Any]] = {}
        for r in rows:
            if r["round"] == 1 and r["grp"] == "QB":
                last[r["fr"]] = r
        answers = [Answer(fr, f"Last one: {last[fr]['name']} ({last[fr]['season']})" if fr in last
                          else "None since 1980", 1.0) for fr in FRANCHISES if fr not in took]
        yield QuestionDraft(
            id=f"draft-teams:no-qb-r1:since{lo}",
            prompt=f"Name a team that has not drafted a quarterback in the first round since {lo}.",
            note=f"Drafts {lo}-{CURRENT_SEASON}; the team that made the pick, whatever trades followed",
            family="draft-teams", category="draft", entity_type="team", answers=answers, base_quality=82)


# ---------------------------------------------------------------------------
# Runs and droughts
# ---------------------------------------------------------------------------


def _streaks(seasons: set[int], first: int, last: int, present: bool) -> list[tuple[int, int]]:
    """Maximal runs of consecutive seasons in first..last that are (present) or are not in `seasons`."""
    out: list[tuple[int, int]] = []
    start = None
    for y in range(first, last + 2):
        hit = y <= last and ((y in seasons) == present)
        if hit and start is None:
            start = y
        elif not hit and start is not None:
            out.append((start, y - 1))
            start = None
    return out


@family("team-runs")
def team_runs(ctx: Ctx):
    """Playoff runs and droughts, big scoring seasons: franchises as answers, 1999 to the last full season."""
    ensure(ctx, "x_starts")
    po = ctx.q("SELECT fr, season, game_type, res FROM x_starts WHERE playoff AND season <= ?", [LAST_FULL_SEASON])
    made: dict[str, set[int]] = defaultdict(set)
    won_game: dict[str, set[int]] = defaultdict(set)
    ccg: dict[str, set[int]] = defaultdict(set)
    for r in po:
        made[r["fr"]].add(r["season"])
        if r["res"] == "W":
            won_game[r["fr"]].add(r["season"])
        if r["game_type"] in ("CON", "SB"):
            ccg[r["fr"]].add(r["season"])
    lo, hi = FIRST_STATS_SEASON, LAST_FULL_SEASON
    note = f"{lo}-{hi} seasons"

    def q(key: str, prompt: str, answers: list[Answer], quality: int, extra: str = ""):
        return QuestionDraft(id=f"team-runs:{key}", prompt=prompt, note=note + extra, family="team-runs",
                             category="games", entity_type="team", answers=answers, base_quality=quality)

    def run_text(runs: list[tuple[int, int]]) -> str:
        a, b = max(runs, key=lambda r: (r[1] - r[0], r[1]))
        return f"{b - a + 1} straight, {a}-{b}"

    for n in (5,):
        ans = []
        for fr in FRANCHISES:
            runs = [r for r in _streaks(made[fr], lo, hi, True) if r[1] - r[0] + 1 >= n]
            if runs:
                ans.append(Answer(fr, run_text(runs), sal(max(b - a + 1 for a, b in runs), n)))
        yield q(f"playoff-streak:{n}",
                f"Name a team that has made the playoffs in {_WORD[n]} or more straight seasons since 1999.", ans,
                84 if n == 5 else 80)
    for n in (6, 8):
        ans = []
        for fr in FRANCHISES:
            first = 2002 if fr == "HOU" else lo  # the Texans began play in 2002
            runs = [r for r in _streaks(made[fr], first, hi, False) if r[1] - r[0] + 1 >= n]
            if runs:
                ans.append(Answer(fr, run_text(runs), sal(max(b - a + 1 for a, b in runs), n)))
        yield q(f"playoff-drought:{n}",
                f"Name a team that has missed the playoffs in {_WORD[n]} or more straight seasons since 1999.", ans,
                84 if n == 6 else 80, "; the Texans' seasons count from 2002, their first")
    yield q("playoffs:15", "Name a team that has made the playoffs in 15 or more seasons since 1999.",
            [Answer(fr, plural(len(made[fr]), "trip"), sal(len(made[fr]), 15)) for fr in FRANCHISES if len(made[fr]) >= 15],
            78)
    yield q("playoffs:max-6", "Name a team that has made the playoffs in six or fewer seasons since 1999.",
            [Answer(fr, plural(len(made[fr]), "trip") + (f", last in {max(made[fr])}" if made[fr] else ""), 1.0)
             for fr in FRANCHISES if len(made[fr]) <= 6], 80)
    since = 2015
    dry = 2019
    yield q(f"ccg:since{since}",
            f"Name a team that has played in a conference championship game since the {since} season.",
            [Answer(fr, ", ".join(str(s) for s in sorted(x for x in ccg[fr] if x >= since)),
                    sal(len([x for x in ccg[fr] if x >= since]), 1))
             for fr in FRANCHISES if any(x >= since for x in ccg[fr])], 82, f"; title games after the {since}-{hi} seasons")
    yield q(f"no-playoff-win:since{dry}",
            f"Name a team that has not won a playoff game since the {dry} season.",
            [Answer(fr, f"Last playoff win: {max(won_game[fr])} season" if won_game[fr] else "None since 1999", 1.0)
             for fr in FRANCHISES if not any(x >= dry for x in won_game[fr])], 84,
            f"; playoffs after the {dry}-{hi} seasons")

    pts = ctx.q("""
        SELECT fr, season, sum(pts) AS pf, sum(opp_pts) AS pa FROM x_starts
        WHERE NOT playoff AND season <= ? GROUP BY fr, season
    """, [hi])
    for key, col, thr, prompt, quality in (
        ("scored-500", "pf", 500, "Name a team that has scored 500 or more points in a season since 1999.", 82),
        ("allowed-max-250", "pa", 250, "Name a team that has allowed 250 or fewer points in a season since 1999.", 76),
    ):
        by: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for r in pts:
            if (r[col] >= thr) if key == "scored-500" else (r[col] <= thr):
                by[r["fr"]].append(r)
        ans = []
        for fr, rs in by.items():
            best = max(rs, key=lambda r: r[col]) if key == "scored-500" else min(rs, key=lambda r: r[col])
            ans.append(Answer(fr, f"{num(best[col])} points in {best['season']} ({team_then(fr, best['season'])})"
                              + (f", {len(rs)} such seasons" if len(rs) > 1 else ""), sal(len(rs), 1)))
        yield q(key, prompt, ans, quality, "; regular season")


assert set(TEAMS) == set(FRANCHISES)

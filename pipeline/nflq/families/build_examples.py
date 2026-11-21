"""Small families that exercise the build: player answers from drafts and games, team answers.

Real coverage lives in the other family modules; these stay small and use family keys
nobody else registers.
"""
from __future__ import annotations

from ..core import CURRENT_SEASON, FIRST_STATS_SEASON, Answer, Ctx, QuestionDraft, family
from ..membership import full_then
from ..teams import TEAMS, team_full
from .draft_picks import draft_team, team_pick_answer, team_pick_rows, traded_picks_note

_ROUND = {"WC": "Wild Card round", "DIV": "Divisional round", "CON": "Conference title game", "SB": "Super Bowl"}
_ROUND_ORDER = {"WC": 1, "DIV": 2, "CON": 3, "SB": 4}


@family("team-top10-picks")
def team_top10_picks(ctx: Ctx):
    """Name a player <team> drafted in the top 10 since 1980."""
    rows = ctx.q("""
        SELECT fr, pid, season, round, pick, w_av FROM draft
        WHERE pick <= 10 AND pid IS NOT NULL AND fr IS NOT NULL ORDER BY fr, season, pick
    """)
    # A pick traded before he played for the team that drafted him counts for both teams
    # (Eli Manning: Chargers and Giants), see draft_picks.RIGHTS_TRADES.
    by_team = team_pick_rows(ctx, rows)
    for fr in sorted(by_team):
        seen: set[str] = set()
        answers = []
        for r in by_team[fr]:
            if r["pid"] in seen:  # drafted twice by the same team: keep the first
                continue
            seen.add(r["pid"])
            answers.append(team_pick_answer(r, f"Pick {r['pick']}, {r['season']}", 1.0))
        traded = traded_picks_note(ctx, by_team[fr])
        yield QuestionDraft(
            id=f"team-top10-picks:{fr.lower()}",
            prompt=f"Name a player {draft_team(fr, 1980)} drafted in the top 10 since 1980.",
            note=f"1980-{CURRENT_SEASON} drafts, picks 1-10" + (f".{traded}" if traded else ""),
            family="team-top10-picks",
            category="draft",
            answers=answers,
            base_quality=74,
        )


@family("season-playoff-teams")
def season_playoff_teams(ctx: Ctx):
    """Name a team that made the playoffs after the <season> season (team answers)."""
    rows = ctx.q("""
        SELECT season, fr, max(rnd) AS rnd, bool_or(won_sb) AS champ FROM (
            SELECT season, home_fr AS fr, game_type, winner_fr = home_fr AND game_type = 'SB' AS won_sb,
                   CASE game_type WHEN 'WC' THEN 1 WHEN 'DIV' THEN 2 WHEN 'CON' THEN 3 ELSE 4 END AS rnd
            FROM games WHERE game_type <> 'REG'
            UNION ALL
            SELECT season, away_fr, game_type, winner_fr = away_fr AND game_type = 'SB',
                   CASE game_type WHEN 'WC' THEN 1 WHEN 'DIV' THEN 2 WHEN 'CON' THEN 3 ELSE 4 END
            FROM games WHERE game_type <> 'REG'
        ) GROUP BY season, fr ORDER BY season, fr
    """)
    finished = {r["season"] for r in ctx.q("SELECT DISTINCT season FROM games WHERE game_type = 'SB'")}
    by_season: dict[int, list[dict]] = {}
    for r in rows:
        if r["season"] in finished and r["fr"] in TEAMS:
            by_season.setdefault(r["season"], []).append(r)
    names = {v: k for k, v in _ROUND_ORDER.items()}
    for season in sorted(by_season):
        answers = []
        for r in by_season[season]:
            detail = "Won the Super Bowl" if r["champ"] else f"Lost in the {_ROUND[names[r['rnd']]]}"
            then = full_then(r["fr"], season)
            if then != team_full(r["fr"]):  # the franchise had another name then
                detail += f" (as the {then})"
            answers.append(Answer(r["fr"], detail, salience=1.0 + 0.5 * (r["rnd"] - 1) + (1.0 if r["champ"] else 0)))
        yield QuestionDraft(
            id=f"season-playoff-teams:{season}",
            prompt=f"Name a team that made the playoffs in the {season} season.",
            note=f"{season} NFL season (playoffs played in {season + 1})",
            family="season-playoff-teams",
            category="games",
            entity_type="team",
            answers=answers,
            base_quality=66,
        )

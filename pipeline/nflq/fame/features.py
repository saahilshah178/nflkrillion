"""On-field prominence features from the league database (one row per pid)."""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..core import CURRENT_SEASON, Ctx

POS_GROUPS = ["QB", "RB", "WR", "TE", "OL", "DL", "LB", "DB", "SPEC"]


def onfield(ctx: Ctx) -> pd.DataFrame:
    df = ctx.con.execute("""
        WITH d AS (
            SELECT pid, min(TRY_CAST(pick AS INT)) AS pick, max(COALESCE(TRY_CAST(w_av AS DOUBLE), 0)) AS w_av,
                   max(COALESCE(TRY_CAST(car_av AS DOUBLE), 0)) AS car_av, max(COALESCE(TRY_CAST(probowls AS DOUBLE), 0)) AS probowls,
                   max(COALESCE(TRY_CAST(allpro AS DOUBLE), 0)) AS allpro, bool_or(TRY_CAST(hof AS BOOLEAN)) AS hof,
                   max(COALESCE(TRY_CAST(seasons_started AS DOUBLE), 0)) AS seasons_started, max(COALESCE(TRY_CAST(games AS DOUBLE), 0)) AS dgames
            FROM draft WHERE pid IS NOT NULL GROUP BY pid
        ), s AS (
            SELECT pid, sum(games) AS games99, sum(COALESCE(TRY_CAST(fantasy_points_ppr AS DOUBLE), 0)) AS fppr,
                   max(COALESCE(TRY_CAST(fantasy_points_ppr AS DOUBLE), 0)) AS fppr_best,
                   sum(COALESCE(TRY_CAST(passing_yards AS DOUBLE), 0) + COALESCE(TRY_CAST(rushing_yards AS DOUBLE), 0) + COALESCE(TRY_CAST(receiving_yards AS DOUBLE), 0)) AS yds,
                   sum(COALESCE(TRY_CAST(def_sacks AS DOUBLE), 0)) AS sacks, sum(COALESCE(TRY_CAST(def_interceptions AS DOUBLE), 0)) AS ints,
                   sum(COALESCE(TRY_CAST(fg_made AS DOUBLE), 0)) AS fgm,
                   max(CASE WHEN season >= {cur} - 1 THEN COALESCE(TRY_CAST(fantasy_points_ppr AS DOUBLE), 0) ELSE 0 END) AS fppr_recent
            FROM stats_season WHERE pid IS NOT NULL GROUP BY pid
        ), p AS (
            SELECT pid, count(*) AS post_games FROM stats_week
            WHERE season_type = 'POST' AND pid IS NOT NULL GROUP BY pid
        ), qb AS (
            SELECT pid, count(*) AS qb_starts, sum(CASE WHEN game_type = 'SB' THEN 1 ELSE 0 END) AS sb_starts
            FROM (SELECT home_qb_pid AS pid, game_type FROM games UNION ALL SELECT away_qb_pid, game_type FROM games)
            WHERE pid IS NOT NULL GROUP BY pid
        ), sn AS (
            SELECT pid, sum(COALESCE(TRY_CAST(offense_snaps AS DOUBLE), 0) + COALESCE(TRY_CAST(defense_snaps AS DOUBLE), 0)) AS snaps,
                   sum(COALESCE(TRY_CAST(st_snaps AS DOUBLE), 0)) AS st_snaps,
                   sum(CASE WHEN season >= {cur} - 1 THEN COALESCE(TRY_CAST(offense_snaps AS DOUBLE), 0) + COALESCE(TRY_CAST(defense_snaps AS DOUBLE), 0) ELSE 0 END) AS snaps_recent
            FROM snaps WHERE pid IS NOT NULL GROUP BY pid
        ), r AS (
            SELECT pid, count(DISTINCT season) AS roster_seasons, count(DISTINCT fr) AS n_teams
            FROM rosters WHERE pid IS NOT NULL GROUP BY pid
        ), sb AS (
            SELECT w.pid, count(*) AS sb_games, sum(CASE WHEN w.team = g.winner_fr THEN 1 ELSE 0 END) AS sb_wins
            FROM stats_week w JOIN games g USING (game_id)
            WHERE g.game_type = 'SB' AND w.pid IS NOT NULL GROUP BY w.pid
        ), td AS (
            SELECT pid, sum(COALESCE(TRY_CAST(passing_tds AS DOUBLE), 0)) AS pass_tds,
                   sum(COALESCE(TRY_CAST(rushing_tds AS DOUBLE), 0) + COALESCE(TRY_CAST(receiving_tds AS DOUBLE), 0)) AS scrim_tds,
                   sum(COALESCE(TRY_CAST(receptions AS DOUBLE), 0)) AS receptions
            FROM stats_season WHERE pid IS NOT NULL GROUP BY pid
        )
        SELECT pl.pid, pl.name, pl.pos, pl.pos_group, pl.rookie, pl.last, pl.draft_round, pl.draft_pick,
               pl.birth_date, pl.college, pl.pfr_id, pl.espn_id,
               d.w_av, d.car_av, d.probowls, d.allpro, d.hof, d.seasons_started, d.dgames,
               s.games99, s.fppr, s.fppr_best, s.fppr_recent, s.yds, s.sacks, s.ints, s.fgm,
               p.post_games, qb.qb_starts, qb.sb_starts, sn.snaps, sn.st_snaps, sn.snaps_recent,
               r.roster_seasons, r.n_teams, sb.sb_games, sb.sb_wins, td.pass_tds, td.scrim_tds, td.receptions
        FROM players pl
        LEFT JOIN d USING (pid) LEFT JOIN s USING (pid) LEFT JOIN p USING (pid) LEFT JOIN qb USING (pid)
        LEFT JOIN sn USING (pid) LEFT JOIN r USING (pid) LEFT JOIN sb USING (pid) LEFT JOIN td USING (pid)
    """.format(cur=CURRENT_SEASON)).df()
    num = [c for c in df.columns if c not in ("pid", "name", "pos", "pos_group", "birth_date", "college", "pfr_id", "espn_id", "hof")]
    for c in num:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df["hof"] = df["hof"].fillna(False).astype(bool)
    df["pos_group"] = df["pos_group"].where(df["pos_group"].isin(POS_GROUPS), "SPEC")
    return df


def design(df: pd.DataFrame) -> pd.DataFrame:
    """Numeric feature matrix from on-field columns (no web signals)."""
    X = pd.DataFrame(index=df.index)
    f = lambda c: df[c].fillna(0).clip(lower=0)  # noqa: E731
    X["l_wav"] = np.log1p(f("w_av"))
    X["l_car_av"] = np.log1p(f("car_av"))
    X["probowls"] = np.sqrt(f("probowls"))
    X["allpro"] = np.sqrt(f("allpro"))
    X["hof"] = df["hof"].astype(float)
    if "heisman" in df:
        X["heisman"] = df["heisman"].fillna(0).astype(float)
    X["l_games"] = np.log1p(np.maximum(f("dgames"), f("games99")))
    X["l_fppr"] = np.log1p(f("fppr"))
    X["l_fppr_best"] = np.log1p(f("fppr_best"))
    X["l_fppr_recent"] = np.log1p(f("fppr_recent"))
    X["l_post"] = np.log1p(f("post_games"))
    X["l_qbstarts"] = np.log1p(f("qb_starts"))
    X["sb_starts"] = np.sqrt(f("sb_starts"))
    X["l_snaps"] = np.log1p(f("snaps"))
    X["l_snaps_recent"] = np.log1p(f("snaps_recent"))
    X["l_seasons"] = np.log1p((df["last"] - df["rookie"]).clip(lower=0).fillna(0) + 1)
    X["l_sacks_ints"] = np.log1p(f("sacks") + f("ints"))
    pick = df["draft_pick"].fillna(300).clip(1, 300)
    X["drafted"] = df["draft_pick"].notna().astype(float)
    X["first_round"] = (df["draft_round"] == 1).astype(float)
    X["l_pick"] = np.log(pick)
    rec = (CURRENT_SEASON - df["last"]).clip(lower=0)
    X["active"] = (df["last"] >= CURRENT_SEASON - 1).astype(float)
    X["recency"] = np.exp(-rec / 10.0)
    X["era_pre99"] = (df["last"] < 1999).astype(float)
    X["rookie_cur"] = (df["rookie"] >= CURRENT_SEASON).astype(float)
    for g in POS_GROUPS[1:]:
        X[f"pos_{g}"] = (df["pos_group"] == g).astype(float)
    X = X.drop(columns=["l_car_av"]).fillna(0.0)
    return X


def pre1999_share(df: pd.DataFrame) -> pd.Series:
    """Share of a career played before 1999, where the league tables have no stats (and before
    1980 no draft data either): how blind the on-field features are to this player."""
    span = (df["last"] - df["rookie"] + 1).clip(lower=1)
    return ((1999 - df["rookie"]) / span).clip(0, 1).fillna(0)


def design_field(df: pd.DataFrame) -> pd.DataFrame:
    """`design` plus the extra on-field terms of the prominence model behind `z_field`:
    Super Bowl games and wins, touchdowns, receptions, field goals, honours per position group,
    and honours interacted with the pre-1999 share (Super Bowls and stats before 1999 are invisible,
    so a Hall of Famer from then is otherwise underrated)."""
    X = design(df)
    f = lambda c: df[c].fillna(0).clip(lower=0) if c in df else pd.Series(0.0, index=df.index)  # noqa: E731
    pre = pre1999_share(df)
    X["pre1999"] = pre
    X["hof_pre"] = X["hof"] * pre
    X["pb_pre"] = X["probowls"] * pre
    X["ap_pre"] = X["allpro"] * pre
    X["l_sb_games"] = np.log1p(f("sb_games"))
    X["sb_wins"] = np.sqrt(f("sb_wins"))
    X["l_scrim_tds"] = np.log1p(f("scrim_tds"))
    X["l_pass_tds"] = np.log1p(f("pass_tds"))
    X["l_receptions"] = np.log1p(f("receptions"))
    X["l_fgm"] = np.log1p(f("fgm"))
    X["probowls2"] = X["probowls"] ** 2
    X["allpro2"] = X["allpro"] ** 2
    for g in POS_GROUPS:
        grp = (df["pos_group"] == g).astype(float)
        if g in ("QB", "RB", "WR", "TE"):
            X[f"fppr_{g}"] = X["l_fppr"] * grp
        X[f"pb_{g}"] = X["probowls"] * grp
        X[f"ap_{g}"] = X["allpro"] * grp
    return X.fillna(0.0)

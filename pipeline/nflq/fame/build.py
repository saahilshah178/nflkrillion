"""Build the web-fame estimate: data/fame/{players,teams,coaches,colleges}.csv and aliases.json.

    python -m nflq.fame.build                 # SPARQL (cached), fetch missing pageviews (75 min budget), write outputs
    python -m nflq.fame.build --minutes 10    # smaller fetch budget
    python -m nflq.fame.build --no-fetch      # no pageview fetching (SPARQL still allowed if not cached)
    python -m nflq.fame.build --offline       # no network at all: rebuild outputs from the caches
    python -m nflq.fame.build --queue-only    # just rewrite the fetch queue (for a fetcher running elsewhere)

Composite (all in log10 of annual English-Wikipedia pageviews):
    z_pv = 0.35 * log10(views12 + 50) + 0.65 * log10(views_all + 50)       (monthly series fetched)
    z_pv ~ calibrated from the last-60-day views (+ sitelinks, recency)      (only the bulk 60-day pull)
    z    = z_pv + 0.15 * (sitelink-implied z - z_pv)                         (nudge by sitelinks)
    unmeasured: ridge regression on web + on-field features, minus a no-article penalty.
    z_field: on-field prominence, a robust ridge regression of z on on-field features only (every player);
             with `coach` and `hof_pre1999` it feeds the playing fame of question priors (fame_table.play_z).
See data/fame/README.md for the numbers.
"""
from __future__ import annotations

import argparse
import json
import re
import threading
import time
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from ..core import DATA, Ctx, make_ctx, norm_name, slugify
from ..teams import TEAMS
from . import bulk60, match, pageviews
from . import wikidata as wd
from .features import design, design_field, onfield, pre1999_share
from .model import Ridge, cv_stats
from .net import FAME_CACHE

OUT = DATA / "fame"
QUEUE = FAME_CACHE / "pv_queue.txt"  # monthly series (slow host): most valuable first
QUEUE_BULK = FAME_CACHE / "b60_queue.txt"  # 60-day bulk pull: everything
W12, WALL = 0.35, 0.65
FLOOR = 50.0
SITELINK_NUDGE = 0.15
N_COLLEGES = 160
OTHER_CAREER_SHRINK = 0.5
FIELD_ALPHA = 3.0
# Occupations that bring web fame unrelated to football.
OTHER_CAREER = {
    "actor", "television actor", "film actor", "voice actor", "stage actor", "professional wrestler",
    "mixed martial arts fighter", "boxer", "politician", "rapper", "record producer", "singer", "musician",
    "composer", "reality television participant", "film producer", "film director", "screenwriter",
    "comedian", "YouTuber",
}


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------


def load(ctx: Ctx, offline: bool) -> dict[str, Any]:
    df = onfield(ctx)
    pm, dropped = match.match_players(df, offline)
    df = df.merge(pm, on="pid", how="left")
    hon = wd.honours(offline)
    df["hof"] = df.hof | df.qid.map(lambda q: "hof" in hon.get(q, ())).astype(bool)
    df["heisman"] = df.qid.map(lambda q: "heisman" in hon.get(q, ())).astype(float)
    occ = wd.occupations(df.qid.dropna(), offline)
    df["other_career"] = df.qid.map(lambda q: ", ".join(sorted(occ.get(q, set()) & OTHER_CAREER)))

    coach_rows = ctx.q("""
        SELECT name, count(*) AS games, max(season) AS last FROM (
            SELECT home_coach AS name, season FROM games UNION ALL SELECT away_coach, season FROM games)
        GROUP BY name""")
    coaches = pd.DataFrame(coach_rows)
    ci = match.coach_items(list(coaches.name), offline)
    coaches["id"] = coaches.name.map(slugify)
    for k in ("qid", "title", "sitelinks", "statements"):
        coaches[k] = coaches.name.map(lambda n, k=k: ci.get(n, {}).get(k))
    # A player who is also a `games` head coach (same Wikidata item): his article and pageviews
    # are mostly about the coach.
    coach_qids = set(coaches.qid.dropna())
    df["coach"] = df.qid.isin(coach_qids) & df.qid.notna()

    col_rows = ctx.q("SELECT college AS name, count(*) AS picks FROM draft WHERE college IS NOT NULL GROUP BY 1 ORDER BY 2 DESC, 1")
    colleges = pd.DataFrame(col_rows).head(N_COLLEGES)
    co = match.college_items(list(colleges.name), offline)
    colleges["id"] = colleges.name.map(slugify)
    for k in ("qid", "title", "sitelinks", "statements"):
        colleges[k] = colleges.name.map(lambda n, k=k: co.get(n, {}).get(k))

    teams = pd.DataFrame({"id": list(TEAMS), "title": [match.team_titles()[a] for a in TEAMS]})

    # fill qid / sitelinks for entity titles known only by name
    need = [t for t in list(colleges.title) + list(teams.title) if isinstance(t, str)]
    info = wd.items_by_title(need, "titles_ent", offline)
    for frame in (colleges, teams):
        for k in ("qid", "sitelinks", "statements"):
            have = frame[k] if k in frame else pd.Series([None] * len(frame))
            frame[k] = [h if h is not None and h == h else info.get(t, {}).get(k) for h, t in zip(have, frame.title)]
    colleges.loc[colleges.qid.isna(), "title"] = None  # title guessed but no such article

    return {"players": df, "dropped": dropped, "coaches": coaches, "colleges": colleges, "teams": teams}


def views_table(titles: list[str]) -> pd.DataFrame:
    """title -> v12, vall (monthly, if fetched), views60, length (bulk, if fetched)."""
    pv = pageviews.cached(pageviews.connect())
    b6 = bulk60.cached(bulk60.connect())
    rows = []
    for t in dict.fromkeys(titles):
        rec: dict[str, Any] = {"title": t}
        p = pv.get(t)
        if p and p["status"] in (200, 404):
            v12, vall = pageviews.summarize(p["months"], p["end"])
            rec.update(v12=v12, vall=vall, pv_fetched=p["fetched"])
        b = b6.get(t)
        if b and not b["missing"] and b["n_days"] >= 30:
            rec.update(views60=b["views60"] * 60 / b["n_days"], length=b["length"], b60_fetched=b["fetched"])
        elif b and b["missing"]:
            rec.update(missing=True)
        rows.append(rec)
    out = pd.DataFrame(rows)
    for c in ("v12", "vall", "views60", "length", "missing", "pv_fetched", "b60_fetched"):
        if c not in out:
            out[c] = np.nan
    return out


# ---------------------------------------------------------------------------
# Fetch queue
# ---------------------------------------------------------------------------


def write_queue(st: dict[str, Any], seed: int = 7) -> list[str]:
    """All titles, most valuable first. Entities lead; players are ordered by measured recent
    views when known (else predicted), with a stratified calibration sample interleaved so the
    monthly series covers the whole fame range, not just the top."""
    df = st["players"]
    titled = df[df.title.notna()].copy()
    vt = views_table(list(titled.title)).set_index("title")
    titled["lv60"] = np.log10(titled.title.map(vt["views60"]) + 5)
    X = design(titled).assign(l_sl=np.log1p(titled.sitelinks.fillna(0)))
    known = titled.lv60.notna().to_numpy()
    if known.sum() > 200:
        m = Ridge(3.0).fit(X[known], titled.lv60[known].to_numpy())
        pred = m.predict(X)
    else:
        pred = X["l_sl"].to_numpy() + 0.3 * X["l_qbstarts"].to_numpy() + 0.2 * X["l_fppr"].to_numpy()
    titled["prio"] = np.where(known, titled.lv60, pred) + 0.25 * X["l_sl"].to_numpy()
    titled = titled.sort_values("prio", ascending=False)
    ranked = list(dict.fromkeys(titled.title))
    rng = np.random.default_rng(seed)
    tail = ranked[150:]
    sample = [tail[i] for i in rng.choice(len(tail), size=min(200, len(tail)), replace=False)] if tail else []
    sset = set(sample)
    head = [t for t in ranked[150:] if t not in sset]
    inter: list[str] = []
    for i in range(max(len(head), len(sample))):
        inter += head[i : i + 1] + sample[i : i + 1]
    ents = [t for t in st["colleges"].title if isinstance(t, str)] + \
        [t for t in st["coaches"].sort_values("games", ascending=False).title if isinstance(t, str)]
    teams = list(st["teams"].title)
    col_t = [t for t in st["colleges"].title if isinstance(t, str)]
    coach_t = [t for t in st["coaches"].sort_values("games", ascending=False).title if isinstance(t, str)]
    monthly = list(dict.fromkeys(teams + ranked[:150] + col_t[:50] + coach_t[:30] + inter + ents))
    bulk = list(dict.fromkeys(teams + ranked[:150] + ents + ranked[150:]))
    QUEUE.parent.mkdir(parents=True, exist_ok=True)
    QUEUE.write_text("\n".join(monthly) + "\n")
    QUEUE_BULK.write_text("\n".join(bulk) + "\n")
    final = monthly
    return final


def fetch(minutes: float) -> None:
    """Run the monthly and bulk fetchers side by side (different hosts) for up to `minutes`."""
    ts = [
        threading.Thread(target=pageviews.run, args=(QUEUE, minutes)),
        threading.Thread(target=bulk60.run, args=(QUEUE_BULK, minutes)),
    ]
    for t in ts:
        t.start()
    for t in ts:
        t.join()


# ---------------------------------------------------------------------------
# Composite
# ---------------------------------------------------------------------------


def _l(x: pd.Series) -> pd.Series:
    return np.log10(x.astype(float) + FLOOR)


def composite(st: dict[str, Any]) -> dict[str, Any]:
    df = st["players"].copy()
    ent_titles = [t for f in ("teams", "coaches", "colleges") for t in st[f].title if isinstance(t, str)]
    vt = views_table(list(df.title.dropna()) + ent_titles).set_index("title")
    for c in ("v12", "vall", "views60", "length", "missing"):
        df[c] = df.title.map(vt[c]) if len(vt) else np.nan
    df.loc[df.missing == True, "title"] = None  # noqa: E712  (title no longer resolves)

    X = design(df)
    X["l_sl"] = np.log1p(df.sitelinks.fillna(0))
    X["l_st"] = np.log1p(df.statements.fillna(0))
    X["has_item"] = df.qid.notna().astype(float)
    X["has_article"] = df.title.notna().astype(float)
    X["l_len"] = np.log1p(df.length.fillna(0))

    monthly = df.vall.notna()
    df["z_pv"] = np.where(monthly, W12 * _l(df.v12) + WALL * _l(df.vall), np.nan)
    df["source"] = np.where(monthly, "monthly", "")
    report: dict[str, Any] = {}

    # Calibrate 60-day views -> z_pv on players that have both.
    has60 = df.views60.notna()
    C = pd.DataFrame({
        "lv60": np.log10(df.views60.fillna(0) + 5),
        "l_sl": X.l_sl, "l_len": X.l_len, "active": X.active, "recency": X.recency,
        "era_pre99": X.era_pre99, "l_post": X.l_post, "hof": X.hof, "probowls": X.probowls,
    })
    both = (monthly & has60).to_numpy()
    cal = Ridge(0.5).fit(C[both], df.z_pv[both].to_numpy())
    report["calibration"] = {**cv_stats(C[both], df.z_pv[both].to_numpy(), 0.5),
                             "simple_r2": float(np.corrcoef(C.lv60[both], df.z_pv[both])[0, 1] ** 2)}
    only60 = (has60 & ~monthly).to_numpy()
    df.loc[only60, "z_pv"] = cal.predict(C[only60])
    df.loc[only60, "source"] = "views60"
    measured = df.z_pv.notna().to_numpy()

    # Sitelink nudge: move 15% of the way to the z implied by the sitelink count.
    sl_fit = np.polyfit(X.l_sl[measured & (df.sitelinks.notna().to_numpy())], df.z_pv[measured & df.sitelinks.notna().to_numpy()], 1)
    z_sl = np.polyval(sl_fit, X.l_sl)
    df["z"] = np.where(measured, df.z_pv + SITELINK_NUDGE * (z_sl - df.z_pv), np.nan)
    report["sitelink_fit"] = [float(v) for v in sl_fit]

    # Fame from a second career (actor, wrestler, politician...) says little about how often fans
    # name the player in a football quiz. For players without football honours, halve the excess of
    # z over the on-field model, before the imputation models are fit.
    field_cols0 = [c for c in X.columns if c not in ("l_sl", "l_st", "has_item", "has_article", "l_len")]
    zf0 = Ridge(3.0).fit(X.loc[measured, field_cols0], df.z[measured].to_numpy()).predict(X[field_cols0])
    other = (df.other_career.fillna("") != "") & (df.probowls.fillna(0) == 0) & (df.allpro.fillna(0) == 0) \
        & ~df.hof & (df.heisman == 0) & pd.Series(measured, index=df.index) & (df.z > zf0 + 0.5)
    df.loc[other, "z"] = zf0[other] + OTHER_CAREER_SHRINK * (df.z[other] - zf0[other])
    df["other_adj"] = other
    report["other_career_adjusted"] = df.loc[other, ["name", "other_career"]].values.tolist()

    # Regression for the unmeasured.
    y = df.z[measured].to_numpy()
    # article length is only known for fetched titles, so it cannot be used to impute the rest
    web_cols = [c for c in X.columns if c != "l_len"]
    field_cols = [c for c in X.columns if c not in ("l_sl", "l_st", "has_item", "has_article", "l_len")]
    full = Ridge(3.0).fit(X.loc[measured, web_cols], y)
    field = Ridge(3.0).fit(X.loc[measured, field_cols], y)
    report["full_model"] = cv_stats(X.loc[measured, web_cols], y, 3.0)
    report["field_model"] = cv_stats(X.loc[measured, field_cols], y, 3.0)
    report["full_importance"] = [(c, round(float(v), 3)) for c, v in full.importance()[:12]]
    report["field_importance"] = [(c, round(float(v), 3)) for c, v in field.importance()[:12]]
    q10, q25 = np.quantile(y, [0.10, 0.25])
    report["measured_quantiles"] = {k: float(v) for k, v in zip(("q10", "q25", "q50", "q90"), np.quantile(y, [0.1, 0.25, 0.5, 0.9]))}

    um = ~measured
    art = um & df.title.notna().to_numpy()
    item_only = um & df.title.isna().to_numpy() & df.qid.notna().to_numpy()
    nothing = um & df.qid.isna().to_numpy()
    df.loc[art, "z"] = full.predict(X[art])
    df.loc[art, "source"] = "imputed_article"
    # No English article: nobody reads about them on Wikipedia, and English Wikipedia covers nearly
    # everyone who played a regular-season game, so these sit below the measured distribution:
    # start from its 1st percentile, step down, and spread by on-field prominence.
    q01 = float(np.quantile(y, 0.01))
    report["no_article_anchor"] = q01
    zf_all = field.predict(X[field_cols])
    for mask, step, name in ((item_only, 0.6, "imputed_item"), (nothing, 1.0, "imputed_field")):
        if mask.any():
            dev = zf_all[mask] - np.median(zf_all[mask])
            df.loc[mask, "z"] = np.minimum(q01 - step + 0.6 * dev, q10)
            df.loc[mask, "source"] = name
    df["z"] = df.z.clip(lower=1.0)

    # On-field prominence (`z_field`): the z a player's on-field record alone predicts, for every
    # player. A richer on-field design than the imputation model (Super Bowls, touchdowns, field
    # goals, honours by position and by era), fit on the measured players with one robust re-weighting
    # pass so that off-field stories (the very cases z_field exists to expose) do not pull the fit.
    XF = design_field(df)
    yf = df.z[measured].to_numpy()
    prom = Ridge(FIELD_ALPHA).fit(XF[measured], yf)
    res0 = yf - prom.predict(XF[measured])
    s0 = float(np.std(res0))
    wts = np.minimum(1.0, 2.0 * s0 / np.maximum(np.abs(res0), 1e-9))
    prom = Ridge(FIELD_ALPHA).fit(XF[measured], yf, wts)
    df["z_field"] = prom.predict(XF)
    df["hof_pre1999"] = np.where(df.hof, pre1999_share(df), 0.0)
    report["prominence_model"] = {**cv_stats(XF.loc[measured], yf, FIELD_ALPHA), "robust_weights_below_1": int((wts < 1).sum())}
    report["prominence_importance"] = [(c, round(float(v), 3)) for c, v in prom.importance()[:12]]
    gap = (df.z - df.z_field)[measured]
    report["prominence_gap_quantiles"] = {k: float(v) for k, v in zip(("q50", "q90", "q97", "q99"), np.quantile(gap, [0.5, 0.9, 0.97, 0.99]))}
    report["coach_players"] = df.loc[df.coach, ["name", "z", "z_field"]].round(3).values.tolist()
    df["measured"] = measured.astype(int)
    report["counts"] = {
        "players": int(len(df)), "wikidata": int(df.qid.notna().sum()), "article": int(df.title.notna().sum()),
        "monthly": int(monthly.sum()), "views60_only": int(only60.sum()), "measured": int(measured.sum()),
        "imputed_article": int(art.sum()), "imputed_item": int(item_only.sum()), "imputed_field": int(nothing.sum()),
        "match_how": {k: int(v) for k, v in df.how.value_counts().items()},
    }

    # Entities: same pageview formula; 60-day-only via a views-only calibration.
    simple = Ridge(0.1).fit(C.loc[both, ["lv60"]], df.z_pv[both].to_numpy())
    ents = {}
    for kind in ("teams", "coaches", "colleges"):
        e = st[kind].copy()
        for c in ("v12", "vall", "views60"):
            e[c] = e.title.map(vt[c]) if len(vt) else np.nan
        m = e.vall.notna()
        e["z"] = np.where(m, W12 * _l(e.v12) + WALL * _l(e.vall), np.nan)
        o = e.views60.notna() & ~m
        if o.any():
            e.loc[o, "z"] = simple.predict(pd.DataFrame({"lv60": np.log10(e.views60[o] + 5)}))
        e["source"] = np.where(m, "monthly", np.where(o, "views60", "imputed"))
        ents[kind] = e
    co = ents["coaches"]
    mm = co.z.notna()
    if mm.sum() > 10 and (~mm).any():
        fit = np.polyfit(np.log1p(co.games[mm]), co.z[mm], 1)
        co.loc[~mm, "z"] = np.minimum(np.polyval(fit, np.log1p(co.games[~mm])), co.z[mm].quantile(0.25)) - 0.3
    cl = ents["colleges"]
    mm = cl.z.notna()
    if mm.sum() > 10 and (~mm).any():
        fit = np.polyfit(np.log1p(cl.picks[mm]), cl.z[mm], 1)
        cl.loc[~mm, "z"] = np.minimum(np.polyval(fit, np.log1p(cl.picks[~mm])), cl.z[mm].quantile(0.25)) - 0.3
    report["entity_counts"] = {k: {"n": int(len(v)), **{s: int((v.source == s).sum()) for s in ("monthly", "views60", "imputed")}}
                               for k, v in ents.items()}
    return {"players": df, "ents": ents, "report": report, "models": {"full": full, "field": field, "cal": cal}}


# ---------------------------------------------------------------------------
# Aliases
# ---------------------------------------------------------------------------

# Well-known nicknames Wikidata lacks: (name, position, a season played, aliases).
EXTRA_ALIASES = [
    ("Calvin Johnson", "WR", 2012, ["Megatron"]),
    ("Terrell Owens", "WR", 2004, ["T.O."]),
    ("Ben Roethlisberger", "QB", 2010, ["Big Ben"]),
    ("Brian Dawkins", "S", 2005, ["Weapon X"]),
    ("Darrelle Revis", "CB", 2010, ["Revis Island"]),
    ("Jerome Bettis", "RB", 2000, ["The Bus"]),
    ("Steve Smith", "WR", 2008, ["Steve Smith Sr."]),
    ("Michael Strahan", "DE", 2001, ["Stray"]),
    ("Rob Gronkowski", "TE", 2015, ["Gronk"]),
    ("Christian Okoye", "RB", 1989, ["The Nigerian Nightmare"]),
    ("Craig Heyward", "RB", 1993, ["Ironhead"]),
    ("Ed Jones", "DE", 1980, ["Too Tall Jones"]),
    ("Joe Greene", "DT", 1979, ["Mean Joe Greene"]),
    ("DeSean Jackson", "WR", 2010, ["D-Jax"]),
    ("Antonio Brown", "WR", 2016, ["AB"]),
    ("Saquon Barkley", "RB", 2024, ["Saquads"]),
    ("Patrick Mahomes", "QB", 2022, ["Showtime"]),
    ("Johnny Manziel", "QB", 2014, ["Johnny Football"]),
    ("Robert Griffin", "QB", 2012, ["RG3", "RGIII", "Robert Griffin III"]),
    ("Fred Taylor", "RB", 2003, ["Fragile Fred"]),
    ("Ickey Woods", "RB", 1989, ["Ickey"]),
    ("Deacon Jones", "DE", 1974, ["Secretary of Defense"]),
    ("Kenny Stabler", "QB", 1977, ["The Snake"]),
    ("Tony Gonzalez", "TE", 2005, ["Tony G"]),
    ("Earl Campbell", "RB", 1980, ["The Tyler Rose"]),
    ("DK Metcalf", "WR", 2021, ["D. K. Metcalf"]),
    ("A.J. Brown", "WR", 2023, ["AJ Brown"]),
    ("CeeDee Lamb", "WR", 2023, ["Cee Dee Lamb"]),
    ("Michael Vick", "QB", 2010, ["Mike Vick"]),
]

_JUNK = re.compile(r"[0-9()\[\]/@:]|^[A-Z]\.?\s?[A-Z]\.?$")


def build_aliases(df: pd.DataFrame, offline: bool, resolver: Any = None) -> dict[str, list[str]]:
    have = df[df.qid.notna()]
    raw = wd.aliases(have.qid, offline)
    by_pid: dict[str, list[str]] = {}
    all_names = Counter(norm_name(n) for n in df.name)
    counts: Counter[str] = Counter()
    cand: dict[str, list[str]] = {}
    for r in have.itertuples():
        a = raw.get(r.qid, {})
        real = norm_name(r.name)
        real_toks = set(real.split())
        keep = []
        for kind in ("nickname", "alias", "birthname"):
            for v in sorted(a.get(kind, ())):
                v = v.strip()
                n = norm_name(v)
                if not n or n == real or len(v) > 32 or _JUNK.search(v) or not re.fullmatch(r"[A-Za-z .'\-&\"]+", v):
                    continue
                toks = n.split()
                if real_toks <= set(toks) and len(toks) > len(real_toks):
                    continue  # full legal name with middle names
                if set(toks) < real_toks:
                    continue  # just a surname or first name
                if kind != "nickname" and len(toks) >= 3:
                    continue  # legal names with middle names
                rt = real.split()
                if len(toks) >= 2 and len(rt) >= 2 and toks[-1] == rt[-1] and toks[0][0] == rt[0][0]:
                    continue  # Joseph Mixon for Joe Mixon: formal spelling of the same name
                if all_names.get(n, 0) and n != real:
                    continue  # another player's actual name
                if any(norm_name(k) == n for k in keep):
                    continue
                keep.append(v)
        if keep:
            cand[r.pid] = keep
            counts.update({norm_name(k) for k in keep})
    for pid, keep in cand.items():
        k2 = [k for k in keep if counts[norm_name(k)] == 1]
        if k2:
            by_pid[pid] = k2
    if resolver is not None:
        for name, pos, year, extra in EXTRA_ALIASES:
            pid = resolver.find(name, pos=pos, year=year)
            if not pid or not extra:
                continue
            cur = by_pid.setdefault(pid, [])
            for e in extra:
                if norm_name(e) not in {norm_name(c) for c in cur} and norm_name(e) != norm_name(df.loc[df.pid == pid, "name"].iloc[0]):
                    cur.append(e)
    return {k: v for k, v in by_pid.items() if v}


# ---------------------------------------------------------------------------
# Outputs
# ---------------------------------------------------------------------------


def _fmt(x: Any, nd: int = 0) -> str:
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return ""
    return f"{x:.{nd}f}" if nd else str(int(round(float(x))))


def write_outputs(res: dict[str, Any], aliases: dict[str, list[str]]) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    df = res["players"].sort_values("z", ascending=False)
    monthly = df.vall.notna()
    lines = ["pid,z,z_field,coach,hof_pre1999,measured,views12,views_all,sitelinks,qid,title"]
    for r, mo in zip(df.itertuples(), monthly):
        title = r.title if isinstance(r.title, str) else ""
        if "," in title or '"' in title:
            title = '"' + title.replace('"', '""') + '"'
        lines.append(",".join([
            r.pid, f"{r.z:.3f}", f"{r.z_field:.3f}", str(int(bool(r.coach))), f"{r.hof_pre1999:.2f}", str(int(r.measured)),
            _fmt(r.v12) if mo else "", _fmt(r.vall) if mo else "",
            _fmt(r.sitelinks) if isinstance(r.qid, str) else "",
            r.qid if isinstance(r.qid, str) else "", title,
        ]))
    (OUT / "players.csv").write_text("\n".join(lines) + "\n")
    for kind in ("teams", "coaches", "colleges"):
        e = res["ents"][kind].sort_values("z", ascending=False)
        (OUT / f"{kind}.csv").write_text("id,z\n" + "".join(f"{i},{z:.3f}\n" for i, z in zip(e.id, e.z)))
    (OUT / "aliases.json").write_text(json.dumps(dict(sorted(aliases.items(), key=lambda kv: int(kv[0]) if kv[0].isdigit() else 10**9)), indent=0, ensure_ascii=False) + "\n")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true", help="no network: rebuild outputs from caches only")
    ap.add_argument("--no-fetch", action="store_true", help="skip pageview fetching")
    ap.add_argument("--queue-only", action="store_true", help="only rewrite the fetch queue")
    ap.add_argument("--minutes", type=float, default=75, help="pageview fetch budget")
    a = ap.parse_args(argv)
    t0 = time.time()
    ctx = make_ctx()
    st = load(ctx, a.offline)
    print(f"loaded + matched in {time.time() - t0:.0f}s")
    write_queue(st)
    if a.queue_only:
        return
    if not (a.offline or a.no_fetch):
        fetch(a.minutes)
        write_queue(st)
    res = composite(st)
    try:
        al = build_aliases(res["players"], a.offline, ctx.resolver)
    except FileNotFoundError as e:
        # offline and a SPARQL alias chunk is not cached (the matched set of items changed):
        # keep the aliases already committed rather than failing the whole rebuild
        if not a.offline or not (OUT / "aliases.json").exists():
            raise
        print(f"aliases: {e}; keeping the existing {OUT / 'aliases.json'}")
        al = {str(k): list(v) for k, v in json.loads((OUT / "aliases.json").read_text(encoding="utf-8")).items()}
    write_outputs(res, al)
    from .validate import report as vreport

    vreport(ctx, st, res, al)
    print(json.dumps(res["report"]["counts"], indent=1))
    print(f"done in {(time.time() - t0) / 60:.1f} min")


if __name__ == "__main__":
    main()

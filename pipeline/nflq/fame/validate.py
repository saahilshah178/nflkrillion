"""Face-validity table, suspicious-match list, coverage and the generated data/fame/README.md."""
from __future__ import annotations

import json
from pathlib import Path
from datetime import date
from typing import Any

import numpy as np
import pandas as pd

from ..core import Ctx
from .build import OUT, SITELINK_NUDGE, W12, WALL

# (label, name, pos hint, year hint) - spread across the fame range
FACE = [
    ("", "Tom Brady", "QB", 2010), ("", "Patrick Mahomes", "QB", 2022), ("", "Travis Kelce", "TE", 2022),
    ("", "Aaron Rodgers", "QB", 2015), ("", "Peyton Manning", "QB", 2010), ("", "Jerry Rice", "WR", 1995),
    ("", "Walter Payton", "RB", 1980), ("", "Barry Sanders", "RB", 1995), ("", "Lawrence Taylor", "LB", 1985),
    ("", "Dan Marino", "QB", 1990), ("", "Randy Moss", "WR", 2005), ("Tebow", "Tim Tebow", "QB", 2011),
    ("", "Colin Kaepernick", "QB", 2013), ("Bills QB", "Josh Allen", "QB", 2022),
    ("Jaguars edge, same name", "Josh Hines-Allen", "DE", 2022),
    ("Vikings RB", "Adrian Peterson", "RB", 2012), ("Bears RB, same name", "Adrian Peterson", "RB", 2005),
    ("", "Lamar Jackson", "QB", 2022), ("", "Justin Jefferson", "WR", 2022), ("", "Aaron Donald", "DT", 2020),
    ("", "Saquon Barkley", "RB", 2024), ("", "Chad Johnson", "WR", 2008), ("", "Jason Kelce", "C", 2020),
    ("", "Justin Tucker", "K", 2020), ("", "Johnny Manziel", "QB", 2014), ("", "Ryan Leaf", "QB", 1999),
    ("mid-level starter", "Jakobi Meyers", "WR", 2024), ("mid-level starter", "Tyler Lockett", "WR", 2022),
    ("mid-level starter", "Jonnu Smith", "TE", 2024), ("starting guard", "Dalton Risner", "G", 2021),
    ("1990s Pro Bowl guard", "Ruben Brown", "G", 1998), ("1990s Pro Bowl guard", "Nate Newton", "G", 1994),
    ("long snapper", "Morgan Cox", "LS", 2020), ("long snapper (also a magician)", "Jon Dorenbos", "LS", 2010),
    ("long snapper", "Zach Wood", "LS", 2020), ("punter", "Johnny Hekker", "P", 2018),
    ("backup QB", "Chase Daniel", "QB", 2015), ("1980s nose tackle", "Tim Krumrie", "NT", 1988),
]


def _resolve(ctx: Ctx, name: str, pos: str, year: int) -> str | None:
    pid = ctx.resolver.find(name, pos=pos, year=year)
    return pid or ctx.resolver.find(name, pos=pos, year=year, strict=False)


def face_table(ctx: Ctx, df: pd.DataFrame) -> pd.DataFrame:
    d = df.set_index("pid")
    rank = d.z.rank(ascending=False, method="min")
    rows = []
    for label, name, pos, year in FACE:
        pid = _resolve(ctx, name, pos, year)
        if pid is None or pid not in d.index:
            continue
        r = d.loc[pid]
        rows.append({"player": name, "note": label, "pos": r.pos, "years": f"{r.rookie}-{r.last}", "z": r.z,
                     "rank": int(rank[pid]), "source": r.source,
                     "views12": r.v12, "views_all": r.vall, "sitelinks": r.sitelinks})
    # one-game call-ups and anonymous recent players from the data itself
    cand = df[(df.rookie >= 2018) & (df.games99.fillna(0) == 1) & (df.qid.isna())]
    for r in cand.sort_values("pid").head(2).itertuples():
        rows.append({"player": r.name, "note": "one-game call-up, no article", "pos": r.pos,
                     "years": f"{r.rookie}-{r.last}", "z": r.z, "rank": int(rank[r.pid]), "source": r.source,
                     "views12": np.nan, "views_all": np.nan, "sitelinks": np.nan})
    return pd.DataFrame(rows).sort_values("z", ascending=False)


def suspicious(df: pd.DataFrame, n: int = 25) -> pd.DataFrame:
    """Measured players whose fame far exceeds what their on-field record predicts."""
    m = df[df.measured == 1].assign(gap=lambda x: x.z - x.z_field)
    return m.sort_values("gap", ascending=False).head(n)[["pid", "name", "pos", "rookie", "last", "how", "title", "z", "z_field", "gap"]]


def _md_table(df: pd.DataFrame, fmt: dict[str, str]) -> str:
    cols = list(df.columns)
    out = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for r in df.itertuples(index=False):
        cells = []
        for c, v in zip(cols, r):
            if v is None or (isinstance(v, float) and np.isnan(v)):
                cells.append("")
            elif c in fmt:
                cells.append(format(v, fmt[c]))
            else:
                cells.append(str(v))
        out.append("| " + " | ".join(cells) + " |")
    return "\n".join(out)


def report(ctx: Ctx, st: dict[str, Any], res: dict[str, Any], aliases: dict[str, list[str]]) -> None:
    df = res["players"]
    rep = res["report"]
    face = face_table(ctx, df)
    sus = suspicious(df)
    (OUT / "validation.json").write_text(json.dumps({
        "report": rep, "dropped_matches": st["dropped"],
        "face": json.loads(face.to_json(orient="records")),
        "suspicious": json.loads(sus.to_json(orient="records")),
    }, indent=1, default=str) + "\n")
    print(face.to_string(index=False))
    print(sus.to_string(index=False))
    write_readme(st, res, aliases, face, sus)


def write_readme(st, res, aliases, face, sus) -> None:
    from .pageviews import last_full_month

    df = res["players"]
    rep = res["report"]
    c = rep["counts"]
    y, m = last_full_month()
    cal = rep["calibration"]
    fm, fl = rep["full_model"], rep["field_model"]
    ec = rep["entity_counts"]
    notes = Path(__file__).with_name("notes.md")
    manual = notes.read_text() if notes.exists() else ""
    face_md = _md_table(
        face[["player", "note", "pos", "years", "z", "rank", "source", "views12", "views_all", "sitelinks"]],
        {"z": ".2f", "views12": ",.0f", "views_all": ",.0f", "sitelinks": ".0f"},
    )
    sus_md = _md_table(sus[["name", "pos", "rookie", "last", "how", "title", "z", "z_field"]], {"z": ".2f", "z_field": ".2f"})
    dropped = st["dropped"]
    text = f"""# Fame estimate (`data/fame/`)

Generated by `python -m nflq.fame.build` (code in `pipeline/nflq/fame/`). Pull date: {date.today().isoformat()};
monthly pageview window 2015-07 .. {y}-{m:02d}; 60-day window ending the pull date.

`z` is log10 of an entity's estimated **annual English-Wikipedia pageviews** (user agents only).
Superstars land around 6-7, a typical starter around 4, anonymous players around 2.

## Files

| file | rows | content |
|---|---|---|
| `players.csv` | {c['players']:,} | `pid,z,measured,views12,views_all,sitelinks,qid,title` - every pid in `players` |
| `teams.csv` | {ec['teams']['n']} | `id,z` for the 32 franchises |
| `coaches.csv` | {ec['coaches']['n']} | `id,z`, id = `slugify(name)` of every `games` head coach |
| `colleges.csv` | {ec['colleges']['n']} | `id,z`, id = `slugify(draft.college)`; the {ec['colleges']['n']} schools with most draft picks, measured on the football-program article |
| `aliases.json` | {len(aliases):,} players | nicknames / former names from Wikidata (P1449 nickname, P1477 birth name, English aliases), filtered |
| `validation.json` | | numbers behind this file, dropped matches, face-validity rows |

`measured` = 1 when real pageview counts went into z: either the full monthly series
(`views12`, `views_all` filled) or, for most players, the bulk last-60-day count (those two columns blank).
`measured` = 0 means z is a regression estimate.

## Signals

1. **Wikidata (SPARQL, bulk)**: players are mapped by Pro-Football-Reference id (P3561), then ESPN NFL id
   (P3686), then name + exact birth date among people whose occupation is American football player/coach.
   For each item: English Wikipedia title, sitelink count (number of Wikipedia language editions and
   other wikis with a page), statement count, aliases, nicknames.
2. **Wikipedia monthly pageviews** (Wikimedia REST per-article API, `user` agent, 2015-07 onward):
   `views12` = trailing 12 full months, `views_all` = mean annual views since 2015-07. Heavily rate limited
   from this network (about 300 titles/hour), so fetched in priority order for the most prominent players
   plus a stratified random calibration sample.
3. **Wikipedia last-60-day pageviews + article length** (MediaWiki action API `prop=pageviews|info`, 50
   titles per request, about 17,000 titles/hour): covers nearly every player with an article.
4. **On-field prominence** (league database): draft value (`w_av`), Pro Bowls, All-Pro, Hall of Fame,
   draft slot, games, fantasy points 1999+, postseason games, QB starts and Super Bowl starts, snaps 2012+,
   sacks + interceptions, seasons, position group, recency of last season.

## Formula

    z_pv = {W12} * log10(views12 + 50) + {WALL} * log10(views_all + 50)        (monthly series measured)
    z_pv = calibration(log10(views60), sitelinks, length, recency, era, honours)   (60-day only)
    z    = z_pv + {SITELINK_NUDGE} * (z_sitelinks - z_pv)                        (measured players)

The long-run mean gets the larger weight so a retired legend is not buried and a news spike is not
overrated. `z_sitelinks` = {rep['sitelink_fit'][1]:.2f} + {rep['sitelink_fit'][0]:.2f} * ln(1 + sitelinks), the z a player's
sitelink count implies (fit on measured players).

The 60-day calibration was fit on the {cal['n']} players with both pulls: cross-validated
R^2 = {cal['r2']:.3f}, residual SD = {cal['resid_sd']:.3f} (views60 alone: R^2 = {cal['simple_r2']:.3f}). The 60-day
window is in-season, so it overstates active players relative to retired ones; the recency and era terms
in the calibration correct most of that.

Unmeasured players (no article, or article not fetched) get a ridge regression fit on the
{fm['n']:,} measured players:

* **web + on-field model** (sitelinks, statements, has-item, has-article, article length, all on-field
  features): CV R^2 = {fm['r2']:.3f}, residual SD = {fm['resid_sd']:.3f}. Used for players with an English article
  but no fetched views.
* For a Wikidata item **without an English article**, the same model as if an article existed, minus 0.4,
  capped at the 25th percentile of measured z ({rep['measured_quantiles']['q25']:.2f}).
* **on-field-only model**: CV R^2 = {fl['r2']:.3f}, residual SD = {fl['resid_sd']:.3f}. For players with no Wikidata
  item at all: prediction minus 0.6, capped at the 10th percentile of measured z
  ({rep['measured_quantiles']['q10']:.2f}); floor 1.0.

Teams, coaches and colleges use the same pageview formula (60-day only: calibrated from views60 alone).
Unmeasured coaches/colleges are extrapolated from games coached / draft picks, minus 0.3.

Top regression weights (standardised): web model {', '.join(f'{k} {v:+.2f}' for k, v in rep['full_importance'][:8])};
on-field model {', '.join(f'{k} {v:+.2f}' for k, v in rep['field_importance'][:8])}.

## Coverage

| | players |
|---|---|
| in `players` | {c['players']:,} |
| matched to Wikidata | {c['wikidata']:,} (PFR id {c['match_how'].get('pfr', 0):,}, ESPN id {c['match_how'].get('espn', 0):,}, name + birth date {c['match_how'].get('name_dob', 0):,}) |
| with an English Wikipedia article | {c['article']:,} |
| pageviews measured | {c['measured']:,} (monthly series {c['monthly']:,}; 60-day only {c['views60_only']:,}) |
| imputed, article but not fetched | {c['imputed_article']:,} |
| imputed, Wikidata item but no article | {c['imputed_item']:,} |
| imputed, no Wikidata item | {c['imputed_field']:,} |

Teams: {ec['teams']}. Coaches: {ec['coaches']}. Colleges: {ec['colleges']}.

## Face validity

Rank is among all {c['players']:,} players.

{face_md}

## Wrong-entity guard

* Id matches whose Wikidata birth date differs by more than two years from the league data are
  dropped ({sum(1 for d in dropped if 'birth dates' in d['why'])} cases, e.g. a 1982-born Tommy Davis pointing at the 1934-born kicker's item).
* Name matches need the exact birth date and a football occupation; ambiguous ones are dropped
  ({sum(1 for d in dropped if 'several' in d['why'])}); an item claimed by two pids stays only with the one whose birth date agrees
  ({sum(1 for d in dropped if 'shared' in d['why'])} dropped).
* Measured players whose fame most exceeds the on-field model (all reviewed; see notes below):

{sus_md}

{manual}
"""
    (OUT / "README.md").write_text(text)

"""Map players, coaches, teams and colleges to Wikidata items / English Wikipedia titles.

Players: Pro-Football-Reference id (P3561) first, then ESPN NFL id (P3686),
then name + exact birth date among people whose occupation is American
football player/coach. Guards against wrong-entity matches:
  * an id match whose Wikidata birth date is more than 2 years off is dropped;
  * an item claimed by several pids is kept only for the pid whose birth date agrees;
  * name matches require exact birth date and a football occupation.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any

import pandas as pd

from ..core import norm_name, slugify
from ..teams import TEAMS, team_full
from . import wikidata as wd
from .net import qid as _qid
from .net import sparql


def _dob_gap(a: str | None, dobs: set[str]) -> int | None:
    if not isinstance(a, str) or not dobs:
        return None
    try:
        d = date.fromisoformat(a[:10])
        return min(abs((date.fromisoformat(x) - d).days) for x in dobs)
    except ValueError:
        return None


def _name_ok(player: str, label: str | None, title: str | None) -> bool:
    p = norm_name(player)
    for cand in (label, re.sub(r"\s*\(.*\)$", "", title or "")):
        if not cand:
            continue
        c = norm_name(cand)
        if c == p:
            return True
        pf, *_, pl = p.split() if " " in p else (p, p)
        cf, *_, cl = c.split() if " " in c else (c, c)
        if pl == cl and (pf[:3] == cf[:3] or pf[0] == cf[0] and len(pf) <= 2):
            return True
    return False


def match_players(df: pd.DataFrame, offline: bool = False) -> tuple[pd.DataFrame, list[dict[str, Any]]]:
    """Returns (one row per pid with qid/title/sitelinks/statements/how, list of dropped suspicious matches)."""
    pfr = wd.pfr_items(offline)
    espn = wd.espn_items(offline)
    out: dict[str, dict[str, Any]] = {}
    dropped: list[dict[str, Any]] = []
    for r in df.itertuples():
        for how, table, key in (("pfr", pfr, r.pfr_id), ("espn", espn, r.espn_id)):
            it = table.get(key or "")
            if not it:
                continue
            gap = _dob_gap(r.birth_date, it["dobs"])
            if gap is not None and gap > 730:
                dropped.append({"pid": r.pid, "name": r.name, "qid": it["qid"], "title": it["title"],
                                "why": f"{how} id match but birth dates {r.birth_date} vs {sorted(it['dobs'])}"})
                continue
            out[r.pid] = {**it, "how": how, "dob_gap": gap}
            break

    # name + birth date fallback
    rest = df[~df.pid.isin(out) & df.birth_date.notna()]
    people = wd.football_people_by_dob([b[:10] for b in rest.birth_date], offline)
    by_dob: dict[str, list[dict[str, Any]]] = {}
    for p in people:
        by_dob.setdefault(p["dob"], []).append(p)
    taken = {v["qid"] for v in out.values()}
    for r in rest.itertuples():
        hits = {p["qid"]: p for p in by_dob.get(r.birth_date[:10], []) if _name_ok(r.name, p["label"], p["title"])}
        hits = {k: v for k, v in hits.items() if k not in taken}
        if len(hits) == 1:
            it = next(iter(hits.values()))
            out[r.pid] = {**it, "dobs": {it["dob"]}, "how": "name_dob", "dob_gap": 0}
        elif len(hits) > 1:
            dropped.append({"pid": r.pid, "name": r.name, "qid": ",".join(hits), "title": "",
                            "why": "several Wikidata people share name and birth date"})

    # last resort: English titles "<Name> (American football)" etc. for football people born within a year
    rest = df[~df.pid.isin(out)]
    taken = {v["qid"] for v in out.values()}
    suffixes = ["", " (American football)", " (gridiron football)", " (American football player)", " (football player)"]
    cands = {r.pid: [f"{r.name}{s}" for s in suffixes] for r in rest.itertuples()}
    found = football_titles(sorted({t for ts in cands.values() for t in ts}), offline)
    for r in rest.itertuples():
        hits = {}
        for t in cands[r.pid]:
            it = found.get(t)
            if not it or it["qid"] in taken:
                continue
            gap = _dob_gap(r.birth_date, it["dobs"])
            if gap is not None and gap <= 400:
                hits[it["qid"]] = {**it, "dob_gap": gap}
        if len(hits) == 1:
            it = next(iter(hits.values()))
            out[r.pid] = {**it, "how": "title_dob"}
            taken.add(it["qid"])

    # an item claimed by several pids
    claims: dict[str, list[str]] = {}
    for pid, v in out.items():
        claims.setdefault(v["qid"], []).append(pid)
    for q, pids in claims.items():
        if len(pids) < 2:
            continue
        exact = [p for p in pids if out[p]["dob_gap"] == 0]
        keep = exact[0] if len(exact) == 1 else None
        for p in pids:
            if p != keep:
                dropped.append({"pid": p, "name": df.loc[df.pid == p, "name"].iloc[0], "qid": q,
                                "title": out[p]["title"], "why": f"item shared by pids {pids}"})
                del out[p]

    rows = [
        {"pid": pid, "qid": v["qid"], "title": v.get("title") or None, "sitelinks": v["sitelinks"],
         "statements": v["statements"], "how": v["how"], "dob_gap": v["dob_gap"]}
        for pid, v in out.items()
    ]
    return pd.DataFrame(rows), dropped


def football_titles(titles: list[str], offline: bool = False) -> dict[str, dict[str, Any]]:
    """English title -> item record, only for people with a football occupation and a birth date."""
    out: dict[str, dict[str, Any]] = {}
    for i in range(0, len(titles), 200):
        chunk = titles[i : i + 200]
        vals = " ".join('"' + t.replace("\\", "\\\\").replace('"', '\\"') + '"@en' for t in chunk)
        q = f"""SELECT ?title ?item ?sl ?st ?dob WHERE {{
  VALUES ?title {{ {vals} }}
  ?a schema:name ?title; schema:isPartOf <https://en.wikipedia.org/>; schema:about ?item.
  ?item wdt:P106 wd:Q19204627; wdt:P569 ?dob; wikibase:sitelinks ?sl; wikibase:statements ?st.
}}"""
        for r in sparql(q, cache_key=f"ftitles_{i}_{wd._h(vals)}", offline=offline):
            rec = out.setdefault(r["title"], {"qid": _qid(r["item"]), "sitelinks": int(r["sl"]),
                                              "statements": int(r["st"]), "title": r["title"], "dobs": set()})
            rec["dobs"].add(r["dob"][:10])
    return out


# ---------------------------------------------------------------------------
# Teams, coaches, colleges
# ---------------------------------------------------------------------------


def team_titles() -> dict[str, str]:
    return {abbr: team_full(abbr) for abbr in TEAMS}


# Coaches whose plain-name article is not the coach (or who share a name).
COACH_TITLES = {
    # Father (Colts 1999-2001) and son (Falcons 2004-06, Seahawks 2009) share the name in the
    # games table; "Jim Mora" is a disambiguation page. The son has more games in range.
    "Jim Mora": "Jim L. Mora",
    "Mike Smith": "Mike Smith (American football coach)",
    "Jim Bates": "Jim Bates (American football)",
    "Dennis Allen": "Dennis Allen (American football)",
    "Ben Johnson": "Ben Johnson (American football coach)",
    "Mike McCoy": "Mike McCoy (American football coach)",
    "Jim Zorn": "Jim Zorn",
    "Mike Tice": "Mike Tice",
    "Chris Palmer": "Chris Palmer (American football)",
    "Mike Martz": "Mike Martz",
    "Al Groh": "Al Groh",
    "Matt Patricia": "Matt Patricia",
    "Gary Moeller": "Gary Moeller",
    "Jim Caldwell": "Jim Caldwell (American football)",
    "Mike Nolan": "Mike Nolan",
    "Bobby Ross": "Bobby Ross",
    "Art Shell": "Art Shell",
    "Ray Rhodes": "Ray Rhodes",
    "Emmitt Thomas": "Emmitt Thomas",
    "Chris Tabor": "Chris Tabor",
    "Steve Wilks": "Steve Wilks",
    "Mike Sherman": "Mike Sherman",
    "Brian Callahan": "Brian Callahan",
    "Arthur Smith": "Arthur Smith (American football, born 1982)",
    "Bill Callahan": "Bill Callahan (American football coach)",
    "Mike Riley": "Mike Riley (gridiron football)",
    "Joe Brady": "Joe Brady (American football coach)",
}


def coach_items(names: list[str], offline: bool = False) -> dict[str, dict[str, Any]]:
    """coach name -> item record, via candidate English titles restricted to football people."""
    cands: dict[str, list[str]] = {}
    for n in names:
        default = [n, f"{n} (American football)", f"{n} (American football coach)", f"{n} (coach)"]
        cands[n] = [COACH_TITLES[n]] + default if n in COACH_TITLES else default
    all_titles = sorted({t for ts in cands.values() for t in ts})
    found: dict[str, dict[str, Any]] = {}
    for i in range(0, len(all_titles), 150):
        chunk = all_titles[i : i + 150]
        vals = " ".join('"' + t.replace('"', '\\"') + '"@en' for t in chunk)
        q = f"""SELECT ?title ?item ?sl ?st (COUNT(?o) AS ?fb) WHERE {{
  VALUES ?title {{ {vals} }}
  ?a schema:name ?title; schema:isPartOf <https://en.wikipedia.org/>; schema:about ?item.
  ?item wikibase:sitelinks ?sl; wikibase:statements ?st.
  OPTIONAL {{ ?item wdt:P106 ?o. ?o rdfs:label ?ol FILTER(lang(?ol) = "en" && CONTAINS(?ol, "football")) }}
}} GROUP BY ?title ?item ?sl ?st"""
        for r in sparql(q, cache_key=f"coach_titles_{i}_{wd._h(vals)}", offline=offline):
            found[r["title"]] = {"qid": _qid(r["item"]), "sitelinks": int(r["sl"]), "statements": int(r["st"]),
                                 "title": r["title"], "football": int(r["fb"]) > 0}
    out = {}
    for n, ts in cands.items():
        if n in COACH_TITLES and COACH_TITLES[n] in found:
            out[n] = found[COACH_TITLES[n]]
            continue
        hits = [found[t] for t in ts if t in found and found[t]["football"]]
        if hits:
            out[n] = max(hits, key=lambda h: h["sitelinks"])
    return out


# draft.college spelling -> English Wikipedia football-program article
COLLEGE_TITLES = {
    "Miami (FL)": "Miami Hurricanes football",
    "Miami (OH)": "Miami RedHawks football",
    "USC": "USC Trojans football",
    "LSU": "LSU Tigers football",
    "TCU": "TCU Horned Frogs football",
    "BYU": "BYU Cougars football",
    "SMU": "SMU Mustangs football",
    "UCLA": "UCLA Bruins football",
    "UNLV": "UNLV Rebels football",
    "Central Florida": "UCF Knights football",
    "Mississippi": "Ole Miss Rebels football",
    "Pittsburgh": "Pittsburgh Panthers football",
    "Boston Col.": "Boston College Eagles football",
    "Texas-El Paso": "UTEP Miners football",
    "La-Monroe": "Louisiana–Monroe Warhawks football",
    "Louisiana": "Louisiana Ragin' Cajuns football",
    "Ala-Birmingham": "UAB Blazers football",
    "Southern": "Southern Jaguars football",
    "Southern Miss": "Southern Miss Golden Eagles football",
    "Northwestern St. (LA)": "Northwestern State Demons football",
    "Middle Tenn. St.": "Middle Tennessee Blue Raiders football",
    "S.F. Austin": "Stephen F. Austin Lumberjacks football",
    "Cal State-Fullerton": "Cal State Fullerton Titans football",
    "Texas A&M-Kingsville": "Texas A&M–Kingsville Javelinas football",
    "Cal Poly-San Luis Obispo": "Cal Poly Mustangs football",
    "Chattanooga": "Chattanooga Mocs football",
    "Texas-Arlington": "UT Arlington Mavericks football",
    "Boston Univ.": "Boston University Terriers football",
    "Long Beach St.": "Long Beach State 49ers football",
    "Florida International": "FIU Panthers football",
    "Connecticut": "UConn Huskies football",
    "Washington": "Washington Huskies football",
    "Hawaii": "Hawaii Rainbow Warriors football",
    "Pacific": "Pacific Tigers football",
    "Navy": "Navy Midshipmen football",
    "Army": "Army Black Knights football",
    "Air Force": "Air Force Falcons football",
    "Louisiana Tech": "Louisiana Tech Bulldogs football",
    "North Carolina St.": "NC State Wolfpack football",
    "Texas St.": "Texas State Bobcats football",
    "Western Kentucky": "Western Kentucky Hilltoppers football",
    "Tennessee St.": "Tennessee State Tigers football",
    "Alabama": "Alabama Crimson Tide football",
    "Georgia": "Georgia Bulldogs football",
    "Florida": "Florida Gators football",
    "Texas": "Texas Longhorns football",
    "Tennessee": "Tennessee Volunteers football",
    "Michigan": "Michigan Wolverines football",
    "Ohio St.": "Ohio State Buckeyes football",
    "Oklahoma": "Oklahoma Sooners football",
    "Kansas": "Kansas Jayhawks football",
    "Arizona": "Arizona Wildcats football",
    "Oregon": "Oregon Ducks football",
    "Iowa": "Iowa Hawkeyes football",
    "Utah": "Utah Utes football",
    "Virginia": "Virginia Cavaliers football",
    "Kentucky": "Kentucky Wildcats football",
    "Indiana": "Indiana Hoosiers football",
    "Minnesota": "Minnesota Golden Gophers football",
    "Colorado": "Colorado Buffaloes football",
    "California": "California Golden Bears football",
    "Houston": "Houston Cougars football",
    "Nevada": "Nevada Wolf Pack football",
    "Idaho": "Idaho Vandals football",
    "Montana": "Montana Grizzlies football",
    "Maine": "Maine Black Bears football",
    "Buffalo": "Buffalo Bulls football",
    "Delaware": "Delaware Fightin' Blue Hens football",
    "Richmond": "Richmond Spiders football",
    "Toledo": "Toledo Rockets football",
    "Akron": "Akron Zips football",
    "Troy": "Troy Trojans football",
    "Memphis": "Memphis Tigers football",
    "Cincinnati": "Cincinnati Bearcats football",
    "Louisville": "Louisville Cardinals football",
    "Arkansas": "Arkansas Razorbacks football",
    "Missouri": "Missouri Tigers football",
    "Nebraska": "Nebraska Cornhuskers football",
    "Wisconsin": "Wisconsin Badgers football",
    "Illinois": "Illinois Fighting Illini football",
    "Purdue": "Purdue Boilermakers football",
    "Maryland": "Maryland Terrapins football",
    "Auburn": "Auburn Tigers football",
    "Clemson": "Clemson Tigers football",
    "Stanford": "Stanford Cardinal football",
    "Notre Dame": "Notre Dame Fighting Irish football",
    "Syracuse": "Syracuse Orange football",
    "Rutgers": "Rutgers Scarlet Knights football",
    "Temple": "Temple Owls football",
    "Tulane": "Tulane Green Wave football",
    "Tulsa": "Tulsa Golden Hurricane football",
    "Rice": "Rice Owls football",
    "Duke": "Duke Blue Devils football",
    "Vanderbilt": "Vanderbilt Commodores football",
    "Northwestern": "Northwestern Wildcats football",
    "Baylor": "Baylor Bears football",
    "Wyoming": "Wyoming Cowboys football",
    "Marshall": "Marshall Thundering Herd football",
    "Hampton": "Hampton Pirates football",
    "Furman": "Furman Paladins football",
    "Yale": "Yale Bulldogs football",
    "Southern Illinois": "Southern Illinois Salukis football",
    "Grambling St.": "Grambling State Tigers football",
    "McNeese St.": "McNeese Cowboys football",
    "Nicholls St.": "Nicholls Colonels football",
    "Bethune-Cookman": "Bethune–Cookman Wildcats football",
    "Sam Houston St.": "Sam Houston Bearkats football",
    "West Texas A&M": "West Texas A&M Buffaloes football",
}

_ABBR = [(r"\bSt\.$", "State"), (r"\bSt\.\s", "State "), (r"\bCol\.$", "College"), (r"\bUniv\.$", "University"),
         (r"\bTenn\.", "Tennessee")]


def college_items(colleges: list[str], offline: bool = False) -> dict[str, dict[str, Any]]:
    """draft.college name -> football-program item (title/qid/sitelinks)."""
    rows = sparql(
        """SELECT ?item ?title ?sl ?st WHERE { ?item wdt:P31 wd:Q18558301; wdt:P31 wd:Q17156793.
 ?a schema:about ?item; schema:isPartOf <https://en.wikipedia.org/>; schema:name ?title.
 ?item wikibase:sitelinks ?sl; wikibase:statements ?st }""",
        cache_key="college_teams", offline=offline,
    )
    progs = {r["title"]: {"qid": _qid(r["item"]), "sitelinks": int(r["sl"]), "statements": int(r["st"]),
                          "title": r["title"]} for r in rows if r["title"].endswith(" football")}
    out: dict[str, dict[str, Any]] = {}
    for c in colleges:
        if c in COLLEGE_TITLES:
            t = COLLEGE_TITLES[c]
            out[c] = progs.get(t, {"qid": None, "sitelinks": None, "statements": None, "title": t})
            continue
        name = c
        for pat, rep in _ABBR:
            name = re.sub(pat, rep, name)
        name = name.replace("-", " ")
        hits = []
        for t in progs:
            if not t.startswith(name + " "):
                continue
            mascot = t[len(name) + 1 : -len(" football")]
            first = mascot.split()[0] if mascot else ""
            # "Washington State Cougars" is not "Washington"; mascots are capitalised nouns.
            if first in ("State", "A&M", "Tech", "Christian", "Southern", "Northern", "Eastern", "Western",
                         "Central", "College", "University", "St.") or not mascot:
                continue
            hits.append(progs[t])
        if len(hits) == 1:
            out[c] = hits[0]
        elif len(hits) > 1:
            out[c] = max(hits, key=lambda h: h["sitelinks"])
    return out


def college_id(name: str) -> str:
    return slugify(name)

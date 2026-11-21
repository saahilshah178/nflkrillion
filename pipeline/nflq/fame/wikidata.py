"""Bulk Wikidata pulls through SPARQL (one query per id prefix, cached on disk)."""
from __future__ import annotations

import string
from typing import Any, Iterable

import hashlib

from .net import qid, sparql


def _h(s: str) -> str:
    return hashlib.sha1(s.encode()).hexdigest()[:10]

ENWIKI = "<https://en.wikipedia.org/>"
FOOTBALL_PLAYER = "wd:Q19204627"  # occupation: American football player

_ITEM_FIELDS = f"""
  ?item wikibase:sitelinks ?sl; wikibase:statements ?st.
  OPTIONAL {{ ?a schema:about ?item; schema:isPartOf {ENWIKI}; schema:name ?title }}
  OPTIONAL {{ ?item rdfs:label ?label FILTER(lang(?label) IN ("en", "mul")) }}
  OPTIONAL {{ ?item wdt:P569 ?dob }}
"""


def _item_rows(rows: Iterable[dict[str, str]], key: str) -> dict[str, dict[str, Any]]:
    """Collapse SPARQL rows to one record per external id (first item wins, multi-valued dob kept as set)."""
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        k = r[key]
        rec = out.setdefault(k, {
            "qid": qid(r["item"]), "sitelinks": int(r["sl"]), "statements": int(r["st"]),
            "title": r.get("title"), "label": r.get("label"), "dobs": set(),
        })
        if rec["qid"] != qid(r["item"]):
            rec.setdefault("other_qids", set()).add(qid(r["item"]))
            continue
        if r.get("dob"):
            rec["dobs"].add(r["dob"][:10])
    return out


def pfr_items(offline: bool = False) -> dict[str, dict[str, Any]]:
    """PFR player id (our format, e.g. 'BradTo00') -> Wikidata item record."""
    rows: list[dict[str, str]] = []
    for letter in string.ascii_uppercase:
        q = f"""SELECT ?item ?pfr ?sl ?st ?title ?label ?dob WHERE {{
  ?item wdt:P3561 ?pfr. FILTER(STRSTARTS(?pfr, "{letter}/"))
  {_ITEM_FIELDS} }}"""
        rows += sparql(q, cache_key=f"pfr_{letter}", offline=offline)
    for r in rows:
        r["pfr"] = r["pfr"].split("/", 1)[-1]
    return _item_rows(rows, "pfr")


def espn_items(offline: bool = False) -> dict[str, dict[str, Any]]:
    """ESPN NFL player id -> item record."""
    rows: list[dict[str, str]] = []
    for d in "123456789":
        q = f"""SELECT ?item ?espn ?sl ?st ?title ?label ?dob WHERE {{
  ?item wdt:P3686 ?espn. FILTER(STRSTARTS(?espn, "{d}"))
  {_ITEM_FIELDS} }}"""
        rows += sparql(q, cache_key=f"espn_{d}", offline=offline)
    return _item_rows(rows, "espn")


def football_people_by_dob(dobs: list[str], offline: bool = False) -> list[dict[str, Any]]:
    """Items born on one of the given dates who are American football players (or have a
    football id / play for an NFL team). Used for the name + birth-date fallback."""
    out: list[dict[str, Any]] = []
    dobs = sorted(set(dobs))
    for i in range(0, len(dobs), 150):
        chunk = dobs[i : i + 150]
        vals = " ".join(f'"{d}T00:00:00Z"^^xsd:dateTime' for d in chunk)
        q = f"""SELECT ?item ?sl ?st ?title ?label ?dob ?occ WHERE {{
  VALUES ?dob {{ {vals} }}
  ?item wdt:P569 ?dob; wdt:P31 wd:Q5.
  ?item wdt:P106 ?occ. FILTER(?occ IN ({FOOTBALL_PLAYER}, wd:Q15983985, wd:Q2066131))
  ?item wikibase:sitelinks ?sl; wikibase:statements ?st.
  OPTIONAL {{ ?a schema:about ?item; schema:isPartOf {ENWIKI}; schema:name ?title }}
  OPTIONAL {{ ?item rdfs:label ?label FILTER(lang(?label) IN ("en", "mul")) }}
}}"""
        for r in sparql(q, cache_key=f"dob_{chunk[0]}_{len(chunk)}_{_h(vals)}", offline=offline):
            out.append({
                "qid": qid(r["item"]), "sitelinks": int(r["sl"]), "statements": int(r["st"]),
                "title": r.get("title"), "label": r.get("label"), "dob": r["dob"][:10],
                "occ": qid(r["occ"]),
            })
    return out


def aliases(qids: Iterable[str], offline: bool = False) -> dict[str, dict[str, set[str]]]:
    """qid -> {"alias": {...}, "nickname": {...}, "birthname": {...}} (English only)."""
    qids = sorted(set(qids))
    out: dict[str, dict[str, set[str]]] = {}
    for i in range(0, len(qids), 400):
        chunk = qids[i : i + 400]
        vals = " ".join(f"wd:{q}" for q in chunk)
        q = f"""SELECT ?item ?kind ?v WHERE {{
  VALUES ?item {{ {vals} }}
  {{ ?item skos:altLabel ?v FILTER(lang(?v) IN ("en", "mul")) BIND("alias" AS ?kind) }}
  UNION {{ ?item wdt:P1449 ?v FILTER(lang(?v) = "en" || lang(?v) = "mul") BIND("nickname" AS ?kind) }}
  UNION {{ ?item wdt:P1477 ?v FILTER(lang(?v) = "en" || lang(?v) = "mul") BIND("birthname" AS ?kind) }}
}}"""
        for r in sparql(q, cache_key=f"alias_{chunk[0]}_{len(chunk)}", offline=offline):
            out.setdefault(qid(r["item"]), {}).setdefault(r["kind"], set()).add(r["v"])
    return out


def items_by_title(titles: Iterable[str], cache_prefix: str, offline: bool = False) -> dict[str, dict[str, Any]]:
    """English Wikipedia title -> item record (sitelinks, statements, qid)."""
    titles = sorted(set(titles))
    out: dict[str, dict[str, Any]] = {}
    for i in range(0, len(titles), 200):
        chunk = titles[i : i + 200]
        vals = " ".join('"' + t.replace("\\", "\\\\").replace('"', '\\"') + '"@en' for t in chunk)
        q = f"""SELECT ?title ?item ?sl ?st WHERE {{
  VALUES ?title {{ {vals} }}
  ?a schema:name ?title; schema:isPartOf {ENWIKI}; schema:about ?item.
  ?item wikibase:sitelinks ?sl; wikibase:statements ?st.
}}"""
        for r in sparql(q, cache_key=f"{cache_prefix}_{i}_{len(chunk)}_{_h(vals)}", offline=offline):
            out[r["title"]] = {"qid": qid(r["item"]), "sitelinks": int(r["sl"]), "statements": int(r["st"]), "title": r["title"]}
    return out


def occupations(qids: Iterable[str], offline: bool = False) -> dict[str, set[str]]:
    """qid -> set of English occupation labels (P106)."""
    qids = sorted(set(qids))
    out: dict[str, set[str]] = {}
    for i in range(0, len(qids), 500):
        chunk = qids[i : i + 500]
        vals = " ".join(f"wd:{q}" for q in chunk)
        q = f"""SELECT ?item ?ol WHERE {{
  VALUES ?item {{ {vals} }}
  ?item wdt:P106 ?o. ?o rdfs:label ?ol FILTER(lang(?ol) = "en")
}}"""
        for r in sparql(q, cache_key=f"occ_{chunk[0]}_{len(chunk)}_{_h(vals)}", offline=offline):
            out.setdefault(qid(r["item"]), set()).add(r["ol"])
    return out


HONOURS = {"Q778412": "hof", "Q1035067": "heisman"}


def honours(offline: bool = False) -> dict[str, set[str]]:
    """qid -> {"hof", "heisman"} for Pro Football Hall of Fame members and Heisman winners."""
    vals = " ".join(f"wd:{q}" for q in HONOURS)
    q = f"""SELECT ?item ?aw WHERE {{ VALUES ?aw {{ {vals} }} ?item wdt:P166 ?aw. }}"""
    out: dict[str, set[str]] = {}
    for r in sparql(q, cache_key="honours", offline=offline):
        out.setdefault(qid(r["item"]), set()).add(HONOURS[qid(r["aw"])])
    return out

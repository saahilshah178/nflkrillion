"""Canonical colleges: one stable id per school, whatever table the name came from.

    college_id("Southern California")  -> "usc"
    college_id("Miami (FL)")           -> "miami-fl"   (plain "Miami" too)
    college_id("Miami (Ohio)")         -> "miami-ohio"
    college_id("North Carolina St.")   -> "nc-state"
    college_universe(ctx)              -> [(id, name, sub, alts), ...]

The three sources spell schools differently:
  players.college   full names, sometimes several schools joined by ";"
                    ("Auburn; Blinn College; Florida"). The FIRST school listed
                    is the one the player finished at (Burrow "LSU; Ohio State",
                    Hurts "Oklahoma; Alabama", Flacco "Delaware; Pittsburgh"),
                    the rest are earlier stops, often junior colleges.
                    "Miami" means Miami (FL); Miami (Ohio) is always qualified.
  draft.college     PFR style abbreviations: "Ohio St.", "Miami (FL)", "Boston Col.",
                    "La-Monroe", "Ala-Birmingham"
  combine.school    a mix of both.

Every raw name goes through _key() (ascii, lower case, punctuation dropped,
"St." -> "State" unless it leads the name, "University (of)" dropped) and then
through ALIASES (key -> canonical display name). Names not in ALIASES keep
their own cleaned spelling as the display name. The id is the slug of the
display name, so ids never depend on which table a name came from.

Use player_schools() to split a players.college value: it returns the
canonical ids in source order (first = final school), without duplicates.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any

from .core import slugify

# Canonical display name -> alternate names shown to search (also accepted as raw spellings).
CANON: dict[str, list[str]] = {
    "Ohio State": ["OSU", "The Ohio State University", "Ohio St."],
    "USC": ["Southern California", "Southern Cal", "University of Southern California"],
    "Miami (FL)": ["Miami", "Miami (Fla.)", "Miami Florida", "Miami Hurricanes", "The U"],
    "Miami (Ohio)": ["Miami (OH)", "Miami of Ohio", "Miami Ohio"],
    "LSU": ["Louisiana State", "Louisiana St", "Louisiana State University"],
    "Ole Miss": ["Mississippi", "University of Mississippi"],
    "Mississippi State": ["Miss State", "Mississippi St."],
    "Pittsburgh": ["Pitt", "University of Pittsburgh"],
    "NC State": ["North Carolina State", "N.C. State", "North Carolina St."],
    "BYU": ["Brigham Young", "Brigham Young University"],
    "TCU": ["Texas Christian", "Texas Christian University"],
    "UCF": ["Central Florida", "University of Central Florida"],
    "SMU": ["Southern Methodist", "Southern Methodist University"],
    "UNLV": ["Nevada-Las Vegas", "Nevada Las Vegas"],
    "UTEP": ["Texas-El Paso", "Texas El Paso", "UT El Paso"],
    "UAB": ["Alabama-Birmingham", "Ala-Birmingham", "Alabama Birmingham"],
    "UTSA": ["Texas-San Antonio", "Texas San Antonio", "UT San Antonio"],
    "UConn": ["Connecticut", "University of Connecticut"],
    "UMass": ["Massachusetts", "UMass Amherst", "Massachusetts Amherst"],
    "Southern Miss": ["Southern Mississippi", "Southern Miss."],
    "Louisiana-Lafayette": ["Louisiana", "Louisiana Lafayette", "UL Lafayette", "Southwestern Louisiana",
                            "Louisiana-Lafayette (Southwestern Louisiana)"],
    "Louisiana-Monroe": ["ULM", "La-Monroe", "Northeast Louisiana", "Louisiana Monroe", "UL Monroe"],
    "Louisiana Tech": ["La Tech", "Louisiana Tech."],
    "Middle Tennessee": ["Middle Tennessee State", "MTSU", "Middle Tenn. St.", "Middle Tenn State"],
    "Western Kentucky": ["WKU"],
    "Florida International": ["FIU"],
    "Florida Atlantic": ["FAU"],
    "Florida State": ["FSU", "Florida St."],
    "South Florida": ["USF", "University of South Florida"],
    "Texas A&M": ["TAMU", "Texas A & M"],
    "Texas A&M-Kingsville": ["Texas A&M University-Kingsville", "Texas A&I", "Texas A&M Kingsville"],
    "Texas A&M-Commerce": ["East Texas State", "East Texas A&M", "Texas A&M Commerce"],
    "Texas State": ["Texas State-San Marcos", "Southwest Texas State", "Texas St."],
    "Boston College": ["BC", "Boston Col."],
    "Boston University": ["Boston Univ.", "BU"],
    "Cal": ["California", "Cal Berkeley", "UC Berkeley", "University of California"],
    "UCLA": ["California-Los Angeles", "UC Los Angeles"],
    "UC Davis": ["California-Davis", "Cal Davis"],
    "Cal Poly": ["Cal Poly (San Luis Obispo)", "Cal Poly-San Luis Obispo", "California Polytechnic"],
    "Long Beach State": ["California State - Long Beach", "Cal State-Long Beach", "Long Beach St."],
    "Cal State Fullerton": ["California State-Fullerton", "Cal State-Fullerton", "Fullerton"],
    "Cal State Northridge": ["California State-Northridge", "Cal State-Northridge"],
    "Chattanooga": ["Tennessee-Chattanooga", "Tenn-Chattanooga", "UT Chattanooga"],
    "UT Martin": ["Tennessee-Martin", "Tennessee Martin"],
    "UT Arlington": ["Texas-Arlington", "University of Texas-Arlington"],
    "Arkansas-Pine Bluff": ["Ark-Pine Bluff", "University of Arkansas at Pine Bluff", "UAPB"],
    "Arkansas-Monticello": ["Arkansas–Monticello", "Univ of Arkansas at Monticello"],
    "Indiana (PA)": ["Indiana PA, University of", "Indiana University of Pennsylvania", "IUP"],
    "Northwestern State": ["Northwestern State (LA)", "Northwestern St. (LA)", "NW State (LA)"],
    "Stephen F. Austin": ["Stephen F. Austin State", "S.F. Austin", "SFA", "Stephen F. Austin St."],
    "Jackson State": ["Jackson State University", "Jackson St."],
    "Grambling State": ["Grambling", "Grambling St."],
    "Mississippi Valley State": ["Mississippi Valley State University", "Miss. Valley St."],
    "Bethune-Cookman": ["Bethune-Cookman College"],
    "Prairie View A&M": ["Prairie View"],
    "Southern University": ["Southern", "Southern U."],
    "West Texas A&M": ["West Texas State"],
    "Wichita State": ["Wichita State University"],
    "Pacific": ["University of U. of Pacific", "University of the Pacific"],
    "Central State (OH)": ["Central State University, Oh", "Central State"],
    "Northeastern": ["Northeastern University, Mass", "Northeastern (MA)"],
    "Winston-Salem State": ["Winston Salem State University", "Winston-Salem St."],
    "Maryland-Eastern Shore": ["Maryland Univ. (Eastern Shore)"],
    "Tennessee Tech": ["Tennessee Technological Univ"],
    "Northwest Missouri State": ["NW Missouri State University", "NW Missouri St."],
    "Southeast Missouri State": ["SE Missouri St.", "Southeast Missouri"],
    "Southeastern Louisiana": ["SE Louisiana"],
    "Northeastern State (OK)": ["Northeastern State (Ok)", "NE State (OK)", "Northeastern State"],
    "Southern Utah": ["Southern Utah State", "Southern Utah St."],
    "Towson": ["Towson State"],
    "Pittsburg State": ["Pittsburg State (KS)", "Pittsburg St."],
    "Missouri Western": ["Missouri Western State", "Missouri Western St."],
    "Central Missouri": ["Central Missouri State", "Central Missouri St."],
    "Angelo State": ["Angelo State University", "Angelo State (TX)"],
    "Albany State": ["Albany State (GA)"],
    "Albany": ["Albany (NY)"],
    "Penn": ["Pennsylvania", "University of Pennsylvania"],
    "Penn State": ["PSU", "Penn St."],
    "Eastern Washington": ["East. Washington"],
    "Eastern Kentucky": ["East. Kentucky"],
    "Eastern Michigan": ["East. Michigan"],
    "Eastern Illinois": ["East. Illinois"],
    "Western Michigan": ["West. Michigan"],
    "Western Illinois": ["West. Illinois"],
    "Western Carolina": ["West. Carolina"],
    "The Citadel": ["Citadel"],
    "Minnesota-Duluth": ["Duluth/University of Minnesota", "Minnesota Duluth"],
    "Wisconsin-Stevens Point": ["Wisconsin–Stevens Point"],
    "Wisconsin-Whitewater": ["Wisconsin–Whitewater"],
    "Wisconsin-La Crosse": ["Wisconsin–LaCrosse", "Wisconsin La Crosse"],
    "Wisconsin-Stout": ["Wisconsin–Stout", "Wisconsin-Stout Menomonie"],
    "Saint John's (MN)": ["St. John's (MN)"],
    "Saint Mary's (CA)": ["St. Mary's (CA)", "St. Mary's College (CA)"],
    "Lenoir-Rhyne": ["Lenoir Rhyne"],
    "Carson-Newman": ["Carson Newman"],
    "Nebraska-Omaha": ["Nebraska Omaha"],
    "Nebraska-Kearney": ["Kearney State"],
    "Colorado State-Pueblo": ["Colorado State (Pueblo)"],
    "Colorado Mesa": ["Mesa State College", "Mesa State"],
    "Delta State": ["Delta State University"],
    "Texas Southern": [],
    "Virginia Military Institute": ["VMI"],
    "Hawaii": ["Hawai'i"],
    "Georgia Tech": ["GT"],
    "Virginia Tech": ["VT"],
    "Oklahoma State": ["Oklahoma St."],
    "Arizona State": ["ASU", "Arizona St."],
    "San Diego State": ["SDSU", "San Diego St."],
    "Kansas State": ["K-State", "Kansas St."],
    "Michigan State": ["MSU", "Michigan St."],
    "West Virginia": ["WVU"],
    "East Carolina": ["ECU"],
    "Northern Illinois": ["NIU"],
    "Bowling Green": ["BGSU", "Bowling Green State"],
    "Morgan State": [],
    "Sam Houston": ["Sam Houston State", "Sam Houston St."],
    "Houston Christian": ["Houston Baptist", "Houston Christian University"],
    "Shippensburg": ["University of Shippensburg"],
    "Edinboro": ["University of Edinboro"],
    "Clarion": ["University of Clarion"],
    "Millersville": ["University of Millersville"],
    "Cheyney": ["University of Cheyney"],
    "Lock Haven": ["University of Lock Haven"],
    "Elizabeth City State": ["Elizabeth City State Univ"],
    "C.W. Post": ["C.W. Post Center"],
    "Central Connecticut State": ["CCSU", "Central Connecticut St."],
    "Fort Hays State": ["Fort Hays"],
    "East Stroudsburg": ["East Stroudsburg State"],
    "West Chester": ["West Chester State University"],
    "Kutztown": ["Kutztown (PA)", "Kutztown Pennsylvania"],
    "Monmouth": ["Monmouth (NJ)"],
    "Wayne State (MI)": ["Wayne State"],
    "Wayne State (NE)": ["Wayne State College"],
    "Missouri State": ["Southwest Missouri State"],
    "Iowa Central CC": ["Iowa, Central University of", "Iowa Central CC-Eagle Grove"],
    "Mount San Antonio College": ["Mt. San Antonio", "Mount San Antonio JC"],
    "Butte College": ["Butte JC (CA)"],
    "Pasadena City College": ["Pasadena College", "Pasadena CC"],
    "Long Beach City College": ["Long Beach CC"],
    "Pearl River CC": ["Pearl River"],
    "Hinds CC": [],
    "Itawamba CC": ["Itawamba JC", "Itawamba (MS)"],
    "Miami-Dade College": ["Miami-Dade Community College", "Miami-Dade CC North FL"],
    "Concordia (MN)": ["Concordia-St.Paul (MN)", "Concordia College St. Paul"],
    "Augustana (SD)": [],
    "Southwest Minnesota State": ["Southwest Minnesota", "Southwest Minnesota State University"],
    "Charleston (WV)": ["Charleston"],
    "Lane": ["Lane (TN)", "Lane College"],
    "Clark Atlanta": ["Clark (GA)", "Clark Atlanta University"],
    "Georgetown (KY)": ["Georgetown College (KY)"],
    "Hobart": ["Hobart & William Smith"],
    "Mississippi College": ["Mississippi Col."],
    "Dixie State": ["Dixie College (UT)"],
    "Morris Brown": ["Morris Brown College"],
    "Saint Augustine's": ["St. Augustine's", "Saint Augustine's College"],
    "Saint Paul's": ["St. Paul's", "St. Paul's College"],
    "Trinity (CT)": ["Trinity College Conn."],
    "Trinity (IL)": ["Trinity Christian College"],
    "Bethel (TN)": ["Bethel College (Tenn.)"],
    "Albion": ["Albion College"],
    "UNC Pembroke": [],
    "William & Mary": ["William and Mary", "College of William & Mary"],
    "Cal State Chico": ["California State - Chico", "Cal State-Chico"],
    "San Francisco State": ["California State-San Francisco", "San Francisco St."],
    "Humboldt State": ["Humboldt St."],
    "UC Santa Barbara": ["University of California-Santa Barbara", "Santa Barbara"],
    "UC Riverside": ["California Riverside, Univ"],
    "UC San Diego": ["Univ of California-San Diego"],
    "UC Irvine": [],
    "Sonoma State": ["University of Sonoma State", "Sonoma St."],
    "Ottawa (KS)": ["University of Ottawa (Kans.)"],
    "Anderson (IN)": ["Anderson University, In"],
    "Xavier": ["Xavier University, Ohio"],
    "St. Thomas (MN)": ["University of St. Thomas"],
    "Wheaton": ["Wheaton College Illinois"],
    "Austin Peay": ["Austin Peay St.", "Austin Peay State"],
    "Morehead State": ["Morehead State University"],
    "Kentucky State": ["Kentucky State University"],
    "Johnson C. Smith": ["Johnson C. Smith University"],
    "Northern Michigan": ["Northern Michigan University"],
    "Northwestern Oklahoma State": ["Northwestern Oklahoma State University", "NW Oklahoma St."],
    "Southwestern Oklahoma State": ["Southwestern Oklahoma State University", "SW Oklahoma St."],
    "Langston": ["Langston University"],
    "Truman State": ["Truman State University"],
    "Emporia State": ["Emporia State University"],
    "Fayetteville State": ["Fayetteville State University", "Fayetteville St. University"],
    "Howard Payne": ["Howard Payne University"],
    "Lincoln (MO)": ["Lincoln University (MO)"],
    "Mount Union": ["Mount Union College"],
    "Savannah State": ["Savannah State College"],
    "Montclair State": ["Montclair State College"],
    "New Haven": ["University of New Haven"],
    "Central Washington": ["Central Washington University"],
    "Western Washington": ["Western Washington University"],
    "Santa Clara": ["Santa Clara University"],
    "St. Cloud State": ["St. Cloud State University"],
    "Tuskegee": ["Tuskegee University"],
    "Lehigh": ["Lehigh University"],
    "Henderson State": ["Henderson State University"],
    "Tampa": ["University of Tampa"],
    "Western Ontario": [],
    "British Columbia": ["University of British Columbia"],
    "Manitoba": ["Manitoba (Canada)"],
    "Queen's (Canada)": ["Queens University (Canada)", "Queens (Canada)"],
    "Toronto": ["University of Toronto (Canada)"],
    "Calgary": ["Calgary, Canada"],
    "Concordia (QC)": ["Concordia University, Quebec", "Concordia (QB)"],
    "Catawba": ["Catawba College"],
    "Ferrum": ["Ferrum College"],
    "Gustavus Adolphus": ["Gustavus Adolphus College"],
    "Holy Cross": ["Holy Cross College"],
    "Knoxville": ["Knoxville College"],
    "Lafayette": ["Lafayette College"],
    "Livingstone": ["Livingstone College"],
    "Merrimack": ["Merrimack College"],
    "Morehouse": ["Morehouse College"],
    "Morningside": ["Morningside College"],
    "Occidental": ["Occidental College"],
    "Presbyterian": ["Presbyterian College"],
    "Rowan": ["Rowan College"],
    "Stillman": ["Stillman College"],
    "Tusculum": ["Tusculum College"],
    "Wabash": ["Wabash College"],
    "Whitworth": ["Whitworth College"],
    "William Jewell": ["William Jewell College"],
    "Williams": ["Williams College"],
    "Benedictine": ["Benedictine College"],
    "Jamestown": ["Jamestown College (ND)"],
    "Fort Valley State": ["Fort Valley State College", "Fort Valley St."],
    "Grand Valley State": ["Grand Valley", "Grand Valley St.", "GVSU"],
    "West Liberty": ["West Liberty State College"],
    "Shorter": ["Shorter College", "Shorter University"],
    "Malone": ["Malone University (Ohio)"],
    "Western State (CO)": ["Western State", "Western St. (CO)", "Western Colorado"],
    "Ohio University": ["Ohio", "Ohio Bobcats"],
    "Oregon Tech": ["Oregon Institute Of Technology"],
    "Salem International": ["Salem International University", "Salem"],
    "East Central (OK)": ["East Central"],
    "Union (NY)": ["Union College"],
    "Concordia-Moorhead (MN)": ["Concordia College"],
    "Coffeyville CC": [],
    "Garden City CC": [],
    "Butler CC": ["Butler County JC", "Butler County CC"],
}

# Raw spellings that the generic rules would get wrong, mapped straight to a display name.
_EXTRA_RAW: dict[str, str] = {
    "Miami": "Miami (FL)",
    "N.C. State": "NC State",
    "Louisiana": "Louisiana-Lafayette",
    "LSU (Shreveport)": "LSU-Shreveport",
    "Pittsburgh-Johnstown": "Pitt-Johnstown",
    "Penn State Beaver": "Penn State Beaver",
    "Rutgers-Camden": "Rutgers-Camden",
}

_JUNK = {"", "none", "nan", "null", "no college", "unknown", "-"}


def _key(raw: str) -> str:
    s = unicodedata.normalize("NFKD", raw).encode("ascii", "ignore").decode().lower()
    s = s.replace("&", " and ")
    s = re.sub(r"[.,'`]", "", s)
    s = re.sub(r"[-/()–]", " ", s)
    toks = s.split()
    out: list[str] = []
    for i, t in enumerate(toks):
        if t == "st":
            t = "saint" if not out else "state"
        if t in {"university", "univ", "the"}:
            continue
        if t == "of" and (i == 0 or toks[i - 1] in {"university", "univ"}):
            continue
        out.append(t)
    return " ".join(out)


_ALIAS: dict[str, str] = {}


def _register(display: str, *spellings: str) -> None:
    for sp in (display, *spellings):
        k = _key(sp)
        prev = _ALIAS.get(k)
        assert prev is None or prev == display, f"college alias clash: {sp!r} -> {prev} / {display}"
        _ALIAS[k] = display


for _disp, _alts in CANON.items():
    _register(_disp, *_alts)
for _raw, _disp in _EXTRA_RAW.items():
    _ALIAS[_key(_raw)] = _disp


def college_name(raw_name: str | None) -> str | None:
    """Canonical display name for one school name ("Ohio St." -> "Ohio State")."""
    if raw_name is None:
        return None
    raw = re.sub(r"\s+", " ", str(raw_name)).strip().strip(",;")
    if raw.lower() in _JUNK:
        return None
    k = _key(raw)
    if not k:
        return None
    if k in _ALIAS:
        return _ALIAS[k]
    # Unknown school: keep the source spelling, expanding a trailing "St." and dropping "University".
    disp = re.sub(r"\bSt\.?$", "State", raw)
    disp = re.sub(r"\s+St\.\s+", " State ", disp)
    disp = re.sub(r"^University of\s+", "", disp)
    disp = re.sub(r"\s+University$", "", disp)
    return disp.strip() or None


def college_id(raw_name: str | None) -> str | None:
    """Canonical college slug for one raw school name, or None for blanks.

    For a players.college value with several schools ("Wyoming; Reedley") this
    returns the first one, the school the player finished at.
    """
    if raw_name is None:
        return None
    first = str(raw_name).split(";")[0]
    name = college_name(first)
    if name is None:
        return None
    return slugify(name) or None


def player_schools(raw: str | None) -> list[str]:
    """All canonical school ids in a players.college value, final school first."""
    out: list[str] = []
    for part in (raw or "").split(";"):
        cid = college_id(part)
        if cid and cid not in out:
            out.append(cid)
    return out


def display_names() -> dict[str, str]:
    """id -> display name for every school in CANON (others come from the data)."""
    return {slugify(d): d for d in CANON}


def college_universe(ctx: Any) -> list[tuple[str, str, str, list[str]]]:
    """Every school seen in players, draft or combine: (id, name, sub, alts).

    sub counts players in the players table (active 1974-2026) who list the
    school anywhere in their college history.
    """
    names: dict[str, str] = {}
    counts: dict[str, int] = {}
    for (raw,) in ctx.con.execute("SELECT college FROM players WHERE college IS NOT NULL ORDER BY college").fetchall():
        for part in raw.split(";"):
            nm = college_name(part)
            if nm:
                names.setdefault(slugify(nm), nm)
        for cid in player_schools(raw):
            counts[cid] = counts.get(cid, 0) + 1
    for (raw,) in ctx.con.execute(
        "SELECT college FROM draft UNION ALL SELECT school FROM combine ORDER BY 1"
    ).fetchall():
        nm = college_name(raw)
        if nm:
            names.setdefault(slugify(nm), nm)
    alts_by_id = {slugify(d): list(a) for d, a in CANON.items()}
    out = []
    for cid, nm in sorted(names.items()):
        n = counts.get(cid, 0)
        sub = f"{n} NFL player{'s' if n != 1 else ''} since 1974" if n else "College"
        alts = [a for a in alts_by_id.get(cid, []) if a != nm]
        out.append((cid, nm, sub, alts))
    return out

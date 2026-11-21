"""The 32 current franchises and the mapping from historical team codes to them."""
from __future__ import annotations

# abbr -> (city/region, nickname, conference, division, alternate names for search)
TEAMS: dict[str, tuple[str, str, str, str, list[str]]] = {
    "ARI": ("Arizona", "Cardinals", "NFC", "West", ["Phoenix Cardinals", "St. Louis Cardinals", "Cards"]),
    "ATL": ("Atlanta", "Falcons", "NFC", "South", []),
    "BAL": ("Baltimore", "Ravens", "AFC", "North", []),
    "BUF": ("Buffalo", "Bills", "AFC", "East", []),
    "CAR": ("Carolina", "Panthers", "NFC", "South", []),
    "CHI": ("Chicago", "Bears", "NFC", "North", []),
    "CIN": ("Cincinnati", "Bengals", "AFC", "North", []),
    "CLE": ("Cleveland", "Browns", "AFC", "North", []),
    "DAL": ("Dallas", "Cowboys", "NFC", "East", []),
    "DEN": ("Denver", "Broncos", "AFC", "West", []),
    "DET": ("Detroit", "Lions", "NFC", "North", []),
    "GB": ("Green Bay", "Packers", "NFC", "North", []),
    "HOU": ("Houston", "Texans", "AFC", "South", []),
    "IND": ("Indianapolis", "Colts", "AFC", "South", ["Baltimore Colts"]),
    "JAX": ("Jacksonville", "Jaguars", "AFC", "South", ["Jags"]),
    "KC": ("Kansas City", "Chiefs", "AFC", "West", []),
    "LA": ("Los Angeles", "Rams", "NFC", "West", ["St. Louis Rams", "LA Rams"]),
    "LAC": ("Los Angeles", "Chargers", "AFC", "West", ["San Diego Chargers", "LA Chargers"]),
    "LV": ("Las Vegas", "Raiders", "AFC", "West", ["Oakland Raiders", "Los Angeles Raiders"]),
    "MIA": ("Miami", "Dolphins", "AFC", "East", ["Fins"]),
    "MIN": ("Minnesota", "Vikings", "NFC", "North", ["Vikes"]),
    "NE": ("New England", "Patriots", "AFC", "East", ["Pats"]),
    "NO": ("New Orleans", "Saints", "NFC", "South", []),
    "NYG": ("New York", "Giants", "NFC", "East", ["NY Giants"]),
    "NYJ": ("New York", "Jets", "AFC", "East", ["NY Jets"]),
    "PHI": ("Philadelphia", "Eagles", "NFC", "East", []),
    "PIT": ("Pittsburgh", "Steelers", "AFC", "North", []),
    "SEA": ("Seattle", "Seahawks", "NFC", "West", ["Hawks"]),
    "SF": ("San Francisco", "49ers", "NFC", "West", ["Niners", "Forty Niners"]),
    "TB": ("Tampa Bay", "Buccaneers", "NFC", "South", ["Bucs"]),
    "TEN": ("Tennessee", "Titans", "AFC", "South", ["Houston Oilers", "Tennessee Oilers"]),
    "WAS": ("Washington", "Commanders", "NFC", "East", ["Washington Redskins", "Washington Football Team"]),
}


def team_full(abbr: str) -> str:
    city, nick, *_ = TEAMS[abbr]
    return f"{city} {nick}"


def team_nick(abbr: str) -> str:
    """Name used inside prompts: "the Raiders", "the Commanders"."""
    return TEAMS[abbr][1]


# Codes that always mean the same franchise, whatever the season.
_SIMPLE = {
    "ARZ": "ARI", "PHO": "ARI", "CRD": "ARI",
    "BLT": "BAL", "RAV": "BAL",
    "CLV": "CLE",
    "GNB": "GB",
    "HST": "HOU", "HTX": "HOU",
    "CLT": "IND",
    "JAC": "JAX",
    "KAN": "KC",
    "RAM": "LA", "SL": "LA", "LAR": "LA",
    "SD": "LAC", "SDG": "LAC",
    "OAK": "LV", "RAI": "LV", "LVR": "LV",
    "NWE": "NE",
    "NOR": "NO",
    "SFO": "SF",
    "TAM": "TB",
    "OTI": "TEN",
}


def franchise(code: str | None, season: int | None) -> str | None:
    """Map a team code from any nflverse dataset (1980+) to the current franchise.

    Three codes changed hands and need the season:
      BAL  = Colts through 1983 (-> IND), Ravens from 1996
      HOU  = Oilers through 1996 (-> TEN), Texans from 2002
      STL  = Cardinals through 1987 (-> ARI), Rams from 1995 (-> LA)
    Returns None for codes that are not one of the 32 current franchises
    (pre-1970 defunct teams).
    """
    if not code:
        return None
    code = code.strip().upper()
    s = season or 9999
    if code == "BAL":
        return "IND" if s <= 1983 else "BAL"
    if code == "HOU":
        return "TEN" if s <= 1996 else "HOU"
    if code == "STL":
        return "ARI" if s <= 1987 else "LA"
    code = _SIMPLE.get(code, code)
    return code if code in TEAMS else None


# The same mapping as a DuckDB scalar macro: fr(code, season).
FR_MACRO_SQL = (
    "CREATE OR REPLACE MACRO fr(code, season) AS CASE "
    "WHEN code IS NULL THEN NULL "
    "WHEN upper(code) = 'BAL' THEN (CASE WHEN season <= 1983 THEN 'IND' ELSE 'BAL' END) "
    "WHEN upper(code) = 'HOU' THEN (CASE WHEN season <= 1996 THEN 'TEN' ELSE 'HOU' END) "
    "WHEN upper(code) = 'STL' THEN (CASE WHEN season <= 1987 THEN 'ARI' ELSE 'LA' END) "
    + "".join(f"WHEN upper(code) = '{k}' THEN '{v}' " for k, v in _SIMPLE.items())
    + "WHEN upper(code) IN (" + ",".join(f"'{t}'" for t in TEAMS) + ") THEN upper(code) "
    "ELSE NULL END"
)

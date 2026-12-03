"""
Single source of truth for team identity.

Every source names teams differently: the NHL score feed says "Devils" + "NJD",
MoneyPuck uses abbreviations, the UI shows short names, and predictions are
stored under full names. Everything resolves through the abbreviation here,
and stored rows always use the canonical full name below.
"""
from datetime import date, datetime
from typing import Optional, Union

# Abbreviation -> canonical full name (what the database stores).
TEAMS = {
    "ANA": "Anaheim Ducks",
    "BOS": "Boston Bruins",
    "BUF": "Buffalo Sabres",
    "CGY": "Calgary Flames",
    "CAR": "Carolina Hurricanes",
    "CHI": "Chicago Blackhawks",
    "COL": "Colorado Avalanche",
    "CBJ": "Columbus Blue Jackets",
    "DAL": "Dallas Stars",
    "DET": "Detroit Red Wings",
    "EDM": "Edmonton Oilers",
    "FLA": "Florida Panthers",
    "LAK": "Los Angeles Kings",
    "MIN": "Minnesota Wild",
    "MTL": "Montreal Canadiens",
    "NSH": "Nashville Predators",
    "NJD": "New Jersey Devils",
    "NYI": "New York Islanders",
    "NYR": "New York Rangers",
    "OTT": "Ottawa Senators",
    "PHI": "Philadelphia Flyers",
    "PIT": "Pittsburgh Penguins",
    "SJS": "San Jose Sharks",
    "SEA": "Seattle Kraken",
    "STL": "St. Louis Blues",
    "TBL": "Tampa Bay Lightning",
    "TOR": "Toronto Maple Leafs",
    "VAN": "Vancouver Canucks",
    "VGK": "Vegas Golden Knights",
    "WSH": "Washington Capitals",
    "WPG": "Winnipeg Jets",
    "UTA": "Utah Mammoth",     # 2025-26 name; was Utah Hockey Club in 2024-25
    "ARI": "Arizona Coyotes",  # historical: 2014-15 to 2023-24 (relocated to Utah in 2024)
    "PHX": "Phoenix Coyotes",  # historical: same franchise as ARI, used until 2013-14
    "ATL": "Atlanta Thrashers",  # historical: relocated to Winnipeg (WPG) in 2011
}

HISTORICAL = {"ARI", "PHX", "ATL"}

# Older seasons in MoneyPuck are filed under the franchise's previous code.
HISTORICAL_CODES = {"UTA": ["UTA", "ARI"]}

# Extra spellings beyond full names, abbreviations and the last word(s) of the name.
_EXTRA_ALIASES = {
    "montréal canadiens": "MTL",
    "canadiens": "MTL",
    "blue jackets": "CBJ",
    "red wings": "DET",
    "maple leafs": "TOR",
    "golden knights": "VGK",
    "mammoth": "UTA",
    "utah hockey club": "UTA",
    "hockey club": "UTA",
    "utah": "UTA",
    "coyotes": "ARI",   # "Coyotes" alone means the most recent Coyotes team
    "jets": "WPG",
}


def _build_aliases():
    aliases = {}
    for abbrev, full in TEAMS.items():
        aliases[abbrev.lower()] = abbrev
        aliases[full.lower()] = abbrev
        aliases[full.split()[-1].lower()] = abbrev  # "Devils", "Sharks", ...
    aliases.update(_EXTRA_ALIASES)
    return aliases


_ALIASES = _build_aliases()


def team_abbrev(name: Optional[str]) -> Optional[str]:
    """'Devils', 'New Jersey Devils', 'NJD' -> 'NJD'. None if unknown."""
    if not name:
        return None
    return _ALIASES.get(name.strip().lower())


def canonical_name(name: Optional[str]) -> Optional[str]:
    """Any known alias -> canonical full name; unknown input is returned unchanged."""
    abbrev = team_abbrev(name)
    return TEAMS[abbrev] if abbrev else name


def game_date_str(value: Union[str, datetime, date]) -> str:
    """'2026-12-01', '2026-12-01T00:00:00Z' or a datetime -> '2026-12-01' (how game_date is stored)."""
    if isinstance(value, (datetime, date)):
        return value.strftime("%Y-%m-%d")
    return datetime.fromisoformat(str(value).strip().replace("Z", "+00:00")).strftime("%Y-%m-%d")

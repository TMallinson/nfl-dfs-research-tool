"""Team abbreviation normalization. Canonical form = nflverse abbreviations."""

from __future__ import annotations

# Alternate abbreviations seen at DK / other sources -> nflverse.
_ALIASES: dict[str, str] = {
    "LAR": "LA",
    "STL": "LA",
    "JAC": "JAX",
    "WSH": "WAS",
    "OAK": "LV",
    "LVR": "LV",
    "SD": "LAC",
    "SDG": "LAC",
    "KAN": "KC",
    "GNB": "GB",
    "NWE": "NE",
    "NOR": "NO",
    "SFO": "SF",
    "TAM": "TB",
    "ARZ": "ARI",
    "BLT": "BAL",
    "CLV": "CLE",
    "HST": "HOU",
}

# DK lists DSTs by nickname ("Vikings ") in contest standings.
NICKNAME_TO_TEAM: dict[str, str] = {
    "cardinals": "ARI",
    "falcons": "ATL",
    "ravens": "BAL",
    "bills": "BUF",
    "panthers": "CAR",
    "bears": "CHI",
    "bengals": "CIN",
    "browns": "CLE",
    "cowboys": "DAL",
    "broncos": "DEN",
    "lions": "DET",
    "packers": "GB",
    "texans": "HOU",
    "colts": "IND",
    "jaguars": "JAX",
    "chiefs": "KC",
    "rams": "LA",
    "chargers": "LAC",
    "raiders": "LV",
    "dolphins": "MIA",
    "vikings": "MIN",
    "patriots": "NE",
    "saints": "NO",
    "giants": "NYG",
    "jets": "NYJ",
    "eagles": "PHI",
    "steelers": "PIT",
    "seahawks": "SEA",
    "49ers": "SF",
    "niners": "SF",
    "buccaneers": "TB",
    "titans": "TEN",
    "commanders": "WAS",
    "washington": "WAS",
    "football team": "WAS",  # 2020-21 "WAS Football Team"
    "redskins": "WAS",
}

TEAMS: frozenset[str] = frozenset(NICKNAME_TO_TEAM.values())


def norm_team(abbr: str | None) -> str | None:
    """Return the nflverse abbreviation for any common alias (case/space-insensitive)."""
    if abbr is None:
        return None
    a = abbr.strip().upper()
    a = _ALIASES.get(a, a)
    if a not in TEAMS:
        raise ValueError(f"unknown team abbreviation: {abbr!r}")
    return a


def dst_name_to_team(name: str) -> str | None:
    """Map a DK DST label ('Vikings ', 'Vikings DST', 'MIN') to a team abbreviation."""
    key = name.strip().lower().removesuffix(" dst").removesuffix(" d/st").strip()
    if key in NICKNAME_TO_TEAM:
        return NICKNAME_TO_TEAM[key]
    if key.endswith("football team"):  # "WAS Football Team", "Washington Football Team"
        return "WAS"
    # last word, e.g. "Minnesota Vikings"
    last = key.split()[-1] if key else ""
    if last in NICKNAME_TO_TEAM:
        return NICKNAME_TO_TEAM[last]
    try:
        return norm_team(key)
    except ValueError:
        return None

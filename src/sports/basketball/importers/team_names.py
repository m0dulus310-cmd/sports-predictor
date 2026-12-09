"""NBA team name normalization between CSV datasets and API-Sports Basketball."""

NBA_TEAMS = {
    "Atlanta Hawks",
    "Boston Celtics",
    "Brooklyn Nets",
    "Charlotte Hornets",
    "Chicago Bulls",
    "Cleveland Cavaliers",
    "Dallas Mavericks",
    "Denver Nuggets",
    "Detroit Pistons",
    "Golden State Warriors",
    "Houston Rockets",
    "Indiana Pacers",
    "Los Angeles Clippers",
    "Los Angeles Lakers",
    "Memphis Grizzlies",
    "Miami Heat",
    "Milwaukee Bucks",
    "Minnesota Timberwolves",
    "New Orleans Pelicans",
    "New York Knicks",
    "Oklahoma City Thunder",
    "Orlando Magic",
    "Philadelphia 76ers",
    "Phoenix Suns",
    "Portland Trail Blazers",
    "Sacramento Kings",
    "San Antonio Spurs",
    "Toronto Raptors",
    "Utah Jazz",
    "Washington Wizards",
}

NBA_TEAM_NAME_MAP = {
    "LA Clippers": "Los Angeles Clippers",
    "L.A. Clippers": "Los Angeles Clippers",
    "LA Lakers": "Los Angeles Lakers",
    "L.A. Lakers": "Los Angeles Lakers",
}


def normalize_nba_team_name(name: str) -> str:
    """Normalize an NBA team name to a canonical display name."""
    if not name:
        return name
    cleaned = name.strip()
    return NBA_TEAM_NAME_MAP.get(cleaned, cleaned)


def is_nba_team(name: str) -> bool:
    """Return True if the normalized team name is one of the 30 official NBA franchises."""
    return normalize_nba_team_name(name) in NBA_TEAMS

"""League configuration for API-Sports Basketball v1."""

BASKETBALL_LEAGUES = [
    {"id": 12, "name": "NBA", "country": "USA"},
]


def get_basketball_league_by_name(name: str):
    for league in BASKETBALL_LEAGUES:
        if league["name"] == name:
            return league
    return None


def get_basketball_league_names() -> list:
    return [league["name"] for league in BASKETBALL_LEAGUES]

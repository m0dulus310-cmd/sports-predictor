"""League configuration for API-Sports American Football v1."""

AMERICAN_FOOTBALL_LEAGUES = [
    {"id": 1, "name": "NFL", "country": "USA"},
]


def get_american_football_league_by_name(name: str):
    for league in AMERICAN_FOOTBALL_LEAGUES:
        if league["name"] == name:
            return league
    return None


def get_american_football_league_names() -> list:
    return [league["name"] for league in AMERICAN_FOOTBALL_LEAGUES]

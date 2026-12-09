"""League configuration for API-Football v3.

Add a new league by adding one line to LEAGUES. The dict keys are:
  id:       API-Football league ID
  name:     Display name used in the database and web app
  country:  Country name
  csv_code: football-data.co.uk division code (for CSV imports)
"""

LEAGUES = [
    # England
    {"id": 39,  "name": "Premier League",      "country": "England",    "csv_code": "E0"},
    {"id": 40,  "name": "Championship",        "country": "England",    "csv_code": "E1"},
    # Germany
    {"id": 78,  "name": "Bundesliga",          "country": "Germany",    "csv_code": "D1"},
    # Spain
    {"id": 140, "name": "La Liga",             "country": "Spain",      "csv_code": "SP1"},
    # Italy
    {"id": 135, "name": "Serie A",             "country": "Italy",      "csv_code": "I1"},
    # France
    {"id": 61,  "name": "Ligue 1",            "country": "France",     "csv_code": "F1"},
    # Netherlands
    {"id": 88,  "name": "Eredivisie",          "country": "Netherlands", "csv_code": "N1"},
    # Portugal
    {"id": 94,  "name": "Primeira Liga",       "country": "Portugal",   "csv_code": "P1"},
    # Europe
    {"id": 2,   "name": "Champions League",    "country": "Europe",     "csv_code": None},
    {"id": 3,   "name": "Europa League",       "country": "Europe",     "csv_code": None},
]


def get_league_by_name(name: str) -> dict:
    for league in LEAGUES:
        if league["name"] == name:
            return league
    return None


def get_league_by_id(league_id: int) -> dict:
    for league in LEAGUES:
        if league["id"] == league_id:
            return league
    return None


def get_league_names() -> list:
    return [l["name"] for l in LEAGUES]


def get_csv_codes() -> list:
    return [l["csv_code"] for l in LEAGUES if l["csv_code"]]
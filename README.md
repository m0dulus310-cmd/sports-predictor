# Sports Predictor

A beginner-friendly sports prediction app for football (soccer) that collects match data, calculates team statistics, tests prediction accuracy against historical data, and shows only picks that meet a minimum accuracy threshold.

## What It Does

- Collects past match data for football leagues (shots on target, goals, corners, cards, form, and bookmaker odds from CSVs)
- Fetches upcoming matches and bookmaker odds from API-Football using as few requests as possible (strictly capped at 90 requests/day)
- Computes team statistics from historical matches (using only earlier matches — no future data)
- Removes the bookmaker's profit margin from odds so probabilities sum to 100%, and marks **Value Picks** only when our model's calibrated chance is at least 5 percentage points higher than the bookmaker's
- Backtests both accuracy and profit/loss against bookmaker odds honestly (comparing qualified value picks vs betting on everything)
- Shows the Top 5 qualified picks ranked by value, with odds, model chance, bookmaker chance, tested accuracy, sample size, and plain-English reasons
- Logs upcoming predictions before kickoff and lets you check them against real results afterwards
- Never claims guarantees — always shows honest results, even when negative

## Project Structure

```
sportizzy/
├── data/                    # Raw and processed data (gitignored)
├── src/
│   ├── core/               # Shared code (settings, database, utilities)
│   │   ├── settings.py     # Single place for all API keys
│   │   └── ...
│   ├── sports/
│   │   ├── football/       # Football (soccer) - complete module
│   │   │   ├── collectors/ # Data collection from APIs
│   │   │   ├── stats/      # Team statistics computation
│   │   │   ├── backtest/   # Historical accuracy testing
│   │   │   └── picks/      # Top pick selection
│   │   ├── basketball/     # Basketball (NBA) - Stage 1 & Stage 2
│   │   │   ├── collectors/ # API-Sports Basketball v1 client
│   │   │   └── importers/  # Open NBA CSV importer + team name normalization
│   │   └── american_football/  # American Football (NFL) - Stage 1: setup & data
│   │       ├── collectors/ # API-Sports American Football v1 client
│   │       └── importers/  # nflverse open dataset importer + team normalization
│   ├── db/                 # Database models (shared)
│   └── download_data.py    # Entry point for data collection
├── tests/                  # Unit tests
├── requirements.txt
├── .env.example            # Template for environment variables
├── .gitignore
└── README.md
```

## Setup

1. **Clone the repository**
   ```bash
   git clone <your-repo-url>
   cd sportizzy
   ```

2. **Create a virtual environment**
   ```bash
   python -m venv venv
   # Windows
   venv\Scripts\activate
   # macOS/Linux
   source venv/bin/activate
   ```

3. **Install dependencies**
   ```bash
   pip install -r requirements.txt
   ```

4. **Configure environment variables**
   ```bash
   cp .env.example .env
   # Edit .env and add your API keys
   ```

5. **Run the app** (once implemented)
   ```bash
   python -m src.main
   ```

## Setting Up Your API Keys

All API keys live in the `.env` file in the project root. **This file is never committed to Git.**

1. Copy the template:
   ```bash
   cp .env.example .env
   ```

2. Edit `.env` and fill in your keys:

   | Key | Where to Get It | Free Tier |
   |-----|-----------------|-----------|
   | `FOOTBALL_API_KEY` | [PitchAPI](https://pitchapi.dev) — click "Get your API key" | 15,000 req/day, no card |
   | `BASKETBALL_API_KEY` | SportRadar, BallDontLie, etc. | Varies by provider |
   | `AMERICAN_FOOTBALL_API_KEY` | SportRadar, MySportsFeeds, etc. | Varies by provider |
   | `ODDS_API_KEY` | [The Odds API](https://the-odds-api.com), Pinnacle, etc. | Varies by provider |

3. **Important:** Never hardcode keys in your code. The `src/core/settings.py` module is the **only** place that reads `.env`. Every other part of the project gets keys from there.

4. If a key is missing, the app stops with a clear message telling you which key is missing and where to get it. Keys are never printed in logs or error messages.

5. **Backup your keys:** `.env` is not uploaded to GitHub. If your laptop dies, the keys are gone. Keep a copy in a password manager. You can always regenerate them from the provider's dashboard.

## Data Sources

- **Football (current)**: PitchAPI — free, 15k req/day, 77 leagues, shot-level data
- **Future**: Add basketball/NFL by creating modules under `src/sports/` following the football pattern

## Development

- **Format code**: `black src/ tests/`
- **Lint**: `ruff check src/ tests/`
- **Run tests**: `pytest`
- **Run full test suite**: `python tests/test_all.py`

## Usage

After setting up your API key and downloading data:

```bash
# 1. Download match data (run once per season update)
python src/download_data.py

# 2. Compute team stats
python -m src.sports.football.stats.compute_stats --compute-all

# 3. Run backtest to measure accuracy and value profit/loss
python src/sports/football/backtest/predict.py --test-start 2024-01-01 --min-matches 50

# 4. Download upcoming fixtures and bookmaker odds (max 90 requests/day)
python src/download_upcoming.py

# 5. View Top 5 picks ranked by value (also logs predictions before kickoff)
python src/sports/football/picks/top_picks.py

# 6. Check logged predictions against real results afterwards
python src/sports/football/backtest/predict.py --check-predictions
python src/sports/football/backtest/predict.py --forward-summary

# 7. Run the web app
streamlit run src/streamlit_app.py

# 8. View team stats & validate
python -m src.sports.football.stats.compute_stats --team "Arsenal"
python src/sports/football/stats/validate_stats.py --team "Arsenal"
python src/sports/football/stats/validate_stats.py --quality

# Basketball (Stage 1 & Stage 2: Data, Stats, Predictions, Backtest)
python src/download_basketball.py --import-csv --enrich-quarters --import-api-2024
python -m src.sports.basketball.stats.compute_stats --compute-all
python src/sports/basketball/stats/validate_stats.py --quality
python src/sports/basketball/backtest/predict.py --test-start 2023-10-24 --min-matches 50
python src/sports/basketball/backtest/predict.py --check-predictions

# American Football / NFL (Stage 1 & Stage 2: Data, Stats, Predictions, Backtest)
python src/download_american_football.py --import-csv
python -m src.sports.american_football.stats.compute_stats --compute-all
python src/sports/american_football/stats/validate_stats.py --quality
python src/sports/american_football/backtest/predict.py --test-start 2024-08-01 --min-matches 50
python src/sports/american_football/backtest/predict.py --check-predictions

# Daily laptop refresh (safe to run multiple times/day or after missed days; <=90 req/day, checks finished matches, logs picks, updates snapshot.db, writes logs/daily_refresh.log, pushes to GitHub)
python src/daily_refresh.py

# Register/update automatic daily 2:00 AM Nigeria time (WAT, UTC+01:00) Windows Task Scheduler job
powershell -ExecutionPolicy Bypass -File scripts/setup_daily_task.ps1

# Check whether the scheduled task ran and inspect the sanitized daily log
Get-ScheduledTask -TaskName SportizzyDailyRefresh | Get-ScheduledTaskInfo
Get-Content logs/daily_refresh.log -Tail 25
```

## Deploying Online (Streamlit Community Cloud)

- **Main file path:** `src/streamlit_app.py`
- **Database snapshot:** `data/snapshot.db` (read-only slim snapshot; `data/matches.db` stays local & gitignored)
- **Secrets:** Add `FOOTBALL_API_KEY` in Streamlit Community Cloud **App settings → Secrets** (never commit `.env` or `.streamlit/secrets.toml`)

## Data Sources

- **Football (current)**: [API-Football](https://api-football.com) — free tier: 10 req/min, 100 req/day, 1000+ leagues
- **Future**: Add basketball/NFL by creating modules under `src/sports/` following the football pattern
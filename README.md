# Sports Predictor

A beginner-friendly sports prediction app for football (soccer) that collects match data, calculates team statistics, tests prediction accuracy against historical data, and shows only picks that meet a minimum accuracy threshold.

## What It Does

- Collects past match data for football leagues (shots on target, goals, corners, cards, form)
- Computes team statistics from historical matches
- Tests different bet types (match winner, over/under goals, both teams to score, shots on target) against past matches
- Shows only the top 5 picks that achieved **60%+ accuracy** in backtesting
- Displays the real tested accuracy and sample size next to every pick
- Never claims guarantees — only shows what actually worked historically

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
│   │   ├── basketball/     # Future: basketball module
│   │   └── american_football/  # Future: NFL module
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

# 3. Run backtest to measure accuracy
python src/sports/football/backtest/predict.py --test-start 2024-12-01

# 4. View team stats
python -m src.sports.football.stats.compute_stats --team "Arsenal"

# 5. Validate stats (compare with manual calculation)
python src/sports/football/stats/validate_stats.py --team "Arsenal"
python src/sports/football/stats/validate_stats.py --quality

# 6. Check qualified bet types accuracy
cat results/backtest_results.json
```

## Data Sources

- **Football (current)**: [API-Football](https://api-football.com) — free tier: 10 req/min, 100 req/day, 1000+ leagues
- **Future**: Add basketball/NFL by creating modules under `src/sports/` following the football pattern
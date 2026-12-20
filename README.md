<p align="left">
  <img src="assets/oddvault-logo.svg" alt="OddVault logo" width="64" height="64">
</p>

# OddVault

> **Honest picks. Tested accuracy.**

A multi-sport research and prediction app built with **Python** and **Streamlit** covering **Football (Soccer)**, **Basketball (NBA)**, and **American Football (NFL)**.

Instead of hiding behind cherry-picked picks, it enforces strict **no-future-leakage** rules, tests every prediction type out-of-sample against a naive baseline, compares its probabilities against **bookmaker odds**, and logs upcoming picks **before kickoff/tipoff** to measure real-world forward accuracy over time.

---

## What It Does (In One Minute)

- **Three sports in one app:**
  - **Football (Soccer):** 10 European leagues (`Premier League`, `Championship`, `Bundesliga`, `La Liga`, `Serie A`, `Ligue 1`, `Eredivisie`, `Primeira Liga`, `Champions League`, `Europa League`) — Match Winner (`1X2`), Double Chance (`1X`/`X2`/`12`), Over/Under 2.5 Goals, Both Teams to Score (`BTTS`).
  - **Basketball (NBA):** Game Winner, Point Spread, and Total Points Over/Under using box scores (shooting %, rebounds, assists, turnovers, rest days).
  - **American Football (NFL):** Game Winner, Point Spread, and Total Points Over/Under using same-season stats (points, total/passing/rushing yards, turnovers, sacks, penalties, rest days).
- **Why the testing is honest:**
  1. **Stats only use earlier matches:** For any game on date *D*, rolling stats (last 3, last 5, last 10, home/away splits) are computed **strictly from games played before date *D***. Zero future data leaks into past predictions.
  2. **Naive baseline comparison:** Every bet type is compared against a simple rule like *"always pick Home"* or *"always pick Over"*.
  3. **60% Qualification Gate:** A bet type only qualifies for **Top 5 Picks** if its out-of-sample test achieves **>= 60.0% accuracy**, across **>= 50 test games**, AND beats the naive baseline by **>= 3.0 percentage points**.
  4. **Bookmaker margin removal & value check:** Odds are converted to fair implied probabilities (removing the bookmaker's overround). Picks are only flagged as **Value Picks** if the model's calibrated probability exceeds the bookmaker's fair chance by **>= 5 percentage points**.
  5. **Forward predictions log + auto-pause:** Top picks are saved *before* games start, checked against final scores afterwards, and automatically paused from Top 5 if live forward accuracy drops **10+ percentage points** below backtest accuracy (over >= 10 resolved picks).

### Tech Stack
- **Language:** Python 3.12+ (tested on Python 3.15)
- **Web App & Charts:** Streamlit, Plotly
- **Data & Storage:** SQLAlchemy, SQLite (`data/matches.db` locally, slim read-only `data/snapshot.db` for cloud hosting), Pandas, NumPy
- **Configuration & Logging:** Pydantic Settings (`.env` locally, `st.secrets` online), Loguru, sanitized daily run logs
- **Testing & Automation:** Pytest + Streamlit `AppTest` (30 automated checks), Windows Task Scheduler (`08:00 AM WAT` morning & `10:30 PM WAT` evening routines)

---

## How Data Flows

```mermaid
flowchart LR
    A["Open CSV Datasets + Free APIs (<=90 req/day)"] --> B["SQLite Database (matches.db)"]
    B --> C["Chronological Rolling Stats (Prior Games Only)"]
    C --> D["Out-of-Sample Backtest vs Baseline (>=60%, >=50 games, +3pp)"]
    D --> E["Bookmaker Odds Margin Removal & Value Check (+5pp edge)"]
    E --> F["Pre-Match Top 5 + Forward Predictions Log"]
    F --> G["Resolve Final Scores + Drift Guardrail (-10pp auto-pause)"]
    G --> H["Slim Snapshot (snapshot.db) -> Streamlit Web App"]
```

---

## Results (Real Forward Accuracy vs. Historical Backtests)

> **Important:** Backtests prove how a model behaved on past data, **not** future profits. Always judge performance by the **Forward Predictions Log** below.

### 1. Real Forward Predictions (Pre-Match Logged Picks Checked After Final Score)

*Last verified from `data/matches.db`: **December 11, 2026**.*

| Sport | Bet Type | Pending Logged | Forward Picks Resolved | Right Picks | Real Forward Accuracy | Status |
|---|---|---:|---:|---:|---:|---|
| **Football** | Double Chance (`1X` / `X2` / `12`) | **27** | **0** | 0 | **Pending live picks** | Active (automated daily log running) |
| **Basketball (NBA)** | Game Winner / Spread / Total | **0** | **0** | 0 | **Pending live picks** | Active (daily NBA fixtures enabled) |
| **American Football (NFL)** | Game Winner | **0** | **0** | 0 | **Pending live picks** | Active (historical seasons / waiting next schedule) |

*Real accuracy and 1-unit P&L populate only from picks logged **before kickoff/tipoff** once those matches finish. Do not judge real-world performance until sufficient forward picks resolve on the `Results` page.*

### 2. Historical Out-of-Sample Backtest Summary (Archive Reference Only)

Generated from saved local backtest runs (`results/*_backtest_results.json`) — never forward proof:

| Sport | Test Window | Bet Type | Tested Accuracy | Sample Size | Baseline | Edge | Qualified? |
|---|---|---|---:|---:|---:|---:|:---:|
| **Football** | `2024-01-01` onward | **Double Chance** | **72.4%** | 1,626 | 67.7% | +4.7 pp | ✅ Yes |
| **Football** | `2024-01-01` onward | Match Winner | 49.9% | 1,492 | 41.5% | +8.4 pp | ❌ Below 60% |
| **Football** | `2024-01-01` onward | BTTS | 54.2% | 808 | 55.5% | -1.3 pp | ❌ No |
| **Football** | `2024-01-01` onward | Over/Under 2.5 | 51.1% | 221 | 55.7% | -4.5 pp | ❌ No |
| **Basketball (NBA)** | `2023-10-24` onward | **Game Winner** | **66.7%** | 2,168 | 54.7% | +12.1 pp | ✅ Yes |
| **Basketball (NBA)** | `2023-10-24` onward | **Point Spread** | **68.0%** | 1,997 | 52.7% | +15.2 pp | ✅ Yes |
| **Basketball (NBA)** | `2023-10-24` onward | **Total Points** | **66.8%** | 1,822 | 52.5% | +14.3 pp | ✅ Yes |
| **American Football (NFL)** | `2024-08-01` onward | **Game Winner** | **67.6%** | 374 | 54.0% | +13.6 pp | ✅ Yes |
| **American Football (NFL)** | `2024-08-01` onward | Point Spread | 50.8% | 254 | 52.3% | -1.6 pp | ❌ No |
| **American Football (NFL)** | `2024-08-01` onward | Total Points | 49.1% | 234 | 54.8% | -5.6 pp | ❌ No |

**Honest Value Backtest (Football historical odds, 1-unit flat stakes):**
- **Qualified Value Picks (`Double Chance` with +5pp edge):** 456 bets, 55.7% win rate, **-8.05 units** (-1.8% ROI)
- **Qualified All Picks:** 1,461 bets, 72.6% win rate, **-41.22 units** (-2.8% ROI)
- **Betting on Everything:** 4,431 bets, 58.4% win rate, **-207.32 units** (-4.7% ROI)

*Takeaway:* Even a model with 72.4% accuracy on Double Chance loses money overall against sharp bookmaker odds (`-8.05u` vs `-207.32u`). Filtering by value dramatically reduces losses, which is why forward testing and honest tracking come before any real-world use.

---

## Screenshots

| Picks (Today's Matches & Top 5) | Match Predictor |
|---|---|
| ![Picks Page](docs/screenshots/01_picks.png) | ![Match Page](docs/screenshots/02_match.png) |

| Real Results & Guardrails | About & Limitations |
|---|---|
| ![Results Page](docs/screenshots/03_results.png) | ![About Page](docs/screenshots/04_about.png) |

---

## How to Run It

### Python version (pinned: 3.12)

This project is pinned to **Python 3.12** for both laptop and deployment:

- **Laptop:** `.python-version` at the repo root contains `3.12`. Tools that read it (uv, pyenv) will use 3.12 automatically. If your existing `.venv` was created with a different Python (for example 3.15 from `uv`), delete it and recreate it so the pinned version is used:
  ```bash
  # Windows (PowerShell): remove old venv, then recreate with the pinned version
  Remove-Item -Recurse -Force .venv
  uv venv --python 3.12   # or: py -3.12 -m venv .venv
  ```
- **Every library in `requirements.txt` supports 3.12** — verified by resolving the full pinned requirements with pip on Python 3.12 (pandas, numpy, streamlit, sqlalchemy, fastapi, plotly, and the rest all resolve).
- **Streamlit Community Cloud:** Cloud does **not** read `.python-version` or `runtime.txt`. The Python version is chosen only in the **Advanced settings** dialog when you deploy. Pick **3.12** there so the deployed app matches this pin. Note: you cannot change the Python version of an already-deployed app — to change it, delete the app and redeploy (your subdomain, GitHub coordinates, and secrets are re-entered during redeploy).

### Quick Start (View the App Immediately with Bundled Snapshot)

The repo includes a small read-only `data/snapshot.db` (~2 MB), so you can launch the web app right away without downloading anything else:

```bash
git clone https://github.com/m0dulus310-cmd/sports-predictor.git
cd sports-predictor
python -m venv .venv

# Windows (PowerShell):
.\.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -r requirements.txt
streamlit run src/streamlit_app.py
```

### Full Local Setup (Import Data, Compute Stats, Run Tests)

To build your full local `data/matches.db` from open CSV datasets (no API key required for historical data and tests):

```bash
# 1. Create your .env file from the template
# Windows: copy .env.example .env
# macOS / Linux: cp .env.example .env
# (Optional: add your free API-Sports key inside .env to download live upcoming fixtures)

# 2. Import historical datasets for all 3 sports (0 API requests)
python -m src.sports.football.importers.csv_importer --import-all
python src/download_basketball.py --import-csv
python src/download_american_football.py --import-csv

# 3. Compute rolling team stats using prior matches only
python -m src.sports.football.stats.compute_stats --compute-all
python -m src.sports.basketball.stats.compute_stats --compute-all
python -m src.sports.american_football.stats.compute_stats --compute-all

# 4. Run the full automated test suite (43 checks)
python tests/test_all.py
# Or with pytest:
pytest -v

# 5. Launch the web app (and optional Test-Mode Paystack webhook service)
streamlit run src/streamlit_app.py
# Optional billing webhook server (test mode):
# uvicorn src.api.billing_server:app --host 127.0.0.1 --port 8000
```

### Optional: Daily Updates, Telegram Digest & Automated Schedule

If you have an API-Sports key (and optional Telegram bot credentials `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `TELEGRAM_ENABLED` from `.env.example`) in `.env`:

```bash
# Find your Telegram chat ID after sending 'hi' to your bot (never prints the token)
python src/core/telegram_notifier.py --find-chat-id

# Turn Telegram notifications off or back on anytime
python src/core/telegram_notifier.py --disable
python src/core/telegram_notifier.py --enable
python src/core/telegram_notifier.py --status

# Single safe daily command (<=90 API req/day, checks & logs picks, sends Telegram digest, rebuilds snapshot, pushes to GitHub)
python src/daily_refresh.py --telegram morning
python src/daily_refresh.py --telegram evening

# Register Windows Task Scheduler for 8:00 AM WAT morning picks + 10:30 PM WAT evening recap
powershell -ExecutionPolicy Bypass -File scripts/setup_daily_task.ps1

# Check scheduled task status & sanitized run logs
Get-ScheduledTask -TaskName SportizzyDailyRefresh,SportizzyEveningTelegram | Get-ScheduledTaskInfo
Get-Content logs/daily_refresh.log -Tail 25
```

---

## Limitations

- **No guarantees:** Sports outcomes have high variance. OddVault provides statistical information and opinion only — never financial/betting advice or guaranteed wins.
- **Bookmaker odds are hard to beat:** Even a `72.4%` Double Chance historical backtest (`1,626` out-of-sample matches) returned `-8.05 units` across `456` qualified value picks against closing odds.
- **Missing context (injuries, lineups, trades):** Team rolling averages do not yet account for starting quarterback/star injuries, squad rotation, coaching changes, or weather.
- **Free API limits & data rights:** API-Sports free plans allow 100 requests/day (strictly capped at **90/day** per sport in this app), restrict Basketball `/games?date=` to a rolling `yesterday..tomorrow` window, and restrict NFL season APIs to `2022–2024`. Commercial odds/betting displays require commercial API-Sports clearance (see [COMPLIANCE_RISK_REPORT.md](docs/COMPLIANCE_RISK_REPORT.md)).

---

## Data Sources & Attribution

- **API-Sports (`api-sports.io`):** Live/upcoming fixtures and pre-game Football odds feeds.
- **football-data.co.uk:** Historical football match results & bookmaker CSV odds (*www.football-data.co.uk*).
- **NocturneBear / NBA-Data-2010-2024:** Historical NBA box-score CSVs (**MIT License**).
- **nflverse / nflverse-data:** Historical NFL weekly team stats (**CC-BY 4.0** data / **MIT** code).
- **All UI logos, icons, SVG rings & CSS animations:** Original project work; zero external web-font/analytics trackers.

---

## Roadmap

- [x] **Player & lineup context:** Key injuries (NFL QBs, NBA starters) tracked via `player_injuries` table + CSV importer (`src/core/injuries.py`) and wired into Basketball & NFL expected-margin predictions; rest days already in `Team*GameStats.days_rest` and prediction adjustments.
- [ ] **Live NBA & NFL odds + current-season feeds:** Integrate upcoming fixtures and pre-game odds across Basketball and NFL just like Football.
- [ ] **Better probability calibration:** Compare logistic regression / gradient-boosted calibration against rolling heuristics using Brier score.
- [x] **Daily Top 5 alerts:** Morning & evening Telegram digest for qualified logged picks with duplicate and error guards.

---

## Project Structure

```text
sports-predictor/
├── .env.example                 # Environment template (copy to .env locally)
├── .streamlit/config.toml       # OddVault dark obsidian & green Streamlit theme
├── assets/                      # Original OddVault SVG logo & PNG browser/phone icons
├── requirements.txt             # Python dependencies
├── data/
│   ├── csv/                     # Bundled historical European football CSVs (2021–2024)
│   └── snapshot.db              # Slim read-only SQLite snapshot for web hosting
├── docs/
│   ├── COMPLIANCE_RISK_REPORT.md # Legal, privacy, licensing & business readiness report
│   └── screenshots/            # UI screenshots (refresh if theme updated)
├── results/                     # Saved backtest summaries & latest daily run status
├── scripts/
│   └── setup_daily_task.ps1     # Windows Task Scheduler installer (08:00 AM & 10:30 PM WAT)
├── src/
│   ├── core/                    # Settings, leagues, quota, billing config, Paystack test mode, security, Telegram
│   ├── api/                     # Lightweight FastAPI webhook service (Paystack HMAC verification)
│   ├── db/                      # SQLAlchemy sports models & separate user/billing models
│   ├── sports/
│   │   ├── football/            # Collectors, CSV importers, stats, backtest, value, Top 5 picks
│   │   ├── basketball/          # NBA collectors, CSV importers, stats, backtest, Top 5 picks
│   │   ├── american_football/   # NFL collectors, nflverse importers, stats, backtest, Top 5 picks
│   │   ├── ice_hockey/          # NHL collectors, CSV importers, rolling stats, backtest & picks
│   │   └── registry.py          # Shared sport plug-in registry
│   ├── create_snapshot.py       # Builds data/snapshot.db from data/matches.db
│   ├── daily_refresh.py         # Single idempotent daily update + Telegram + log + snapshot + push
│   ├── download_upcoming.py     # Upcoming fixtures & odds downloader (<=90 req/day)
│   └── streamlit_app.py         # Mobile-first OddVault Streamlit web app
└── tests/
    └── test_all.py              # 49 end-to-end, security, scheduler, group chat & multi-sport tests
```

## Multi-League Expansion & Smart Scheduler

- **League Registry (`src/core/league_registry.py`):** Tracks discovered API-Football leagues & cups (`Active`, `Scores only`, `Pending`, `Disabled`), coverage flags (`Full stats`, `Scores only`, `Minimal`), seasons imported, matches saved, aggregate popularity, and request cost. Youth, reserve, amateur, and women's competitions are excluded by default and can be toggled in the private Admin page.
- **Worldwide Daily Sync & Team IDs (`src/core/global_football_sync.py`):** Fetches all worldwide matches for a date in 1 request, auto-registers unseen leagues, and keys clubs permanently by `api_team_id` (`TeamRegistry`) so same-name clubs in different countries never merge.
- **Smart Scheduler (`src/core/smart_scheduler.py`):** Enforces a fair-share 90 req/day cap (`live=40`, `upcoming=10`, `results=20`, `backfill=remainder`), resumes cleanly across days, and never downloads the same season twice.
- **90-Minute Odds Refresh & Match Popup (`src/core/odds_refresh.py`, `src/core/match_popup_service.py`):** Refreshes pre-match odds inside a dedicated 40 req/day budget (5 req/run cap, auto-stretching if low), stores timestamped `odds_snapshots` with 7-day compaction, displays `This match` vs `Bet type record`, fair odds (`1/prob`), margin-removed market probabilities, and `Possible value` (qualified markets only) inside the Match Detail popup.
- **Data Attribution & Commercial Terms:** Historical European football CSVs & odds via [Football-Data.co.uk](https://www.football-data.co.uk/); live & fixture feeds via [API-Football (API-Sports)](https://www.api-football.com/). Note: API-Sports permits website/app integration but restricts standalone JSON reselling and flags betting/gambling platforms for commercial licence review before paid launch.

# LeadPilot

LeadPilot finds local businesses, fills in missing contact emails, and scores leads for review in a dashboard or CSV.

[LeadPilot web app](https://lead-pilot-ten.vercel.app)

## Pipeline

- **Google Maps.** Search by city and business category. Requests starts Apify jobs, polls their status, and fetches their results. Pandas standardizes fields, drops closed businesses, and deduplicates each result set by business name and phone. Scoring uses website presence, ratings, review counts, and business type. [Pipeline](main.py), [cleaning](cleaner.py), [scoring](scorer.py).
- **Business websites.** The Google Maps CLI flag `--find-emails` fills missing emails. Requests fetches the homepage and, if needed, a linked contact page. BeautifulSoup parses the HTML for `mailto:` links and text, where regex finds email addresses. [Email lookup](email_scraper.py).
- **Instagram.** Search user profiles by keyword through Apify. Regex extracts emails from bios. Scoring filters profiles based on follower count, website links, niche keywords, and whether the bio matches a city inferred from the search. [Instagram pipeline](instagram_pipeline.py).
- **Output.** Google Maps writes `data/leads.csv` and a timestamped copy. Instagram writes `data/instagram_leads.csv` and a timestamped copy when at least one profile qualifies. If none qualify, it skips the export and keeps any previous CSVs. Google Maps also saves live Apify results to `data/raw.json`. The API worker saves leads from both sources in `data/leadpilot.db` (SQLite) for the dashboard.

The dashboard supports batch jobs, target suggestions from plain-English goals, and search templates by industry. With a Gemini key, LeadPilot can draft outreach from Google Maps lead details and Instagram bios.

## Tech stack

| Layer | Technology |
|-------|------------|
| **Frontend** | Next.js 16, React 19, Tailwind CSS 4 |
| **Backend API** | FastAPI, Uvicorn |
| **Core Logic** | Python 3.11+, Pandas |
| **AI Engine** | Google Gemini (via `google-genai`) |
| **Scraping** | Apify REST API, Requests, BeautifulSoup4 |
| **Container** | Docker |

---

## Installation

### Prerequisites
- Node.js 22 for the frontend
- Python 3.11+
- Apify Account (for scraping)
- Google AI Studio Key (for Gemini)

### 1. Clone the repository
```bash
git clone https://github.com/Rishet11/LeadPilot.git
cd LeadPilot
```

### 2. Set up the backend
```bash
# Create and activate virtual env (Python 3.11+)
python3.11 -m venv venv
source venv/bin/activate  # Windows: venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Configure environment
cp .env.example .env
```
Set these values in `.env`.
- `APIFY_API_TOKEN`
- `GEMINI_API_KEY`
- `GOOGLE_CLIENT_ID` (for Google login)
- `GEMINI_MODEL_NAME` (optional, defaults to `gemini-2.0-flash`)

### 3. Set up the frontend
```bash
cd frontend
npm install

# Configure environment
cp .env.example .env.local
# Required for Google login
# NEXT_PUBLIC_GOOGLE_CLIENT_ID=your-google-client-id
```

---

## Usage

### CLI

Run these commands from the repository root. If you are still in `frontend/`, run `cd ..` first.

```bash
# Google Maps
python main.py --city "London" --category "Gym" --limit 20

# Google Maps with website email lookup
python main.py --city "Austin" --category "Plumber" --find-emails

# Instagram targets from the sample batch config
python instagram_pipeline.py instagram_batch_config.json
```

### Dashboard

Start the API, worker, and frontend in separate terminals.

**API**
```bash
uvicorn api.main:app --reload
```

**Worker**
```bash
python worker.py
```

**Frontend**
```bash
cd frontend
npm run dev
```
Access the dashboard at `http://localhost:3000`.

Or start all three with `make dev`.

```bash
make dev
```

### Docker
```bash
docker-compose up --build
```

---

## Project structure

```
LeadPilot/
├── api/                 # FastAPI backend routers and logic
│   ├── routers/         # Endpoints for leads, scraping, jobs
│   └── main.py          # App entry point
├── frontend/            # Next.js 16 Application
├── data/                # Generated CSVs and JSONs
├── logs/                # Runtime logs
├── scripts/             # Manual checks and utility scripts
├── main.py              # CLI entry point
├── lead_agent.py        # Gemini AI Logic
├── instagram_pipeline.py# Instagram specific logic
├── email_scraper.py     # Website crawler
└── tests/               # Pytest suite
```

---

## Testing

```bash
PYTHON_DOTENV_DISABLED=1 python -m pytest tests/
```

GitHub Actions runs the suite on Python 3.11 with network sockets disabled. The manual Gemini checks in `scripts/test_*.py` run outside pytest because they can call the live Gemini API and require a key.

---

## License

MIT License. Built by [Rishet Mehra](https://github.com/Rishet11).

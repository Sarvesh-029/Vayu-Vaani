# Vayu-Vaani

**Vayu-Vaani** is a grounded conversational weather assistant for **English**, **Hindi (हिन्दी)**, and **Marathi (मराठी)** queries. The LLM (Groq, through its OpenAI-compatible API) decides which weather tools to call via function calling, the backend fetches real data from Open-Meteo, and the assistant explains the result in the user's language without ever inventing weather numbers.

> **Demo**: _[Demo GIF placeholder — record a walkthrough of English/Hindi/Marathi queries, saved locations, and voice I/O]_

## Architecture

```mermaid
flowchart LR
    User["User (Web UI / Voice)"] -->|"POST /api/chat"| API["FastAPI Backend"]
    API -->|"Load/Save History"| DB[("SQLite / PostgreSQL")]
    API -->|"Run Turn"| Orch["WeatherOrchestrator (OpenAI Python SDK)"]
    Orch <-->|"Function Calling (max 5 loops)"| Groq["Groq API"]
    Orch -->|"Validated Args"| Tools["Tool Dispatcher + TTL Cache"]
    Tools --> Geo["Open-Meteo Geocoding"]
    Tools --> Fcst["Open-Meteo Forecast"]
    Tools --> Hist["Open-Meteo Archive"]
    Tools --> AQI["Open-Meteo Air Quality"]
    Tools --> Alerts["Derived Alerts (alert_thresholds.json)"]
    Sched["APScheduler (Optional)"] -->|"Check Saved Locations"| Alerts
    Sched -->|"Send Advisories"| TG["Telegram Bot API"]
```

## Key Features

- **Grounded Answers Only**: All temperatures, rain probabilities, wind speeds, UV index, and AQI values come directly from Open-Meteo tool responses, ending with `Source: Open-Meteo, fetched <timestamp> IST`.
- **5 Groq Function-Calling Tools**:
  - `geocode_location`: Resolves place names to coordinates, timezone, and ambiguity status.
  - `get_forecast`: Current, hourly, or daily forecasts (1–16 days).
  - `get_historical_weather`: Aggregated mean/max/min temperature and total rainfall from the Open-Meteo Archive.
  - `get_air_quality`: Current US AQI, European AQI, PM2.5, and PM10.
  - `get_derived_alerts`: Rule-based advisories using [backend/app/alert_thresholds.json](backend/app/alert_thresholds.json), always labeled `"Advisory (derived from forecast, not an official IMD warning)"`.
- **Persistence & Saved Locations**: SQLAlchemy models (`ChatMessage`, `SavedLocation`) backed by SQLite by default and switchable to PostgreSQL via `DATABASE_URL`.
- **React + Vite UI with Voice I/O**: Responsive single-page chat interface with saved locations sidebar, tool-used chips, and browser Web Speech API microphone input + read-aloud (`en-IN`, `hi-IN`, `mr-IN`).
- **Scheduled Telegram Alerts**: Optional `APScheduler` background job checking saved locations and sending derived advisories via Telegram.

## Quick Start

### 1. Configure Environment

**Windows PowerShell**:
```powershell
Copy-Item backend/.env.example .env
# Edit .env and set GROQ_API_KEY=... (GROQ_MODEL defaults to openai/gpt-oss-120b)
```

**Linux / macOS**:
```bash
cp backend/.env.example .env
# Edit .env and set GROQ_API_KEY=... (GROQ_MODEL defaults to openai/gpt-oss-120b)
```

### 2. Run the Backend

**Windows PowerShell**:
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

**Linux / macOS**:
```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

API docs: `http://localhost:8000/docs` | Health check: `http://localhost:8000/api/health`

### 3. Run the Frontend

In a second terminal:
```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`.

### 4. Docker (Backend)

```powershell
Copy-Item backend/.env.example .env
docker compose up --build
```

## Testing, Linting, and Evaluation

### Backend Tests & Ruff
```powershell
cd backend
.\.venv\Scripts\Activate.ps1
pytest -v
ruff check .
ruff format --check .
```

### Frontend Production Build
```powershell
cd frontend
npm run build
```

### 25-Question Multilingual Evaluation
Requires `GROQ_API_KEY` in `.env` and internet access:
```powershell
cd backend
.\.venv\Scripts\Activate.ps1
cd ..
python eval/run_eval.py
```
Outputs a summary table to the console and writes `eval/results.md`.

## Limitations

- **Derived Advisories Only**: Alert rules in `alert_thresholds.json` are forecast-based heuristics, not official IMD (India Meteorological Department) warnings.
- **Browser Voice Support**: Speech-to-text (`SpeechRecognition`) and text-to-speech (`speechSynthesis`) depend on browser support (best in Chromium-based browsers on desktop/Android).
- **Open-Meteo Resolution & Rate Limits**: Forecasts rely on Open-Meteo model grids and public API availability; an in-memory 10-minute TTL cache reduces repeat calls.
- **Single-User Telegram Target**: The Phase 4 scheduler sends alerts to a single configured `TELEGRAM_CHAT_ID`.

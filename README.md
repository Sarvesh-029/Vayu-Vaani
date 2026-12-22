# Vayu-Vaani

A grounded conversational weather assistant for English, Hindi, and Marathi queries. Vayu-Vaani uses Google Gemini function calling to fetch live, historical, and air-quality data from Open-Meteo—never inventing weather numbers.

## Project Status

- [x] **Phase 0**: Repository scaffold, configuration, health endpoint, Docker setup
- [ ] **Phase 1**: Open-Meteo services, geocoding, forecast tool, Gemini orchestrator, `/api/chat`
- [ ] **Phase 2**: Historical weather, air quality, derived alerts, SQLite persistence, React UI
- [ ] **Phase 3**: Multilingual polish and browser voice input/output
- [ ] **Phase 4**: Telegram alert scheduler, evaluation harness, CI, final documentation

## Quick Start (Local Development)

### Windows PowerShell

```powershell
# 1. Create environment file
Copy-Item .env.example .env

# 2. Create and activate virtual environment
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 3. Install dependencies
pip install -r requirements.txt

# 4. Run the API server
uvicorn app.main:app --reload --port 8000
```

### Linux / macOS

```bash
cp .env.example .env
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

### Verify Health Endpoint

- API docs: `http://localhost:8000/docs`
- Health check: `http://localhost:8000/api/health`

## Running Tests & Linting

From `backend/` with the virtual environment activated:

```powershell
pytest
ruff check .
ruff format --check .
```

## Docker

```powershell
Copy-Item .env.example .env
docker compose up --build
```

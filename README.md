# MarketFlow Platform

Enterprise direct-mail marketing data processing platform modelled on **LBG's MarketFlow**—delivering configurable data hygiene, simulated CASS/NCOA postal processing, deduplication, suppression, error-rate tolerance gates, DBM scoring, and end-to-end record lineage.

---

## Documentation
* [Project Brief](docs/build%20design.txt)
* [Architecture Reference](docs/architecture.md)
* [Agile Breakdown (Epics & Stories)](docs/agile-breakdown.md)

---

## Quick Start (Local Docker)

### Prerequisites
* Docker Desktop (with Docker Compose v2)
* Git

### 1. Configure Environment
```powershell
Copy-Item .env.example .env
```

### 2. Start All Services
```powershell
docker compose up --build
```

### 3. Access Services
* **Frontend (React):** http://localhost:5173
* **Backend API (FastAPI):** http://localhost:8000
* **OpenAPI / Swagger Docs:** http://localhost:8000/docs
* **Health Check:** http://localhost:8000/health

### 4. Run Backend Tests
```powershell
docker compose exec backend pytest
```

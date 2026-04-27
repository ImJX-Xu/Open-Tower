# OpenTower

OpenTower is now organized as a monorepo with a Python control-plane backend and a Vite/React visual console frontend.

## Layout

```text
backend/   Python CLI, API server, runtime, tests, company instances
frontend/  Vite React Three.js visual console
docs/      Cross-frontend/backend planning and integration notes
scripts/   Root-level development and validation helpers
```

The backend remains its own runtime root. Run backend commands from `backend/` or use the root scripts.

## Quick Start

Start the backend API:

```powershell
.\scripts\dev-backend.ps1
```

Start the frontend dev server:

```powershell
.\scripts\dev-frontend.ps1
```

By default, the frontend proxies `/api` to `http://127.0.0.1:8765`.

## Manual Commands

Backend:

```powershell
cd backend
python -m pip install -e ".[dev]"
python -m opentower_cli serve-api --host 127.0.0.1 --port 8765
python -m pytest -q tests
```

Frontend:

```powershell
cd frontend
npm ci
npm run dev
npm run build
```

## Validation

Run both backend tests and frontend build:

```powershell
.\scripts\check-all.ps1
```

If you prefer the WSL Python environment for backend tests:

```powershell
.\scripts\check-all.ps1 -BackendInWsl
```

## API Contract

The frontend should continue to call backend APIs through the Vite proxy:

- `/api/company`
- `/api/agents`
- `/api/overview`

`VITE_OPENTOWER_COMPANY_ROOT` is resolved by the backend relative to `backend/`, so values such as `production/companies/game-company` are valid.

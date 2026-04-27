# OpenTower Monorepo Consolidation Summary

Date: 2026-04-27

## Baselines

- Backend source: `D:\Code\opentowerBE`, branch `rlcr/skills-tools-closeout`, checkpoint `bb13bc3`.
- Backend boundary commit before migration: `787a31d docs: define monorepo migration boundary`.
- Frontend source: `D:\Code\opentowerFE`, branch `main`, checkpoint `3d474af`.

## Result

- Created unified project at `D:\Code\opentower`.
- Preserved backend history by cloning backend as the monorepo base.
- Preserved frontend history by importing `frontend-source/main` as a merge parent under `frontend/`.
- Kept backend as the Python runtime root under `backend/`.
- Kept frontend as the Vite runtime root under `frontend/`.
- Added root-level README, environment reference, ignore rules, and development scripts.

## Cleanup

- Removed obsolete backend static frontend files:
  - `backend/app.js`
  - `backend/app-render.js`
  - `backend/index.html`
  - `backend/styles.css`
- Removed generated frontend preview image:
  - `frontend/opentower-preview.png`
- Removed empty directory shells left by the backend directory move.
- Moved cross-stack integration planning to:
  - `docs/frontend-backend-integration.md`
- Renamed frontend package metadata from `nexus-tower` to `opentower-frontend`.
- Rebased tracked production instance paths from `D:/Code/opentowerBE` to `D:/Code/opentower/backend`.

## Compatibility Fix

- Updated backend tool materialization to treat `backend/` as Git-capable when it lives inside a parent monorepo worktree.
- Fixed WSL path conversion in `scripts/test-backend.ps1`.
- Ignored generated TypeScript build info from frontend builds.

## Validation

Command:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File D:\Code\opentower\scripts\check-all.ps1 -BackendInWsl
```

Result:

- Backend: `303 passed, 4 skipped`.
- Frontend: `npm ci` completed and `npm run build` succeeded.

Known non-blocking warnings:

- `npm audit` reports 3 dependency vulnerabilities: 1 moderate, 2 high.
- Vite reports a large production JS chunk.

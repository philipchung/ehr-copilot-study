# Study App Development

## Local Postgres

From [packages/study_app](.):

```bash
docker compose up -d
```

This starts a dedicated Postgres container named `study_app_postgres` on host port `55432` and creates:

- `study_app`
- `study_app_e2e`

Copy `.env.example` to `.env` if you want local environment overrides.
For local development, keep:

- `STUDY_APP_HOSTNAME=127.0.0.1`
- `STUDY_APP_PUBLIC_APP_BASE_URL=http://127.0.0.1:5174`
- `STUDY_APP_ALLOWED_ORIGINS=http://127.0.0.1:5174,http://localhost:5174`

If you want real password-reset emails during local development, also configure the SMTP settings in `.env`. Otherwise the app will keep using the in-memory dev outbox only. The admin UI still supports direct temporary-password resets without SMTP.

Config ownership:

| Concern | Source of truth |
| --- | --- |
| Public URL and CORS | backend `.env` via `Settings` |
| Hostname and fallback hostnames | backend `.env` via `Settings` |
| Container routing and reverse proxy targets | Docker Compose |
| Frontend dev host/port/proxy | Vite config and dev Compose wiring |

By default, non-Compose study-app runtime artifacts live outside the repo under
`~/.ehr-copilot-study/study_app`. Override `STUDY_APP_DATA_DIR` if you want a different
root. Dev Compose uses explicit container path variables such as
`STUDY_APP_PRIMARY_EXPORT_CONTAINER_DIR` and bind-mounts host directories from
`STUDY_APP_PRIMARY_EXPORT_HOST_DIR`, `STUDY_APP_PRIMARY_BACKUP_HOST_DIR`,
`STUDY_APP_SECONDARY_EXPORT_HOST_DIR`, and `STUDY_APP_SECONDARY_BACKUP_HOST_DIR`
under `packages/study_app/.study_app` by default. Compose maps those explicit
names to the backend's internal export and backup settings.
The API worker count defaults to `1`; in development you should generally leave
`STUDY_APP_API_WORKERS` unset.

In the admin UI, `/admin/exports` lets you:

- run exports immediately with `Run exports now`
- run `pg_dump` immediately with `Run pg_dump now`
- configure optional primary and secondary export destinations
- configure optional primary and secondary backup destinations
- leave the primary export override blank to fall back to the primary export container directory
- leave the secondary export override blank to fall back to the secondary export container directory
- leave the secondary backup override blank to fall back to the secondary backup container directory

Recommended local refresh command:

```bash
./refresh_dev.sh
./refresh_dev.sh --seed
```

The wrapper ensures local Postgres is running, waits for it to become ready,
applies migrations, optionally reseeds the canonical dataset, and then
starts `study-app run-api`.

## Local Dev Architecture

Local development uses two separate processes:

- Frontend dev server on `http://127.0.0.1:5174`
- Backend API on `http://127.0.0.1:8740`

In the browser, you normally open only the frontend URL:

```text
http://127.0.0.1:5174/login
```

The frontend dev server proxies `/api/...` requests to the backend on port `8740`.
That means the login page can load successfully on `5174` even when the backend is
down. In that state, sign-in and other API-backed actions will fail until the backend
is started.

Recommended local startup:

```bash
./refresh_dev.sh --seed
```

If you are starting processes manually, run both:

```bash
uv run study-app run-api
cd frontend && npm run dev
```

If you want refresh and API startup in one command:

```bash
uv run study-app refresh-dev --seed --run-api
```

## Containerized Dev

From [packages/study_app](.):

```bash
docker compose -f docker-compose.dev.yml up -d --build
```

This starts:

- Postgres on host port `55432`
- FastAPI plus the supervised worker on host port `8740`
- Vite on host port `5174`

The API container applies migrations automatically on startup.

Seed demo data:

```bash
docker compose -f docker-compose.dev.yml exec study_app_api uv run study-app seed-dev
```

Reset and reseed:

```bash
docker compose -f docker-compose.dev.yml exec study_app_api uv run study-app reset-dev --yes
docker compose -f docker-compose.dev.yml exec study_app_api uv run study-app seed-dev
```

Tail logs:

```bash
docker compose -f docker-compose.dev.yml logs -f study_app_api study_app_frontend
```

Notes:

- The repo is bind-mounted into both app containers.
- Frontend edits hot-reload through Vite.
- Backend behavior matches the existing local CLI flow and does not auto-reload Python changes; restart `study_app_api` after backend edits, especially schema or validation changes.

## Backend

Run migrations:

```bash
uv run study-app migrate
```

Refresh local development state while preserving existing data:

```bash
uv run study-app refresh-dev
```

Refresh local development state with a fresh seed:

```bash
uv run study-app refresh-dev --seed
uv run study-app refresh-dev --seed --scenario e2e
```

Seed deterministic demo data:

```bash
uv run study-app seed-dev
```

Refresh only the canonical demo users without creating blocks or cases:

```bash
uv run study-app seed-dev-users
```

Seed users from a custom TOML file:

```bash
uv run study-app seed-dev-users --users-file ./users/dev.toml
```

Use [users/example.toml](users/example.toml)
as the template.
Supported custom-user fields are `username`, `email`, `password`, `display_name`, `roles`,
`active_secondary_review_pool`, and `force_password_reset`.
The local `.env.example` points `STUDY_APP_USERS_FILE` at `./users/dev.toml`.

The default dev seed creates four sequential lifecycle-aligned blocks in the study timezone:
- `Block 4`: `phase_1_active`
- `Block 3`: `phase_2_queue`
- `Block 2`: `phase_2_active`
- `Block 1`: `complete`

The seed uses only the canonical surgery-specialty study categories and the real study-role model:
- every rater can create `Anes-A` cases
- every active rater in the secondary-review pool may be assigned `Anes-B`, `Anes-C`, and `Anes-D`
- `dual` is seeded as an `ADMIN + RATER` account for view-mode testing
- the default `dev` seed models a small real study with 10 regular raters plus `dual`, 4 lifecycle-aligned blocks, and roughly 3 Anes-A index cases per rater per block
- the historical/current blocks also include enough subset volume to distribute about 1 Anes-C and 1 Anes-D evaluation per rater per block where Phase 2 work exists

Seeded demo logins:

- `admin` / `admin-pass`
- `dual` / `dual-pass`
- `rater-a` / `rater-a-pass`
- `rater-b` / `rater-b-pass`
- `rater-c` / `rater-c-pass`
- `rater-d` / `rater-d-pass`
- `rater-e` / `rater-e-pass`
- `rater-f` / `rater-f-pass`
- `rater-g` / `rater-g-pass`
- `rater-h` / `rater-h-pass`
- `rater-i` / `rater-i-pass`
- `rater-j` / `rater-j-pass`

Seed the Playwright dataset:

```bash
uv run study-app seed-dev --scenario e2e --database-url "$STUDY_APP_E2E_DATABASE_URL"
```

Reset development data:

```bash
uv run study-app reset-dev --yes
uv run study-app reset-dev --yes --keep-users
uv run study-app reset-dev --yes --keep-blocks
```

Default runtime data paths:

- exports: `~/.ehr-copilot-study/study_app/exports`
- backups: `~/.ehr-copilot-study/study_app/backups`

Create or update a local admin:

```bash
uv run study-app create-admin
```

Run the API and worker:

```bash
uv run study-app run-api
```

`run-api` starts the FastAPI server and supervises the worker subprocess for local/dev use. Use `uv run study-app run-api --api-only` plus `uv run study-app run-worker` only when you explicitly want them split.

After backend schema or validation changes, restart the API before trusting browser behavior. Frontend edits hot-reload, but backend Python changes do not.

Quick verification:

```bash
curl -s http://127.0.0.1:8740/healthz | jq
curl -s http://127.0.0.1:8740/openapi.json | jq '.components.schemas.RuntimeSettingsUpdateRequest.properties.personal_goal_anes_b_cases'
```

Use `/healthz` to confirm the live backend runtime metadata, and `/openapi.json` to confirm the active request schema. For the Personal Goal disabled-state change, `personal_goal_anes_b_cases` should report `minimum: 0` on the running server.

## Study Clock

Study Clock is available only in `development` and `test`.

- Admin UI route: `/admin/study-clock`
- It sets the effective study-domain current time for both raters and admins.
- It drives block lifecycle progression, overdue transitions, and freshness escalation.
- It does not replace wall-clock time for auth/session infrastructure or export/job metadata.

The backend exposes dedicated admin endpoints:
- `GET /api/admin/study-clock`
- `PUT /api/admin/study-clock`
- `POST /api/admin/study-clock/advance`
- `POST /api/admin/study-clock/reset`

## Frontend

From [packages/study_app/frontend](frontend):

```bash
npm install
npm run dev
```

This starts only the frontend dev server on port `5174`. It does not start the backend API.

Production asset build:

```bash
npm run build
```

## Playwright

Install the browser once:

```bash
npm run test:e2e:install
```

For Linux CI or a fresh Linux machine that needs browser system packages too:

```bash
npm run test:e2e:install:ci
```

Run the browser suite:

```bash
npm run test:e2e
```

The Playwright harness:

- uses the dedicated `study_app_e2e` database
- resets, migrates, and reseeds the database automatically
- starts both the FastAPI backend and Vite frontend automatically
- covers draft autosave recovery policy in `frontend/e2e/sync-and-progression.spec.ts`,
  including continuous typing, delayed active saves, offline recovery, stale timer
  isolation, and local sync attention behavior

Workflow submission UX policy:

- anesthetic plan submissions use a finality confirmation modal because the plan
  becomes read-only after submission
- routine sync/preflight diagnostics stay hidden on the happy path
- while a plan submission preflight is flushing local draft work, the plan
  action enters an explicit pending state so raters know the app is working and
  cannot double-submit
- when draft or timer sync blocks plan/questionnaire submission, the workflow
  opens the same local sync recovery surface used by the sync badge, with details
  behind `Show details`
- pending-only sync states use calmer `Sync in progress` copy and should not be
  treated as support/escalation states unless a failed or blocked local sync item
  is also present
- local sync attention telemetry is keyed by the visible attention reason and
  source, so submit-time recovery and badge-initiated review can be distinguished
  even when the same underlying local sync issue is involved
- final questionnaire submission remains direct; it only opens recovery UI when
  local sync prevents submission

## Verification

Backend tests:

```bash
uv run pytest packages/study_app/tests -q
```

Targeted lifecycle checks:

```bash
uv run pytest packages/study_app/tests/test_api_flows.py -q
```

Frontend API contract check:

```bash
cd packages/study_app/frontend
npm run check:api-contract
```

This regenerates the OpenAPI-derived TypeScript files and fails if
`src/api/generated/openapi.ts` or `src/api/types.ts` would change.

Frontend CI checks:

```bash
cd packages/study_app/frontend
npm run check
```

Playwright:

```bash
npm run test:e2e
```

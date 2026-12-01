# Public Vercel Demonstration Guide

This guide documents the explicitly public, read-only Vercel demo and the Python dependency packaging correction. The project team reported that the previous deployment failed because FastAPI was missing from the Python Function. The branch now includes runtime dependencies in root `pyproject.toml` and a public-demo mode, but this commit must be pushed and deployed before the production URL can be checked. Do not claim the hosted site works until runtime verification succeeds.

## Deployment model

- Vercel runs the existing FastAPI application as a Python Function using the root `main.py` entrypoint. The existing React/Vite frontend is built into `frontend/dist` and served by FastAPI.
- Vercel's FastAPI static-file CDN promotion remains disabled in `pyproject.toml`; assets and React Router deep links stay behind the same FastAPI application path.
- Public demo mode is available only with `PUBLIC_DEMO_ENABLED=true`, `APP_ENV=production`, `DEMO_MODE=true`, `PREVIEW_AUTH_ENABLED=false`, Python dependencies configured, and a fictional SQLite database under `/tmp`. If public mode is off on Vercel, Basic Auth remains required by the existing configuration validator.
- The public API is a server-enforced allowlist. GET requests may read fictional dashboard, lab, computer, fault, repair, knowledge, diagnostic, exam profile, voice-status, QR, analytics and health data. Only `POST /api/voice/interpret`, `POST /api/solutions/search`, and `POST /api/exam-readiness/check` are allowed, because these are read-only queries. Mutations, monitoring, agent ingestion, undocumented APIs and API documentation endpoints are unavailable.
- The app is configured for `APP_ENV=production`, `DEMO_MODE=true`, and a SQLite file under `/tmp`. Its existing FastAPI lifespan initializes the schema and fictional sample set. A process-local lock serializes initialization when requests share a warm runtime. Each separate serverless runtime has its own temporary SQLite file and seed initialization.
- `/tmp` is ephemeral. Do not rely on user-created records surviving a cold start, instance replacement, or redeployment. This preview is not a persistent institutional service.
- Production mode disables demo mutations, real-device monitoring, operator sessions, agent heartbeat/diagnostic ingestion, and external AI calls. Public mode adds an API allowlist so actor IDs or direct requests cannot mutate records. The hosted frontend clearly labels fictional data and hides role selection and mutation controls; monitoring displays a local-only notice.
- Query POST bodies are limited to 16 KB, request schemas bound query text and result counts, and a per-function-instance limiter allows up to 30 query requests per minute per request client and endpoint. This in-memory limiter is a basic abuse control, not a distributed rate limit.
- QR links use Vercel's system `VERCEL_URL` (`https://` is added by LabNexus). Set `APP_PUBLIC_BASE_URL` only if intentionally overriding the deployment URL.
- Python runtime dependencies are declared in root `pyproject.toml` under `[project].dependencies`, and kept identical in the root `requirements.txt`. Do not override Vercel's Python install step with an npm-only install command. The build installs frontend dependencies, then sets the non-secret Vite public-mode flag from the `PUBLIC_DEMO_ENABLED` environment variable before building the frontend.

## Vercel project configuration

The Vercel project already exists. Keep its Root Directory at the repository root; Vercel needs both `frontend/` and `backend/`. Verify that Install Command is not overridden with `npm ci` alone.

| Vercel setting | Value |
|---|---|
| Framework Preset | **FastAPI** |
| Root Directory | `.` (repository root) |
| Install Command | Leave the override disabled; use Vercel's native Python dependency install from root `pyproject.toml` |
| Build Command | `npm ci --prefix frontend && VITE_PROTECTED_PREVIEW=true VITE_PUBLIC_DEMO="${PUBLIC_DEMO_ENABLED:-false}" npm run build --prefix frontend` |
| Output Directory | Leave unset / use the FastAPI preset default; do not publish `frontend/dist` as an unprotected static output |
| Python version | `3.12` from `.python-version` |
| Python Function entrypoint | `main:app` (`pyproject.toml`, `main.py`) |
| Git deployment branch | `deploy/vercel-preview` |

Do not configure a Dockerfile, Docker Compose, Nginx, or a permanently running Uvicorn command for Vercel. The repository's Docker Compose path remains unchanged for local use.

### Required environment variables

Set these for the Vercel **Production** environment. Public demo mode intentionally has no browser login or operator token.

| Variable | Required value |
|---|---|
| `APP_ENV` | `production` |
| `DEMO_MODE` | `true` |
| `PUBLIC_DEMO_ENABLED` | `true` |
| `DATABASE_URL` | `sqlite:////tmp/labnexus-vercel-preview.db` |
| `PREVIEW_AUTH_ENABLED` | `false` |
| `FRONTEND_DIST_DIR` | `frontend/dist` |
| `AI_PROVIDER` | `disabled` |
| `AI_FALLBACK_ENABLED` | `true` |

`VERCEL_URL` is a Vercel-provided system variable; do not create a duplicate. Leave `APP_PUBLIC_BASE_URL` unset to use that deployment domain, or set it to a reviewed absolute HTTPS origin if a custom domain is configured. `VITE_PROTECTED_PREVIEW` and `VITE_PUBLIC_DEMO` are non-secret build-time switches. Do not add auth, operator, agent, or AI credentials to this public demo.

To retain the protected preview behavior instead, configure `PUBLIC_DEMO_ENABLED=false`, `PREVIEW_AUTH_ENABLED=true`, `PREVIEW_AUTH_USERNAME`, and `PREVIEW_AUTH_PASSWORD`. The username and password remain server-side Vercel variables; they are not required in public mode.

Do **not** configure `AI_API_KEY`, `MONITORING_OPERATOR_TOKEN`, `LABNEXUS_AGENT_TOKEN`, or any local agent config. No such credentials are needed for this preview. The production backend still blocks the corresponding behavior if one is mistakenly added.

## Deployment steps

1. Review and publish the validated `deploy/vercel-preview` commit using the team's approved Git workflow. The exact Git push command is `git push origin deploy/vercel-preview`.
2. In the existing Vercel project, verify `deploy/vercel-preview` is selected as the Production Branch and apply the settings and server-side environment variables above.
3. Pushing the branch should trigger the connected Git deployment. Alternatively, after the repository is linked through Vercel CLI, run `vercel --prod` from the repository root. Do not deploy until the local commit has been reviewed.
4. Wait for Vercel's build and function health check. Verify `GET https://labnexus.vercel.app/api/health` and unauthenticated `GET /` return HTTP 200; verify assets and a React deep link also load without a credential prompt.
5. Verify the allowed demo APIs, local-rule voice interpretation, solution search, readiness assessment and QR destination. Confirm mutation endpoints reject requests and monitoring/session/agent routes remain unavailable.
6. Do not interpret `/tmp` data as persistent storage or the hosted preview as real-device monitoring. The public demo notice must be visible.

## Local configuration checks

These tests need Python backend dependencies installed and do not create or modify the project's development database:

```bash
PYTHONPATH=backend python -m pytest backend/tests/test_vercel_preview.py backend/tests/test_render_preview.py -q
```

To emulate public mode locally, use a throwaway `/tmp` SQLite database. No preview, operator, agent, or AI credentials are needed:

```bash
VERCEL=1 \
APP_ENV=production \
DEMO_MODE=true \
PUBLIC_DEMO_ENABLED=true \
DATABASE_URL=sqlite:////tmp/labnexus-vercel-local.db \
PREVIEW_AUTH_ENABLED=false \
FRONTEND_DIST_DIR=frontend/dist \
AI_PROVIDER=disabled \
PYTHONPATH=backend /opt/anaconda3/bin/python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

The local command uses Uvicorn only as a local test harness; Vercel itself invokes a Python Function. In another terminal:

```bash
curl -i http://127.0.0.1:8000/
curl -i http://127.0.0.1:8000/assets/index-REPLACE_WITH_BUILT_ASSET.js
curl -i http://127.0.0.1:8000/api/health
curl -i http://127.0.0.1:8000/api/dashboard
curl -i http://127.0.0.1:8000/knowledge/1
curl -i -X POST -H 'Content-Type: application/json' -d '{"computer_id":1,"title":"No write","description":"No write","reported_symptoms":"No write"}' http://127.0.0.1:8000/api/faults
curl -i -X POST -H 'Content-Type: application/json' -d '{"query":"MySQL service not running"}' http://127.0.0.1:8000/api/solutions/search
```

Expected in public mode: `/`, assets, deep links and allowlisted demo APIs return success without credentials; mutation requests return `403`; unavailable API routes and monitoring endpoints return `404` or `403`. `GET /api/health` returns only service/database health data. Use an asset filename actually present in `frontend/dist/assets/`.

## Dependency failure and fix

The team-provided Vercel trace showed the root entrypoint and backend files were present but `from fastapi import FastAPI` failed in `backend/app/main.py`. The previous `vercel.json` set `installCommand` to `npm ci --prefix frontend`, replacing Python dependency installation, while root `pyproject.toml` declared no Python dependencies. The fix removes that npm-only install override, declares all six runtime dependencies in `[project].dependencies`, keeps root `requirements.txt` in sync, and moves `npm ci` into the Vite build command. Backend runtime dependencies stay in the Python project manifest.

Vercel's current Python runtime documentation accepts dependencies from `pyproject.toml` or `requirements.txt` and states that the FastAPI build command runs after dependencies are installed. The Python builder changelog notes that custom build/install commands disable deferred runtime dependency installation. These declarations preserve the native Python dependency build path; the actual function bundle must still be confirmed by a new Vercel deployment.

## Limitations and security boundaries

- Basic Auth is preview access control, not production user authentication, institutional authorization, or a substitute for role-based access control.
- Serverless `/tmp` storage is temporary and isolated by runtime instance. Sample data is fictional; mutations are disabled in production; no institutional/device records should be added.
- Real monitoring and agent ingestion are intentionally disabled; the local monitoring pilot cannot be used on Vercel.
- External AI provider requests are disabled in production. Local deterministic interpretation and database-backed fictional solution retrieval can still operate.
- Wispr Flow remains external dictation into the editable input field. Vercel does not add microphone capture or direct Wispr Flow integration.
- `GET /api/health` is public for platform probes. It exposes service health only and does not return application records.
- The project team must push and redeploy this commit before public access works at the production URL. Codex cannot access the Vercel API or deployment logs from this environment. Do not claim the production application is live until the public health endpoint and frontend are checked after deployment.
- The per-instance query limiter is not distributed and can reset on a cold start; it supplements strict allowlisting, request-size caps, schema bounds, and result limits rather than replacing edge-level abuse protection.

## Official Vercel references

- [FastAPI on Vercel](https://vercel.com/docs/frameworks/backend/fastapi)
- [Python Functions runtime](https://vercel.com/docs/functions/runtimes/python)
- [Vite on Vercel](https://vercel.com/docs/frameworks/frontend/vite)
- [Vercel monorepos](https://vercel.com/docs/monorepos)
- [Vercel project configuration](https://vercel.com/docs/project-configuration/vercel-json)
- [Vercel system environment variables](https://vercel.com/docs/environment-variables/system-environment-variables)
- [FastAPI frontend/static CDN behavior](https://vercel.com/changelog/fastapi-frontends-and-static-files-served-from-the-cdn) — static promotion bypasses the function; `cdn = false` keeps assets on the authenticated app path.

- [Python runtime changelog](https://github.com/vercel/vercel/blob/main/packages/python/CHANGELOG.md) — includes the builder change concerning custom build/install commands and deferred runtime dependency installation.

# Protected Vercel Preview Guide

This guide documents the protected Vercel deployment and its dependency packaging fix. The project team reports that `https://labnexus.vercel.app` currently fails with `FUNCTION_INVOCATION_FAILED` because FastAPI is missing from the Python Function. The local `deploy/vercel-preview` branch contains a packaging correction, but it has not been pushed or redeployed, so the production site is not yet verified as fixed. The correction does not modify `main` or `deploy/render-preview`.

## Deployment model

- Vercel runs the existing FastAPI application as a Python Function using the root `main.py` entrypoint. The existing React/Vite frontend is built into `frontend/dist` and served by FastAPI.
- Vercel's FastAPI static-file CDN promotion is disabled in `pyproject.toml`. This is intentional: promoted static responses can bypass FastAPI middleware. The application serves `/`, asset paths, React Router deep links, `/api` requests, and API docs through the same auth middleware.
- Only `GET /api/health` is unauthenticated for deployment health probing. The health response is limited to service/database status. All other application routes require server-side HTTP Basic authentication.
- The app is configured for `APP_ENV=production`, `DEMO_MODE=true`, and a SQLite file under `/tmp`. Its existing FastAPI lifespan initializes the schema and fictional sample set. A process-local lock serializes initialization when requests share a warm runtime. Each separate serverless runtime has its own temporary SQLite file and seed initialization.
- `/tmp` is ephemeral. Do not rely on user-created records surviving a cold start, instance replacement, or redeployment. This preview is not a persistent institutional service.
- Production mode disables demo mutations, real-device monitoring, agent heartbeat/diagnostic ingestion, and external AI calls, even if corresponding provider or monitoring values are accidentally configured. The protected preview notice remains visible in the frontend.
- QR links use Vercel's system `VERCEL_URL` (`https://` is added by LabNexus). Set `APP_PUBLIC_BASE_URL` only if intentionally overriding the deployment URL.
- Python runtime dependencies are declared in root `pyproject.toml` under `[project].dependencies`, and kept identical in the root `requirements.txt`. Do not override Vercel's Python install step with an npm-only install command. The custom build command runs `npm ci` for the frontend and then performs the protected Vite build.

## Vercel project configuration

The Vercel project already exists. Keep its Root Directory at the repository root; Vercel needs both `frontend/` and `backend/`. Verify the project's build settings match this table, especially that Install Command is not overridden with `npm ci` alone.

| Vercel setting | Value |
|---|---|
| Framework Preset | **FastAPI** |
| Root Directory | `.` (repository root) |
| Install Command | Leave the override disabled; use Vercel's native Python dependency install from root `pyproject.toml` |
| Build Command | `npm ci --prefix frontend && VITE_PROTECTED_PREVIEW=true npm run build --prefix frontend` |
| Output Directory | Leave unset / use the FastAPI preset default; do not publish `frontend/dist` as an unprotected static output |
| Python version | `3.12` from `.python-version` |
| Python Function entrypoint | `main:app` (`pyproject.toml`, `main.py`) |
| Git deployment branch | `deploy/vercel-preview` |

Do not configure a Dockerfile, Docker Compose, Nginx, or a permanently running Uvicorn command for Vercel. The repository's Docker Compose path remains unchanged for local use.

### Required environment variables

Set these for **Production** and **Preview** environments in Vercel. Choose a unique username and a long random password; enter the password only in Vercel's encrypted environment-variable editor.

| Variable | Required value |
|---|---|
| `APP_ENV` | `production` |
| `DEMO_MODE` | `true` |
| `DATABASE_URL` | `sqlite:////tmp/labnexus-vercel-preview.db` |
| `PREVIEW_AUTH_ENABLED` | `true` |
| `PREVIEW_AUTH_USERNAME` | `<your-preview-username>` |
| `PREVIEW_AUTH_PASSWORD` | `<unique-long-secret>` |
| `FRONTEND_DIST_DIR` | `frontend/dist` |
| `AI_PROVIDER` | `disabled` |
| `AI_FALLBACK_ENABLED` | `true` |

`VERCEL_URL` is a Vercel-provided system variable; do not create a duplicate. Leave `APP_PUBLIC_BASE_URL` unset to use that deployment domain, or set it to a reviewed absolute HTTPS origin if a custom domain is configured. `VITE_PROTECTED_PREVIEW=true` is a build-time non-secret switch already set in the Build Command. Never prefix auth secrets with `VITE_` or expose them to browser code.

Do **not** configure `AI_API_KEY`, `MONITORING_OPERATOR_TOKEN`, `LABNEXUS_AGENT_TOKEN`, or any local agent config. No such credentials are needed for this preview. The production backend still blocks the corresponding behavior if one is mistakenly added.

## Deployment steps

1. Review and publish the validated `deploy/vercel-preview` commit using the team's approved Git workflow. The exact Git push command is `git push origin deploy/vercel-preview`.
2. In the existing Vercel project, verify `deploy/vercel-preview` is selected as the Production Branch and apply the settings and server-side environment variables above.
3. Pushing the branch should trigger the connected Git deployment. Alternatively, after the repository is linked through Vercel CLI, run `vercel --prod` from the repository root. Do not deploy until the local commit has been reviewed.
4. Wait for Vercel's build and function health check. Verify `GET https://labnexus.vercel.app/api/health` returns HTTP 200 and a healthy database status; unauthenticated `GET /` should return HTTP 401 with the Basic Auth challenge.
5. With the configured preview credentials, verify the frontend, a React deep link, a static asset, and an authenticated dashboard request. Confirm real monitoring/session/agent routes remain disabled and the QR code uses the deployment's HTTPS host.
6. Do not interpret `/tmp` data as persistent storage or the hosted preview as real-device monitoring.

## Local configuration checks

These tests need Python backend dependencies installed and do not create or modify the project's development database:

```bash
PYTHONPATH=backend python -m pytest backend/tests/test_vercel_preview.py backend/tests/test_render_preview.py -q
```

To emulate configuration locally, use a throwaway `/tmp` SQLite database and temporary credentials. Do not use a production secret in command history:

```bash
APP_ENV=production \
DEMO_MODE=true \
DATABASE_URL=sqlite:////tmp/labnexus-vercel-local.db \
PREVIEW_AUTH_ENABLED=true \
PREVIEW_AUTH_USERNAME=preview \
PREVIEW_AUTH_PASSWORD='replace-with-a-local-test-secret' \
FRONTEND_DIST_DIR=frontend/dist \
AI_PROVIDER=disabled \
PYTHONPATH=backend uvicorn main:app --host 127.0.0.1 --port 8000
```

The local command uses Uvicorn only as a local test harness; Vercel itself invokes a Python Function. In another terminal:

```bash
curl -i http://127.0.0.1:8000/
curl -i http://127.0.0.1:8000/assets/index-REPLACE_WITH_BUILT_ASSET.js
curl -i http://127.0.0.1:8000/api/health
curl -i -u 'preview:replace-with-a-local-test-secret' http://127.0.0.1:8000/
curl -i -u 'preview:replace-with-a-local-test-secret' http://127.0.0.1:8000/api/dashboard
curl -i -u 'preview:replace-with-a-local-test-secret' http://127.0.0.1:8000/computers/1
```

Expected: unauthenticated `/`, asset, dashboard, and deep-link requests return `401`; `/api/health` may return `200` without credentials; authenticated UI and API requests return successful responses. Use an asset filename actually present in `frontend/dist/assets/`.

## Dependency failure and fix

The team-provided Vercel trace shows the root entrypoint and backend files were present but `from fastapi import FastAPI` failed in `backend/app/main.py`. The previous `vercel.json` set `installCommand` to `npm ci --prefix frontend`, replacing Python dependency installation, while root `pyproject.toml` declared no Python dependencies. The fix removes that npm-only install override, declares all six runtime dependencies in `[project].dependencies`, keeps root `requirements.txt` in sync, and moves `npm ci` into the existing protected frontend build command. Backend runtime dependencies stay in the Python project manifest; no runtime `pip install` into an unrelated temporary environment is used.

Vercel's current Python runtime documentation accepts dependencies from `pyproject.toml` or `requirements.txt` and states that the FastAPI build command runs after dependencies are installed. The Python builder changelog notes that custom build/install commands disable deferred runtime dependency installation. These declarations preserve the native Python dependency build path; the actual function bundle must still be confirmed by a new Vercel deployment.

## Limitations and security boundaries

- Basic Auth is preview access control, not production user authentication, institutional authorization, or a substitute for role-based access control.
- Serverless `/tmp` storage is temporary and isolated by runtime instance. Sample data is fictional; mutations are disabled in production; no institutional/device records should be added.
- Real monitoring and agent ingestion are intentionally disabled; the local monitoring pilot cannot be used on Vercel.
- External AI provider requests are disabled in production. Local deterministic interpretation and database-backed fictional solution retrieval can still operate.
- Wispr Flow remains external dictation into the editable input field. Vercel does not add microphone capture or direct Wispr Flow integration.
- `GET /api/health` is public for platform probes. It exposes service health only and does not return application records.
- The current production deployment is team-reported as failing with a missing-FastAPI import. Codex cannot access the Vercel API or deployment logs from this environment, and the corrected code has not been pushed or redeployed. Do not claim the production application is fixed until the public health endpoint and protected frontend are checked after deployment.

## Official Vercel references

- [FastAPI on Vercel](https://vercel.com/docs/frameworks/backend/fastapi)
- [Python Functions runtime](https://vercel.com/docs/functions/runtimes/python)
- [Vite on Vercel](https://vercel.com/docs/frameworks/frontend/vite)
- [Vercel monorepos](https://vercel.com/docs/monorepos)
- [Vercel project configuration](https://vercel.com/docs/project-configuration/vercel-json)
- [Vercel system environment variables](https://vercel.com/docs/environment-variables/system-environment-variables)
- [FastAPI frontend/static CDN behavior](https://vercel.com/changelog/fastapi-frontends-and-static-files-served-from-the-cdn) — static promotion bypasses the function; `cdn = false` keeps assets on the authenticated app path.

- [Python runtime changelog](https://github.com/vercel/vercel/blob/main/packages/python/CHANGELOG.md) — includes the builder change concerning custom build/install commands and deferred runtime dependency installation.

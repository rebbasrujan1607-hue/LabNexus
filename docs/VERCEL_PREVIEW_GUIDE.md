# Protected Vercel Preview Guide

This guide prepares the LabNexus monorepo for a protected hackathon preview on Vercel. The existing `deploy/vercel-preview` branch has been updated by merging the latest published `main` release while preserving its Vercel configuration. This work does not modify `main` or `deploy/render-preview`. The branch has not been pushed or deployed, and no Vercel project or deployment URL exists.

## Deployment model

- Vercel runs the existing FastAPI application as a Python Function using the root `main.py` entrypoint. The existing React/Vite frontend is built into `frontend/dist` and served by FastAPI.
- Vercel's FastAPI static-file CDN promotion is disabled in `pyproject.toml`. This is intentional: promoted static responses can bypass FastAPI middleware. The application serves `/`, asset paths, React Router deep links, `/api` requests, and API docs through the same auth middleware.
- Only `GET /api/health` is unauthenticated for deployment health probing. The health response is limited to service/database status. All other application routes require server-side HTTP Basic authentication.
- The app is configured for `APP_ENV=production`, `DEMO_MODE=true`, and a SQLite file under `/tmp`. Its existing FastAPI lifespan initializes the schema and fictional sample set. A process-local lock serializes initialization when requests share a warm runtime. Each separate serverless runtime has its own temporary SQLite file and seed initialization.
- `/tmp` is ephemeral. Do not rely on user-created records surviving a cold start, instance replacement, or redeployment. This preview is not a persistent institutional service.
- Production mode disables demo mutations, real-device monitoring, agent heartbeat/diagnostic ingestion, and external AI calls, even if corresponding provider or monitoring values are accidentally configured. The protected preview notice remains visible in the frontend.
- QR links use Vercel's system `VERCEL_URL` (`https://` is added by LabNexus). Set `APP_PUBLIC_BASE_URL` only if intentionally overriding the deployment URL.

## Vercel project configuration

Import the existing GitHub repository and configure the project as follows. Keep Root Directory at the repository root; Vercel needs both the `frontend/` and `backend/` directories.

| Vercel setting | Value |
|---|---|
| Framework Preset | **FastAPI** |
| Root Directory | `.` (repository root) |
| Install Command | `npm ci --prefix frontend` |
| Build Command | `VITE_PROTECTED_PREVIEW=true npm run build --prefix frontend` |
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

1. Review and publish the `deploy/vercel-preview` branch to the existing GitHub repository using the team's approved Git workflow. This preparation does not push the branch.
2. In Vercel, choose **Add New → Project**, import `rebbasrujan1607-hue/LabNexus`, and select `deploy/vercel-preview` as the Production Branch.
3. Apply the settings and server-side environment variables from the tables above.
4. Deploy, then wait for Vercel's build and function health check to complete.
5. Open the deployment URL. The browser should request HTTP Basic credentials. Confirm the protected-preview notice is visible after authentication.
6. Confirm a React deep link and a static asset require authentication, while `/api/health` returns a health-only response without credentials.
7. Confirm the QR code destination uses the deployment's HTTPS host. Do not interpret the preview as persistent storage or actual device monitoring.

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

## Limitations and security boundaries

- Basic Auth is preview access control, not production user authentication, institutional authorization, or a substitute for role-based access control.
- Serverless `/tmp` storage is temporary and isolated by runtime instance. Sample data is fictional; mutations are disabled in production; no institutional/device records should be added.
- Real monitoring and agent ingestion are intentionally disabled; the local monitoring pilot cannot be used on Vercel.
- External AI provider requests are disabled in production. Local deterministic interpretation and database-backed fictional solution retrieval can still operate.
- Wispr Flow remains external dictation into the editable input field. Vercel does not add microphone capture or direct Wispr Flow integration.
- `GET /api/health` is public for platform probes. It exposes service health only and does not return application records.
- The branch must be pushed and deployed by the project team before an actual hosted URL, Vercel runtime behavior, or dashboard setup can be verified. No live deployment is claimed by this guide.

## Official Vercel references

- [FastAPI on Vercel](https://vercel.com/docs/frameworks/backend/fastapi)
- [Python Functions runtime](https://vercel.com/docs/functions/runtimes/python)
- [Vite on Vercel](https://vercel.com/docs/frameworks/frontend/vite)
- [Vercel monorepos](https://vercel.com/docs/monorepos)
- [Vercel project configuration](https://vercel.com/docs/project-configuration/vercel-json)
- [Vercel system environment variables](https://vercel.com/docs/environment-variables/system-environment-variables)
- [FastAPI frontend/static CDN behavior](https://vercel.com/changelog/fastapi-frontends-and-static-files-served-from-the-cdn) — static promotion bypasses the function; `cdn = false` keeps assets on the authenticated app path.

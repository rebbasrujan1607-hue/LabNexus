# LabNexus Final Validation Report

## Final monitoring and network release checkpoint (December 11, 2026)

This checkpoint was run on `deploy/vercel-preview` without stopping or restarting the running LabNexus services. Codex independently ran the backend suite (**182 passed**), frontend suite (**46 passed**), monitoring-agent suite (**11 passed**), focused network-profile tests (**19 passed**), the Bash startup/readiness/LAN regression scripts (**passed**), Python compilation, shell syntax checks, `git diff --check`, and the frontend production build (**passed**). The 19 network tests are an additional focused suite and may overlap coverage in the backend/shell suites; they are not added to the 239-test total.

The secret-pattern scan found no recognized credential, API-key, or private-key patterns in publication candidates. A history path audit scanned 10 reachable commits and found no committed environment files, local databases, credentials, generated archives, keys, or runtime logs (the safe `.env.example` is retained). Local credentials, databases, agent configuration, virtual environments, and runtime files remain ignored and were not deleted. The scan is pattern-based and is not a substitute for credential rotation if a secret is suspected to have been exposed.

**Outstanding verification:** the team-reported intermittent frontend proxy HTTP 502 after a network change was not reproduced by Codex. `./stop-labnexus.sh` followed by `./start-labnexus.sh` is the recommended recovery path. The direct Windows `Start-LabNexus.ps1` launcher is a documented fallback if the optional login-start shortcut fails; it was not physically tested here. Remote reconnection of the already enrolled Windows laptops after server-address migration, actual network switching, Windows installer behavior, live Vercel behavior, and physical device connectivity remain pending. No services were restarted during this checkpoint.

**Publication status:** no changes have been pushed or deployed as part of this checkpoint. Vercel Git auto-deployment could not be ruled out: the linked project settings were unavailable to the current CLI session and the dashboard required sign-in. A push is therefore held until the deployment trigger is confirmed or explicitly accepted.

**Date:** December 2, 2026

**Scope:** Release validation records for LabNexus. The latest section documents the public read-only demo mode on `deploy/vercel-preview`.

This report distinguishes Codex-executed tests from manual checks previously reported by the project team. Team-reported results are not presented as independently verified.

## Public read-only Vercel hackathon demo (December 2, 2026)

This branch adds an opt-in public mode intended to let judges explore LabNexus without a login. It is enabled only by the compatible Vercel production configuration (`PUBLIC_DEMO_ENABLED=true`, `APP_ENV=production`, fictional `DEMO_MODE=true`, `PREVIEW_AUTH_ENABLED=false`, `AI_PROVIDER=disabled`, and `/tmp` SQLite). The backend applies an exact API allowlist and retains demo-scoped read queries. Three read-only POST queries remain available for voice interpretation, solution search, and examination readiness. Mutations, monitoring/operator sessions, agent ingestion, API documentation, and external AI are unavailable. Frontend role selection and mutation controls are hidden; the public fictional-data notice is shown and monitoring is marked local-only. Protected Basic Auth behavior remains available when public mode is disabled.

**Deployment status:** implementation and tests are local to `deploy/vercel-preview`. Codex has not pushed, deployed, or verified `https://labnexus.vercel.app`; do not claim that the public URL is currently accessible without credentials. Vercel Function lifecycle, Vercel runtime packaging, CDN/proxy behavior, and live production security remain unverified until the team deploys this commit and checks it.

### Codex-executed verification for this change

| Check | Result | Evidence |
|---|---|---|
| Backend regression suite | **PASS — 162 tests** | `PYTHONPATH=backend /opt/anaconda3/bin/python -m pytest backend/tests -q`; includes public mode, fail-closed settings, unauthenticated frontend/assets/deep links, API allowlist, fictional record scope, blocked mutations/monitoring/agent, body cap and rate limiter. Existing Vercel and Render tests are included. |
| Frontend tests | **PASS — 34 tests** | `npm test` from `frontend/`; includes public/protected flag behavior and public/local-only notices. |
| Monitoring-agent tests | **PASS — 7 tests** | `/opt/anaconda3/bin/python -m pytest tests -q` from `lab-agent/`. |
| Total automated tests | **PASS — 203 tests** | 162 backend + 34 frontend + 7 agent. |
| Frontend production build | **PASS** | `npm run build` from `frontend/`; Vite 8.4.0. |
| Python compilation | **PASS** | `/opt/anaconda3/bin/python -m compileall -q backend/app`. |
| `git diff --check` | **PASS** | No whitespace errors. |
| Credential-pattern scan | **PASS** | Scanned 16 intended changed/untracked release files without outputting file contents; no private-key, GitHub, OpenAI, AWS, Slack, Vercel, or Google access-token patterns found. The only tracked path matching the private-file name check is the safe `.env.example` template. The pre-existing `.gitignore` edit was excluded from staging and the release scan. |
| Live Vercel deployment | **NOT TESTED** | No push or deployment was performed. Vercel Function behavior, live route protection and actual no-login access require deployment verification. |

No team-reported manual browser or hardware checks were counted as Codex-executed verification for this change.

## Vercel Python runtime dependency correction (December 1, 2026)

The project team reported production invocation failures on `https://labnexus.vercel.app`: `main.py` and backend source were present, but importing FastAPI failed with `ModuleNotFoundError`. The previous root `pyproject.toml` declared no dependencies, and `vercel.json` replaced the Python install command with an npm-only `installCommand`. The local correction declares all six Python runtime dependencies in root `[project].dependencies`, matches them to root `requirements.txt`, removes the npm-only install override, and places `npm ci --prefix frontend` in the protected frontend build command. The root `main:app` entrypoint, FastAPI preset, Python 3.12 pin, `cdn=false`, protected routing and production restrictions are retained.

This section reports local checks only. The project team reports that the current production deployment is failing; Codex could not retrieve Vercel build/runtime logs because `api.vercel.com` DNS resolution failed. No corrected branch push, Vercel build, redeployment or live health/auth check was performed. The production application must not be considered fixed yet.

### Codex-executed Vercel branch checks

| Check | Result | Evidence |
|---|---|---|
| Backend suite | **PASS — 148 tests** | `PYTHONPATH=backend /opt/anaconda3/bin/python -m pytest backend/tests -q`; includes Vercel manifest consistency regression test |
| Frontend suite | **PASS — 32 tests** | `npm test` from `frontend/` |
| Monitoring-agent suite | **PASS — 7 tests** | `/opt/anaconda3/bin/python -m pytest tests -q` from `lab-agent/` |
| Total automated tests | **PASS — 187 tests** | 148 backend + 32 frontend + 7 agent |
| Frontend production build | **PASS** | `npm run build` from `frontend/` |
| Python compilation | **PASS** | `/opt/anaconda3/bin/python -m compileall -q backend/app` |
| Runtime manifest consistency | **PASS** | Test asserts root `pyproject.toml` dependencies match `requirements.txt` and are a subset of backend runtime dependencies |
| Local application imports | **PASS, environment-limited** | Root `.venv` imported the app and FastAPI, SQLAlchemy, Pydantic, Pydantic Settings, HTTPX, qrcode, and Pillow under Python 3.14.3; this is not a Python 3.12 or Vercel bundle test. |
| Vercel build/function bundle | **NOT TESTED** | No Python 3.12 interpreter available; Vercel CLI cannot reach Vercel API/DNS. No actual dependency bundle was inspected. |
| Live production health and auth | **NOT TESTED** | Requires pushing/redeploying the fix and checking the live site. |
| `git diff --check` | **PASS** | No whitespace errors after final changes |
| Credential scan | **PASS** | Intended staged publication paths scanned without printing secret values; no credentials or private data added |

Current Vercel settings and manual redeployment checks are in [the Vercel preview guide](VERCEL_PREVIEW_GUIDE.md). Vercel's Python runtime documentation accepts project dependencies in `pyproject.toml`; its FastAPI guide describes the build ordering, and the Python changelog records behavior around custom install/build commands. See the official references in the guide. The missing dependency is addressed in the local source configuration but only a new Vercel deployment can confirm packaging.

## Protected Vercel preview preparation and main synchronization (December 1, 2026)

The local `deploy/vercel-preview` branch was updated by merging the latest published `main` commit `81c11d24418643169031fc174c54c5404411088e`. The Vercel branch retains its own root FastAPI entrypoint, Vercel runtime/build configuration, protected static/SPA serving, and hosted restrictions. No change was made to `main` or `deploy/render-preview`; no push or deployment was performed. The root `main.py` exports the existing FastAPI `app`; `pyproject.toml` selects `main:app`; Vercel builds the Vite assets into `frontend/dist` and includes that directory in the Python Function bundle. Static CDN promotion remains explicitly disabled so preview authentication runs before assets are returned.

The preview requires `APP_ENV=production`, fictional `DEMO_MODE=true`, preview Basic Auth credentials, and SQLite under `/tmp`. FastAPI lifespan creates missing schema and initializes fictional seed records. A process-local lock serializes initialization within a reused runtime; separate Vercel instances have separate ephemeral databases. Production safeguards disable demo mutations, the real monitoring directory/session/status endpoints, agent ingestion, and external AI. Only `GET /api/health` is exempt from Basic Auth. Its response contains health/application/version/database status only. The project team now reports a Vercel project and production URL exist; their deployed runtime is currently failing and has not been independently inspected by Codex.

### Codex-executed Vercel branch checks

| Check | Result | Evidence |
|---|---|---|
| Complete backend suite | **PASS — 147 tests** | `PYTHONPATH=backend /opt/anaconda3/bin/python -m pytest backend/tests -q` |
| Vercel deployment tests | **PASS — 7 tests, included in backend total** | Entrypoint identity, FastAPI preset/config, `main:app`, Python 3.12, CDN opt-out, VERCEL_URL QR base, `/tmp` validation, fail-closed settings, isolated lifespan seeding/concurrent idempotency, protected monitoring endpoints |
| Render preview compatibility | **PASS — 5 tests, included in backend total** | Basic Auth on homepage/static/deep links/API, public health, production mutation/monitoring/AI restrictions |
| Frontend tests | **PASS — 32 tests** | `npm test` from `frontend/` |
| Monitoring-agent tests | **PASS — 7 tests** | `/opt/anaconda3/bin/python -m pytest tests -q` from `lab-agent/` |
| Total automated tests | **PASS — 186 tests** | 147 backend + 32 frontend + 7 agent |
| Frontend production build | **PASS** | `npm run build` from `frontend/`; Vite 8.4.0. An initial concurrent build attempt timed out while Node read a file; rerun alone passed. |
| Python compilation | **PASS** | `/opt/anaconda3/bin/python -m compileall -q backend/app` |
| SQLite initialization compatibility | **PASS in isolated tests** | Concurrent repeated initialization and fictional seeding were tested against a temporary SQLite engine; session table/schema initialization is covered. No local development DB or volume was used. |
| Preview auth coverage | **PASS in automated tests** | Homepage, built assets, React deep links, `/api` routes, monitoring directory/session/status, and agent heartbeat reject unauthenticated requests. Authenticated monitoring calls are then disabled with 503 in production. |
| Vercel config/bundle policy | **PASS by file/config tests** | `vercel.json`, `pyproject.toml`, `.python-version`, and package include/exclude rules parsed and asserted. This is not an actual Vercel build. |
| Compose no-secret startup | **PASS by configuration inspection only** | Compose and settings have safe defaults; no required `.env` or external API key is configured for basic startup. Docker runtime was not invoked. |
| `git diff --check` | **PASS** | No whitespace errors after final documentation and code changes. |
| Credential-pattern scan | **PASS** | The final intended publication file set was scanned without printing secret values; details and scope are recorded below after the final file review. |
| Vercel project/deployment/runtime | **NOT TESTED / NOT DONE** | No Vercel project or deployment exists. The installed CLI 59.9.1 local build attempt could not complete because it could not access its user cache and Vercel team metadata (filesystem permission/DNS restrictions); it was stopped before linking or creating a project. Hosted function lifecycle, Basic Auth, and CDN behavior require a team deployment. |

The exact dashboard settings and environment variables are in [the Vercel preview guide](VERCEL_PREVIEW_GUIDE.md). `/tmp` storage is temporary, private to each runtime instance, and unsuitable for institutional records or durable changes. A scoped scan covered 29 changed/candidate publication files: no known GitHub/OpenAI/AWS/Slack/private-key token patterns were found, and no private database, `.env`, local agent config, video workspace, or recording path is tracked. This is a pattern-based check, not a formal secret scanner.

## Protected Render preview preparation (November 30, 2026)

Code was prepared on the local `deploy/render-preview` branch at the same base commit as `main` (`abfa95912be7ec84decced8d9b361a8bee740553`). `main` was not modified. The preview image combines the React build and FastAPI server in one container. It applies server-side HTTP Basic authentication to all routes except `GET /api/health`, requires credentials at startup when auth is enabled, and serves React Router deep links. Production-mode safeguards disable demo mutations, real-device monitoring ingestion/status and external OpenAI provider use. The frontend preview banner explains that data is fictional and hosted writes/monitoring are unavailable.

### Codex-executed Phase 7 checks

| Check | Result | Evidence |
|---|---|---|
| Backend suite | **PASS — 127 tests** | `PYTHONPATH=backend /opt/anaconda3/bin/python -m pytest backend/tests -q` (all dependencies satisfied within the documented version ranges) |
| Frontend suite | **PASS — 21 tests** | `npm test` from `frontend/` |
| Monitoring agent suite | **PASS — 7 tests** | `/opt/anaconda3/bin/python -m pytest lab-agent/tests -q` |
| Frontend production build | **PASS** | `npm run build` from `frontend/` |
| Protected-preview focused tests | **PASS — 6 tests, included in backend total** | Auth boundary, public health, frontend fallback, API 404 behavior, production mutation denial, monitoring/AI shutoff |
| Credential-pattern scan | **PASS — 135 tracked/non-ignored files scanned; no matches** | Secret values were not printed. `backend/data/labnexus.db` and `lab-agent/config.json` exist locally but are ignored and not tracked. The local video workspace and voice/audio assets are also excluded from Git and the Docker build context. |
| `git diff --check` | **PASS** | No whitespace errors |
| Docker availability/image build/runtime | **NOT TESTED** | No Docker executable is available in this Codex environment. The preview image has not been built or run here. |
| Render deployment / HTTPS URL | **NOT DONE** | No branch push and no service creation/deployment were performed. |

The project team's earlier successful local Docker, actual Wispr Flow, real MacBook monitoring and downloaded/decoded QR checks remain **team-reported** from earlier validation. They are not independent verification of this new Render image or Render deployment. Current Render preview caveats and setup steps are in [RENDER_PREVIEW_GUIDE.md](RENDER_PREVIEW_GUIDE.md). Render Free filesystem loss and idle spin-down limitations are described in that guide; confirm plan details in current Render documentation before choosing a paid option.

The `.venv` backend rerun became unusually slow while importing installed packages, so it was interrupted; the complete 127-test run passed using the available Anaconda Python environment above. The project root virtual environment was not modified.

## Codex-executed checks

| Check | Result | Evidence |
|---|---|---|
| Backend regression suite | **PASS — 134 tests** | `PYTHONPATH=backend /opt/anaconda3/bin/python -m pytest backend/tests -q` |
| Frontend tests | **PASS — 32 tests** | `npm test` from `frontend/` |
| Monitoring agent tests | **PASS — 7 tests** | `/opt/anaconda3/bin/python -m pytest tests -q` from `lab-agent/` |
| Total automated tests | **PASS — 173 tests** | 134 backend + 32 frontend + 7 agent |
| Frontend production build | **PASS** | `npm run build` from `frontend/`; Vite 8.4.0 |
| Python compilation | **PASS** | `python -m compileall -q backend/app` |
| Whitespace validation | **PASS** | `git diff --check` |
| Session security and access tests | **PASS** | Backend tests cover HttpOnly/SameSite/host-only cookie flags, TLS Secure flag, same-origin mutations, invalid-login throttling, hashed session ID, logout, expiry, token rotation, multi-device access, no-store diagnostics, and separation from agent auth. Frontend tests cover cookie requests, state restoration, logout and protected-state clearing. |
| SQLite compatibility | **PASS** | Isolated tests add the session table to an older schema without deleting existing lab data; session and computer rows survive repeated initialization and reopening the same SQLite file through a new engine. No project database was used by tests. |
| Compose startup configuration | **PASS by inspection only** | Compose supplies safe defaults for settings, disables AI by default, defaults the operator token to blank, and does not require an `env_file`. This does not verify container build or runtime. |
| Docker build/runtime and volume persistence | **NOT TESTED by Codex** | Docker is not installed in this execution environment. |
| Browser/manual multi-device acceptance | **NOT TESTED by Codex** | Automated API and reducer tests passed; the live local browser and registered MacBook session flow were not independently exercised. |
| Secret scan | **PASS — 26 candidate publication files** | No private-key blocks, common GitHub/OpenAI/AWS/Slack token patterns, or high-entropy credential assignments were found. Documented placeholder text was excluded; values were not printed. This is a scoped pattern scan, not formal secret-scanner certification. |

At the earlier final-validation checkpoint, the automated suites totaled **149 passing tests** (121 backend + 21 frontend + 7 agent). Phase 7 added six backend tests; the latest complete total is **155 passing tests** (127 backend + 21 frontend + 7 agent). The focused migration/monitoring checks are included in, not added to, their backend suite. Backend tests include role and demo access restrictions, monitoring agent authentication, demo/real data boundaries, unsupported voice inputs, readiness evidence states, analytics/API behavior, isolated repair/knowledge workflows, and monitoring metadata migration/compatibility. These are automated checks, not a substitute for deployment penetration testing or real hardware validation.

## Project-team reported manual results

The project team previously reported (November 30, 2026) successful Docker build/start, frontend-to-backend connectivity, SQLite persistence after container recreation, actual Wispr Flow dictation, QR download/scan, and real MacBook monitoring visuals. Codex did not independently repeat these checks during this update. The project team has not yet reported a manual pass of the newly added persistent browser-session flow in this update.

Earlier tests/manual work involved isolated fictional sample faults and repairs. These do not represent repairs performed on a physical laboratory computer. Windows/Linux physical monitoring, public institutional deployment, and production authentication are not validated.

## Security and data integrity

- The operator token is submitted to the local session-creation endpoint only for verification in the browser workflow. The browser receives a random HttpOnly cookie; the database stores only its hash and a credential-version fingerprint.
- The session TTL defaults to seven days and is bounded to 30 days. Logout, expiry, and changes/removal of the configured operator token reject existing sessions.
- Cookie creation and logout require same-origin checks; invalid operator attempts are rate-limited in the backend process. The local directory and session APIs remain disabled in hosted/production mode.
- Diagnostic responses set private no-store cache headers. Per-device agent credentials remain separate and unchanged.
- The additive `monitoring_operator_sessions` table does not rebuild existing tables. Tests used temporary databases; the actual local database volume and registered computers were not read or modified.
- Local `LabNexus_Video/`, `VIDEO_CONTEXT.md`, `backend/data/`, and `lab-agent/config.json` paths are ignored and remain untracked; none were staged. `.env.example` contains placeholders/defaults only.

## Remaining limitations

- Docker Compose build/start and real container volume persistence were not tested by Codex; Docker is unavailable here.
- The manual browser workflow for persistent sessions, browser reopening and actual registered devices remains for the project team to verify.
- The five-failure limiter is process-local and resets when the backend process restarts.
- Sessions are installation-wide operator sessions, not separate roles or per-device permissions. Legacy local bearer access remains for compatibility.
- OpenAI live calls, actual Wispr Flow speech capture, Windows/Linux hardware, and production authentication remain outside this validation.

## Release interpretation

The implementation and automated checks passed locally. This commit is intended for publication to the existing public repository after review. It has not been pushed by Codex. Manual Docker and browser verification remain outstanding for the latest session change. See [Submission Checklist](SUBMISSION_CHECKLIST.md), [API Reference](API_REFERENCE.md), and [Monitoring Agent Guide](MONITORING_AGENT_GUIDE.md).

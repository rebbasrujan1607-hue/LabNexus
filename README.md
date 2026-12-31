# LabNexus

[Release candidate runbook and outstanding acceptance gates](docs/PHASE10_RELEASE.md)

**LabNexus – AI-Powered Campus Lab Health Monitoring and Exam Readiness System** is a voice-first campus laboratory health and readiness platform for the **Wispr Flow × Scaler** hackathon, under the **Inclusive Education** theme. Its mission is uninterrupted practical education for every student.

LabNexus is intended to help lab assistants and faculty report computer faults through speech, retrieve verified repair knowledge and prepare laboratories for practical examinations. Administrators can use actual records to understand recurring issues; students benefit from improved access to functional lab computers.

> **Development checkpoint (December 20, 2026):** 727 backend, 68 frontend,
> 36 agent and 99 script tests passed; two agent tests were skipped. The
> production frontend build, three shell regression suites, Python compilation,
> Docker Compose configuration and Git whitespace checks passed. Physical
> Windows/Linux verification and remote reconnection remain separate from
> automated tests. See the monitoring guide for the Windows code-only update.

## Product vision

Six product modules:

1. Voice-first assistant for fault reporting, solution search, repair logging, PC status and exam readiness queries.
2. Read-only health monitoring agents on authorized physical lab computers.
3. Institutional memory of human-verified repairs, with source attribution.
4. QR-based computer identification.
5. Deterministic, diagnostics-based examination readiness.
6. Analytics based on real database records, with sample data clearly marked.

Wispr Flow is the preferred speech input. The approach is external dictation into an editable LabNexus field using the shortcut configured in Wispr Flow; LabNexus does not control or record Wispr Flow. Direct Wispr Flow API/SDK access is unconfirmed; no unsupported integration is claimed or implemented. Voice interpretation is provider-independent at the application/business-logic boundary. Without configuration, a limited deterministic local fallback is labeled `local_rules`, not live AI. An optional backend-only OpenAI Responses API adapter provides schema-validated extraction when enabled.

## Technology stack

- React, Vite, Tailwind CSS v4 and React Router.
- Python, FastAPI, Uvicorn, SQLAlchemy and Pydantic Settings.
- Persistent SQLite for the MVP.
- Docker Compose for the central web application.
- Optional backend-only OpenAI Responses API integration using Structured Outputs; disabled by default and requires a user-supplied API key and enabled model.

## Repository structure

```text
.
├── frontend/                 # React/Vite workspace, API service, tests and design notes
├── backend/                  # FastAPI, SQLAlchemy models, services and tests
├── docs/DATABASE_SCHEMA.md   # Relational schema and sample data policy
├── docs/API_REFERENCE.md     # Implemented API contracts and access boundaries
├── docs/MONITORING_AGENT_GUIDE.md # Agent setup and status rules
├── docs/EXAM_READINESS_GUIDE.md # Readiness rules and data scope
├── docs/QR_IDENTIFICATION_GUIDE.md # QR payload and URL configuration
├── docs/ANALYTICS_GUIDE.md   # Metric definitions and filters
├── docs/DEMO_GUIDE.md        # Reproducible three-minute demo sequence
├── docs/FINAL_TEST_REPORT.md # Release verification evidence and gaps
├── docs/SUBMISSION_CHECKLIST.md # Remaining software and hackathon actions
├── docs/VERCEL_PREVIEW_GUIDE.md # Public read-only Vercel demo configuration
├── lab-agent/                # Independent read-only Python monitoring agent
├── AGENTS.md                 # Persistent contributor/agent instructions
├── PROJECT_CONTEXT.md        # Agreed product requirements and phase plan
├── docker-compose.yml
├── .env.example
└── README.md
```

The monitoring agent runs on explicitly authorized computers and is not a Docker Compose service.

## Quick start for judges

```bash
git clone https://github.com/rebbasrujan1607-hue/LabNexus.git
cd LabNexus
docker compose up --build -d
```

Open <http://localhost:8080>. The default launch does not require a `.env` file, an OpenAI key, or monitoring credentials. Fictional demo records load by default and are labelled in the application. To stop containers while retaining SQLite data, run `docker compose down` (do not add `-v`). Docker startup and persistence have been manually confirmed by the project team; Codex could not repeat those checks in its current environment. Detailed test attribution is in the [final report](docs/FINAL_TEST_REPORT.md).

## Prerequisites

- Python 3.10 or newer (Docker backend uses Python 3.12).
- Node.js 20.19+ or 22.12+ and npm (required by current Vite releases).
- Docker Engine/Desktop with the Compose plugin for containerized startup.

## Run with Docker Compose

The simplest launch requires no `.env` file and no external API keys:

```bash
docker compose up --build -d
```

Open the frontend at <http://127.0.0.1:8080>. The Compose frontend is bound to loopback for local evaluation; the backend is only available inside the Compose network and is reached through the same-origin `/api` proxy. FastAPI interactive documentation at `/docs` is available when running the backend locally at <http://127.0.0.1:8000/docs>; the Docker Nginx proxy does not expose it. SQLite is stored in the Compose project's named `labnexus_data` volume at `/app/data/labnexus.db`. The project team reports successful Compose build/start, API connectivity, and persistence after container recreation; Codex could not independently rerun Docker because its current environment has no `docker` executable.

Stop containers while preserving the database volume with Ctrl+C or:

```bash
docker compose down
```

Do not use `docker compose down -v` if you want to keep persisted data.

## Local development

### One-command macOS startup

From the project root, run:

```bash
./start-labnexus.sh
```

The same executable can be invoked by its full path from another working directory. Lightweight preflight checks confirm the backend interpreter, virtual environment and application entry point without importing FastAPI, SQLAlchemy or Uvicorn a second time; the actual Uvicorn launch validates those runtime dependencies. The launcher starts FastAPI with the repository `.venv/bin/python` from the project root (equivalent to the documented `python -m uvicorn app.main:app --app-dir backend` command), waits for `/api/health`, then starts Vite on the fixed `127.0.0.1:5173` and the already registered `DEV-MAC-01` agent. Local health and frontend probes explicitly bypass system HTTP proxies. Backend readiness defaults to 180 seconds to tolerate the observed variable import latency; it probes health immediately and continues as soon as it receives a healthy response. Set `LABNEXUS_BACKEND_READY_TIMEOUT_SECONDS` to a value from 30 through 600 to override the deadline (for example, `LABNEXUS_BACKEND_READY_TIMEOUT_SECONDS=240 ./start-labnexus.sh`). While waiting, the launcher reports progress every 10 seconds, detects process exit, and captures a private macOS stack sample before rolling back a still-running unhealthy backend when sampling is permitted. Only after backend health succeeds does startup proceed to the frontend and agent. It opens separate Terminal log windows/tabs and opens <http://127.0.0.1:5173> after the page responds. If Terminal automation is unavailable, separate logs remain under `~/Library/Logs/LabNexus/`.

Frontend readiness verifies the proxied `http://127.0.0.1:5173/api/health` response (healthy LabNexus application and connected database), retrying within a 30-second window with at most 3 seconds per request. After launching DEV-MAC-01, the startup check requires its authenticated heartbeat timestamp to be newer than that process start; an earlier Online heartbeat is not sufficient. Managed Terminal log tabs are labeled and reused on later startups where macOS Terminal exposes their custom titles.

Verified-TLS LAN startup uses the same configured backend readiness deadline as local-only startup. Connection refusal and other non-TLS transport failures are retried while Uvicorn initializes; explicit TLS verification/handshake failures and denied requests still trigger secure local-only fallback, and an unhealthy HTTP response remains a hard failure.

On first use, the launcher securely prompts for the **existing** monitoring operator and `DEV-MAC-01` agent tokens if they are not already available from environment variables, a private (`600`/`400`) root `.env`, the private agent configuration, or `.labnexus.secret`. Prompted values are saved in the Git-ignored root file `.labnexus.secret` with owner-only permissions. It is never sourced as shell code or printed. If the already-issued agent token is unavailable, retrieve it from the authorized agent host's private setup; the launcher does not re-register the computer or generate a replacement token.

Check service/heartbeat status and stop only processes started and tracked by this launcher:

```bash
./status-labnexus.sh
./stop-labnexus.sh
```

Stopping does not signal unrelated or manually started processes, delete database records, or remove the SQLite database. Restart with `./start-labnexus.sh`. Use `./start-labnexus.sh --headless` to keep output in separate service log files without opening Terminal or the browser. Vite uses strict port 5173; if another application owns 5173 or 8000, the launcher reports how to inspect the listener and exits without terminating it. See [the monitoring guide](docs/MONITORING_AGENT_GUIDE.md) for credential and agent details.

The launcher supports macOS's system Bash 3.2. Startup output includes timestamped stage durations without shell tracing or secret values. A failed launch rolls back only services started by that attempt. Run the shell regressions with `/bin/bash scripts/tests/test_macos_bash_compat.sh`, `/bin/bash scripts/tests/test_lan_startup.sh`, and `/bin/bash scripts/tests/test_backend_readiness.sh`; these are logic checks, not proof of live service startup. For live diagnosis, `./diagnose-labnexus-startup.sh` makes one headless start attempt and observes it until the launcher itself exits, capturing PID, process-group, socket, optional macOS stack sample and direct health evidence. It redacts credential-like lines. To run three sequential local start/health/agent/stop cycles, use `./verify-labnexus-local.sh`; it refuses to terminate unmanaged port listeners and reuses the existing database and credentials.

### Backend

From the repository root:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt
uvicorn app.main:app --app-dir backend --reload --host 127.0.0.1 --port 8000
```

The local database defaults to `backend/data/labnexus.db`. At application startup SQLAlchemy creates missing tables; when `DEMO_MODE=true`, the clearly labelled demonstration set is inserted once if its reserved demo marker is absent. API docs are at <http://127.0.0.1:8000/docs>.

Run the backend test suite (database, API and business logic):

```bash
PYTHONPATH=backend pytest backend/tests
```

For the release regression, use the repository virtual environment explicitly:

```bash
PYTHONPATH=backend .venv/bin/python -m pytest backend/tests -q
```

### Seed demonstration data

Seeding is automatic by default on application startup in demo mode. To seed explicitly without starting the API:

```bash
PYTHONPATH=backend python -m app.seed
```

The command creates missing tables, inserts the demo set transactionally once, and reports persisted counts. Re-running it does not overwrite existing demo edits or manually created records. For a fresh institutional database, set `DEMO_MODE=false` before starting LabNexus to disable automatic sample loading. This setting does not remove demo rows already present in an existing database.

### Local monitoring pilot

The monitoring pilot uses separate real, non-demo records. Never attach a real agent to fictional PC-23.

For the central macOS installation, keep the normal commands: `./start-labnexus.sh`, `./status-labnexus.sh`, and `./stop-labnexus.sh`. The launcher starts the backend, local dashboard, and the already registered DEV-MAC-01 agent. Its behavior does not change when more remote computers are registered.

Remote computers require a one-time local LAN opt-in before setup packages can be issued. Run `./configure-labnexus-lan.sh --diagnose` for a read-only, stage-by-stage check of the Wi-Fi interface, default route, private IPv4, gateway, ARP parsing, SSID/BSSID availability, Bonjour, and approval eligibility; it suppresses raw network names and does not change configuration. The wizard first identifies the Wi-Fi interface, route, private IPv4, gateway and gateway MAC. It tries `networksetup` and falls back to `ipconfig getsummary` for the SSID. macOS ARP output may use one-digit hexadecimal octets (for example `bc:7:1d:99:1f:fe`); LabNexus normalizes them and verifies the requested gateway/interface before use, with bounded retries for incomplete cache entries. When macOS exposes a real SSID, the operator can save a persistent profile selected by SSID plus gateway MAC; DHCP addresses are rediscovered at startup. If privacy restrictions redact SSID/BSSID, a permanent profile is refused. Instead the operator may explicitly approve a temporary lease for the exact current interface/address/gateway, expiring on stop, network change, or after 12 hours. A runtime guard monitors both persistent and temporary LAN sessions and closes the verified listener when the bound connection changes. Temporary fingerprints are not authentication. The Mac's Bonjour identity is used when it resolves back to the Mac; otherwise the wizard requires explicit current-IP selection. The dashboard remains local at <http://127.0.0.1:5173>; do not forward the backend port or expose it publicly. TLS verification, the existing CA and remote non-agent route restrictions remain in place. Unknown networks and security failures fall back to loopback. See [the monitoring agent guide](docs/MONITORING_AGENT_GUIDE.md) for profile approval, temporary approval, Windows migration, and DHCP recovery.

An authorized operator opens `/monitoring`, authenticates with the installation-level monitoring session, chooses **Add device**, selects an existing real lab or eligible computer, and downloads a device-specific ZIP. New computer codes are unique within a laboratory. A setup ZIP contains a 30-minute single-use enrollment code and the public TLS CA certificate; it never contains the operator token or server/database/API secrets. Treat the ZIP as a secret, transfer it only to the intended computer, and delete it after setup. The agent exchanges the one-use code over verified HTTPS and saves its own device credential locally; the server stores only the credential hash. Existing DEV-MAC-01 credentials are not replaced by startup or by adding another computer.

On the target computer, use the package's operating-system installer. It displays what the read-only agent collects and requires explicit authorization before installation; starting the agent and optional current-user auto-start are separately confirmed. The package does **not** bundle Python: install Python 3.10+ first and allow access to the configured Python package index. This is a guided per-user installer, not a signed/self-contained application. Do not bypass macOS Gatekeeper, Windows execution policy, antivirus, or administrator prompts. Reopen `/monitoring` to see **Awaiting first heartbeat**, then **Online** only after authenticated agent contact. It becomes **Offline** after the configured heartbeat timeout. The page shows credential/deactivation and diagnostic freshness separately from connection state.

Windows and macOS are the initial pilot targets. Linux receives a per-user shell/systemd setup package where user systemd is available. Physical installers and remote TLS/LAN connections have not been validated on Windows/Linux in this environment. For step-by-step central, Windows, macOS, Linux, reconnection, uninstall and network guidance, see [docs/MONITORING_AGENT_GUIDE.md](docs/MONITORING_AGENT_GUIDE.md) and [lab-agent/README.md](lab-agent/README.md).

The local registered-device directory is backend/database-backed, persists across frontend navigation and refresh, and lists offline and deactivated computers without exposing diagnostic measurements. Detail, registration, metadata edits, re-provisioning and revocation require the local operator session and same-origin requests. Public/hosted preview mode keeps monitoring disabled. A deactivated device's computer, fault, repair, and diagnostic history stays in SQLite; a fresh enrollment is required to restore reporting.

The API computes offline and unchecked status from server heartbeat and diagnostic freshness. Demo dashboard, demo computer pages, demo diagnostic history and voice assistant remain unable to read real pilot records. See [docs/MONITORING_AGENT_GUIDE.md](docs/MONITORING_AGENT_GUIDE.md).

The Monitoring Pilot first loads a persistent directory from explicitly registered non-demo computers with an agent credential. The identity-only `/api/monitoring/devices` endpoint exposes computer ID/code, lab, optional OS, heartbeat-based online/offline state, and whether it is awaiting its first heartbeat; it excludes hostnames, diagnostics, measurements, and credentials. The endpoint is only enabled in local development/test mode and additionally checks the local host and request peer. Docker Compose publishes the frontend on `127.0.0.1:8080` and does not publish the backend port. First access verifies the installation-level operator token through `POST /api/monitoring/session`. The backend stores only a hash of a random session identifier in `monitoring_operator_sessions` and returns the identifier in a host-only HttpOnly cookie. The seven-day default lifetime is configurable with `MONITORING_SESSION_TTL_SECONDS` (1 second to 30 days). Back navigation, browser refresh, page navigation and selecting another device retain the session; **Lock monitoring** revokes it. Operator token rotation invalidates sessions on their next request. Diagnostic responses are private and `no-store`. Detailed views retain the existing CPU/RAM gauges, root-volume storage bar, actual observations, and historical/offline labeling. Directory and authorized detail polling each use the existing 30-second refresh cadence. Existing agent processes should be restarted with their current private config after agent code changes; do not re-register the computer.

### Frontend

In another terminal, from the repository root:

```bash
cd frontend
npm ci
npm run dev
```

Open <http://127.0.0.1:5173>. Vite is configured with `host: 127.0.0.1`, `port: 5173`, and `strictPort: true`; it proxies `/api` to `http://127.0.0.1:8000` by default. To use a different backend for local development, set `VITE_BACKEND_TARGET` before starting Vite. Browser requests use relative `/api` URLs and do not target Docker-only service hostnames.

`frontend/package-lock.json` pins the frontend dependency graph; use `npm ci` for reproducible installation and commit lockfile updates with dependency changes.

### Monitoring agent

The agent has a separate environment. After installing `lab-agent/requirements.txt` as described in [lab-agent/README.md](lab-agent/README.md), run its test suite with:

```bash
lab-agent/.venv/bin/python -m pytest lab-agent/tests -q
```

The agent package is not installed into the backend `.venv` by design.

## API and database configuration

### Runtime profiles (Cloud Mode foundation)

`APP_MODE` is optional and defaults to `local`, unless the existing hosted
preview flags select `demo`. Existing local/LAN startup and SQLite data are
unchanged. `DEMO_MODE` still controls fictional seeding, not the runtime profile.

| `APP_MODE` | Requirements |
| --- | --- |
| `local` | `APP_ENV=development`, `dev` or `test`; SQLite; no hosted preview flags. |
| `demo` | `APP_ENV=production` (or `prod`), `DEMO_MODE=true`, SQLite, exactly one of `PUBLIC_DEMO_ENABLED` or `PREVIEW_AUTH_ENABLED`. Existing Vercel/Render boundaries still apply. |
| `cloud` | Reserved and always rejected before database engine initialization. Future configuration requires production, PostgreSQL, no demo/preview or local LAN/operator settings, and external AI disabled. |

Cloud Mode cannot yet serve requests. Do not use development settings to bypass
the guard, copy local credentials into a hosted service, or point either preview
at an institutional database. The existing isolated preview deployment settings
remain supported; `APP_MODE=demo` may be set explicitly. Cloud authorization
remains unavailable. For Phase 3's offline PostgreSQL support, see
[the database migration guide](docs/CLOUD_DATABASE_PHASE3.md).

### Optional protected Render preview

An optional single-service Render preview is prepared on the local `deploy/render-preview` branch. It serves the built React app and FastAPI from one container, requires server-side HTTP Basic credentials for all routes except `GET /api/health`, and runs with `APP_ENV=production` so demo writes and real-device monitoring remain disabled. It uses fictional sample records and no OpenAI credentials. The service has not been deployed by Codex. See [the Render preview guide](docs/RENDER_PREVIEW_GUIDE.md) for configuration and its non-persistent SQLite limitations on a free instance.

### Public Vercel hackathon demo

The `deploy/vercel-preview` branch now supports an explicitly enabled public, read-only fictional demo. When configured with `APP_ENV=production`, `DEMO_MODE=true`, `PUBLIC_DEMO_ENABLED=true`, `PREVIEW_AUTH_ENABLED=false`, `AI_PROVIDER=disabled`, and SQLite under `/tmp`, judges can load the React application without Basic Auth. A backend allowlist permits only fictional-data reads and the read-only voice interpretation, solution search, and exam readiness query endpoints. Record mutations, real-device monitoring, operator sessions, agent ingestion, external AI, and API documentation are unavailable. The public demo notice is displayed in the UI; monitoring is marked local-only. `/tmp` data is ephemeral and is not institutional storage.

This change is committed locally but has not been pushed or redeployed. The public URL must not be considered verified until a fresh Vercel deployment is checked. Use the exact Vercel settings and verification steps in [the Vercel preview guide](docs/VERCEL_PREVIEW_GUIDE.md).

`GET /api/health` performs a real lightweight `SELECT 1` database connection check. It returns HTTP 200 when connected and HTTP 503 with a degraded response when unavailable. FastAPI interactive documentation is exposed at `/docs`. Implemented product endpoints and parameters are listed in [docs/API_REFERENCE.md](docs/API_REFERENCE.md).

### Phase 2.3 API access boundary

Product APIs currently expose fictional demo records only. Reads require `DEMO_MODE=true`. Mutations require an active demo user selected through `X-Demo-Actor-Id`, an allowed role, a local request host, and a non-production environment. This is a local demonstration mechanism, not authentication. Do not expose the demo API publicly. `DEMO_MODE=false` disables product data APIs until production authentication and authorization are implemented. Phase 2.7 adds separately authenticated ingestion for explicitly registered non-demo devices and a separately protected local monitoring pilot; it does not widen demo APIs. The API records the declared input method but does not verify whether Wispr Flow actually inserted the text.

Configuration is centralized in backend settings. Copy `.env.example` to `.env` only if local overrides are needed; the app has safe defaults without it. `DEMO_MODE` defaults to `true` for evaluation and loads fictional sample data once on startup. Use `DEMO_MODE=false` for a fresh real-institution database. Local SQLite defaults to `backend/data/labnexus.db`; Compose explicitly uses `/app/data/labnexus.db` backed by the named volume. `CORS_ORIGINS` is a comma-separated list of allowed development origins. Optional voice settings are `AI_PROVIDER`, `AI_API_KEY`, `AI_MODEL`, `AI_BASE_URL`, `AI_TIMEOUT_SECONDS`, and `AI_FALLBACK_ENABLED`; see [docs/VOICE_AI_GUIDE.md](docs/VOICE_AI_GUIDE.md). The app starts without a key. Do not put provider keys in frontend variables. Provider accounts may incur charges; availability, cost, data handling and retention depend on the configured account. `.env.example` also documents the optional local frontend variables `VITE_BACKEND_TARGET` and `VITE_API_BASE_URL`, plus monitoring-agent overrides `LABNEXUS_SERVER_URL`, `LABNEXUS_COMPUTER_CODE`, `LABNEXUS_AGENT_TOKEN`, and `LABNEXUS_ACADEMIC_PYTHON`. Configure agent values only on an authorized agent host; never commit a real agent token. Agent thresholds, interval, network probe and hostname options are set in the local JSON configuration described in `lab-agent/README.md` and `lab-agent/config.example.json`.

The optional monitoring pilot uses `MONITORING_OPERATOR_TOKEN` (blank disables diagnostic access), `MONITORING_SESSION_TTL_SECONDS` (604800 by default; maximum 2592000), `MONITORING_HEARTBEAT_TIMEOUT_SECONDS` (180 by default), and `MONITORING_DIAGNOSTIC_STALE_SECONDS` (900 by default). Do not set the operator token in a frontend build variable. Agent tokens are created only by the backend's explicit local registration command and are hashed at rest. Browser operator access uses a separate random session cookie; the local identity-only directory does not accept the operator token but returns a minimal allowlist and is disabled in production. See [docs/MONITORING_AGENT_GUIDE.md](docs/MONITORING_AGENT_GUIDE.md).

Optional secure LAN agent access supports multiple operator-approved Wi-Fi profiles. The wizard identifies a network by the active Wi-Fi name plus gateway hardware address, then follows DHCP address changes and renews only the server certificate leaf under the existing trusted CA. Agents use the Mac's verified Bonjour name when available, with an explicit current-IP fallback for networks where mDNS is unavailable. Their per-device credentials and CA validation are preserved during migration. The network identity is only a profile selector, never authentication; the dashboard remains localhost-only and remote non-agent routes remain blocked. See the LAN setup, Windows migration, and network-switching instructions in [docs/MONITORING_AGENT_GUIDE.md](docs/MONITORING_AGENT_GUIDE.md).

Phase 2.8 adds `APP_PUBLIC_BASE_URL` for the demo computer QR destination (local default `http://127.0.0.1:5173`; Docker uses port 8080) and `DEMO_READINESS_STALE_SECONDS` (86400 by default for sample evidence). Install backend dependencies with `python -m pip install -r backend/requirements.txt`; QR generation requires `qrcode[pil]`. The Docker frontend currently binds only to host loopback, so a phone cannot open that QR destination over the LAN; changing the encoded base URL alone does not expose the app. See [readiness](docs/EXAM_READINESS_GUIDE.md), [QR](docs/QR_IDENTIFICATION_GUIDE.md), and [analytics](docs/ANALYTICS_GUIDE.md) guides for semantics and limitations.

### Current database models

The database contains users, laboratories, computers, fault reports, repair attempts, verified-repair knowledge entries, append-only diagnostics and examination profiles. Human-readable PC codes are unique within their lab. New computers default to `unchecked`. Verified repairs require verification details, timestamp and verifier; sample repairs and sample knowledge remain marked as demo data. See [docs/DATABASE_SCHEMA.md](docs/DATABASE_SCHEMA.md) for fields, constraints and the ER diagram.

The schema is initialized with SQLAlchemy `metadata.create_all`, which creates missing tables but **does not migrate existing table definitions**. A migration tool will be needed before future schema changes are applied to a populated institutional database.

### Inspect SQLite

The local file is `backend/data/labnexus.db`. For a quick, read-only table/count inspection with Python's standard library:

```bash
python -c "import sqlite3; c=sqlite3.connect('backend/data/labnexus.db'); print(c.execute(\"SELECT name FROM sqlite_master WHERE type='table' ORDER BY name\").fetchall()); print(c.execute('SELECT is_demo, status, COUNT(*) FROM computers GROUP BY is_demo, status').fetchall())"
```

In Docker, inspect the persistent volume through the backend container, for example `docker compose exec backend python -m app.seed` (the command is idempotent and prints demo counts).

## Development phases

- 2.1 Project foundation and environment setup — implemented; local frontend-backend communication was browser-verified, and the project team reports Docker/runtime and container persistence passed.
- 2.2 Database models and clearly labeled seed data — implemented and tested locally.
- 2.3 Backend APIs and business logic — implemented and tested locally with isolated SQLite databases.
- 2.4 Frontend navigation, API-backed product views and glassmorphism design — implemented; includes an accessible light/dark theme toggle with system-preference first visit and saved preference. See [frontend/README.md](frontend/README.md).
- 2.5 Wispr Flow-compatible input and AI text processing — implemented; project team reports actual Wispr Flow dictation and interpretation passed. Live provider calls remain unverified.
- 2.6 Verified institutional knowledge and deterministic solution retrieval — implemented with explainable ranking, source attribution, diagnostic compatibility, natural-language search UI, and voice assistant integration; see [docs/KNOWLEDGE_RETRIEVAL_GUIDE.md](docs/KNOWLEDGE_RETRIEVAL_GUIDE.md).
- 2.7 Read-only PC monitoring agent, hashed per-device credentials, authenticated heartbeat and diagnostic ingestion, and a separately protected local pilot view. See [docs/MONITORING_AGENT_GUIDE.md](docs/MONITORING_AGENT_GUIDE.md).
- 2.8 Examination readiness, QR codes and analytics — implemented; automated PNG generation/rendering passed, and the project team reports QR download and independent scan passed.
- 2.9 Complete integration — local browser integration and project-team Docker connectivity/persistence checks are documented in the final and integration reports.
- 2.10 Final regression, debugging and release preparation — latest Codex regression: 118 backend, 15 frontend and 6 agent tests passed; production build passed.
- 3.5.1 Voice classification safety correction — greetings, unrelated requests and unsafe computer-control requests no longer default to a fault; automated backend/frontend coverage passes.

Phase 2.10 and Phase 3.5.1 regression evidence and remaining verification tasks are maintained in [the final test report](docs/FINAL_TEST_REPORT.md), [integration report](docs/INTEGRATION_TEST_REPORT.md), and [submission checklist](docs/SUBMISSION_CHECKLIST.md). Third-party dependencies, credentials and pricing items requiring current verification are summarized in [the dependency inventory](docs/THIRD_PARTY_DEPENDENCIES.md).

See `PROJECT_CONTEXT.md` for full requirements, security rules and phase scope.

## Known limitations

- Phase 2.4 provides the glassmorphism workspace; Phase 2.8 adds stored-sample readiness assessment, analytics filters and QR controls to computer details. Product read APIs remain demo-scoped.
- No production authentication, direct Wispr Flow API integration, audio transcription, live physical exam execution checks, or real monitoring-device readiness endpoint are implemented. The voice workspace uses external Wispr Flow-compatible text insertion and editable text; no audio is captured. The monitoring operator token is only a local pilot gate, not production authentication.
- The default local interpretation handles a limited set of English terms and example Telugu-English transliterations. It is not live AI and does not establish broad language accuracy. The project team reports Wispr Flow dictation and interpretation were manually tested; comprehensive English/Telugu/mixed-language coverage is not established.
- Optional AI uses a configurable Responses-compatible endpoint and schema-validated extraction. It is off by default, needs a backend key and model ID to activate, may incur account-specific usage charges, and was not tested against a live paid provider. Provider availability, data handling, retention and price depend on the configured account.
- Voice interpretation is read-only. The interface calls existing demo APIs for confirmed fault and repair actions. Repair attempts remain unverified until separate confirmation with evidence; only verified repairs become knowledge. Demo role selection is not production authentication.
- Solution search uses a deterministic, bounded rules-based ranking over eligible verified demo repair entries. It does not require an LLM key and never treats its score as repair-success probability. Diagnostic compatibility labels unknown, unsupported, missing and stale data as insufficient; current diagnostic output and all repair history remain demo-labelled.
- Demo records are fictional and illustrative; no records were collected from KMIT or another institution and no sample diagnostic represents a real computer.
- The SQLite `create_all` bootstrap does not perform schema migrations. SQLite triggers protect cross-table verification/provenance rules and diagnostic append-only history; equivalent enforcement must be added when migrating to another database.
- Wispr Flow's external dictation workflow was manually confirmed by the project team. Codex did not independently observe the speech input, and the declared input source remains user-selected rather than cryptographically verified.
- Examination readiness uses the persisted demo profiles and stored sample checks. It does not invoke a physical PC or perform database login/query, Java execution, or Python execution tests. Existing sample diagnostic timestamps are preserved; demo freshness defaults to one day.
- Analytics report demo records only, use UTC calendar date filters, and label recurrence as possible related reports rather than shared causes. Verification rate divides attempts created in the period by their current verification state; it is not a historical state snapshot.
- `APP_PUBLIC_BASE_URL` defaults to localhost for local development. The Compose frontend is loopback-bound for local evaluation; cross-device QR access is not enabled by the supplied Compose configuration. Do not expose demo APIs on a network without production authentication. QR is identification only and does not grant authorization.
- Demo mutation actor selection uses a public request header and is not identity security. Demo mutations are restricted by mode, role, local request host and environment checks; proper authentication must be added before remote/public use.
- Docker/Compose build, startup, API access and volume persistence were manually confirmed by the project team. Codex's current environment cannot independently run Docker; details are separated in the final report.
- Demo records are fictional. Real monitoring observations are stored only after local explicit provisioning. Physical/macOS ingestion, Windows/Linux runtime, browser, and Docker verification status is reported explicitly in the monitoring guide and phase report.

## Round 2 submission readiness

- **Application:** automated checks pass as listed in the final report. Project-team manual Docker and voice/QR checks are recorded separately.
- **Public GitHub repository:** the configured public repository is [rebbasrujan1607-hue/LabNexus](https://github.com/rebbasrujan1607-hue/LabNexus). This work does not push changes.
- **YouTube demonstration:** not recorded or uploaded. The required video must be no longer than three minutes and may be public or unlisted.
- **Pitch deck:** not prepared. The PDF must be at most 30 pages and 10 MB and cover the problem, solution, addressable market, third-party dependencies and costs, availability risks, and go-to-market strategy.
- **Optional public deployment:** not deployed.

Do not claim these submission deliverables are complete until the project team has created and checked them.

## Hackathon constraints

The central application starts with `docker compose up --build -d` without a `.env` file or API keys. Never commit real credentials. Clearly label fictional sample data and simulated workflows. The public repository is [rebbasrujan1607-hue/LabNexus](https://github.com/rebbasrujan1607-hue/LabNexus). Remaining deliverables are a public or unlisted YouTube demo up to three minutes and a pitch deck PDF up to 30 pages and 10 MB. The deck should cover addressable market, third-party dependencies and costs, availability risks and go-to-market strategy. This workspace does not push the current local changes or deploy the app.

## Phase 1: Student complaints

Local installations include anonymous student complaints and authenticated staff
access. Provision the first administrator interactively, then assign faculty and
assistants to laboratories. See [Student Complaints Guide](docs/STUDENT_COMPLAINTS_GUIDE.md)
for setup, permissions, privacy limits and verification. Hosted previews remain read-only.

### Voice troubleshooting

Signed-in staff can describe a problem, check a computer, or search for similar reports in Voice assistant. See the [Voice Assistant guide](docs/VOICE_ASSISTANT_GUIDE.md) for evidence boundaries, operator access and manual testing.

The optional local Gemini troubleshooting integration is disabled by default.
Developer-only connectivity and minimal JSON tests succeeded, but complete live
troubleshooting remains unverified. See the guide for validation and privacy limits.

### Optional Groq troubleshooting

To use Groq with the standard local app and existing physical monitoring, follow
the [local development configuration](docs/GROQ_TROUBLESHOOTING_GUIDE.md#standard-local-development),
then run `./start-labnexus.sh`. Institutional and hosted activation remain separate.

For an isolated demonstration of the complete application with optional Groq,
see [the full application instructions](docs/GROQ_TROUBLESHOOTING_GUIDE.md#full-labnexus-application).
Run `.venv/bin/python scripts/start_developer_demo.py --full-app` after
confirming the developer eligibility and free-tier settings privately.

The optional staff-only Groq troubleshooting adapter is disabled by default. Phase 3.3 accepts general questions without a topic or intent match, using privacy-filtered text and display-only answers; the local action registry remains the fallback. See the [Groq troubleshooting guide](docs/GROQ_TROUBLESHOOTING_GUIDE.md) for the expanded symptom catalog, review status, approval gates and local fallback.

### Common faults

After staff sign-in, open **Maintenance → Common faults** to compare reports
and supported monitoring conditions within assigned labs. Monitoring evidence
requires a monitoring operator session. See the [Common faults guide](docs/COMMON_FAULT_GUIDE.md)
for rules, configuration and verification.


### Monitoring Pilot and agent updates

The Monitoring Pilot presents compact resource cards, categorized software,
application activity and diagnostics. Authorized agents can opt in separately
to extended monitoring and native application icon collection. Icons are
cached by content hash; older agents continue to report without them. Missing
or unsupported observations remain distinguishable from failures.

For an existing Windows installation, use the code-only update procedure in
the [Monitoring Agent Guide](docs/MONITORING_AGENT_GUIDE.md). It preserves the
existing enrollment and credential. Native Windows collection and reconnection
must be verified on the target laptop; automated fixtures do not establish
physical connectivity. Icon source and trademark considerations are recorded in
[the asset attribution manifest](frontend/src/assets/monitoring-icons/ATTRIBUTION.md).

### Cloud Mode deployment preparation (Phase 7)
The [Phase 7 deployment guide](docs/CLOUD_MODE_PHASE7.md) describes the separate
institutional Cloud Mode build, explicit PostgreSQL preparation, hosting
limits and fail-closed activation. Hosted activation is disabled by default;
the existing Local Mode and public/protected preview startup paths are unchanged.

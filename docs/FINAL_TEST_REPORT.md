# LabNexus Final Validation Report

**Date:** November 30, 2026
**Scope:** Round 2 final regression and release-preparation review, including backward-compatible monitoring resource metadata and the compact real-device dashboard.

This report separates tests executed by Codex from manual results reported by the LabNexus project team. A team-reported manual pass is not represented as an independent Codex verification.

## Protected Vercel preview preparation (December 1, 2026)

The local `deploy/vercel-preview` branch was created from `deploy/render-preview`; neither `main` nor the Render branch was modified. The root FastAPI entrypoint serves the Vite build and API through one protected app. Vercel static CDN promotion is disabled to keep static assets behind the FastAPI authentication middleware. Startup requires production mode, fictional demo mode, preview credentials, and SQLite under `/tmp`; app lifespan initializes the schema and fictionally seeds each instance-local database. The process lock serializes concurrent initialization in a warm instance. Production safeguards disable demo writes, monitoring and agent ingestion, and external AI. No push or deployment has occurred, so Vercel-hosted behavior and a live URL remain unverified.

### Codex-executed Vercel branch checks

| Check | Result | Evidence |
|---|---|---|
| Complete backend suite | **PASS — 133 tests** | `PYTHONPATH=backend /opt/anaconda3/bin/python -m pytest backend/tests -q` |
| Vercel deployment tests | **PASS — 6 tests, included in backend total** | Entrypoint/configuration, static-CDN protection, package inclusion/exclusion, VERCEL_URL QR base, `/tmp` settings, fail-closed configuration, lifespan seeding, concurrent idempotent initialization |
| Protected-preview routing/auth regression | **PASS — 5 tests, included in backend total** | UI, static asset, deep link and API require Basic Auth; public health exception; production writes/monitoring/AI disabled |
| Frontend tests | **PASS — 21 tests** | `npm test` from `frontend/` |
| Monitoring-agent tests | **PASS — 7 tests** | `/opt/anaconda3/bin/python -m pytest lab-agent/tests -q` |
| Frontend production build | **PASS** | `npm run build` from `frontend/`; Vite 8.4.0 |
| Total automated tests | **PASS — 161 tests** | 133 backend + 21 frontend + 7 agent |
| Vercel deployment/runtime | **NOT TESTED** | No Vercel project, CLI deployment, or pushed branch was used. Static hosting/config is verified by code/tests, not by a live deployment. |
| GitHub push/deployment | **NOT DONE** | User requested no automatic push; branch remains local. |

Dashboard values and exact environment settings are in [the Vercel preview guide](VERCEL_PREVIEW_GUIDE.md). The local `/tmp` SQLite arrangement is only for a protected fictional preview: Vercel runtime storage is ephemeral and isolated per instance, so any database changes may disappear and concurrent instances do not share data.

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
| Backend regression | **PASS — 121 tests** | `PYTHONPATH=backend ./.venv/bin/python -m pytest backend/tests -q` |
| Frontend tests | **PASS — 21 tests** | `npm test` from `frontend/`; includes monitoring metric logic and voice result/action tests |
| Monitoring agent tests | **PASS — 7 tests** | `/opt/anaconda3/bin/python -m pytest lab-agent/tests -q`; run with the available Anaconda environment |
| Frontend production build | **PASS** | `npm run build` from `frontend/`; Vite 8.4.0 |
| SQLite compatibility migration and monitoring metadata | **PASS** | The isolated old-schema migration test and monitoring API metadata/backward-compatibility tests passed within the 121-test suite; the three focused tests were also rerun separately. Existing diagnostic rows were preserved. |
| `git diff --check` | **PASS** | No whitespace errors after release documentation updates |
| Credential-pattern scan | **PASS, scoped** | 129 publishable tracked/untracked files scanned for private-key blocks, common OpenAI-style keys, GitHub tokens and AWS access-key IDs; zero matches. This is a pattern scan, not a formal secret-scanner certification. |
| Sensitive-path review | **PASS, scoped** | No tracked `.env`, SQLite database, `node_modules`, virtual environment, or local agent config. `.env.example` and `lab-agent/config.example.json` are tracked as intended. Local `backend/data/labnexus.db` and `lab-agent/config.json` exist but are ignored and untracked. |
| Docker config/build/runtime/volume test | **NOT TESTED by Codex** | `docker` is not installed/available in this execution environment. |
| Post-change live browser check | **NOT TESTED by Codex** | Local app ports refused the connection; frontend logic tests and production build passed. |
| Live OpenAI call | **NOT TESTED** | No authorized real credential/model request was made. |
| Actual Wispr Flow dictation | **NOT TESTED by Codex** | Team reports a successful manual test; Codex did not independently observe it. |
| Windows/Linux physical agent run | **NOT TESTED** | No physical Windows or Linux target was available. |

At the earlier final-validation checkpoint, the automated suites totaled **149 passing tests** (121 backend + 21 frontend + 7 agent). Phase 7 added six backend tests; the latest complete total is **155 passing tests** (127 backend + 21 frontend + 7 agent). The focused migration/monitoring checks are included in, not added to, their backend suite. Backend tests include role and demo access restrictions, monitoring agent authentication, demo/real data boundaries, unsupported voice inputs, readiness evidence states, analytics/API behavior, isolated repair/knowledge workflows, and monitoring metadata migration/compatibility. These are automated checks, not a substitute for deployment penetration testing or real hardware validation.

## Project-team manual results (reported November 30, 2026)

The project team reports these manual checks passed after the Phase 3.5.1 correction:

- Docker image builds and container startup.
- Frontend-to-backend connectivity and database connectivity through Docker.
- SQLite data persisted after container recreation.
- Actual Wispr Flow dictation inserted editable text and the request was interpreted.
- The simulated fault-to-repair workflow, separate repair verification, and institutional knowledge creation.
- QR image generation, PNG download, independent scanning, and expected destination URL comparison.
- Docker rebuild and browser testing of greeting, unsupported, destructive, and valid laboratory requests.

These are attributed to the project team and were not rerun by Codex because Docker is unavailable here and no project-team browser/device session was provided. The repair workflow is a fictional demonstration scenario, not a repair performed on a physical lab computer.

Earlier project context reports a real macOS monitoring pilot and authenticated diagnostic ingestion. Physical Windows/Linux agent operation remains unverified. Codex did not repeat the macOS hardware test during this pass.

For this release, the project team also reports manually checking that the real MacBook's CPU and RAM readings render in radial gauges, utilization changes select the pastel gradients, storage uses the root-volume bar, and the compact layout fits the page. Codex verified the implementation's metric logic through unit tests and the frontend production build, but did not independently view those live hardware readings or compare a rendered browser screenshot.

## Security and integrity review

- Voice interpretation is read-only; unsupported and unsafe classifications do not create a fault or execute a command. Mutation continues through separate explicitly confirmed APIs.
- Demo actor selection is a local demonstration boundary, not production authentication. Do not expose demo operations publicly.
- Agent credentials are per-device and token hashes are stored; monitoring data is separate from demo records. The automated suite covers authentication and provenance boundaries.
- Demo records and sample diagnostics are fictional and labelled. Readiness and analytics are based on stored records; readiness does not run subject programs on physical computers.
- The default Docker setup documented in the project does not require a `.env`, OpenAI key, or monitoring token. Team reports successful startup without these credentials; Codex verified the Compose defaults by inspection, not by running Compose.
- QR codes contain a computer destination, not credentials. A localhost QR is not reachable from another device unless an appropriate accessible base URL and network exposure are configured.
- No high-confidence credential pattern was found in the 129 publishable files scanned. The ignored local database and private agent configuration were not staged; `.env.example` and the safe example agent config remain publishable.

## Remaining limitations

- Live OpenAI API behavior with real credentials was not verified; the local deterministic fallback works without a key.
- English and tested Telugu-English patterns are supported, but comprehensive multilingual understanding is not established.
- Demo users/role switching do not provide production-grade authentication.
- No AI-generated or user-requested repair command is executed automatically.
- Windows/Linux physical monitoring, physical examination execution, and institutional deployment are not validated.
- Codex could not independently rerun Docker, live browser/device, actual Wispr Flow, or QR file-decoding checks in this environment; the team reports the relevant manual checks passed.
- Current environment does not provide live evidence about service pricing; verify current vendor terms and pricing when preparing the pitch deck.

## Release interpretation

The implementation and automated regression suite are ready for the project team to prepare its pitch deck and final demonstration video. The team-reported Docker, Wispr Flow, simulated repair, and QR checks complete the stated core manual demonstration path. This report does not claim live OpenAI validation, production authentication, physical Windows/Linux coverage, deployment, institutional adoption, or measured educational impact. See [Submission Checklist](SUBMISSION_CHECKLIST.md), [Integration Test Report](INTEGRATION_TEST_REPORT.md), and [Demo Guide](DEMO_GUIDE.md).

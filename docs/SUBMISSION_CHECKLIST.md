# LabNexus Hackathon Submission Checklist

## Latest release checkpoint (December 11, 2026)

- [x] Codex-run verification: backend 182, frontend 46, monitoring agent 11 (239 total); focused network-profile tests 19; shell regression suites; production build; Python compilation; shell syntax; `git diff --check`.
- [x] Publication candidate scan: no recognized credential/private-key patterns found; 10 reachable commits checked for sensitive/generated file paths. Local `.env`, database, agent config, credentials, and runtime files remain ignored and preserved.
- [ ] Reproduce and resolve the team-reported frontend proxy HTTP 502 after switching networks. Recommended current recovery is `./stop-labnexus.sh` then `./start-labnexus.sh`; the incident was not reproduced by Codex.
- [ ] Physically test Windows startup using the direct `Start-LabNexus.ps1` fallback if the optional login-start shortcut fails.
- [ ] Verify remote reconnection for existing enrolled Windows laptops after server-address migration and test actual Wi-Fi/hotspot switching.
- [ ] Verify the actual hosted Vercel deployment and determine its branch auto-deployment behavior before pushing this checkpoint.

The checks above are Codex-executed except where explicitly labeled team-reported/pending. See [Final Test Report](FINAL_TEST_REPORT.md).

## Latest public Vercel demo status (December 2, 2026)

- [x] Public access is explicit and defaults off; configuration requires Vercel, production, fictional demo data, `PREVIEW_AUTH_ENABLED=false`, disabled external AI, and `/tmp` SQLite.
- [x] Backend allowlist keeps fictional-data reads and the three read-only POST query endpoints; mutations, monitoring, agent ingestion, and API docs are blocked.
- [x] Public frontend notice and local-only monitoring notice are implemented; protected Basic Auth mode remains available when public demo mode is off.
- [x] Root `pyproject.toml` declares Python runtime dependencies; the npm-only Vercel install override remains removed and frontend `npm ci` runs in the build command.
- [x] Latest public-demo regression run: 162 backend, 34 frontend, and 7 agent tests (203 total); production build and Python compilation passed.
- [x] `git diff --check` and scoped credential-pattern scan passed; `.env.example` is the only safe template matching the private-path name scan, and no credential patterns were found.
- [ ] Push and redeploy `deploy/vercel-preview`; verify unauthenticated homepage/assets/deep links and allowed fictional APIs at `https://labnexus.vercel.app`.
- [ ] Verify the deployed Vercel Function dependency bundle, runtime initialization, and live production restrictions. Codex has not deployed or verified the hosted site.

The completed local results above supersede older Vercel counts and protected-preview status below; those entries remain historical records.

## Software and repository

- [x] Protected Vercel preview configuration prepared on local branch `deploy/vercel-preview`, based on `deploy/render-preview`; `main` and Render branch are unchanged. Configuration routes frontend/assets/API through FastAPI authentication and requires production mode, demo data, `/tmp` SQLite and server-side credentials.
- [ ] Vercel dependency fix has not been pushed or redeployed; current live URL is team-reported as failing due to missing FastAPI. Latest local regressions: 148 backend, 32 frontend, and 7 agent tests (187 total); build and Python compilation passed.
- [x] Vercel deployment guide documents preset, root, commands, Python version, environment settings, auth checks, and ephemeral SQLite limitations: [VERCEL_PREVIEW_GUIDE.md](VERCEL_PREVIEW_GUIDE.md).
- [x] Vercel build configuration excludes local environment/database/agent/video data; `.vercelignore` and Git ignore rules exclude sensitive local files. Final stage-scope scan is recorded with this branch's release commit.

- [x] Optional access-protected Render preview configuration prepared locally on `deploy/render-preview`; server-side Basic Auth is fail-closed, and production mode disables demo writes, real-device monitoring, and external AI.
- [ ] Render image build/runtime is **not independently verified** because Docker is unavailable in this Codex environment. No deployment URL exists; the branch has not been pushed and no Render service has been created.
- [x] Render preview test coverage: backend regression is 127 passed, frontend 21 passed, monitoring agent 7 passed, frontend production build passed; `git diff --check` and the local credential-pattern scan passed.
- [x] Local `backend/data/labnexus.db` and `lab-agent/config.json` remain ignored/untracked. Do not stage them when publishing.

- [x] LabNexus source remains in one local Git repository; public remote: [rebbasrujan1607-hue/LabNexus](https://github.com/rebbasrujan1607-hue/LabNexus).
- [x] Latest Codex regression: 127 backend, 21 frontend, and 7 monitoring-agent tests passed (155 total); frontend production build passed.
- [x] SQLite metric metadata migration preserves existing diagnostics; monitoring API compatibility and ingestion tests passed.
- [x] Credential-pattern scan of 129 publishable files found no matches. Local agent config and SQLite database are ignored/untracked; safe example files remain trackable.
- [x] `git diff --check` passed after release documentation updates.
- [x] Root `.env.example` documents supported settings. Default startup does not require a `.env`, OpenAI key, or monitoring credentials.
- [x] Fictional demo data, demo access limits, voice safety, and module limitations are documented.
- [x] Project team reports Docker image build/start, backend connectivity, database connectivity, and data persistence after container recreation passed. Codex could not repeat these checks because Docker is unavailable in its current environment.
- [x] Project team reports actual Wispr Flow dictation/interpretation passed; Codex did not independently observe it.
- [x] Project team reports QR PNG download and independent scan passed; Codex did not independently decode the downloaded file in this pass.
- [x] Project team reports real MacBook CPU/RAM monitoring, radial gauges, dynamic pastel gradients, root-volume storage bar, and compact dashboard layout passed manual visual verification. Codex verified tests/build but could not inspect a live rendered page.
- [ ] Prepare pitch deck PDF (maximum 30 pages and 10 MB); verify addressable market, third-party dependencies/costs, availability risks and go-to-market content. Check current vendor pricing before quoting it.

- [x] LabNexus remains in one local Git repository; the existing public remote is the project team's intended destination.
- [x] Published `main` baseline before the Vercel synchronization: 134 backend, 32 frontend, and 7 monitoring-agent tests passed (173 total); Vercel test totals have since changed as recorded in the latest status section above.
- [x] Frontend production build and Python compilation passed.
- [x] Persistent monitoring directory and authenticated heartbeat-based Online/Offline state are implemented.
- [x] Operator authentication uses a hashed, revocable server session and a host-only HttpOnly SameSite cookie; default lifetime is seven days and can be configured.
- [x] Tests cover token rotation/expiry, same-origin session mutations, protected detail access, SQLite compatibility, and agent/browser credential separation.
- [x] `.env.example` documents `MONITORING_SESSION_TTL_SECONDS`; startup does not require a `.env` file or external AI credentials, based on Compose configuration inspection.
- [x] Local video directory and `VIDEO_CONTEXT.md` are excluded from Git without deleting their local copies.
- [ ] Run `docker compose up --build -d` on the project team's Mac and verify the existing volume, cookie session after backend/container restart, and logout. Codex could not run Docker because the executable is unavailable in its environment.
- [ ] Manually test the new persistent session in the running browser and with the registered MacBook. Codex's session verification is automated API/state testing only.
- [ ] Review the pending local commit and push it to the existing public GitHub repository using the project team's authorized workflow. Codex will not push.
- [ ] Prepare pitch deck PDF (maximum 30 pages and 10 MB); verify market, dependencies/costs/risks, and go-to-market. Verify current vendor pricing before quoting it.
- [ ] Record and review a public or unlisted YouTube demo, maximum three minutes, following [Demo Guide](DEMO_GUIDE.md).
- [ ] Check the deck/video for credentials, private institutional data, unsupported impact claims, and sample records presented as real incidents.
- [ ] Optional public deployment remains separate; demo and monitoring controls are not production authentication.

## Judge quick start

```bash
git clone https://github.com/rebbasrujan1607-hue/LabNexus.git
cd LabNexus
docker compose up --build -d
```

Open <http://localhost:8080>. Fictional demo data loads by default. Stop containers without deleting persistent database data with `docker compose down`; do not add `-v`. Compose settings contain safe defaults, but Codex did not run Docker in its current environment.

## Monitoring session recheck

Use the same Compose project name and named volume as the existing local installation. Do not run `down -v`.

1. Open `/monitoring`, select a registered device, enter the installation-level operator token once, and choose **Configure**.
2. Go Back, select another device, refresh, and reopen the browser; a valid session should remain usable until expiry.
3. Restart the backend without removing the volume: `docker compose restart backend`.
4. Reopen a device to confirm the session and registered-device directory remain available.
5. Choose **Lock monitoring**, then select a computer to confirm operator authentication is requested again.
6. Confirm that the monitoring agent still uses its own per-device token and its heartbeat updates Online/Offline independently of the browser session.

The default session lifetime is 604800 seconds and can be changed with `MONITORING_SESSION_TTL_SECONDS` (maximum 2592000). The latest browser and Docker runtime checks remain pending project-team verification.

## Previous team-reported manual results

The project team previously reported successful Docker startup/API connectivity/database persistence, actual Wispr Flow dictation, QR download/scan, and real MacBook monitoring visuals. Codex did not independently repeat those checks in the latest session update. See [Final Test Report](FINAL_TEST_REPORT.md) for attribution and limitations.

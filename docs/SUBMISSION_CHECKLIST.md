# LabNexus Hackathon Submission Checklist

## Software and repository

- [x] Protected Vercel preview configuration prepared on local branch `deploy/vercel-preview`, based on `deploy/render-preview`; `main` and Render branch are unchanged. Configuration routes frontend/assets/API through FastAPI authentication and requires production mode, demo data, `/tmp` SQLite and server-side credentials.
- [ ] Vercel branch publication and deployment are **not done**. No Vercel project/URL exists; live function lifecycle, dashboard settings, hosted auth, and runtime limits still require deployment verification by the project team.
- [x] Vercel branch Codex regressions: 133 backend, 21 frontend, 7 agent tests passed (161 total), and frontend production build passed. Vercel-specific six tests are included in the backend count.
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
- [ ] Record and review a public or unlisted YouTube demo, maximum three minutes, following [Demo Guide](DEMO_GUIDE.md).
- [ ] Push the final approved local commit to the existing public GitHub remote using the project team's GitHub Desktop workflow. Codex will not push.
- [ ] Confirm the video and deck contain no credentials, private institutional data, unverified performance claims or fictional data represented as real incidents.
- [ ] Optional public deployment is not done. Do not expose demo APIs as production authentication is not implemented.

## Judge quick start

```bash
git clone https://github.com/rebbasrujan1607-hue/LabNexus.git
cd LabNexus
docker compose up --build -d
```

Open <http://localhost:8080>. Fictional demonstration data loads by default. Stop containers while preserving the database with `docker compose down`; do not add `-v`. The project team reports this flow works. Codex could not execute Docker in its current environment.

## Optional isolated Docker recheck

If the project team wants an isolated extra recheck, use a unique Compose project name and do not remove its volume or any existing project volume:

```bash
docker compose -p labnexus-release-check config
docker compose -p labnexus-release-check build
docker compose -p labnexus-release-check up -d
docker compose -p labnexus-release-check ps
curl -fsS http://localhost:8080/api/health
curl -fsS http://localhost:8080/api/dashboard
```

Open `http://localhost:8080`, exercise voice interpretation and QR generation, then run `docker compose -p labnexus-release-check stop` and `docker compose -p labnexus-release-check up -d`. Confirm a uniquely identified test record persists. When finished, `docker compose -p labnexus-release-check down` removes test containers and network but keeps the named volume. Never use `down -v` against project data.

The backend is internal to Compose. The frontend proxy routes `/api` requests. If verifying demo mutation host restrictions, use a request expected to be rejected and do not use a valid mutation payload:

```bash
curl -i -X POST http://localhost:8080/api/faults \
  -H 'Host: remote.example' \
  -H 'X-Demo-Actor-Id: 1' \
  -H 'Content-Type: application/json' \
  -d '{}'
```

Expect HTTP 403 with `demo_mutations_local_only`. This is a demo safeguard, not production authentication. The Compose frontend binds to loopback, so other devices cannot access it by using the host's LAN address unless deployment networking is deliberately changed.

## Voice and QR checks

The project team reports actual Wispr Flow dictation/interpretation and QR PNG download/independent scanning are complete. When repeating on the recording machine:

1. Focus the editable assistant field, invoke the configured Wispr Flow shortcut, dictate the PC-23 MySQL example, review/correct the inserted text, then interpret it.
2. Keep the Wispr Flow input-source label truthful; text typed manually is not a speech test.
3. Generate and download a QR for a registered computer. Scan it with an independent camera/decoder and compare the decoded URL with the destination shown in LabNexus.
4. A localhost QR is only reachable on the computer running the app. Cross-device scanning requires an accessible deployment address configured as the public base URL.

The repair scenario is simulated and uses fictional records. Repairs remain unverified until separate evidence-backed confirmation; LabNexus does not execute repair commands.

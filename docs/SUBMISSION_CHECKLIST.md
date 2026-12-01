# LabNexus Hackathon Submission Checklist

## Software and repository

- [x] LabNexus remains in one local Git repository; the existing public remote is the project team's intended destination.
- [x] Latest Codex regression: 134 backend, 32 frontend, and 7 monitoring-agent tests passed (173 total).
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

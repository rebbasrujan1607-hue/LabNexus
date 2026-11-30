# LabNexus Hackathon Submission Checklist

## Software release

- [x] Source project and local Git repository exist in one workspace.
- [x] Backend regression tests pass (111).
- [x] Frontend tests pass (11) and production build succeeds.
- [x] Monitoring agent test suite passes (6) in an environment with its declared dependencies.
- [x] Root `.env.example` is present; startup does not require an `.env` or external AI key.
- [x] Demo records are fictional and labelled; demo access is documented as not production authentication.
- [x] Local secret-pattern inspection found no high-confidence key patterns.
- [ ] Run Docker Compose config/build/start and verify application routes and API. Rechecked for Phase 3/4 on November 30, 2026: `docker` is not installed/available, so none of those runtime checks could be run.
- [ ] Verify SQLite named-volume persistence across a normal container recreation.
- [ ] Verify real Wispr Flow dictation into the editable field on the recording device.
- [ ] Save a generated QR PNG and independently decode it against the visible destination URL.
- [ ] Review the final demonstration on the exact computer/network that will be used for judging.

## Submission deliverables

- [ ] Create and publish the public GitHub repository after reviewing and committing the local source. No remote repository exists and no files have been staged, committed or pushed by this work.
- [ ] Record and review a public or unlisted YouTube demonstration of no more than three minutes. Follow [the Demo Guide](DEMO_GUIDE.md); do not claim typed sample text was speech.
- [ ] Prepare the pitch deck PDF (30 pages maximum, 10 MB maximum) covering problem, solution, addressable market, third-party dependencies and cost, availability risks, and go-to-market strategy. Verify current third-party pricing from providers at deck preparation time; this project does not assert prices.
- [ ] Confirm the deck, video and public repository contain no real credentials, private institutional records or unsupported performance claims.
- [ ] Optional: decide whether to deploy publicly. This workspace has not been deployed; demo APIs are not production authentication and must not be exposed as-is.

## Docker manual verification

Use an installed Docker Engine/Desktop with Compose. The default frontend port binds to `127.0.0.1:8080` for local evaluation. Do not run `down -v` against any project data. For an isolated test, use a unique Compose project name to create a separate named volume:

```bash
docker compose -p labnexus-release-check config
docker compose -p labnexus-release-check build
docker compose -p labnexus-release-check up -d
docker compose -p labnexus-release-check ps
curl -fsS http://localhost:8080/api/health
curl -fsS http://localhost:8080/api/dashboard
```

Open `http://localhost:8080`, exercise a read-only voice interpretation and QR generation, then use `docker compose -p labnexus-release-check stop` followed by `docker compose -p labnexus-release-check up -d`. Confirm previously created isolated test data is still present. When finished, `docker compose -p labnexus-release-check down` removes test containers/network but keeps the named volume; only remove a test volume after positively identifying it as the disposable release-check volume. Never delete the existing development volume. The backend is internal to Compose; request API endpoints through `http://localhost:8080/api/...`. FastAPI `/docs` is not exposed in Docker.

For a meaningful persistence assertion, create one uniquely named demo fault through the UI while this isolated Compose project is running, record its returned ID, and confirm that same ID remains after the stop/start cycle. Do not use the primary development database or volume for this check.

The loopback bind should prevent access through the machine's LAN address. The backend's local-host mutation guard should reject a forwarded non-local Host value. Once the isolated Compose app is running, confirm the proxy behavior without creating a record:

```bash
curl -i -X POST http://localhost:8080/api/faults \
  -H 'Host: remote.example' \
  -H 'X-Demo-Actor-Id: 1' \
  -H 'Content-Type: application/json' \
  -d '{}'
```

Expect HTTP 403 with the `demo_mutations_local_only` error. Also confirm another device cannot connect to the host's Docker port while it remains bound to loopback. These checks have not been run in Codex because Docker is unavailable. Do not treat either mechanism as production authentication.

## Wispr Flow and QR manual verification

1. On the evaluation machine, focus the voice assistant's editable input, invoke the configured Wispr Flow shortcut, dictate the PC-23 MySQL example, and confirm the text is inserted and editable before interpretation.
2. Record this as the actual speech test only if Wispr Flow performed the transcription. If it fails, show manual input as a separate fallback and report the failure honestly.
3. Open a registered computer detail popup, generate a QR, use the UI download action to save its PNG, and scan it with an independent phone/camera or QR decoder. Compare decoded URL with the destination displayed in LabNexus. A `localhost` URL will not open the evaluator's computer from a phone; configure a reachable address for cross-device scanning.

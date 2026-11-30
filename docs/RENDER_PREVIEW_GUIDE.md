# Protected Render Preview

This is an optional, access-protected demonstration deployment. It is not production authentication or an institutional deployment. The image serves the React build and FastAPI from one Render Web Service. It uses a separate, fictional demo database and refuses demo mutations and real-device monitoring when `APP_ENV=production`.

## Render service configuration

Create a **Web Service** from the existing LabNexus GitHub repository after the team pushes the `deploy/render-preview` branch. Do not deploy the existing local Compose services for this preview.

| Setting | Value |
|---|---|
| Runtime | Docker |
| Branch | `deploy/render-preview` |
| Dockerfile Path | `./Dockerfile.render` |
| Docker Build Context Directory | `.` |
| Health Check Path | `/api/health` |
| Instance type | Free for a temporary preview, or a paid instance if persistent disks are later required |

Add these service environment variables in Render's dashboard. Generate a unique long password and keep it in Render's secret environment settings; do not add it to GitHub or browser variables.

| Variable | Value |
|---|---|
| `APP_ENV` | `production` |
| `DEMO_MODE` | `true` |
| `DATABASE_URL` | `sqlite:////app/data/labnexus.db` |
| `PREVIEW_AUTH_ENABLED` | `true` |
| `PREVIEW_AUTH_USERNAME` | A chosen non-secret username |
| `PREVIEW_AUTH_PASSWORD` | A strong, unique Render secret |
| `AI_PROVIDER` | `disabled` |
| `AI_FALLBACK_ENABLED` | `true` |

Do not set `MONITORING_OPERATOR_TOKEN`, `LABNEXUS_AGENT_TOKEN`, or `AI_API_KEY` for this preview. The backend explicitly disables real-device monitoring and demo writes in production mode even if monitoring credentials were accidentally configured. The single protected origin serves the frontend and API. Only `GET /api/health` is unauthenticated for the platform health check; frontend files, React deep links, API routes, and API documentation require HTTP Basic authentication. Credentials are checked by the backend and are not bundled into the JavaScript build.

Render supplies the service port and external URL. The container listens on `0.0.0.0:$PORT` (defaulting to 10000 for local container checks). If `APP_PUBLIC_BASE_URL` is omitted, QR destinations use Render's `RENDER_EXTERNAL_URL` value.

## Preview scope and data limits

- The service starts a new SQLite database and loads only clearly labelled fictional sample records.
- `APP_ENV=production` rejects demo mutations, including fault creation, repair verification and any other demo actor writes.
- Agent heartbeat/diagnostic ingestion and monitoring-operator status are disabled.
- AI provider calls are disabled; deterministic local voice interpretation and retrieval remain available.
- The database file is inside the container at `/app/data/labnexus.db`.
- Render Free web services use an ephemeral filesystem. Local SQLite changes can be lost after restart, redeploy, or instance spin-down; the free service can also spin down after inactivity. Do not use this service for persistent records. Use a paid persistent disk or a separately managed database only after a future architecture/security review.
- HTTP Basic authentication protects the preview audience but does not replace user accounts, role-based production authorization, or institutional security controls.
- Wispr Flow remains external dictation into the editable text field. The deployment does not claim a direct Wispr Flow API integration or guarantee that the viewer's device has Wispr Flow configured.

## Build and local checks

From the repository root, the preview image can be built locally without `.env` or external API credentials:

```bash
docker build -f Dockerfile.render -t labnexus-render-preview .
docker run --rm -p 10000:10000 \
  -e PREVIEW_AUTH_ENABLED=true \
  -e PREVIEW_AUTH_USERNAME=preview \
  -e PREVIEW_AUTH_PASSWORD='replace-with-a-local-test-secret' \
  labnexus-render-preview
```

Open <http://localhost:10000>; the browser prompts for the configured username and password. The public health check can be tested without credentials:

```bash
curl -i http://localhost:10000/api/health
curl -i http://localhost:10000/api/dashboard
curl -i -u 'preview:replace-with-a-local-test-secret' http://localhost:10000/api/dashboard
```

Do not use a real preview password in shell history or documentation. The ephemeral container invocation above discards its database when the container is removed.

## Safe branch publication and deployment

The branch is prepared locally and has not been pushed or deployed by Codex. After reviewing the branch and approving publication, the project team can push it to the existing GitHub repository, then select it in Render. No deployment was performed as part of this preparation.

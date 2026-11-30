# LabNexus Third-Party Dependencies

This inventory reflects declared project dependencies and current configuration. It does not quote vendor prices. Pricing, terms, availability and data-retention details can change; verify them directly with each provider before choosing a paid plan or preparing the pitch deck.

## Runtime and application dependencies

| Dependency | Role | Required for basic app? | Credentials / cost notes | Availability considerations |
|---|---|---:|---|---|
| Python | Backend and monitoring agent runtime | Yes, for local backend/agent | Open-source runtime; no service credential. | Install a compatible version and platform build; Docker image uses Python 3.12. |
| FastAPI, Uvicorn, SQLAlchemy, Pydantic, Pydantic Settings | Backend API, ASGI server, persistence and validation | Yes | Python packages declared in `backend/requirements.txt`; no separate service account. | PyPI/network access needed to install; package releases must remain compatible. |
| SQLite | Local MVP database | Yes | Bundled with Python in normal builds; no service credential or separate hosted database cost. | File storage must be writable and persisted. SQLite does not replace production migration/backup planning. |
| React, React DOM, React Router, Vite, Tailwind CSS and Vite plugins | Frontend and production build | Yes | npm dependencies pinned in `frontend/package.json` and lockfile; no account needed. | npm registry/network availability affects clean installation; Node must satisfy Vite's supported version. |
| qrcode and Pillow | QR PNG generation | Yes for QR feature | `qrcode[pil]` declared in backend requirements; no account. | Pillow native wheels/platform compatibility and dependency availability can affect installation. |
| psutil | Read-only system measurements in the independent lab agent | Yes for agent execution; not required by backend | Declared in `lab-agent/requirements.txt`; no account. | Requires installation in the agent environment and platform testing. Current Codex environment could not install it into that venv because package-index DNS failed. |
| HTTPX | Backend API tests and agent HTTP client | Test/agent dependency | Declared in relevant requirements; no service account. | Agent and backend environments intentionally have separate dependencies. |
| Nginx | Frontend container serving and same-origin API proxy | Docker deployment only | Base image/configuration; no credentials. | Docker image registry access and image availability required for clean builds. |
| Docker Engine and Compose | Central application container launch | Docker launch only | No application API key. Installation is an external system prerequisite. | The project team reports image builds, startup, API connectivity and volume persistence passed manually. Docker is unavailable in the current Codex environment, so Codex could not independently repeat those checks. |

## Optional external services and user applications

| Service/application | Role | Mandatory? | Credential / cost status | Availability and privacy notes |
|---|---|---:|---|---|
| Wispr Flow desktop app | Preferred external dictation into the focused editable text field | Preferred for spoken demo; not required for app startup | Requires user installation/configuration. Current product pricing is not asserted here; verify with Wispr Flow directly. No direct Wispr API/SDK is used. | The project team reports successful dictation and interpretation. Codex did not independently observe speech insertion. Dictation text is reviewed in LabNexus; LabNexus does not capture/store raw audio. |
| OpenAI Responses-compatible API | Optional structured intent extraction | No; deterministic `local_rules` fallback remains available | Backend-only key and configured model identifier required; account usage may be billable. Current pricing must be checked with the provider before use. | Network, account, model access and provider availability are required. Do not send institutional/private data without authorization and review current provider data terms. Live calls were not tested in this pass. |

## Configuration and policy

- No external API key is needed for basic startup, local deterministic interpretation, database-backed APIs, QR generation, or local tests.
- Keep AI keys in backend environment configuration only; never use `VITE_` variables for secrets.
- Do not claim Wispr Flow API integration, live AI operation, or pricing without verified access and current provider documentation.
- Source packages, base images and hosted APIs may change or become unavailable; pin dependencies/images and revalidate before release.
- This inventory is not a legal, licensing, procurement, or security audit. Review package licenses and vendor terms before public/organizational deployment.

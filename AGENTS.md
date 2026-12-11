# LabNexus Development Instructions

## Project identity and scope

- **LabNexus** is the only official project name. Do not use alternative project names in code, UI, documentation, repository metadata, or configuration.
- Read `PROJECT_CONTEXT.md` before making substantial changes and inspect the current implementation before editing.
- Implement only the requested phase. Preserve existing working functionality, avoid unrelated rewrites, and do not create placeholder features merely to fill directories.
- Keep architecture decisions aligned with the agreed product context. Explain any necessary deviation before or alongside the change.

## Development workflow

- Work incrementally through the development phases documented in `PROJECT_CONTEXT.md`.
- Prefer small, modular changes, clear names, and dependencies with a direct purpose.
- Use environment configuration for runtime settings and secrets. Keep `.env.example` safe and trackable; never commit real credentials.
- Update documentation when commands, configuration, behavior, or limitations change.
- Run relevant checks available in the environment. Report exact results, versions and blockers; distinguish tested from untested behavior.
- Do not claim an integration, feature, test, or deployment succeeded unless it was actually implemented and verified.
- Do not install system-level software, publish, push, deploy, or perform destructive operations without explicit authorization.

## Coding and architecture conventions

- Frontend: React with JavaScript, Vite, Tailwind CSS and React Router. Use reusable components and a centralized API service; never put backend secrets in browser code.
- Frontend design: preserve the approved light glassmorphism design using the LabNexus tokens in `frontend/src/index.css` (Deep Navy `#101B35`, Nexus Purple `#7957E8`, Electric Blue `#528DFF`, Soft Lavender `#E8E0FF`, Ice Blue `#DDEEFF`, Frosted White `#F8FAFF`), and keep the accessible charcoal-and-teal dark theme consistent across pages. Theme preference is controlled by the header toggle and `html[data-theme]`; retain the original light appearance, persistent preference, system-preference first visit, readable glass surfaces, non-backdrop-filter fallbacks, reduced-motion support and keyboard focus indicators. Dashboard data must come from APIs; never hardcode live-looking figures.
- Backend: FastAPI with Pydantic schemas/settings and SQLAlchemy. Keep configuration, database lifecycle, routes and business services separated as the codebase grows.
- Database: persistent SQLite for the MVP, with portable SQLAlchemy models. Enable SQLite foreign-key enforcement and use managed sessions/connections.
- Use REST APIs with request validation, meaningful HTTP status codes, and consistent, non-sensitive error responses.
- Keep health/readiness claims tied to actual checks. Missing, stale, unsupported or offline diagnostics must not be reported as healthy.

## Security, privacy and safety

- Apply least privilege and validate all external input.
- Keep provider credentials on the backend; missing optional provider settings must not prevent startup.
- Do not collect passwords, student files, unrelated sensitive data, or raw voice recordings by default.
- Do not automatically execute AI-generated commands or perform destructive repairs. Authorized humans retain control over repairs and verification.
- Only human-confirmed, verified repairs may become trusted knowledge. Keep source attribution and distinguish reported symptoms from diagnostic findings.
- Do not invent or reverse engineer Wispr Flow APIs, SDKs, credentials, or integrations.

## Wispr Flow and hackathon constraints

- Wispr Flow is the preferred dictation workflow: users focus an editable LabNexus text field, activate Wispr Flow through its supported device shortcut, dictate, and review the inserted text.
- Do not show a microphone control that implies unsupported direct Wispr Flow control. Alternative speech recognition requires an explicitly authorized future phase and clear provider labeling.
- The application must start without `.env` or external API keys, have a useful labeled local/demo mode where appropriate, and clearly label sample records and simulated information.
- The central application must support `docker compose up`; document setup, limitations, and optional integrations accurately.
- Never present deterministic fallback logic as live AI or sample data as real monitoring.
- Keep the voice text pipeline provider-independent. The optional AI adapter must use documented API contracts, strict structured output and application schema validation; keep secrets backend-only and default to no external provider.
- Voice interpretation is read-only. Use the existing fault/repair APIs only after a human reviews extracted fields and explicitly confirms an action. Repair verification stays a distinct evidence-backed action through the existing verification service.
- Never send retrieved campus records to an LLM unless a later phase explicitly authorizes that data flow. Do not log utterance content or provider credentials. State clearly when text is sent to a configured provider.
- Label interpretation as `live_ai` or `local_rules`; deterministic rules must never be described as AI. Declare Wispr Flow as an input method only when the user says it was used; example text must persist as manual input.
- Institutional memory recommendations must come only from active knowledge entries with complete verified-repair provenance. Keep ranking deterministic and explainable unless a later phase explicitly authorizes another retrieval provider; do not present ranking scores as probabilities. Missing, unknown, unsupported, or stale diagnostics are insufficient evidence. Same-computer history must not outweigh symptom incompatibility. Search is read-only and newly verified repairs must be queryable immediately through the existing database records.

## Testing and reporting

- Add or update focused tests for behavior being changed, and run relevant tests/builds when tools are available.
- Report actual commands and outcomes. If a tool or service is missing, state what could not be verified; do not imply that configuration validation equals runtime verification.
- Keep phase boundaries intact. Do not begin the next phase automatically.

## Phase 2.7 monitoring boundaries

- Run the lightweight agent only on authorized computers. It is read-only, uses fixed argument lists and timeouts, and never runs commands supplied by a user, LLM, or server.
- Agent credentials are per-computer, random, hashed at rest, and provisioned locally. Never add public self-registration or accept client-selected computer identity, demo flag, or data source.
- Keep real agent diagnostics (`agent`, non-demo) separate from sample diagnostics (`sample`, demo) and preserve the existing demo-only API boundary. Use the separately protected local pilot view for real records.
- Missing/stale/unsupported observations are not success. Determine offline from server heartbeats; require fresh CPU, RAM, disk and network results for healthy classification.
- The local monitoring operator's original token is used to create a persistent browser session; legacy local bearer access remains supported only for compatibility. Never persist the token in browser storage or logs. Browser monitoring access uses a random HttpOnly SameSite cookie backed by a hashed, expiring, revocable database session; keep it separate from per-device agent credentials. Protect cookie mutations with same-origin checks, disable browser sessions in hosted/production environments, preserve no-store diagnostic responses, and invalidate sessions when the operator credential changes.
- Do not claim physical Windows/Linux testing when only mocked checks exist. State exact actual host testing and Docker limitations.

## Phase 2.8 readiness, QR and analytics rules

- Use persisted examination profile requirements; do not keep a second hardcoded requirements list. Assessment is deterministic and read-only. Missing, unknown, unsupported, warning, failed and stale checks remain distinct; general health is not examination readiness.
- Preserve original sample timestamps. Demo assessment uses a documented sample freshness window and never refreshes sample evidence to manufacture readiness. Keep classifications exclusive and percentages based on all selected computers; an empty lab is 0%, not ready.
- Keep real agent records isolated behind the monitoring operator flow. Demo readiness, QR and analytics endpoints return demo data only.
- QR payloads contain only an application destination URL. Use the validated `APP_PUBLIC_BASE_URL` and existing computer route; QR is not authorization. Never encode credentials or trust arbitrary destination URLs.
- Analytics use complete database aggregates, define date windows/timezone and percentage denominators, and label recurrence as a possible relation rather than a confirmed root cause. Do not imply measured improvement or forecast outcomes without evidence.

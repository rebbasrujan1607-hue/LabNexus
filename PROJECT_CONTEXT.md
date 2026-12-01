# LabNexus Project Context

## Optional Render preview release boundary

The optional protected Render preview is isolated on local branch `deploy/render-preview`; the published `main` branch and existing Docker Compose setup remain unchanged. The preview uses one Docker Web Service to serve the existing React build and FastAPI application. Server-side HTTP Basic authentication protects all routes except the nonsensitive `GET /api/health` check. It runs with `APP_ENV=production`, which disables demo actor mutations and real-device monitoring; OpenAI is disabled. Its database contains fictional demo data only. A free Render filesystem is ephemeral, so this is a temporary preview and not a persistent institutional deployment. Deployment and branch publication require separate team action. See `docs/RENDER_PREVIEW_GUIDE.md`.

## Project identity

- **Official project name:** LabNexus
- **Full title:** LabNexus – AI-Powered Campus Lab Health Monitoring and Exam Readiness System
- **Team:** CodeFlow
- **Hackathon:** Wispr Flow × Scaler
- **Theme:** Inclusive Education
- **Tagline:** Detect. Diagnose. Resolve. Remember. Prevent.
- **Mission:** Uninterrupted practical education for every student.
- **Submission deadline:** November 30, 2026, 11:59 PM IST

LabNexus is an educational accessibility and academic continuity platform, not merely an IT maintenance application.

## Problem statement

Computer laboratory sessions and practical examinations in educational institutions are disrupted by software failures, missing applications, configuration problems, network issues and recurring computer faults. Troubleshooting is often manual, previous repairs are poorly documented, and repeated work wastes academic time. Manual reporting also adds effort and language barriers. There is no unified, accessible system to detect, document, retrieve, resolve and prevent recurring lab faults.

Examples include MySQL login/service problems, missing AutoCAD or Jupyter, unavailable Python packages, Java/PATH configuration, and operating system, display or network faults. Do not claim measurable improvements without testing or validation.

## Inclusive Education theme and users

LabNexus aims to improve equitable access to functional lab computers, reduce practical-learning disruption, support examination readiness and regional-language reporting, make institutional repair knowledge accessible, and use educational infrastructure effectively.

- **Lab assistants:** monitor health, report and resolve faults, retrieve prior solutions, document and verify repairs, prepare labs for exams.
- **Faculty:** report issues, retrieve verified solutions, check computer status/history and readiness, escalate unresolved faults.
- **Administrators:** review lab performance, recurring issues, readiness and maintenance needs.
- **Students:** beneficiaries of more reliable practical access; no dedicated student portal is required for the MVP.

## Six core product modules

1. **Voice-first intelligent assistant:** editable transcribed text, intent recognition, structured extraction, confirmation, fault reporting, solution retrieval, repair documentation, status and readiness queries. Initial intents: `REPORT_FAULT`, `FIND_SOLUTION`, `LOG_REPAIR`, `CHECK_PC_STATUS`, `CHECK_EXAM_READINESS`.
2. **Automatic PC health monitoring:** separate, lightweight Python agents on authorized physical lab PCs report supported read-only OS, CPU, RAM, disk, network, software, MySQL, Python, Java/JDK, Jupyter/package and heartbeat checks. Offline must never mean healthy.
3. **AI-powered institutional memory:** retrieve PC-specific history and similar cross-PC issues; recommend verified repairs with sources; store a repair as trusted knowledge only after human confirmation and verification. Never fabricate history or claim generated suggestions are verified. Escalate when no relevant record exists.
4. **QR-based computer identification:** unique QR links to authorized computer details. Do not encode secrets or private system information in QR codes.
5. **Automated examination readiness:** rule-based profiles for DBMS, Java, Python, Machine Learning, Web Development and Online Examination. Use actual diagnostics; missing, stale or unsupported checks are unknown/unchecked. Show counts, readiness percentage and failed requirements.
6. **Recurring fault analytics:** compute trends from actual database records and clearly label prototype sample data.

## Primary voice-first workflow

1. Faculty or a lab assistant opens LabNexus, focuses an editable text field, activates Wispr Flow using its supported shortcut and dictates a fault (for example, “PC-23 lo MySQL open avvatledu. Previous solution emaina undha?”).
2. Wispr Flow inserts text. The user reviews and edits it.
3. The backend processes the text, identifies compatible intent(s), extracts computer/application/symptom/problem details and asks for clarification if required information is ambiguous or missing.
4. LabNexus retrieves relevant verified repairs with source computer and applicability clearly shown. Reported symptoms must not be mistaken for verified diagnostic facts.
5. The user confirms before the fault is registered.
6. An authorized person applies a suitable repair and tests it.
7. The assistant dictates repair and verification details. The user reviews and confirms; only then is the repair stored as verified institutional knowledge and computer history updated.

## Wispr Flow integration strategy

Initial integration uses external Wispr Flow dictation into a prominent, accessible and editable LabNexus input field. The frontend then sends text to a provider-independent backend pipeline. English, Telugu and Telugu-English recognition must be tested before claiming language coverage.

Direct Wispr Flow API/SDK availability is unconfirmed. Implement direct integration only with official documentation or authorized access; never invent endpoints, SDK methods, authentication or private APIs. An optional alternative speech recognizer may be considered in the appropriate phase, must be clearly identified, and must not silently replace Wispr Flow. Manual editable text remains available for accessibility and correction, not as a replacement for the preferred voice-first workflow. Do not store raw voice recordings by default.

## Technology stack

- Frontend: React, Vite, JavaScript, Tailwind CSS, React Router; Chart.js for analytics when that module is reached.
- Frontend visual identity (Phase 2.4): premium professional glassmorphism using Deep Navy `#101B35`, Nexus Purple `#7957E8`, Electric Blue `#528DFF`, Soft Lavender `#E8E0FF`, Ice Blue `#DDEEFF`, and Frosted White `#F8FAFF`. Use restrained blur, translucent borders, soft layered shadows, readable high-contrast forms/tables, responsive floating navigation, reduced-motion support, and accessible status labels. Keep a solid-surface fallback when backdrop blur is unavailable. The voice orb is decorative and must not indicate recording/listening.
- Backend: Python, FastAPI, SQLAlchemy, Pydantic and Pydantic Settings; REST APIs.
- Database: persistent SQLite for the MVP, using portable SQLAlchemy models for possible PostgreSQL/MySQL migration.
- Phase 2.2 database foundation: eight ORM models share one declarative base, UTC timestamp type, existing configured engine and session factory. Startup creates missing tables with `metadata.create_all`; this does not migrate existing schemas. SQLite-specific triggers enforce verified-knowledge provenance, demo/real label consistency and append-only diagnostics.
- Demo evaluation mode defaults on through `DEMO_MODE=true`; it seeds a transactionally inserted fictional sample set once. Set `DEMO_MODE=false` for a fresh institutional database. Existing demo rows are retained, never silently removed.
- Voice: Wispr Flow dictation first; optional configurable STT only when implemented and labeled.
- AI: configurable LLM provider for intent/extraction, validated structured output; graceful missing-key handling.
- Retrieval: database keyword/relevance search first, semantic search as a later enhancement.
- Agent: Python, psutil and supported platform-specific read-only checks.
- Additional: QR code library, Docker, Docker Compose, Git and GitHub.

Avoid unnecessary infrastructure and paid services. Any paid dependency should have its purpose, cost implications and alternatives explained.

## System architecture

React frontend → FastAPI REST API → validated intent/extraction and business rules → verified knowledge retrieval or confirmed database operation → SQLite persistence → frontend response. External dictation (Wispr Flow) provides editable text input. Separate authenticated monitoring agents report diagnostics and heartbeats from authorized physical machines. Docker Compose runs the central application; it cannot directly inspect all physical lab computers. Examination readiness uses deterministic rules, not generative AI.

## MVP priorities

- **P0:** Wispr Flow-compatible input and real dictation demo; editable transcription; AI intent and structured extraction; fault reporting; computer-specific repair history; cross-computer verified-solution retrieval; voice repair documentation; human review/verification; persistent DB; dashboard; Docker Compose.
- **P1:** read-only PC monitoring, subject-specific exam readiness, individual diagnostics.
- **P2:** QR identification, database-derived recurring analytics, semantic retrieval, more languages, stronger role authentication.
- **Future:** failure prediction, authorized automated repairs, software installation, institutional integrations, multi-institution deployment.

## Functional requirements

- Five initial assistant intents listed above; extract intent, computer/lab, application, symptoms, repair, verification, fault reference and requested status where available.
- Clarify rather than invent missing/ambiguous fields; users review and correct extraction before writes.
- Persistent entities implemented in Phase 2.2: users, laboratories, computers, faults, repairs, knowledge entries, diagnostics and examination profiles, with keys, relationships, constraints, indexes, UTC timestamps and status validation. See `docs/DATABASE_SCHEMA.md` for the exact schema.
- Proposed API surface includes `/api/health`, dashboard, labs, computers/details, voice interpret, faults, solution search, repairs, knowledge, diagnostics, exam readiness and analytics. Refine contracts by phase.
- Pages planned: login or explicitly labeled demo role selector, dashboard, assistant, labs, computers/details, faults, repair history, knowledge base, exam readiness, analytics and settings. No misleading controls or hardcoded real-looking analytics.

## Security, privacy and reliability

Validate API requests, keep secrets in backend environment variables, protect privileged operations, and do not expose private data to external AI unnecessarily. Do not collect passwords, personal student files or unrelated sensitive data. Never execute AI-generated commands or perform destructive repairs automatically. Only authorized humans apply and verify repairs. Preserve accurate history, distinguish diagnostic findings from reported symptoms, and represent offline/missing/stale data accurately.

## Hackathon and submission requirements

- Core workflow must be voice-first and at least one meaningful end-to-end workflow must work.
- Public-repository-suitable source; central application starts with `docker compose up`.
- Main screen starts without `.env` or real API keys. Include `.env.example`; never commit secrets. Missing external keys show a clear configuration state rather than crashing.
- README setup instructions, clearly identified sample data, and no presentation of simulated diagnostics/sample records as real.
- Optional public deployment only with authorization and appropriate data protections.
- Submission deliverables: public GitHub repository, public/unlisted YouTube demo ≤3 minutes, pitch deck PDF ≤30 pages and ≤10 MB, optional deployed URL. Deck covers problem, solution, addressable market, third-party dependencies, costs, availability risks and go-to-market strategy.

## Development phases

- **2.1 Project foundation and environment:** inspect workspace/tools, structure, persistent instructions, frontend/backend, SQLite foundation, health route, API connectivity, Docker and safe configuration.
- **2.2 Database models and seed data:** relational models, initialization, clearly labeled sample records.
- **2.3 Backend APIs:** routes, schemas, validation, business rules, error handling and backend tests.
- **2.4 Frontend/UI:** navigation, dashboard, lab/computer/fault/repair pages and central assistant.
- **2.5 Wispr Flow and AI:** dictation compatibility, text pipeline, LLM extraction, confirmation, language evaluation and authorized direct integration assessment.
- **2.6 Knowledge base/retrieval:** PC history, cross-computer matches, source attribution and verified repair storage.
- **2.7 Monitoring agent:** implemented as an independent read-only Python agent, authenticated heartbeat/diagnostic ingestion, hashed per-computer credentials, and a separately protected local monitoring pilot view. Actual host/platform and Docker verification is reported separately.
- **2.8 Readiness, QR and analytics:** deterministic stored-diagnostic assessment, configured computer QR destinations and demo-scoped database analytics.
- **2.9 Integration:** connect frontend/backend/database/AI/agents and verify voice workflows.
- **2.10 Testing and optimization:** user journeys, persistence, missing keys, ambiguous input, diagnostic accuracy, clean Docker startup, fixes and documentation.

### Phase 2.3 implementation decisions

- Product REST APIs implemented in Phase 2.3 are deliberately scoped to fictional demo rows. `DEMO_MODE=false` disables product data APIs until real authentication and authorization are available.
- The `X-Demo-Actor-Id` header selects an active demo role for local mutation demonstrations only. It is not authentication; mutations also require a local host and non-production `APP_ENV`. Do not expose demo mutations remotely.
- Repair verification, fault resolution and knowledge entry creation run as one request transaction. Only completely evidenced verified repairs are returned as trusted knowledge.
- Phase 2.3 includes demo-scoped read-only diagnostic APIs. Phase 2.7 agent ingestion stores real `agent`/non-demo records and exposes them only through a separately protected local monitoring pilot; it does not widen demo APIs. Phase 2.8 readiness and analytics are demo-scoped and never expose real pilot data.
- API contracts and limitations are documented in `docs/API_REFERENCE.md`. Automated backend API coverage uses isolated temporary SQLite databases.

### Phase 2.4 frontend decisions

- The frontend uses a responsive glassmorphism workspace shell with real data from the Phase 2.3 REST APIs. Dashboard counts and chart proportions are derived from the response; demo/sample provenance is shown in the UI.
- Implemented views include overview, external Wispr Flow dictation workspace, laboratories, computers/details, fault reports, repairs, verified knowledge, examination readiness, fault analytics, monitoring pilot, and settings/demo actor selection. The ComputersPage details popup includes QR generation, preview, destination and PNG download for eligible demo computers.
- Phase 2.4 initially provided editable text for external Wispr Flow insertion without interpretation. Phase 2.5 adds text interpretation and confirmation-gated intent actions; the page still does not claim active audio capture or control Wispr Flow.
- The readiness page evaluates stored sample checks through `/api/exam-readiness/check`; this is not an active physical computer test. Voice readiness invokes the same deterministic service and asks for missing lab context. Analytics are database-derived and demo-labeled.

### Phase 2.5 voice and AI decisions

- Wispr Flow is still external dictation into an editable text field. No direct Wispr Flow API/SDK, browser microphone, audio upload, or audio storage is implemented. A user-declared input source is not proof that Wispr Flow inserted the text; example text is persisted as manual input.
- `GET /api/voice/status` and read-only `POST /api/voice/interpret` expose provider availability and voice interpretation. Supported intents are REPORT_FAULT, FIND_SOLUTION, LOG_REPAIR, VERIFY_REPAIR, CHECK_PC_STATUS, and CHECK_EXAM_READINESS. Response categories are action, clarification, greeting, help, unsupported, and unsafe_action. Structured provider output is validated and cannot promote text beyond locally supported action evidence; computer IDs, fault matching, diagnostic summaries, verified KB retrieval, and examination profile lookup are derived from demo database records. Ambiguous PC codes require lab context.

### Phase 2.7 monitoring decisions

- The independent `lab-agent/` runner performs bounded read-only checks with `psutil`, fixed subprocess argument lists, and timeouts. It is not a Compose service and does not discover devices or execute remote commands.
- Monitoring credentials bind to one explicitly provisioned real computer. Only a hash is stored in additive `agent_credentials`; no self-registration endpoint exists. SQLite triggers prevent associating a credential with a demo computer.
- The local `/monitoring` experience keeps device registration separate from diagnostic authorization. `GET /api/monitoring/devices` lists a minimal allowlist from persistent real computer/agent-credential relationships, including offline and never-connected devices, without diagnostic content or credential fields. It is local-only, disabled outside development/test, checks both local host and peer address, and relies on the Compose frontend's loopback-only binding; it is not production authentication. First detail access verifies the operator token through a same-origin endpoint, then stores only a hash of a random session identifier and a credential-version fingerprint in the additive `monitoring_operator_sessions` table. The browser receives a seven-day default host-only HttpOnly SameSite=Strict cookie. Device selection, Back navigation, page navigation, browser refresh and backend restart retain a valid session; explicit logout, expiry or operator-token rotation invalidates it. The status endpoint still filters to the selected internal computer ID, disables cache, and preserves legacy local bearer access. Agent tokens remain unrelated and agent ingestion behavior is unchanged.
- Ingestion assigns computer identity, `data_source=agent`, non-demo provenance and receipt timestamps server-side. The protected operator pilot endpoint and `/monitoring` UI are separate from the demo-scoped dashboard/computer/diagnostic/voice APIs.
- Health status uses fresh CPU, RAM, disk and configured network checks; network failure is critical, other fresh warnings/failures require attention, missing/unknown/stale required checks stay unchecked, and heartbeat timeout marks offline. Exam readiness is a separate subject-specific evaluation over stored diagnostics.
- Monitoring resource visuals use optional structured agent metadata with exact utilization thresholds and raw psutil byte measurements. CPU/RAM and root-volume storage use matching radial gauges plus a full-width storage bar; heartbeat connection state remains distinct from overall health. An additive nullable SQLite JSON column preserves old diagnostic rows. The frontend uses 70% as its visual Elevated boundary and the agent's warning threshold (defaults 85% CPU/RAM and 90% storage) for High; it never recalculates backend health. Legacy agent payloads remain accepted, and missing or stale readings are neutral rather than fabricated.
- Latest monitoring-session release report (December 1, 2026): Codex independently ran 134 backend, 32 frontend, and 7 agent tests (173 total), frontend production build, Python compilation, and whitespace checks. Session verification covers hashed identifiers, HttpOnly cookies, CSRF/origin checks, logout, expiry, token rotation, cross-device reuse, agent/session separation and additive SQLite compatibility. The project team previously reported manual Docker and real MacBook checks; Codex did not independently verify Docker runtime or the new browser session with real hardware in this pass. See `docs/FINAL_TEST_REPORT.md` for attribution and remaining limitations.
- A local macOS dry-run and end-to-end authenticated ingestion were tested with a disposable SQLite database. The project team reports Docker build/startup/API connectivity/persistence passed manually; Codex could not independently rerun Docker. Windows/Linux physical tests and public/production authentication are not complete.
- The default fallback is a deliberately limited deterministic rule set labeled `local_rules`, never live AI. Optional OpenAI Responses API extraction uses strict JSON Schema Structured Outputs, is disabled by default, has no model/key default, uses `store: false`, and only receives the current utterance plus a short prior user utterance when supplied. Retrieved institutional records are not sent to the provider. Costs/data handling are controlled by the provider account; actual provider calls remain unverified until configured.
- Voice interpretation does not write data. The reviewed UI calls existing fault/repair APIs after explicit confirmation and an active local demo actor. Repair creation remains unverified; human verification with evidence is a separate step. Existing backend transaction logic resolves the fault and creates provenance-linked knowledge only for verified outcome.
- Status and exam interpretations use actual recorded sample data. Readiness is computed deterministically from the stored profile and lab context; Java profile queries without a resolvable lab ask for clarification. Only selected English and example Telugu-English transliterated phrases are handled by fallback rules; this is not a general multilingual accuracy claim.

### Phase 2.8 implementation decisions

- The readiness endpoint is `POST /api/exam-readiness/check`; it uses stored `required_checks`, latest sample diagnostics, the explicit 86400-second demo freshness default, exclusive status precedence, and a denominator that includes every selected computer. It is read-only and demo-only; no real monitoring pilot assessment endpoint was added.
- `APP_PUBLIC_BASE_URL` is the validated QR target base; default local destinations use the existing `/computers/{internal_id}` route. QR payloads carry no sensitive records or authorization.
- `GET /api/analytics` returns bounded demo-only aggregates with UTC report-date windows, current unresolved counts, current repair-status denominator, validated resolution durations and possible-recurrence labels. Recurrence does not prove shared causes.
- The project root virtual environment now has `qrcode[pil]` installed. Actual PNG generation, encoded destination, popup rendering and scrolling were verified in the running browser. The project team later reported QR download and independent scanning passed; see `docs/FINAL_TEST_REPORT.md` and `docs/QR_IDENTIFICATION_GUIDE.md`.

### Phase 2.9 integration checkpoint

- The browser loaded API-backed computer inventory and rendered PC-23's diagnostic and QR details. The external-dictation voice workspace interpreted the sample PC-23 MySQL request using the labeled local-rules fallback and returned verified historical repairs from other computers with source links. This was a read-only browser check; it did not create or resolve a fault.
- Latest Codex verification (November 30, 2026): 118 backend tests, 15 frontend tests, 6 monitoring-agent tests, and the frontend production build passed. The project team reports successful Docker startup/API connectivity/database persistence and actual Wispr Flow dictation/interpretation. Codex cannot independently rerun Docker in the current environment because `docker` is unavailable; live OpenAI calls remain unverified.
- Phase 3.5.1 voice-safety correction: unrecognized text no longer defaults to `REPORT_FAULT`. Voice responses distinguish action, clarification, greeting, help, unsupported and unsafe-action outcomes. Deterministic safety classification gates optional AI output; only locally evidenced action intents are eligible for review controls. Verification requests remain separate from repair logging and never verify a repair through interpretation. Regression coverage includes the reported greetings/automatic-control requests, supported English/Telugu-English requests, unknown PCs, blank input, provider mismatch and read-only mutation checks.
- Phase 2.10/3.6 release checkpoint: latest regressions passed (118 backend, 15 frontend, 6 agent) and the production build passed. A tracked-file secret-pattern scan found no matches. The project team reports manual Docker/persistence, Wispr Flow, simulated repair workflow and QR download/scan checks passed. Codex did not independently repeat those container/browser/device checks. Live OpenAI and Windows/Linux physical agent checks remain open. See `docs/FINAL_TEST_REPORT.md` and `docs/SUBMISSION_CHECKLIST.md`.
- The root environment's system Python lacks the monitoring agent's `psutil`; the agent suite passed when run with the configured Anaconda Python that has the dependency. Use the environment from `lab-agent/requirements.txt` for agent development.
- Configuration uses optional `AI_PROVIDER`, `AI_API_KEY`, `AI_MODEL`, `AI_BASE_URL`, `AI_TIMEOUT_SECONDS`, and `AI_FALLBACK_ENABLED`. Missing credentials do not block startup. See `docs/VOICE_AI_GUIDE.md` and `docs/API_REFERENCE.md`.

### Optional Vercel preview preparation

- The `deploy/vercel-preview` branch has been updated by merging the latest published `main` release while preserving its Vercel-specific configuration; neither `main` nor `deploy/render-preview` is modified by that branch update. Root `main.py` exposes the existing FastAPI app as a Python Function, and Vercel builds the Vite frontend into `frontend/dist`. Requests, including assets and React Router paths, remain inside FastAPI; static CDN promotion is disabled because static promotion can bypass application middleware. Server-side Basic Auth protects all preview routes except `GET /api/health`.
- Hosted configuration requires production mode, fictional demo data, preview credentials, and SQLite under `/tmp`. Database initialization and fictional seed loading run through FastAPI lifespan; a process-local lock serializes concurrent initialization in a reused runtime. Each serverless instance has isolated ephemeral storage, so this is not durable storage or an institutional deployment.
- In production mode, demo mutations, real monitoring, agent ingestion, and external AI requests are disabled. Vercel's system `VERCEL_URL` is used for QR destinations unless server-side `APP_PUBLIC_BASE_URL` is configured. No local database or monitoring credentials are included in the deployment package.
- The project team reports that the Vercel project `binary-brains16/labnexus` is live at `https://labnexus.vercel.app`, but the current deployment returns `FUNCTION_INVOCATION_FAILED` because the Python Function cannot import FastAPI. The local `deploy/vercel-preview` correction declares runtime dependencies in root `pyproject.toml`, removes the npm-only install override, and moves frontend `npm ci` into the Vite build command. The correction is not considered live until pushed, redeployed, and verified.
- Locally, the updated branch passed 148 backend, 32 frontend, and 7 monitoring-agent tests (187 total), the frontend production build, and Python compilation. Vercel CLI 68.0.0 could not reach Vercel's API from the current environment, and Python 3.12 is unavailable locally; function bundle packaging and live health/auth are still unverified. See `docs/FINAL_TEST_REPORT.md` and `docs/VERCEL_PREVIEW_GUIDE.md`.

### Phase 2.6 institutional memory and retrieval decisions

- Reuse the existing knowledge, repair, fault, computer, laboratory and diagnostic tables. The shared `solution_retrieval` service is called by read-only `POST /api/solutions/search` and the voice FIND_SOLUTION/combined REPORT_FAULT pipeline. Search has no LLM, embedding, or external service dependency; successful verified repair transactions are searchable on the next request without a separate index.
- Search currently remains demo-scoped and only returns active entries with complete verified repair/source provenance. Ranking uses Unicode/case normalization, curated technical aliases and symptom concepts, exact application matching, token overlap, lightweight fuzzy matching, relevant computer/lab history, and modest recency. Incompatible failure types can be excluded. Categories are ordinal (`strong_match`, `related_issue`, `limited_match`), not success probabilities. Exact scoring and cutoffs are in `docs/KNOWLEDGE_RETRIEVAL_GUIDE.md`.
- Recommendations include source entry/fault/repair/computer/lab, verifier and evidence, matching explanation, source location and diagnostic compatibility. Missing, unknown, unsupported or >24-hour-old relevant checks are insufficient; fresh relevant pass/fail records may conflict/support only where mapped to the historical repair subject. They remain advisory.
- Voice fault review separates unresolved possible duplicates from similar resolved recurrence history. Neither auto-merges faults nor claims identical root cause. Knowledge UI supports natural-language query and application/lab filters, ranked result cards, expandable provenance routes, and honest no-result states using the approved glass design.
- Candidate retrieval is currently capped at 500 active demo entries and results at 20. Phrase coverage is curated, not a broad multilingual semantic claim. No production authentication or real-data search is available. See the retrieval guide for security, performance, manual evaluation and limitations.

## Development rules

For each phase inspect existing files, read this context and `AGENTS.md`, understand dependencies, implement only the requested scope, preserve working behavior, use modular maintainable code, avoid unnecessary dependencies, implement real functionality, run relevant verification, update documentation, report changed files and exact results, and clearly identify blockers and untested behavior. Do not silently alter architecture, expose secrets, push code or deploy without explicit permission. Use **LabNexus** as the only project name.

# LabNexus API Reference

Base URL for local development: `http://localhost:8000`. OpenAPI UI: `http://localhost:8000/docs`.

## Scope and access model

Phase 2.3 exposes the fictional demonstration dataset only. Read endpoints require `DEMO_MODE=true` and return demo rows only. Mutations additionally require an active demo user in `X-Demo-Actor-Id`, an allowed role, a local request host, and an environment other than `production`/`prod`. Find actor IDs through `GET /api/users`. This header is a demo role selector, not authentication; never expose this mode publicly. With demo mode disabled, product data endpoints return 403 until proper authentication and institutional data authorization are implemented. `GET /api/health` remains available.

Clients cannot assign demo provenance, verification users/timestamps, resolution timestamps, or trusted knowledge directly. `input_method="wispr_flow_dictation"` is a declared input workflow; text insertion alone does not prove Wispr Flow was used. Demo-facing diagnostic endpoints remain read-only. The separate authenticated agent ingestion endpoints are documented below.

## Common conventions

Paginated endpoints return `{"items": [...], "total": 0, "limit": 20, "offset": 0}`. Defaults are `limit=20`, `offset=0`; maximum `limit=100`. Ordering is deterministic. Errors use `{"error":{"code":"...","message":"...","details":[]}}` (details omitted when not relevant). Typical statuses: 201 create; 403 access boundary; 404 missing resource; 409 conflicting state or integrity rule; 422 invalid request; 503 database unavailable. Internal database details and stack traces are not returned.

## Endpoints

| Method | Endpoint | Purpose / query parameters |
|---|---|---|
| GET | `/api/health` | Actual database connectivity check; preserves Phase 2.1 response. |
| GET | `/api/users` | Demo actors. Filters: `role`, `active`, `limit`, `offset`. |
| GET | `/api/dashboard` | Database-derived demo totals and recent activity. Optional `lab_id`. |
| GET | `/api/labs` | Demo labs; optional `search`, `limit`, `offset`. |
| GET | `/api/labs/{lab_id}` | Lab details and computer status counts. |
| GET | `/api/computers` | Filters: `lab_id`, `status`, `search` (PC code), `limit`, `offset`. |
| GET | `/api/computers/{computer_id}` | Computer, lab, active fault count and latest available diagnostic summaries. |
| GET | `/api/computers/{computer_id}/qr-code` | Generates a demo QR PNG data URL for the configured frontend computer-details URL. |
| GET | `/api/computers/{computer_id}/history` | Paginated fault history with repair attempts and provenance. |
| GET | `/api/computers/{computer_id}/diagnostics` | Diagnostic history; `latest_only` (default true), `check_name`, `result`, pagination. |
| GET | `/api/faults` | Filters: `lab_id`, `computer_id`, `application`, `status`, `severity`, `search`, pagination. |
| POST | `/api/faults` | Create a demo fault; actor role: admin, faculty, lab assistant. |
| GET | `/api/faults/{fault_id}` | Demo fault detail. |
| PATCH | `/api/faults/{fault_id}/status` | Change permitted non-resolved status; actor role: admin or lab assistant. Body: `{"status":"in_progress"}`. |
| GET | `/api/repairs` | Filters: `fault_id`, `lab_id`, `verification_status`, pagination. |
| POST | `/api/repairs` | Create unverified attempt; actor role: admin or lab assistant. |
| GET | `/api/repairs/{repair_id}` | Demo repair attempt detail. |
| POST | `/api/repairs/{repair_id}/verify` | Finalize a repair attempt; actor role: admin or lab assistant. |
| GET | `/api/knowledge-base` | Active knowledge backed by fully evidenced verified demo repair. Filters: `application`, `search`, `lab_id`, pagination. |
| GET | `/api/knowledge-base/{solution_id}` | One eligible verified demo solution, including source attribution. |
| POST | `/api/solutions/search` | Read-only deterministic ranking over active verified demo repair knowledge. Bounded request body: `query`, `application`, `reported_symptoms`, optional `computer_id`, `laboratory_id`, `fault_id`, and `limit` (1–20). |
| GET | `/api/diagnostics` | Read-only diagnostic records; filters: `computer_id`, `lab_id`, `check_name`, `result`, `data_source`, `latest_only`, pagination. |
| GET | `/api/diagnostics/{diagnostic_id}` | One demo diagnostic record. |
| GET | `/api/exam-profiles` | Demo profiles; `active_only` (default true), pagination. |
| GET | `/api/exam-profiles/{profile_id}` | One demo examination profile and required checks. |
| POST | `/api/exam-readiness/check` | Read-only deterministic assessment of a demo profile against current stored sample diagnostics. Body: `profile_id`, `lab_id`, optional non-empty `computer_ids`. |
| GET | `/api/analytics` | Read-only database-derived demo analytics. Filters: `lab_id`, `period=7d|30d|all`, optional `start_date`, `end_date` (UTC calendar days). |
| GET | `/api/voice/status` | Reports optional AI configuration and external Wispr Flow dictation status; never reveals credentials. |
| POST | `/api/voice/interpret` | Schema-validates intent extraction, resolves demo entities and retrieves fault, repair, PC or examination readiness context; read-only and requires `DEMO_MODE=true`. |

### Phase 2.8 examples

```http
POST /api/exam-readiness/check
Content-Type: application/json
```

```json
{"profile_id":1,"lab_id":1}
```

The response includes profile and lab, sample scope, assessment timestamp, exclusive readiness counts, percentage, per-computer required checks and explanations. It does not create diagnostics or update computer health. See `docs/EXAM_READINESS_GUIDE.md`.

```http
GET /api/analytics?period=30d&lab_id=1
```

The response separates faults reported and repair attempts created during the range from current unresolved fault counts. Resolution summaries include only valid resolved timestamps. All records returned by these product analytics are explicitly demo data.

```http
GET /api/computers/23/qr-code
```

The response provides `computer_id`, `pc_code`, laboratory, `destination_url`, a PNG `qr_code_data_url`, and `is_demo`. The destination is `${APP_PUBLIC_BASE_URL}/computers/{internal_id}`. QR codes identify a page and do not authorize access.

## Request examples

Use `GET /api/users` to select a demo actor. Requests below assume the returned local demo actor ID is `2` and that the referenced records exist in the demo database.

```http
POST /api/faults
Content-Type: application/json
X-Demo-Actor-Id: 2
```

```json
{
  "computer_id": 23,
  "application": "MySQL",
  "title": "MySQL fails to open",
  "description": "The MySQL terminal closes unexpectedly.",
  "reported_symptoms": "Terminal closes after attempting to log in.",
  "severity": "unknown",
  "input_method": "manual"
}
```

`computer_id` is an internal database ID, not a promise that the row is PC-23. Resolve human-readable PC codes with `GET /api/computers?search=PC-23` and use its lab context if codes overlap between labs.

```http
POST /api/repairs
Content-Type: application/json
X-Demo-Actor-Id: 2
```

```json
{
  "fault_id": 1,
  "repair_description": "Restarted the MySQL service and tested a database connection.",
  "input_method": "manual"
}
```

The new attempt is always `unverified`, regardless of any supplied fields (protected fields are rejected as unexpected).

```http
POST /api/repairs/1/verify
Content-Type: application/json
X-Demo-Actor-Id: 2
```

```json
{
  "outcome": "verified",
  "verification_details": "A database connection and test query both succeeded.",
  "confirmed": true
}
```

The server timestamps verification, attributes the verifier, resolves the associated fault and creates one knowledge entry in the same transaction. `outcome` may instead be `failed`; then the fault remains unresolved and no knowledge is created. Repeated finalization returns 409.

## Status and transaction rules

- Fault transitions: `open → in_progress` or `escalated`; `in_progress → escalated`; `escalated → in_progress`. `resolved` is terminal. Direct transition to resolved is rejected; successful repair verification resolves the fault.
- New repair attempts start unverified. Verification requires `confirmed: true` and non-empty verification evidence.
- Verification is final (`verified` or `failed`). Verified repair, fault resolution and knowledge entry creation share the request transaction. A transaction error rolls back all related changes.
- Knowledge is returned only when its active/demo labels agree with the related repair, fault and computer, and the repair has verified status, verification details, timestamp and verifier.
- Diagnostic rows are read-only through this API and retain their recorded source (`sample`, `manual`, or `agent`). Missing checks are not treated as passes.

## Example response shapes

Actual values depend on the current database and demo seed. These abbreviated shapes are illustrative of the tested response schemas:

```json
{"total_laboratories":3,"total_computers":60,"healthy_computers":0,"computers_requiring_attention":0,"critical_computers":0,"offline_computers":0,"unchecked_computers":0,"open_faults":0,"in_progress_faults":0,"escalated_faults":0,"resolved_faults":0,"verified_repairs":0,"knowledge_base_entries":0,"recent_faults":[],"recent_repair_activity":[],"is_demo":true,"data_scope":"demo"}
```

```json
{"id":23,"lab_id":1,"pc_code":"PC-23","hostname":null,"operating_system":null,"status":"attention","last_seen_at":null,"is_demo":true,"lab":{"id":1,"lab_code":"DBMS-LAB","name":"DBMS Laboratory","location":"...","is_demo":true},"active_fault_count":1,"diagnostic_summaries":[]}
```

The numeric IDs and abbreviated lab fields above are examples only; query the running API for current records.

## Security limitations and next integration steps

There is no production authentication, authorization identity, or real-data API in this phase. The demo actor header is client-selectable and is safe only for local fictional evaluation data. Local-host checks and production environment checks are additional guardrails, not a substitute for authentication. Before deployment, add real authentication/authorization, tenant/lab scoping, rate limits, trusted proxy/host configuration, and security review. No Wispr Flow API or SDK is used; Wispr Flow remains external dictation into the editable field.

### Voice API details

`GET /api/voice/status` returns `provider` (`openai` only when the provider, key and model are configured; otherwise `local_rules`), `configured`, `fallback_enabled`, `wispr_flow: "external_dictation_only"`, and a human-readable message. The message can indicate that a configured provider receives text; no secret value is exposed.

`POST /api/voice/interpret` accepts text (1–3000 characters), a declared `input_method` (`wispr_flow_dictation`, `manual`, `other_voice`, or `example`), and optional demo `laboratory_id`, `computer_id`, `fault_id`, and a short previous user utterance. Example request:

```json
{
  "text": "PC-23 lo MySQL open avvatledu. Previous solution emaina undha?",
  "input_method": "manual"
}
```

The response contains the interpretation `source` (`live_ai` or `local_rules`), `response_kind` (`action`, `clarification`, `greeting`, `help`, `unsupported`, or `unsafe_action`), a user-facing `response_message`, intents, `requested_computer_code`, resolved computer/fault or ambiguity candidates, missing information, possible duplicate reports, verified knowledge matches with source attribution, recorded status/diagnostics, and exam-profile requirements when available. Empty and whitespace-only text receives HTTP 422. Greetings, help, unsupported requests and unsafe execution requests have no mutation intents. The endpoint does not mutate records or accept an actor identity. Unknown/missing entities are not invented. PC code conflicts require laboratory context; an unknown code is returned as clarification and is never replaced with another registered computer. A configured AI provider cannot introduce an intent that conflicts with the local intent evidence.

Interpretation source is always labeled. Local rules are limited deterministic fallback, not live AI. Configured provider output is validated against strict JSON Schema and then Pydantic. Provider error text/credentials are not returned. With fallback disabled, an unconfigured or unavailable provider yields 503. Text containing obvious password/token/API-key assignments is rejected. The configured provider receives the current utterance and optional prior user utterance only; retrieved institutional records are not sent to it.

`AI_PROVIDER=openai`, backend-only `AI_API_KEY`, and `AI_MODEL` enable the optional documented Responses API adapter. `AI_BASE_URL` is configurable for an authorized compatible endpoint. The app starts without these values. See [`VOICE_AI_GUIDE.md`](VOICE_AI_GUIDE.md) for privacy, setup and evaluation details.

Voice interpretation does not create faults or repairs. After review, the frontend calls the existing `POST /api/faults` or `POST /api/repairs` API with the selected local demo actor. Repair verification remains a separate explicit `POST /api/repairs/{repair_id}/verify`; only the existing transactional verification service can resolve a fault and create trusted knowledge. Example text is persisted as `manual`, not as Wispr Flow dictation.

### Solution retrieval

`POST /api/solutions/search` is read-only and returns only eligible verified demonstration repairs with provenance. It is available without any AI key. Request example (the numeric ID is illustrative; resolve IDs with `/api/computers`):

```json
{
  "query": "PC-23 lo MySQL open avvatledu. Previous solution emaina undha?",
  "application": "MySQL",
  "reported_symptoms": "MySQL client does not open.",
  "computer_id": 23,
  "limit": 5
}
```

The response contains `items`, `total`, `limit`, `demo_data`, and `no_results_message` when there are no sufficiently relevant matches. Each item includes the original title/symptoms/repair, verification evidence and user/time, source computer/laboratory, associated fault and repair IDs, source location, `match_category`, deterministic explanation, diagnostic compatibility and applicability limitations. Categories are `strong_match`, `related_issue`, and `limited_match`; they are ordinal labels, not probabilities. A selected laboratory filters the candidate scope. A selected computer supplies same-computer ranking and current diagnostic context. Cross-lab matches stay inside the demonstration institution.

Missing, unknown, unsupported or more-than-24-hour-old diagnostic checks are reported as insufficient evidence. A fresh related failed check may be supporting evidence; a fresh passing check may conflict with an assumption behind a historical repair. These are advisory signals, not causal conclusions. See [`KNOWLEDGE_RETRIEVAL_GUIDE.md`](KNOWLEDGE_RETRIEVAL_GUIDE.md) for supported aliases, score weights, thresholds, security boundaries, and limitations. The knowledge base page uses this API for ranked search; voice FIND_SOLUTION and combined REPORT_FAULT requests call the same service.
# Public Vercel demonstration API boundary

When `PUBLIC_DEMO_ENABLED=true` is explicitly enabled on Vercel, a backend middleware allowlist is applied before route handlers. It permits fictional-data `GET` routes for health, users, dashboard, laboratories, computers and their history/diagnostics/QR, faults, repairs, knowledge, diagnostics, examination profiles, voice status, and analytics. It additionally permits only these read-only query POSTs: `/api/voice/interpret`, `/api/solutions/search`, and `/api/exam-readiness/check`. Fault/repair mutations, monitoring directory and sessions, agent ingestion, unknown API routes, and API documentation are unavailable. The app still uses the existing demo-scoped read queries and production mode blocks demo actors and external AI.

The public mode requires `APP_ENV=production`, `DEMO_MODE=true`, `PREVIEW_AUTH_ENABLED=false`, `AI_PROVIDER=disabled`, and SQLite under `/tmp`; otherwise Vercel remains in the protected Basic Auth mode. Query POSTs have a 16 KiB declared-content-length cap, schema-level field and result bounds, and an in-memory limit of 30 requests per minute per client and endpoint. The rate limit is per function instance and is not a distributed abuse-control service. The public API contains fictional records only and `/tmp` data is temporary. This code is not live-verified until deployed and tested.

# Phase 2.7 local monitoring pilot

`POST /api/agent/heartbeat` accepts optional `operating_system` and `hostname` metadata with a per-computer bearer token. The server sets `last_seen_at`.

`POST /api/agent/diagnostics` accepts `{"diagnostics":[{"check_name":"cpu_usage","check_category":"system","result":"passed","measured_value":12.4,"metric_data":{"utilization_percent":12.4,"warning_threshold":85},"details":"...","checked_at":"2026-11-30T10:00:00Z"}]}`. `metric_data` is optional for backwards compatibility and is currently accepted only for `cpu_usage`, `ram_usage`, and `disk_space`. It can contain `utilization_percent`, `warning_threshold`, `total_bytes`, `used_bytes`, `available_bytes`, `free_bytes`, and `scope` (`root_volume`). The structured percentage must agree with `measured_value` when both are supplied. The agent uses raw psutil byte measurements; the dashboard displays binary units. Disk scope is `/` only. Each batch is bounded to 100 results. The server assigns the credential's computer, `data_source=agent`, `is_demo=false`, and `received_at`. Check names must match the existing diagnostic constraint; times must be timezone-aware, within 24 hours, and no more than five minutes ahead.

`GET /api/monitoring/devices` returns the persistent identity-only directory for explicitly registered non-demo computers that have an agent credential or enrollment. It requires no operator token but is restricted to local development/test mode, local hostnames, and a loopback client or private frontend proxy/client boundary. The Docker frontend binds to host loopback and the backend port is not published. Its response allowlist includes `computer_id`, `pc_code`, `display_name`, `lab_name`, `operating_system`, `created_at` (the registration timestamp used for ordering), `connection_status` (`online` or `offline`), `awaiting_first_connection`, diagnostic summary state, last heartbeat, credential state, and monitoring-enabled state. Never expose this local-only endpoint through a public proxy; host validation alone is not authorization. It reveals no hostname, diagnostic content, measurements, tokens, or credential hashes. A never-seen device is Offline with `awaiting_first_connection=true`; heartbeat freshness uses `MONITORING_HEARTBEAT_TIMEOUT_SECONDS` (180 seconds by default). The directory includes explicitly registered devices even when the agent credential is inactive so the registration does not disappear; inactive credentials cannot authenticate agent submissions or diagnostic access. Retired devices (`deleted_at` set) are excluded. This endpoint is marked `Cache-Control: no-store, private`.

`POST /api/monitoring/session` accepts `{ "operator_token": "…" }` from a same-origin local browser request. A valid operator credential creates a cryptographically random session identifier; only its SHA-256 hash and credential-version fingerprint are persisted in `monitoring_operator_sessions`. The raw identifier is issued only as a host-only `HttpOnly`, `SameSite=Strict` cookie scoped to `/api/monitoring` (Secure on HTTPS). The JSON response contains only `authenticated` and `expires_at`. `GET /api/monitoring/session` validates the cookie server-side and returns minimal status. `DELETE /api/monitoring/session` validates same-origin request metadata, revokes the server record and clears the cookie. Invalid attempts are rate-limited in the local backend process (five failures per client per five minutes; the in-memory limiter resets on backend restart). Cookie mutation requests require an allowed same-origin `Origin`; cross-origin requests are rejected. `MONITORING_SESSION_TTL_SECONDS` defaults to 604800 seconds (seven days; configurable up to 30 days). Changing/removing `MONITORING_OPERATOR_TOKEN` invalidates existing sessions. Database initialization creates this additive session table without rebuilding existing tables or data.

`GET /api/monitoring/status?limit=50` accepts a valid monitoring session cookie. The earlier `Authorization: Bearer <MONITORING_OPERATOR_TOKEN>` method remains available for local backward compatibility. An optional positive `computer_id` filter restricts the result to exactly one registered computer (404 for an unknown or inactive monitoring device). The endpoint returns latest agent diagnostics for each check, including `is_stale` and optional normalized `metric_data`; details remain separate from directory identity. Successful diagnostic responses set `Cache-Control: no-store, private`, `Pragma: no-cache`, and `Vary: Cookie`. Connection status is `connected` when the last authenticated heartbeat is within the configured timeout and `offline` when no heartbeat exists or the timeout has elapsed. This is distinct from overall diagnostic health. Historical resource details from older agents are parsed where exact byte counts are available. Missing operator configuration returns 503; an incorrect credential returns 401. Both agent ingestion and operator diagnostic access are disabled in production mode. These local pilot endpoints are not production authentication and must not be exposed publicly.

Adding structured diagnostic measurements uses the nullable `diagnostics.metric_data` JSON column. Application startup adds this column to an existing SQLite diagnostics table only if absent and leaves all prior diagnostic records intact. `create_all` is not treated as a schema migration mechanism.

## Dashboard-based local device management

These operations are disabled in hosted/production environments and require a valid local monitoring operator session. Browser mutation requests must also pass same-origin checks. The `GET /api/monitoring/devices` directory remains a separate local-only, identity-only view and never returns diagnostic metrics or credential material.

| Method and path | Purpose | Access |
|---|---|---|
| `GET /api/monitoring/labs` | Non-demo laboratory choices | Local operator session |
| `GET /api/monitoring/eligible-computers` | Existing non-demo computers without an active credential | Local operator session |
| `POST /api/monitoring/devices` | Register a new non-demo computer or provision an eligible existing one; responds with a no-store setup ZIP | Local session + same-origin; secure LAN must be enabled |
| `POST /api/monitoring/devices/{computer_id}/setup` | Issue a replacement 30-minute one-use setup ZIP | Local session + same-origin + explicit confirmation |
| `POST /api/monitoring/devices/{computer_id}/revoke` | Deactivate monitoring and revoke current credential/grants; preserves historical records | Local session + same-origin + explicit confirmation |
| `DELETE /api/monitoring/devices/{computer_id}` | Retire from the active device registry, disable monitoring, revoke agent credentials and unused enrollment codes, and preserve historical records | Local session + same-origin + confirmation body |
| `PATCH /api/monitoring/devices/{computer_id}` | Edit only display name, OS text, and description | Local session + same-origin |
| `POST /api/agent/enroll` | Atomically exchange an enrollment grant for a device-scoped credential | One-use grant; local loopback or verified HTTPS on opted-in private LAN |

A new-device request contains `lab_id`, unique-per-lab `pc_code`, `display_name`, `operating_system` (`Windows`, `macOS`, `Linux`), optional `description`, and `check_interval_seconds` (10–3600; default 60). An existing-device request contains `existing_computer_id`, optional interval, and `confirm_reprovision=true` when replacing or reactivating a revoked, deactivated, or retired device. Retired computer rows remain available through the authenticated eligible-computer flow for intentional re-registration; provisioning clears `deleted_at` only when issuing a new short-lived setup package. Unsupported extra fields are rejected. New computers start with health `unchecked` and remain Offline until an authenticated heartbeat arrives.

The ZIP carries allowlisted agent source/requirements, a 30-minute one-use grant, and the public TLS CA certificate. It does not contain the operator token, API key, database credential, CA private key, or a long-lived agent token. Responses use `Cache-Control: no-store, private`; grant exchange stores only a SHA-256 hash in `agent_enrollments`, creates/rotates the credential hash in `agent_credentials`, and returns the device token only once to the agent. Reissued grants revoke earlier unused grants; credentials for active devices cannot be silently replaced.

LAN is off by default. The explicit macOS wizard selects one private IPv4 interface and creates local TLS certificate material. `./start-labnexus.sh` then binds port 8000 to that selected interface while retaining the dashboard on loopback port 5173. A request-boundary middleware restricts remote peers to exact HTTPS agent enrollment/heartbeat/diagnostic POST paths. No automatic firewall rules, router forwarding, broad CORS, remote dashboard access, TLS verification bypass, or local credential exposure is added.

## Local staff and student complaints

- `POST /api/staff/session`, `GET /api/staff/session`, `DELETE /api/staff/session`:
  provisioned staff login, session check and logout. Mutations require a trusted Origin.
- `GET/POST /api/staff/accounts`, `PATCH /api/staff/accounts/{id}`: administrator
  staff provisioning and access changes.
- `GET/POST /api/staff/labs`, `PATCH /api/staff/labs/{id}`,
  `POST /api/staff/labs/{id}/computers`, `PATCH /api/staff/computers/{id}`:
  scoped lab management; creating labs requires an administrator.
- `GET /api/complaints/labs`, `GET /api/complaints/labs/{id}/computers`:
  minimal local selection data.
- `GET/POST /api/complaints`: shared anonymous list or submission. List accepts
  `category`, `status` and `lab_id`. A duplicate returns 409 with
  `duplicate_complaint` and “This complaint already exists.”
- `GET /api/complaints/staff`: staff list, restricted to assigned labs.
- `POST /api/complaints/{id}/solve`: assigned lab assistant only; idempotent.

These routes are local only. See [the guide](STUDENT_COMPLAINTS_GUIDE.md) for
session setup and limitations.

### Voice assistant source

`POST /api/voice/interpret` remains read-only. For Groq, set
`external_ai_consent: true` and include `consent_session_id` from the
authenticated staff session response. The browser remembers consent for that
login until it is withdrawn, expires or the user signs out. A reference from
another session is rejected. Review each question for sensitive information
before sending it. With the
provider authorized and enabled, ordinary questions of any subject can produce
`guidance.assistant_answer` (display-only Markdown) with
`guidance.answer_source: "groq"` and `source: "live_ai"`. No local intent
or scenario match is required. Local fallback uses `steps` and
`troubleshooting_source: "local_rules"`; Groq failure does not invoke Gemini.
Explicit status, similar-fault and history requests use separate authorized
local records, not provider-generated records.
See [Groq guide](GROQ_TROUBLESHOOTING_GUIDE.md) for activation gates.

### Common faults (local staff)

- `GET /api/monitoring/common-faults`: read-only scoped summary and groups.
  Optional `lab_id`, `search`, `category`, `record_scope=all|real|sample`,
  `page` and `limit` (1–100). Summary covers the selected lab and record
  scope before search/category filters. Real monitoring evidence also requires
  a valid monitoring operator session.
- `GET /api/monitoring/common-faults/{id}`: group evidence and recent matching
  resolved history, within the caller's assigned labs. A disappeared group
  returns 404. Individual complaint resolution continues to use the existing
  `POST /api/complaints/{id}/solve` endpoint and its authorization checks.

See [Common faults](COMMON_FAULT_GUIDE.md) for rules and limitations.

### Optional application icons

- `POST /api/agent/icons/check` checks up to 500 hashes against the
  authenticated device's cache.
- `POST /api/agent/icons` accepts up to 16 `{sha256, png_base64}` entries.
  Only metadata-free 64×64 PNGs of at most 32 KiB each are accepted.
- `GET /api/monitoring/icons/{computer_id}/{sha256}` requires local monitoring
  authorization and respects staff laboratory scope. It revalidates private
  cached responses after authorization.
- Diagnostics may set `icon_references_unchanged: true` with no explicit
  hashes. The server restores matching, device-owned references from the
  previous snapshot. Older agents may omit all icon fields.

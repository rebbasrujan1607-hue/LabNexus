# LabNexus — authenticated active-ingress alternative (Phase 8B)

**Baseline:** `cloud-mode-development`, `987cceea0b6ab399834a10a76c91454ababf7d8c`.
Existing inactive deployment and accepted Neon connectivity, catalog readiness and 245 tests are not repeated. This document introduces a separately selectable ingress, not an upgrade or activation. All hosted application/agent/student/AI flags remain disabled. No provider resources have been created.

## Decision and threat model

| Alternative | Evidence and decision |
|---|---|
| Direct Render HTTPS + CPU/plan/network metadata | Reject for active ingress. Render terminates TLS before the HTTP application, and CPU is not an authenticated network topology claim. Private-network routes to the application port exist on eligible plans. The legacy Render Free active gate remains blocked. |
| Render API control-plane plan lookup | Useful operational evidence, not proof of current effective instance or exclusive inbound topology. Not introduced; no recurring API, API key or fabricated metadata. |
| Direct application authentication, Origin checks or TLS asserted in a header | Necessary defenses, but not an authenticated transport. An alternative private requester could forge the header, and cannot be assumed to use a secure credential-bearing channel. Reject. |
| Trusted proxy CIDRs / client certificate enforcement | Existing narrow CIDR profile remains unchanged; no verified suitable CIDRs or documented mandatory origin mTLS boundary for this Free service. Do not guess. |
| Vercel proxy | Technically possible with cryptographically authenticated requests, but existing Hobby terms limit use to personal/non-commercial projects. Do not change the demo, protected preview, or create a dependency on Vercel Hobby for institutional operation. |
| **One new Cloudflare Workers Free ingress** | Recommended for a **synthetic, non-production** pilot, subject to approval. Workers supports native Web Crypto and secret bindings, and a `workers.dev` endpoint without a purchased domain. Existing Render service, Neon DB and application remain. No recurring infrastructure API or database credential is needed by the gateway. |

Authoritative evidence (consulted 2026-12-28):
- [Render Web Services: TLS termination, HTTPS and application port](https://render.com/docs/web-services), [private network](https://render.com/docs/private-network), [Free limitations](https://render.com/docs/free), [provider variables](https://render.com/docs/environment-variables), [compute plan changes](https://render.com/docs/compute-plans), [service fields](https://api-docs.render.com/reference/service-fields).
- [Cloudflare Web Crypto: AES-GCM and HMAC](https://developers.cloudflare.com/workers/runtime-apis/web-crypto/), [encrypted secret bindings](https://developers.cloudflare.com/workers/configuration/secrets/), [fetch](https://developers.cloudflare.com/workers/runtime-apis/fetch/), [Workers headers](https://developers.cloudflare.com/workers/runtime-apis/headers/), [routing / workers.dev](https://developers.cloudflare.com/workers/configuration/routing/), [Workers limits](https://developers.cloudflare.com/workers/platform/limits/), [pricing](https://developers.cloudflare.com/workers/platform/pricing/). Cloudflare's workers.dev route is designed for personal/hobby non-business-critical use. Render likewise advises against production use of Free instances.
- [Vercel Hobby](https://vercel.com/docs/plans/hobby) and [terms §4](https://vercel.com/legal/terms).

### Security properties

Browser and agent use **only** the canonical HTTPS Worker origin. The Worker validates configured origin, rejects HTTP/preview aliases, has a fixed Render HTTPS destination with no redirects, and does not pass public requests, cookies or Authorization directly through to Render. Instead an outer POST to `/_labnexus_ingress/v1` contains an authenticated-encrypted request (AES-256-GCM and HMAC-SHA256, independent derived keys). Original target, method, query, selected headers, body, activation state, both expected origins, issuance timestamp and independent random nonce are included. Responses including status, session cookies, records and binary downloads are encrypted/authenticated in a separate key domain and bound to the exact request MAC. A reverse proxy that does not possess the independent secret cannot read, change, forge or substitute protected frames, even if its connection from the provider edge to the HTTP process is observable. The Worker trusts only a valid authenticated response, not a response marker, provider error page, redirect or claimed HTTPS header.

The outermost ASGI middleware rejects all other traffic (active 403; inactive 503), including origin/private-network calls and spoofed Host, forwarding, Cloudflare identity, session or MAC headers. It only synthesizes the canonical HTTPS ASGI scope after checking the envelope. The existing guard then independently checks Origin, Fetch Metadata, CSRF, staff sessions/roles/labs, agent credentials/consent, student grants and size limits. Neither the Worker nor Backend trusts a caller-supplied source IP. Cookies remain host-only, Secure, HttpOnly, SameSite=Strict, Path=/; authenticated responses are no-store. There is no cross-origin cookie transfer.

Active frames have a 120-second freshness window and are atomically consumed in existing PostgreSQL `cloud_rate_buckets` using a unique hashed nonce and database-clock minute. A concurrent/replayed envelope cannot dispatch twice, even across process restarts. Also enforce global ingress 600 per minute; existing account/device/sensitive-operation rate limits remain unchanged and persistent. Database errors fail closed. Expired nonce rows are removed using existing rate-counter cleanup, no new migration. Legitimate HTTP/application retries use a new envelope; the agent's own report ID/idempotency policy still applies. Gateway never automatically retries a mutation. An interrupted/oversized reply may mean a mutation committed; re-read state before manually retrying.

Inactive authenticated health handshake returns an encrypted HTTP 503 boundary, with no database access/writes or application dispatch. Parked vs active envelopes are explicitly different; an inactive frame cannot be replayed in active mode. Incompatible signed/legacy/CIDR/diagnostic/demo/local configurations are rejected. No new frontend/agent code, no modifications to application UI or Local/Public Demo isolation.

Trust remains required in the two managed provider accounts, the gateway module, public Worker TLS, the backend and Neon TLS. Cloudflare is an additional processor seeing plaintext **at the Worker** (not in its onward frames); use only synthetic records now. A compromised Worker secret, provider account, application or endpoint remains outside the spoofing threat model. Protect accounts with MFA and restrict account access. Reissue the independent shared key if exposed or on lifecycle rotation; rotate while parked, never allow arbitrary fallback keys. Data lengths and request timing are not hidden. A public service remains vulnerable to denial of service; Free quotas, cold starts, network interruption or abuse may make it inaccessible. This is not a production availability guarantee.

### Free-tier and workload bounds

Workers Free currently limits requests to 100,000 per day across the account, 10 ms CPU per request, 128 MB memory per isolate; network waits do not count toward CPU. No paid plan, Worker KV, Durable Objects, new database, purchased DNS or billing is required. The existing default agent interval is 60s (`lab-agent/config.py`), with a combined report each cycle: 2 devices ~2,880 reports/day, 10 ~14,400 reports/day **before** icons, enrollment, dashboard, extra requests and failure/reconnect traffic. Quota usage also includes every static asset and other calls. Do not infer 50–500 capacity: 50 alone ~72,000 reports/day; 100 and 500 exceed the daily free allowance before all other traffic. Request frames are bounded to 1 MiB body + 32 KiB metadata; replies to 4 MiB + 32 KiB. Files are buffered; larger exports may fail safely. Initial setup archive and SPA are small in the accepted pilot, but test actual assets, downloads and representative largest payloads before acceptance. In particular, 10ms Worker CPU and Render/Neon shared limits are not certified by Node unit tests. Monitor Worker CPU/error/quota, Render memory/latency/bandwidth and Neon usage. If quotas/latency are insufficient, stop the pilot, not upgrade without approval.

## Verification performed

- 149 backend tests, 20 Node Worker tests passed in an isolated workspace; new signed-gateway tests and affected deployment, runtime, health, Render preview, Vercel preview and public demo regressions. No rerun of unrelated accepted suite.
- Actual disposable PostgreSQL 16.2 only: real transactional concurrent nonce/replay, separate-engine reuse, persistent rate limit, current migrations and admin readiness, synthetic encrypted staff login/rotation/logout, CSRF, agent heartbeat with consent and invalid credential rejection. Bundled PG test build had no SSL support; a disposable loopback TLS terminator with a generated certificate and hostname verification was used for the full repeat (not a provider TLS or channel-binding test). The first run with sslmode=disable intentionally could not satisfy the existing readiness test; re-run with verified loopback TLS passed. Hosted 18.7/TLS/channel binding remain the prior accepted evidence.
- Offline Python↔JS native WebCrypto interoperability both directions. Spoofed forwarding/Host, duplicate headers, malformed targets, altered data, stale/replayed frames, invalid key, error/redirect substitution, private response canaries, cookie policy, migration-readiness boundary, static deep link/binary responses, parked/active state separation, Vercel import without the optional crypto library and inactive zero-DB behavior covered. Node mock fetch is not a Cloudflare deployment; actual hosted handshake and CPU metrics are not verified. Real app startup readiness is still enforced by the unchanged application path; synthetic authenticated API tests inject readiness to avoid hosted activation.
- No Docker daemon verification in this workspace; no host installation, live DB, actual institutional data, physical agents, external AI, Git writes or deployment. Validate Docker build when operator applies the patch, and use isolated test environments only.

Reproduce: from your clean Mac checkout, use the existing disposable backend test environment with Node 22+ and install the declared backend requirements into an isolated environment (not production/local database). Verify that LABNEXUS_TEST_POSTGRES_URL points to a dedicated loopback postgres server with verified TLS; never point it to Neon. The helper creates/drops random `labnexus_test_*` databases.

```bash
python -m pytest -q backend/tests/test_signed_gateway.py backend/tests/test_cloud_deployment.py backend/tests/test_runtime_modes.py backend/tests/test_health.py backend/tests/test_render_preview.py backend/tests/test_vercel_preview.py backend/tests/test_public_demo.py
node --test cloud-gateway/tests/worker.test.mjs
git diff --check
```

## Consolidated operator procedure — approval required; keep parked

1. On MacBook, verify the branch and exact baseline, clean working tree, apply/inspect the patch, check Git diff and secret scan. Do not apply to a different commit. Run tests above (or use accepted environment results) and Docker build using synthetic configuration only. After explicit approval, commit/push only cloud-mode-development as usual; Auto-Deploy remains Off. No commit/push/deployment is implied by this guide.
2. **Only after approval** create one Cloudflare Workers Free Worker, account MFA enabled, no paid plan/billing or extra services, and choose its exact workers.dev HTTPS origin. Use `cloud-gateway/worker.mjs` as the sole module; `cloud-gateway/wrangler.jsonc` declares safe defaults and disables previews/observability. The free Worker may be deployed via approved Wrangler or dashboard; do not place secrets in source, command arguments, terminal output, screenshots, logs, or chat. Generate one high-entropy independent 32-byte random lowercase hexadecimal key using a local password manager or secure secret-generation workflow; add it as an encrypted secret to both providers. **Do not reuse** the rate-limit secret or DB credentials. Never set or modify provider-managed metadata.
3. Set Worker bindings:

   | Name | Value |
   |---|---|
   | LABNEXUS_PUBLIC_ORIGIN | exact `https://<worker>.<account>.workers.dev` (no path/trailing slash) |
   | LABNEXUS_UPSTREAM_ORIGIN | `https://labnexus-cloud-pilot.onrender.com` |
   | LABNEXUS_GATEWAY_ACTIVE | `false` |
   | LABNEXUS_GATEWAY_SECRET | encrypted generated key |

   Set the following on **only** the existing `labnexus-cloud-pilot` Render Free Docker service. The currently approved Neon TLS/database/runtime role config stays unchanged; no migration, seed, telemetry, or connectivity diagnostic is needed.

   | Name | Value |
   |---|---|
   | CLOUD_SIGNED_GATEWAY_ENABLED | true |
   | CLOUD_SIGNED_GATEWAY_UPSTREAM | https://labnexus-cloud-pilot.onrender.com |
   | CLOUD_SIGNED_GATEWAY_SECRET | same encrypted independent key |
   | APP_PUBLIC_BASE_URL / CORS_ORIGINS | exact Worker origin, identical to LABNEXUS_PUBLIC_ORIGIN |
   | CLOUD_RENDER_FREE_INGRESS | false |
   | CLOUD_RENDER_UNVERIFIED_PLAN_DIAGNOSTIC | false |
   | CLOUD_CONNECTIVITY_DIAGNOSTIC | false |
   | CLOUD_TRUSTED_PROXY_CIDRS | empty |
   | CLOUD_HOSTED_ENABLED / CLOUD_AGENT_ENABLED / CLOUD_STUDENT_ENABLED / CLOUD_ISOLATED_TEST | false, individually |
   | APP_MODE / APP_ENV / DEMO_MODE | cloud / production / false |
   | AI_PROVIDER / AI_TROUBLESHOOTING_ENABLED / GROQ_TROUBLESHOOTING_ENABLED | disabled / false / false |

   Keep all other AI/preview/demo flags disabled as before. No public health endpoint returning 200 is required: existing Render TCP health check stays in place. Deploy the **exact approved commit** manually once. Verify correct branch, Docker build/dependency install, and inactive startup. No environment dump. Do not touch the older preview service.
4. Verify parked boundary after both approved deployments; wait for a cold Render start, then run these read-only calls (replace WORKER_URL with approved public origin, no credentials required):

```bash
WORKER_URL='https://<worker>.<account>.workers.dev'
ORIGIN_URL='https://labnexus-cloud-pilot.onrender.com'
curl -sS -i --max-time 120 "$WORKER_URL/api/health"
curl -sS -i --max-time 120 "$ORIGIN_URL/api/health"
curl -sS -i --max-time 120 "$ORIGIN_URL/api/dashboard" -H 'X-Forwarded-Proto: https' -H 'X-Forwarded-For: 127.0.0.1'
curl -sS -i --max-time 120 "$ORIGIN_URL/_labnexus_ingress/v1" -X POST -H 'Content-Type: application/octet-stream' -H 'X-LabNexus-Ingress-MAC: invalid' --data 'synthetic'
```

   Worker health must return **503 cloud_boundary with X-LabNexus-Gateway-Verified: v1**. This safe response marker is created by the Worker only after decrypting and authenticating the request-bound origin response. Gateway-local configuration errors may also be 503, but never include this marker. A 502 or missing marker fails acceptance. Direct origin requests must remain 503, no data, no-store, and no authenticated-response marker. Reject redirects/errors; do not pass cookies or secrets to direct origin. Check Worker logs/metrics without enabling request-body logging. If a request fails, check only binding names, origins, active flags, Worker plan/limits and deployment hashes; do not expose secrets.
5. On success, approve inactive architecture handshake. Phase 8C remains separate. No migrations, real accounts, real devices, or AI in this procedure. Retain the original parked checkpoint and settings in protected operator notes.

## Separate future Phase 8C gate (not authorized here)

Follow the existing `docs/CLOUD_MODE_PHASE8B_FINAL.md` Phase 8C migration, backup and runtime grants plan **only after separate approval**, with direct owner-only Alembic migration and synthetic admin. No migration SQL changes in this patch; runtime role must have existing necessary SELECT/INSERT/UPDATE/DELETE rights on `cloud_rate_buckets` (alongside existing allowed application tables), no permanent DDL, superuser or ownership; connection and exact revision/admin gates remain mandatory. Never copy owner credentials to Render. Before active testing use new independent key if rotating; after successful migration/admin checks start the origin active with all agent/student flags initially false, then change Worker binding LABNEXUS_GATEWAY_ACTIVE to true. Ordering means no active envelopes are minted during parked operation. Keep previews disabled. Verify actual Worker health 200, direct origin 403 even with spoofed forwarding, correct X-LabNexus-Gateway-Verified marker, browser cookies and no-store, login/CSRF/logout and direct unauthorized API failure, encrypted static and setup download/agent workflow only after separately enabling synthetic agent access. Check representative response sizes, CPU, requests, cold starts, reconnection and synthetic role/lab restrictions. Any failure: park Worker and Render immediately (Worker flag false, all hosted/agent/student flags false). No real records or production rollout until the institution, provider terms, privacy and reliability are approved.

Rollback: first disable active access at Render; set Worker active false. If signed gateway deployment fails, restore the exact prior inactive commit 987cceea0b6ab399834a10a76c91454ababf7d8c and previous parked origin/CORS/quarantine settings, keeping connectivity diagnostic and activation flags false. Remove the signed gateway settings when switching profiles. Leave Neon untouched. Do not downgrade migrations or delete data as part of ingress rollback. Disable/delete the Worker only with approval. Report failure and stop instead of bypassing a guard or adding paid capacity.

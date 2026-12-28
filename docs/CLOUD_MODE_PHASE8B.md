# LabNexus Cloud Mode — Phase 8B: security and connectivity

**Current procedure:** [Phase 8B consolidated closeout and Phase 8C preparation](CLOUD_MODE_PHASE8B_FINAL.md). The historical instructions below are superseded; active Render ingress remains blocked and the inactive quarantine may now run without a diagnostic connection.

**Target:** `cloud-mode-development`, deployed checkpoint
`231584318df716a056e2423dd51d8061bcceaa24`. Source reconstructed from the
accepted Phase 6.2 archive plus the intervening GitHub commit diff; critical
deployment and security files matched their GitHub blob hashes.
**Status:** Local integration changes prepared and tested; hosted diagnostic
not deployed. Keep hosted mode, agent access, student access and external AI
disabled. No migration, provisioning, billing change or hosted database write
is authorized by this phase.

## Phase 8B.3 — consolidated connectivity evidence (current procedure)

**Authoritative baseline:** GitHub `cloud-mode-development` commit
`1bf88f59a100e4a309734de5033c1996f2a3c993`. Supersedes earlier deployment
procedures in this historical guide. The 8B.2 hosted quarantine started:
`diagnostic_only_candidate=true`, `matches=false`, CPU classification
`unexpected_numeric`; the database target and verify-full configuration
matched, but `connected=false`, `checks_completed=false`. The operator's
native psql connection to Neon using the restricted runtime role succeeded
with TLS 1.3, system roots, verify-full, channel binding required and IPv6.
The actual hosted failure is **not established**.

### Provider and driver evidence

| Official source | Implication |
|---|---|
| [Render connectivity guidance](https://render.com/articles/how-to-connect-a-render-service-to-supabase-postgres), [outbound IP addresses](https://render.com/docs/outbound-ip-addresses), [Free limitations](https://render.com/docs/free) | Render documents no outbound IPv6 support. Its external database guidance uses IPv4-capable endpoints. Free services restrict outbound SMTP ports, not generally PostgreSQL port 5432. This does not prove reachability of this particular endpoint. |
| [Neon application connectivity](https://neon.com/docs/connect/connect-from-any-app), [connection errors](https://neon.com/docs/connect/connection-errors) | AWS-region Neon supports IPv4 and IPv6. Native IPv6 success does not establish hosted A-record resolution or IPv4 reachability. A suspended compute may take time to resume; a successful retry alone is not proof of a cold start. |
| [Neon connection security](https://neon.com/docs/connect/connect-securely), [libpq connection parameters](https://www.postgresql.org/docs/current/libpq-connect.html), [libpq SSL](https://www.postgresql.org/docs/current/libpq-ssl.html) | System root option requires libpq 16+, channel binding requires 13+ and compatible SCRAM server authentication. Preserve original hostname for SNI and verify-full even when selecting a resolved transport address with hostaddr. |
| [Psycopg installation](https://www.psycopg.org/psycopg3/docs/basic/install.html), [Psycopg pq](https://www.psycopg.org/psycopg3/docs/api/pq.html), [Python Docker base](https://github.com/docker-library/python/blob/master/Dockerfile-linux.template), [SQLAlchemy connection hooks](https://docs.sqlalchemy.org/en/20/core/engines.html#controlling-how-parameters-are-passed-to-the-dbapi-connect-function) | psycopg[binary] bundles its own libpq/OpenSSL; native psql may use different versions, roots, environment, and timeout behavior. Docker's CA bundle is explicitly checked at build time and selected via SSL_CERT_FILE. Hosted runtime versions and trust outcome are not yet known. |

The old probe caught exceptions without categorizing them and marked connected
only after SQLAlchemy initialization. It applied the application engine's
five-second libpq timeout. Native psql success does not establish that the
hosted secret URL contains the same percent-encoded password, complete options,
or that SQLAlchemy initializes successfully. Requirements remain psycopg[binary]
3.2–<4 and SQLAlchemy 2–<3; no version change is justified without hosted
evidence. The existing direct endpoint restriction is retained; do not switch
to a pooled hostname, relax TLS, set a raw IP as host, or remove channel binding.

### New inactive-only probe

One subprocess has an absolute 45-second deadline including DNS, TCP, driver,
and read-only checks. DSN is passed only through private stdin, not argv.
The worker emits only allowlisted fixed labels, booleans and validated version
numbers; raw exceptions, stdout/stderr, addresses, URL, usernames, file paths,
and environment values are never forwarded to logs. It first checks the
configured target, verify-full, CA and required channel binding (no network
if invalid), then runtime/build libpq versions, psycopg implementation and
CA availability; endpoint-altering libpq environment variables cause refusal.
It resolves A/AAAA via the system resolver; any non-public answer is rejected.
TCP checks sample at most two addresses per family, two seconds per address,
without credentials. The driver probe prefers reachable IPv4, otherwise
reachable IPv6; original DNS host is retained for TLS hostname verification.
Address selection applies **only to this diagnostic**, not the runtime engine.
One 12-second retry is permitted only after a five-second driver attempt
fails with a timeout or explicit server-not-ready result, before authentication.
No retry for password, channel-binding or TLS failure.

The same SQLAlchemy engine factory and existing catalog checks are used.
The probe does not create a schema, insert data, migrate, provision an admin
or activate readiness. Catalog queries run in a read-only transaction with
five-second statement timeout; connections are closed and disposed. A worker
deadline kills/reaps the subprocess and preserves its last safe progress frame.

| Sanitized evidence | Interpretation |
|---|---|
| `failure=invalid_tls_config/target_mismatch/channel_binding_not_required` | Fix only the private configuration to match the approved secure DSN; no connection attempted. |
| `failure=driver_incompatible/ca_bundle_unavailable/libpq_env_conflict` | Inspect reported libpq runtime/build versions, implementation and CA booleans; investigate conflicting environment or packaging without sharing values. |
| `failure=dns_failure/dns_no_addresses/dns_nonpublic` | DNS failed, returned no supported addresses, or returned a non-public address; no driver connection attempted. |
| `dns_ipv4`, `dns_ipv6`, `ipv4_tcp`, `ipv6_tcp`, `*_sample_limited` | Distinguish no record, reachable, refused, timeout, no route, unsupported and other/mixed failure. Limited sampling is not proof all endpoint addresses fail. IPv6-only plus no route would support the Render egress hypothesis; missing IPv4 warrants provider investigation. |
| `selected_family`, `driver_connected`, `driver_tls`, `connected` | TCP success is not TLS/auth success. Driver connected + TLS proves the libpq phase succeeded; connected means SQLAlchemy also initialized. |
| `failure=authentication_failure/tls_verification_failure/tls_failure/channel_binding_failure/database_rejected` | Indicates the libpq-reported category; check the matching secure option or restricted role privately. An unsupported client option is driver_incompatible. Never copy passwords or raw exceptions. |
| `first_failure`, `retry_attempted`, `retry_succeeded`, `failure=connection_timeout/server_not_ready` | Identify transient versus persistent symptoms. Cold start remains a hypothesis (not proven by retry). |
| `failure=sqlalchemy_initialization_failure/read_only_check_failure/unexpected_connection_error/unexpected_diagnostic_error` | Do not invent a cause. Stage and driver/check booleans narrow the failure; investigate only the indicated layer. |
| `deadline_exceeded=true`, `stage`, `worker_finished=false` | Hard deadline at indicated stage, not successful diagnostic. No unbounded worker remains. |
| `checks_completed=true`, `verified_tls=true`, `read_only=true`, catalog booleans | Inspect **each** expected role, privilege, emptiness, migration prerequisite and version flag independently. Completed does not mean all invariants passed. |

### Active ingress: one-time operator verification, separate from DB connectivity

The Phase 8B.2 strict active predicate and quarantine are unchanged. Unexpected
CPU remains rejected in the active path; no alternative effective-plan
attestation invented. Free compute resources do not prove absence of private
ingress. First verify the **existing pilot** in Render Dashboard: its service ID,
canonical URL, Docker web type, Free plan, no preview, one instance, applied
deploy checkpoint, and no pending plan change. Ask Render support to explain CPU
metadata and confirm the effective Free plan and exclusion of private inbound
traffic for the exact deployed instance. Do not rely on a dashboard screenshot
alone as runtime enforcement.

[Retrieve Service](https://api-docs.render.com/reference/retrieve-service)
provides service identity, type, runtime, URL and `serviceDetails.plan` via
`GET /v1/services/{serviceId}`. If separately approved, an operator can retrieve
it once from the MacBook using a Services Read scoped API key
([Render permissions](https://render.com/docs/api-keys)), privately compare
ID/type/Docker runtime/URL/Free plan and report only matches as booleans.
Do not use an environment-variable retrieval API, embed the key in the app,
paste it into chat, or log the full JSON. No credentials or API calls are
introduced here. [Plan changes apply on a successful deploy](https://render.com/docs/compute-plans#changing-a-services-compute-plan);
the documented deploy/instance responses do not establish a per-instance
effective plan. Confirm the API metadata binds to the applied deployment and
that a change cannot invalidate proof in a running process. Even a verified
one-time operator result alone does not replace the active runtime predicate.
If Render cannot supply authoritative effective-plan/topology proof, remain
quarantined; alternative hosting or a verifiable ingress design requires
separate approval. No phase 8C authorization follows from connectivity success.

### Local verification of 8B.3

- Targeted configuration, ingress/quarantine, DB diagnostic, deployment,
  public demo and protected preview regression: **213 passed**, three tests
  deselected because they create or populate disposable PostgreSQL databases;
  one existing Starlette deprecation warning. No hosted database was contacted.
- Real local Psycopg 3.3.11 binary/libpq 18.7 TLS-refusal test used a disposable
  loopback protocol listener, not a PostgreSQL database. Real subprocess
  preflight/loopback DNS rejection and the secret-canary tests passed.
  Other failure cases are simulations, not hosted observations.
- The Dockerfile CMD executed locally with synthetic metadata/credentials;
  HTTP 503 cloud_boundary, no-store, and sanitized target mismatch passed.
  Docker itself is unavailable in this workspace, so no container image build
  or actual Render-to-Neon verification has been performed.
- No change to active ingress or other application auth/authorization code,
  no database writes by the new diagnostic, and no external API calls.
  Active ingress and actual hosted connectivity remain blocked pending evidence.

### Exact next steps — one subsequent diagnostic deployment, approval required

1. In **MacBook Terminal**, verify the actual repository:
   `git branch --show-current` = cloud-mode-development,
   `git rev-parse HEAD` = 1bf88f59a100e4a309734de5033c1996f2a3c993,
   `git status --short` empty. Run
   `git apply --check /path/to/LabNexus_Cloud_Mode_Phase8B3.patch`,
   `git apply /path/to/LabNexus_Cloud_Mode_Phase8B3.patch`, then
   `git diff --check`. Review the seven changed files.
2. With the existing backend test environment, from the repository root run:
   ```sh
   PYTHONPATH=backend python -m pytest -q backend/tests/test_hosted_connectivity.py \
     backend/tests/test_cloud_connectivity.py backend/tests/test_cloud_deployment.py \
     backend/tests/test_runtime_modes.py backend/tests/test_render_preview.py \
     backend/tests/test_vercel_preview.py backend/tests/test_public_demo.py \
     -k 'not real_pg and not real_postgres and not migration_rejects_unversioned_populated_database'
   ```
   Do not supply live database credentials for tests. Docker verification may
   be performed with a local build only, if Docker is available:
   `docker build -f Dockerfile.cloud -t labnexus-phase8b3-check .`
3. Privately verify the existing Render DSN is the same direct endpoint as the
   successful native connection, restricted role/database, URL-encoded
   password, `sslmode=verify-full&sslrootcert=system&channel_binding=require`.
   Do not print the value or use it in a command history. Verify no endpoint
   override environment variables. Do not change settings before approval.
4. Stop for approval before any commit/push/deploy. If approved, commit and
   push only cloud-mode-development; manually deploy that exact commit to
   the existing labnexus-cloud-pilot service, Auto-Deploy Off. Preserve the
   sole canonical APP_PUBLIC_BASE_URL and CORS_ORIGINS already approved.
   Keep CLOUD_RENDER_FREE_INGRESS=true,
   CLOUD_RENDER_UNVERIFIED_PLAN_DIAGNOSTIC=true,
   CLOUD_CONNECTIVITY_DIAGNOSTIC=true, CLOUD_HOSTED_ENABLED=false,
   CLOUD_AGENT_ENABLED=false, CLOUD_STUDENT_ENABLED=false,
   CLOUD_ISOLATED_TEST=false and AI_PROVIDER=disabled. Do not set or override
   RENDER_* or IS_PULL_REQUEST. No change to compute plan, billing, or resources.
5. Allow up to 45 seconds for the diagnostic plus ordinary startup. Capture
   just the sanitized `LabNexus Phase 8B.2 ingress:` and
   `LabNexus Phase 8B connectivity:` lines. Expected ingress remains
   matches=false and diagnostic_only_candidate=true. Test public HTTPS health
   for HTTP 503 cloud_boundary and private, no-store. No data access.
   Share only these safe lines, no raw environment, connection exception,
   URL, resolved IP or secret. Stop after this single deployment regardless
   of result. Any config correction, rollback or next phase requires approval.

## Phase 8B.2 — CPU metadata mismatch: inactive diagnostic quarantine

**Authoritative baseline:** `cloud-mode-development` at
`36bcc9fe23ce145823531080aeba80602d19a540`. The 8B.1 hosted diagnostic
reported only `RENDER_CPU_COUNT=false`, classification `unexpected_numeric`,
and `matches=false`. The operator confirms the Free Docker web service in
the Dashboard. The raw numeric value is unknown; do not infer it from the
classification. The previous Phase 7 deployment remains live.

### Evidence: plan identification is not CPU identification

| Evidence | Finding and decision |
|---|---|
| [Render compute plans](https://render.com/docs/compute-plans) and [default variables](https://render.com/docs/environment-variables) | The Free web plan lists 0.1 CPU / 512 MB; the CPU variable is plan-based. The real observation conflicts with that expectation. There is no documented alternative exact Free CPU value to authorize. Do not guess a value, relax to a range, infer from WEB_CONCURRENCY, or rely on an undocumented internal variable. |
| [Render Free limitations](https://render.com/docs/free) and [private networking](https://render.com/docs/private-network) | The actual security condition is exclusion of private inbound network traffic, not CPU speed or quota. Paid web services can receive internal traffic. [Public ingress](https://render.com/docs/web-services#connecting-from-the-public-internet) documents HTTPS termination and HTTP redirect at the edge. Dashboard confirmation is useful operator evidence but not automatic per-instance enforcement. |
| [Render service API](https://api-docs.render.com/reference/retrieve-service) and [service fields](https://api-docs.render.com/reference/service-fields) | The authenticated service metadata exposes a plan field (e.g., `serviceDetails.plan`), service ID/type, URL, runtime and related configuration. This is the stronger control-plane source; it is not derived from CPU. Render documents [plan changes require a successful deploy](https://render.com/docs/compute-plans#changing-a-services-compute-plan). Confirm whether returned plan is the effective plan of the exact running instance/deploy, not merely a pending desired configuration; published [deploy](https://api-docs.render.com/reference/retrieve-deploy) and [instance](https://api-docs.render.com/reference/list-instances) responses do not establish a per-instance plan field. |
| [Render API key permissions](https://render.com/docs/api-keys) | Every API request requires an API key. A future verifier would need separately approved narrowly scoped Services Read access, not access to environment variables, credentials or writes. Bind the response to the provider service identity, canonical URL, Docker web type and effective Free plan; fail closed on unavailable, mismatched or stale proof. A check once at process startup may suffice only if Render confirms plan changes always require a new instance with a fresh verification and effective-plan binding; otherwise design invalidation before activation. No key/API client, schedule, or resource is introduced now. |
| [Linux cgroup v2](https://docs.kernel.org/admin-guide/cgroup-v2.html) | CPU quota/period, scheduler weight, CPU affinity and memory limits describe resource controls, not the provider's compute-plan identity or network routes. Render does not document a unique, stable Free-plan cgroup signature. Even an exact 0.1 quota and 512 MB cap cannot prove exclusive edge ingress. Runtime resource data may help Render support diagnose the mismatch but is not a substitute for plan verification. |

**Conclusion:** no authoritative new active-ingress predicate can be justified
within the no-new-credential/no-infrastructure constraints. Keep the original
strict CPU check in the active trust path; it never treats an unexpected CPU
value as Free. Ask Render support for the precise explanation and supported
effective-plan attestation. Before any active hosted activation, separately
approve and validate an authoritative plan/topology proof or provider-supported
correction. Do not self-assert a plan or use numeric ranges.

### Implemented safe correction — not a verified-plan replacement

The existing Phase 8B outbound PostgreSQL probe does not require trusted
inbound traffic. This patch decouples that **inactive read-only diagnostic**
from successful active-ingress validation, with explicit opt-in
`CLOUD_RENDER_UNVERIFIED_PLAN_DIAGNOSTIC=true` (default false). The only
permitted discrepancy is the confirmed classification `unexpected_numeric`
for a positive, syntactically valid number; this is **not** an allowlist of
trusted CPUs. Missing, empty, malformed, zero, recognized paid allocation,
corrected matching CPU while using this exceptional flag, and every other
metadata/origin mismatch fail startup. All unrelated configuration validation
continues. Do not enable the exceptional flag on another service.

- Requires explicit Render Free profile and `CLOUD_CONNECTIVITY_DIAGNOSTIC=true`.
  Incompatible with hosted activation, agent/student access, isolated test,
  Local Mode, demo, protected preview, trusted proxy CIDRs or external AI.
- `RENDER_CPU_COUNT=false` and `not_unverified_plan_diagnostic=false` remain in
  the ingress report; `matches=false` and the request trust predicate remains
  false for the entire quarantine even if CPU metadata later changes.
- Startup admits only the one existing read-only TLS-verified database probe;
  no migration, seed, administrator provisioning or readiness activation.
  The startup guard blocks inconsistent activation, and middleware explicitly
  rejects all hosted application requests whenever hosted activation is off
  or quarantine is selected, regardless of a stale readiness flag.
- No new public endpoint, header trust, network interpretation, raw CPU value,
  environment dump, DSN, credentials, tokens, or API key. Existing Host,
  Origin, HTTPS, CSRF, authorization, rate-limit and isolation rules remain
  unchanged for ordinary verified active configurations.
- The sanitized `LabNexus Phase 8B.2 ingress:` JSON line adds
  `diagnostic_only_candidate` and the quarantine check. Candidate true means
  the ingress validator permits an inactive diagnostic only; other settings
  may still reject startup. It does not establish the Free plan or a secure
  active topology.

### Next safe procedure (requires separate approval before any commit/push/deploy)

1. **MacBook Terminal:** enter the actual LabNexus repository, verify clean
   `git status --short`, branch `cloud-mode-development`, and full checkpoint
   `36bcc9fe23ce145823531080aeba80602d19a540`. Apply the Phase 8B.2 patch with
   `git apply --check <patch>`, then `git apply <patch>` and
   `git diff --check`. The targeted test command below is unchanged from 8B.1.
   This workspace does not have Docker; do a local container build if available.
2. After reviewing tests, stop for approval before committing, pushing or
   deploying. If approved, commit/push only the existing development branch
   and manually deploy the exact new commit to the **existing**
   `labnexus-cloud-pilot` Free Docker service, Auto-Deploy Off. Verify its
   canonical origin, existing Dockerfile and single TCP health port. Do not
   change its compute plan or any provider-managed field.
3. For this one explicitly approved inactive connectivity attempt, preserve the
   existing Phase 8B cloud settings and restricted verified-TLS Neon DSN. Use:

   | Setting | Value |
   |---|---|
   | CLOUD_RENDER_FREE_INGRESS | true |
   | CLOUD_RENDER_UNVERIFIED_PLAN_DIAGNOSTIC | true |
   | CLOUD_CONNECTIVITY_DIAGNOSTIC | true |
   | CLOUD_HOSTED_ENABLED | false |
   | CLOUD_AGENT_ENABLED | false |
   | CLOUD_STUDENT_ENABLED | false |
   | CLOUD_ISOLATED_TEST | false |
   | AI_PROVIDER | disabled |

   Keep `APP_PUBLIC_BASE_URL` and the sole `CORS_ORIGINS` as
   `https://labnexus-cloud-pilot.onrender.com`; no proxy CIDRs or preview
   credentials. Never create/override `RENDER_*` or `IS_PULL_REQUEST`.
4. After the one approved deployment, inspect the private log. Expected:
   `LabNexus Phase 8B.2 ingress:` with `matches=false`,
   `diagnostic_only_candidate=true`, two false checks as described above.
   Then inspect the existing `LabNexus Phase 8B connectivity:` boolean-only
   result, and verify HTTP 503 `cloud_boundary` and `private, no-store`
   at the public HTTPS health endpoint. No application records are accessible.
   If another predicate fails, no diagnostic probe runs; stop and investigate.
5. Share only the sanitized log records. Do not activate Cloud Mode or claim
   verified Free ingress from successful DB connectivity. After capture,
   disable the diagnostic and exceptional opt-ins only as part of a separately
   approved rollback or verified-plan correction; disabling the probe alone
   intentionally fails quarantine startup. Do not initiate a new deployment
   unless approved. No Phase 8C migration is authorized here.

### Verification scope

The patch authoring environment used the exact latest GitHub checkpoint;
all three files from the checkpoint and five additional deployment/security
blobs matched GitHub. The targeted suites cover synthetic metadata,
no-opt-in failure, valid opt-in quarantine, known paid/malformed/missing CPU
and other predicate rejection, conflicting modes, zero public routes, a mocked
single read-only probe, corrupted readiness/activation, forwarded-header
and origin protection, and shared Local/Demo/preview regressions.
The real hosted value of the CPU metadata, effective plan proof, and actual
Neon connection remain unverified by this local environment.
The synthetic value 0.2 in tests represents the observed classification only,
not the actual runtime CPU; no provider variables were changed.

Final targeted run: **174 passed, zero failures, three deliberately
deselected** unrelated disposable PostgreSQL tests; one existing deprecation
warning. Dockerfile CMD host-process startup simulations: **5/5 passed**.
Four unsafe configurations rejected startup before the probe; the explicit
quarantine started and returned HTTP 503, while its intentionally mismatched
synthetic database target was refused before a DB connection. This was not a
Docker container or actual hosted verification. No database migration, hosted
DB write, real device enrollment, commit, push or deployment occurred.


## Phase 8B.1 — Render startup diagnostic correction

**Authoritative implementation baseline:** `cloud-mode-development` at
`f8342c2d134eeae2d399b1da3ba39d33c6e89bc1` (accepted Phase 8B, operator-reported
223 passing tests). The subsequent deploy failed at the Render Free ingress
validator; the previous Phase 7 deployment remains live. The operator confirms
the Free Docker web service and canonical application/CORS HTTPS origin.
The precise failing provider predicate is not known from that error alone.

### Evidence and security decision (official documentation)

Render's [default environment variables](https://render.com/docs/environment-variables)
describes the following fields under **All runtimes**, available at runtime
unless explicitly noted. Its Docker section adds no further default variables.
[Docker on Render](https://render.com/docs/docker#environment-variable-translation)
also documents runtime availability of configured service variables; these
are not evidence of the actual values in a particular container.

| Condition | Required value / relationship |
|---|---|
| Explicit application opt-in | `CLOUD_RENDER_FREE_INGRESS=true` and hosted Cloud profile, no trusted-proxy CIDRs |
| RENDER | `true` |
| RENDER_SERVICE_TYPE | `web`, not `docker` (Docker is the runtime, not a service type) |
| IS_PULL_REQUEST | `false` for a non-PR deployment |
| RENDER_CPU_COUNT | Numeric decimal equivalent to `0.1` (see [Free web compute allocation](https://render.com/docs/compute-plans)) |
| Application origin | Exact canonical `https://<service>.onrender.com`, no port/path suffix; sole matching CORS origin |
| RENDER_EXTERNAL_HOSTNAME | Exact canonical hostname, no scheme |
| RENDER_EXTERNAL_URL | Exact canonical HTTPS origin |

All conditions remain mandatory: the official docs supply no justification
for accepting missing metadata, treating `1` CPU as Free, assuming a missing
PR flag means false, accepting `docker` as the service type, or relaxing host
matching. In particular, the documented CPU entitlement does not establish
what this deployed container actually receives. Ordinary decimal representation
is accepted (e.g. 0.10); malformed numeric input is rejected. No provider
variable is manufactured or defaulted. No inference is made from incoming
forwarding headers. The Free-only topology remains necessary as documented by
[Free service restrictions](https://render.com/docs/free) and
[web service ingress](https://render.com/docs/web-services#connecting-from-the-public-internet).

For the explicit Cloud/Render Free profile, startup now writes one fixed-schema
JSON line to the private Uvicorn service log before later model validation may
abort:

```text
LabNexus Phase 8B.1 ingress: {"checks": {...}, "matches": false, "metadata": {...}}
```

Every check is a boolean; metadata states are fixed labels, never raw values:
`match`, `missing`, `empty`, `malformed`,
`malformed_or_undocumented`, `malformed_or_noncanonical`, `unexpected`,
`unexpected_numeric` or `unexpected:<documented enum or CPU allocation>`.
Even a correctly shaped but mismatching hostname/URL is withheld.
Only known Render service types, boolean markers and listed web compute
allocations may appear as mismatch labels. Logs never contain the Settings
object, raw environment, arbitrary provider values, DSN, token, secret,
configured URL or hostname. The diagnostic has no HTTP endpoint and performs
no database action. The same checks still apply at request time, without
request-time diagnostic logging. Existing inactive boundary, canonical Host,
forwarding-header removal, HTTPS, staff/device authentication, CSRF, origin,
rate limits and isolation are unchanged.

### Historical 8B.1 deployment procedure (superseded by 8B.2 above)

1. On the MacBook, verify `git branch --show-current` is
   `cloud-mode-development`, `git rev-parse HEAD` is
   `f8342c2d134eeae2d399b1da3ba39d33c6e89bc1`, and the working tree is clean.
   Run `git apply --check <Phase8B.1 patch>`, then `git apply <Phase8B.1 patch>`
   and `git diff --check`. The only intended changes are config, connectivity
   tests and this guide. Run the targeted tests / local Docker smoke test below.
2. Stop for approval before committing, pushing or deploying. If approved,
   commit and push only the existing cloud-mode-development branch. Select
   the exact new commit in **labnexus-cloud-pilot** (not an older preview
   service), using the existing Free Docker service with Auto-Deploy Off,
   existing `Dockerfile.cloud`, single port, unchanged command and TCP health
   check. Do not enable billing, override the Docker command, create any
   `RENDER_*` or `IS_PULL_REQUEST` setting, or add a second listener.
3. Verify the existing application settings in the table below. Keep
   `CLOUD_HOSTED_ENABLED=false`, `CLOUD_AGENT_ENABLED=false`,
   `CLOUD_STUDENT_ENABLED=false`, `CLOUD_ISOLATED_TEST=false`,
   `AI_PROVIDER=disabled`. Preserve the existing restricted secret database
   URL and TLS root; do not print or edit them. For a metadata-only deployment
   set `CLOUD_CONNECTIVITY_DIAGNOSTIC=false` (no DB access). If the existing
   Phase 8B read-only Neon diagnostic is also explicitly authorized for this
   same one deployment, preserve its `true` setting: it cannot run unless all
   settings validation succeeds, and never changes readiness or writes records.
4. Trigger exactly one manual deployment **only after approval**. Inspect
   its private startup log for the single `LabNexus Phase 8B.1 ingress:` line,
   whether startup succeeds or fails. Share only this sanitized JSON record.
   Each false check identifies its failed predicate; its metadata state
   distinguishes missing, malformed, undocumented or mismatched values.
   An unexpected/missing CPU or other provider field must be investigated
   with Render support/documentation rather than fabricated or bypassed.
5. If `matches=false`, startup must fail; keep the previous deployment live,
   investigate the specific predicates and do not repeatedly deploy or
   activate. If `matches=true` but startup still fails, investigate the next
   separately reported validation error without sharing raw secret logs.
   If startup succeeds, verify public HTTPS health is still 503
   `cloud_boundary` and `private, no-store`. If the DB diagnostic was
   authorized/enabled, review its sanitized flags separately as described below.
   Do not start 8C or enable production access merely because ingress passes.

### Targeted verification

**138 passed, zero failures, three deliberately deselected** (disposable
PostgreSQL migration/probe cases unrelated to this metadata correction).
The suites covered Render metadata and secret-redaction canaries, inactive
startup, forwarding-header and Host/Origin enforcement, cloud configuration,
Local Mode, Public Demo and protected preview. One existing Starlette/httpx
deprecation warning was emitted. Exact targeted command from the repository root:

```bash
PYTHONPATH=backend python -m pytest -q \
  backend/tests/test_cloud_connectivity.py backend/tests/test_cloud_deployment.py \
  backend/tests/test_runtime_modes.py backend/tests/test_render_preview.py \
  backend/tests/test_vercel_preview.py backend/tests/test_public_demo.py \
  -k 'not real_pg and not real_postgres and not migration_rejects_unversioned_populated_database'
```

Both valid and invalid Dockerfile-command startup simulations passed.
No actual container or hosted Render runtime values were verified here.
No actual Neon connection, database migration or live write was attempted.

### Local Docker smoke test (synthetic values, never use on Render)

Docker is not available in the isolated patch-authoring environment. The
actual Dockerfile CMD was exercised on the host with a synthetic unreachable
DSN and disabled DB diagnostic: invalid metadata rejected startup, valid
metadata started and health remained 503. To verify the actual container on
the MacBook, build the existing Dockerfile and use **local-only** fixtures:

```bash
docker build -f Dockerfile.cloud -t labnexus-phase8b1:local .
smoke=$(mktemp)
cat > "$smoke" <<'SMOKE'
APP_MODE=cloud
APP_ENV=production
DEMO_MODE=false
APP_PUBLIC_BASE_URL=https://synthetic-pilot.onrender.com
CORS_ORIGINS=https://synthetic-pilot.onrender.com
CLOUD_RATE_LIMIT_SECRET=synthetic-only-test-fixture-not-a-real-secret
DATABASE_URL=postgresql://synthetic:unused@unreachable.invalid/pilot?sslmode=verify-full&sslrootcert=system
CLOUD_HOSTED_ENABLED=false
CLOUD_AGENT_ENABLED=false
CLOUD_STUDENT_ENABLED=false
CLOUD_ISOLATED_TEST=false
CLOUD_RENDER_FREE_INGRESS=true
CLOUD_CONNECTIVITY_DIAGNOSTIC=false
AI_PROVIDER=disabled
RENDER=true
RENDER_SERVICE_TYPE=web
IS_PULL_REQUEST=false
RENDER_CPU_COUNT=0.1
RENDER_EXTERNAL_HOSTNAME=synthetic-pilot.onrender.com
RENDER_EXTERNAL_URL=https://synthetic-pilot.onrender.com
SMOKE

# Expected nonzero exit; sanitized CPU status is malformed.
docker run --rm --env-file "$smoke" -e RENDER_CPU_COUNT=invalid labnexus-phase8b1:local

# Valid simulated metadata; no DB connection or activation.
cid=$(docker run --rm -d --env-file "$smoke" -p 127.0.0.1:18080:10000 labnexus-phase8b1:local)
# Wait until "Application startup complete" appears.
docker logs "$cid"
curl -i -H 'Host: synthetic-pilot.onrender.com' http://127.0.0.1:18080/api/health
# Expected HTTP 503 cloud_boundary and private, no-store.
docker stop "$cid"
rm -f "$smoke"
```

These local fixture variables must never be added to the real Render service.
Actual provider metadata can only be established from the opt-in hosted
startup report, not these simulations.

## Ingress decision

The existing narrow-CIDR ingress is appropriate when the actual reverse proxy
networks and forwarding contract are independently verified. No published
stable ingress CIDR list or forwarding-header sanitation guarantee was found
for the applicable Render Free service. Do not guess a CIDR, trust all private
networks or enable Uvicorn's forwarding-header middleware.

Render's [Free service restrictions](https://render.com/docs/free) exclude
inbound private-network connections; its [web service documentation](https://render.com/docs/web-services)
specifies that the application port is inaccessible directly from the public
internet. Render documents managed TLS and redirecting HTTP at the edge
([TLS](https://render.com/docs/tls), web service documentation). This permits
an **exclusive edge ingress** profile for a confirmed Free web service using its
canonical onrender.com HTTPS URL, without claiming that any forwarding header
proves a request's origin. The profile requires explicit operator attestation
and corroborating [provider runtime variables](https://render.com/docs/environment-variables);
[compute plan documentation](https://render.com/docs/compute-plans) lists
0.1 CPU for Free web services. These variables are a consistency guard, not
peer authentication by themselves. The deployed 0.1-CPU value has not yet been
observed from inside Render.

The application checks a single exact Host, disables automatic proxy-header
handling, and removes all forwarding assertions used for transport, identity
or alternate path interpretation. Only the documented exclusive edge topology
permits treating the internal HTTP hop as HTTPS. It never uses a supplied
forwarded address for identity or rate-limiting. Existing HTTPS, allowed
Origin, CSRF, cookie, role, session, agent and rate-limit protections are retained.
Other deployment types retain the narrow verified CIDR requirement.
Public unauthenticated requests remain blocked before any database operation
while hosted mode is inactive.

**Mandatory topology conditions:** Free web service; no PR preview; no private
inbound traffic, custom reverse tunnel, alternate public listener or direct
bypass; canonical provider hostname; unmodified provider variables; one
application worker using the Docker command and `--no-proxy-headers`.
If the provider changes the documented isolation, plan, service type or
canonical host, disable the profile and reassess. Do not use it on paid
instances, private services, a general reverse proxy or other providers.
A separately managed and verified ingress firewall with narrow proxy peers is
an alternative if this topology cannot be confirmed; no new service is
authorized. Render Free has no production-availability guarantee.

## Hosted observations and limitations

Read-only public probes to the existing service returned HTTP 503
`cloud_boundary` (private, no-store) for health and protected application
paths, including requests with spoofed forwarding headers, and a foreign Origin.
HTTP redirected to HTTPS even with a client-supplied HTTPS forwarding assertion.
Public TLS certificate and hostname validation succeeded. A wrong Host produced
an edge/non-JSON error. These results establish the **inactive boundary**, not
per-control active-mode behavior or Render-to-Neon connectivity. The earlier
MacBook-to-Neon TLS/privilege verification is user-reported and is not a
Render-origin test.

Render Free does not provide shell/SSH or one-off jobs. The existing inactive
health response deliberately makes no DB connection. Neither it nor an
external request can establish DB reachability or inspect the restricted role.
No database credentials were retrieved. No database modifications were made.

## One-time opt-in diagnostic (requires approval before deployment)

The new startup diagnostic runs once per process only while inactive, only for
the explicit Render Free profile. It uses the existing configured PostgreSQL
engine and its `verify-full` CA/hostname validation, checks driver wire TLS,
and executes only catalog/privilege queries in a read-only transaction with
a five-second statement timeout. It checks the configured and actual database
and session identity, PostgreSQL major/exact minor version, restricted role
membership/attributes, schema privileges, user-object emptiness (excluding
extension-owned objects) and absence of an Alembic revision. The connection
is rolled back and disposed. It does not create an HTTP endpoint, write
a table, migrate, seed, provision users, reveal catalog details or mark
the app ready. Failures appear as false flags, never raw exceptions or DSNs.
See [PostgreSQL TLS](https://www.postgresql.org/docs/18/libpq-ssl.html)
and [Neon secure connections](https://neon.com/docs/connect/connect-securely).

### Consolidated approval and subsequent check

1. For the accepted Phase 8B checkpoint, follow the Phase 8B.1 procedure above.
   For earlier Phase 8B integration, check the target checkout and local changes
   on the MacBook. Apply the original Phase 8B integration patch only to the verified checkpoint (or a reviewed
   descendant with no conflicts). Run `git apply --check` before applying,
   and `git diff --check` afterward. Do not commit or push merely to test it.
2. Before approving deployment, confirm the existing Render instance is Free,
   web/Docker, canonical `labnexus-cloud-pilot.onrender.com`, with a single
   app port, no alternative inbound listener/tunnel and the existing Docker
   start command. Keep its health check TCP (do not use inactive HTTP
   `/api/health` as a success check). Do not create or override provider
   `RENDER_*` or `IS_PULL_REQUEST` variables.
3. Only upon separate approval for one diagnostic deployment, use these
   settings in the existing service, preserving the existing secret DSN
   configured for the restricted role and verified CA. No new resource,
   secret disclosure, billing or permission change is required.

   | Variable | Intended value |
   |---|---|
   | APP_MODE | cloud |
   | APP_ENV | production |
   | DEMO_MODE | false |
   | APP_PUBLIC_BASE_URL | https://labnexus-cloud-pilot.onrender.com |
   | CORS_ORIGINS | https://labnexus-cloud-pilot.onrender.com |
   | CLOUD_HOSTED_ENABLED | false |
   | CLOUD_AGENT_ENABLED | false |
   | CLOUD_STUDENT_ENABLED | false |
   | CLOUD_ISOLATED_TEST | false |
   | AI_PROVIDER | disabled |
   | CLOUD_TRUSTED_PROXY_CIDRS | unset/empty |
   | CLOUD_RENDER_FREE_INGRESS | true |
   | CLOUD_CONNECTIVITY_DIAGNOSTIC | true |
   | CLOUD_CONNECTIVITY_EXPECTED_DATABASE | labnexus (default) |
   | CLOUD_CONNECTIVITY_EXPECTED_ROLE | labnexus_runtime (default) |

4. Inspect the private service startup log. The one sanitized boolean record
   starts with `LabNexus Phase 8B connectivity:`. Required true flags:
   `configured_verify_full`, `target_matches`, `connected`, `verified_tls`,
   `read_only`, `postgresql_18`, `postgresql_18_7`, `database_matches`,
   `role_matches`, `runtime_restricted`, `schema_ready`, `database_empty`,
   `no_migration_revision`, `checks_completed`. `no_temp` is an additional
   hardening observation (temporary objects do not persist); if false, review
   policy before acceptance. A provider patch-version update requires review;
   never spoof or override version flags. If a mandatory check fails, stop,
   keep inactive and investigate without revealing the DSN. Share only the
   sanitized record, not raw logs, environment or secret values.
5. Confirm public HTTPS `/api/health` still returns 503 `cloud_boundary`.
   Disable `CLOUD_CONNECTIVITY_DIAGNOSTIC` after capture through an approved
   configuration restart. Keep activation and agent/student flags false.
   Rollback if needed: restore the prior deployment checkpoint and unset the
   two Phase 8B opt-ins; no database rollback is required for the read-only probe.
6. Accept 8B only after actual Render-origin results are reviewed. Phase 8C
   migrations require separate approval and controlled migration privileges;
   the runtime-role checks do not prove the future migration role's access.
   Do not migrate or activate as part of 8B.

## Local verification

The targeted suites use disposable synthetic data and real PostgreSQL 16.2
with a loopback TLS terminator using a synthetic CA (Psycopg 3.3.11, libpq
18.7). Valid certificates work; missing CA and mismatched hostname fail.
Privilege, ownership, emptiness, target mismatch, read-only and migration
preconditions were exercised. No real PostgreSQL 18.7 server was available
locally; a libpq client version is not the server version. The actual
Render-origin diagnostic is required to verify this server's connectivity,
version and preconditions. It does not establish full PostgreSQL 18.7
migration compatibility; that remains for controlled verification.

The isolated ingress tests simulate the edge and provider environment;
they verify forwarding-header spoof resistance, canonical Host, Origin,
authentication/agent boundaries and rejection of inconsistent configurations.
Existing real disposable PostgreSQL authorization, session/rate-limit,
schema-parity and loopback HTTPS-agent tests cover shared controls. Local Mode,
public demo and protected preview targeted regressions are included; no
physical agent or comprehensive native MacBook verification was repeated.

Final targeted run: **205 passed, zero failures**: 107 configuration, ingress,
diagnostic and preview/shared tests; 39 real PostgreSQL database-parity tests;
36 real PostgreSQL cloud access/security tests; 23 live loopback HTTPS-agent
integration tests. Existing Starlette/httpx deprecation warnings were emitted.
Patch application and file parity were verified against a second pristine
reconstruction of the deployed checkpoint. Frontend and migrations were
unchanged; the integration run used the prior production frontend build.

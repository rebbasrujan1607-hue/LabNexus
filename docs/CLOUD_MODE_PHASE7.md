# LabNexus Cloud Mode — Phase 7: deployment preparation

> Phase 8B provides a separate, explicitly opted-in [Render Free ingress and connectivity verification](CLOUD_MODE_PHASE8B.md). It supersedes the requirement to discover proxy CIDRs for that restricted topology only. Hosted activation is still disabled; the generic trusted-CIDR path remains unchanged.

**Status:** Prepared, not deployed or activated. No infrastructure has been created. The
source baseline is the 353-file archive from checkpoint
`da99a5c17571bc848bb081fb6f8b682cb1116586`, SHA-256
`8f0cc89fffe181257c09efa073a2f4dd24b87f5e21c62b917b8520613df26bce`.
The integration patch targets that exact source, not `deploy/vercel-preview`.

## 1. Hosting decision (official documents checked 2026-12-27)

Use **one Render web service** with `Dockerfile.cloud`: build the React/Vite
frontend in the image and serve it using the existing FastAPI SPA route. Staff
browsers, student access and synthetic agents use a single canonical public HTTPS
origin. This avoids cross-site session cookies, an unverified external rewrite,
a second cache and a second public API origin. Leave the existing Vercel
fictional preview, protected Render preview and all Local Mode configurations alone.
No new provider-specific SDK, database migration or telemetry schema is introduced.

| Provider | Verified current free capabilities and limitations | Decision |
|---|---|---|
| [Vercel Hobby](https://vercel.com/docs/plans/hobby), [terms](https://vercel.com/legal/terms), [limits](https://vercel.com/docs/limits), [private Git collaboration](https://vercel.com/docs/deployments/troubleshoot-project-collaboration) | No subscription cost; Hobby terms limit use to personal or non-commercial projects. Official allowances include 100 GB fast data transfer, 10 GB origin transfer, 1M CDN requests, 4 CPU-hours, 360 GB-hours provisioned function memory and 1M function invocations. External rewrites have a 120s timeout; Hobby overages may pause features/account. Private repository collaboration is limited. | Suitable for the existing approved fictional demo subject to terms. Education is not a blanket commercial/institutional exemption. No institutional Vercel traffic or secret configuration in Phase 7. A Vercel frontend/rewrite requires terms eligibility, authenticated ingress design and cookie/cache checks; ordinary transparent rewrites do not prove trusted peer identity. |
| [Render Free instances](https://render.com/docs/free), [compute plans](https://render.com/docs/compute-plans), [pricing](https://render.com/pricing), [web services](https://render.com/docs/web-services) | Hobby workspace is $0, oriented toward personal/prototype projects. One free instance has 0.1 CPU and 512 MB RAM; workspace shares 750 free compute hours/month, 5 GB included outbound transfer and 500 build minutes. Idle suspension after 15 min; wake-up around one minute. Ephemeral disk, no free persistent disk or SSH/shell; Render explicitly discourages production workloads on free instances. A continuously connected service can use 720–744 monthly hours; other free services share that allowance. Free external traffic (including DB access) may be suspended for uncommonly high volume. Without payment details, exhausted transfer suspends services and exhausted build minutes prevents new builds; adding payment details can permit charges (published public outbound overage $0.15/GB; check billing before any approval). | Technically plausible for a short synthetic pilot only. Do not attach a paid plan or payment method. No assurance for institutional continuous monitoring. Use external persistent PostgreSQL, one worker, no runtime writes to ephemeral files. |
| [Neon plans](https://neon.com/docs/introduction/plans), [pricing](https://neon.com/pricing), [scale-to-zero](https://neon.com/docs/introduction/scale-to-zero) | Free $0; 100 projects, 10 branches/project; **1 GB PostgreSQL storage/project**, 20 GB total account cap, 100 CU-hours/project/month, public network transfer 5 GB/project/month, autoscaling up to 2 CU (8 GB RAM). 0.25 CU minimum example = about 400 active hours/month; inactivity for 5 min suspends compute. Quota exhaustion can suspend compute; storage exhaustion blocks writes. Six-hour instant restore history (subject to 1 GB change history), one manual snapshot, community support, no uptime SLA/advanced compliance features. The current published 1 GB limit supersedes older 0.5 GB descriptions. | Adequate for short synthetic experiments, not perpetual record retention or an always-on deployment. Confirm institution/data-hosting eligibility, regional location, retention and any required agreements independently; no automatic educational exemption. Paid Launch/Scale are usage-based (published compute $0.106/$0.222 per CU-hour, plus storage/other usage) and not authorized. |

Additional current official references: [Render bandwidth](https://render.com/docs/outbound-bandwidth),
[build pipeline](https://render.com/docs/build-pipeline), [deployment commands](https://render.com/docs/deploys),
[Docker secrets](https://render.com/docs/docker-secrets), [health checks](https://render.com/docs/health-checks);
[Vercel environment variables](https://vercel.com/docs/environment-variables) (64 KB combined for supported runtimes;
do not expose secrets through Vite-prefixed variables), [fair use](https://vercel.com/docs/limits/fair-use-guidelines);
[Neon TLS](https://neon.com/docs/connect/connect-securely), [pooling](https://neon.com/docs/connect/connection-pooling),
[connection choice](https://neon.com/docs/connect/choose-connection).
Check the console's current allowance and terms before approval; provider policies may change.
No provider account, payment card, credits, or paid upgrade has been created or requested by this phase.
Free plans are not a commitment to host personal/institutional data; written institutional approval
and applicable privacy/compliance review remain mandatory.

### 2–10 device pilot estimate

Phase 6.1 documented measured growth from 20 reporting rounds (19 checks, 120 software entries,
concurrency 8, inventory changes, fault/recovery/replay), and projections in
[CLOUD_MODE_PHASE6_1.md](CLOUD_MODE_PHASE6_1.md). Phase 6.2's accepted 500-device
matched result was ingestion p50 54.39–55.14 ms, p95 73.28–74.52 ms; API CPU
89.48–89.92 s versus 127.27 s, sampled peak RSS 182.72–185.84 MiB versus
196.80 MiB, allocated growth 13.17–14.47 MB versus 16.02 MB. These are the
accepted local measurements, not a provider capacity test. Exact 2/10 values from
those final MacBook runs were not included in the supplied archive, so Phase 7
re-ran the **unchanged authoritative Phase 6.2 source** at those sizes, with the
same benchmark (20 rounds, concurrency 8); only process-counter collection
was adapted from macOS ps to Linux /proc, and the database used the disposable
loopback TLS terminator described below. This is a new local measurement,
not an assertion about the earlier MacBook runs or hosted provider latency.

| Devices | Ingest requests | JSON body bytes | Ingest p50 / p95 ms | API CPU s | Peak RSS MiB | Allocated growth bytes |
|---:|---:|---:|---:|---:|---:|---:|
| 2 | 41 | 197,525 | 95.92 / 237.23 | 1.70 | 110.69 | 278,528 |
| 10 | 201 | 880,209 | 184.34 / 356.26 | 5.73 | 118.69 | 745,472 |

The benchmark verified 40/200 unique receipts, 38/190 current diagnostic
states, 42/194 diagnostic events and 10/50 resource buckets; replay did not
duplicate records. Actual dashboard status p95 was 50.64/76.72 ms. The short
2/10-device run extrapolates to about 0.147/0.394 GB/month allocated growth
on the class-hours schedule, broadly consistent with Phase 6.1. CPU and memory
are sampled on the test host, not on Render. The proxy and short-run workload
can materially change measured latency and allocation.

| Devices | Reports per month (1/min, 8 h/day, 22 days) | Phase 6.1 allocated GB/month (projection) | 24x7 reports, 30 days | 24x7 growth extrapolation |
|---:|---:|---:|---:|---:|
| 2 | 21,120 | 0.160 | 86,400 | ~0.65 GB |
| 10 | 105,600 | 0.359 | 432,000 | ~1.47 GB |
| 50 | 528,000 | 1.324 | 2,160,000 | ~5.42 GB |
| 100 | 1,056,000 | 2.452 | 4,320,000 | ~10.0 GB |
| 500 | 5,280,000 | 6.341 | 21,600,000 | ~26 GB |

Assumptions, not quotas: the prior matched 500-device run used 43,828,999 JSON
request + response body bytes across 10,001 ingest requests (roughly 4.38 KB/report).
At 2/10 devices the class-hours projection is roughly 93/463 MB combined body
traffic per month, excluding headers, TLS, frontend, setup ZIP/icons, report
retries, database SQL traffic and queries. Dashboard status was about 6 KB/device
at 50 devices. A hypothetical full-fleet snapshot every 30s for one visible
browser during those hours adds roughly 0.25/1.27 GB at 2/10 devices, respectively;
actual directory/detail polling is scoped and visibility-aware. Additional
browsers, external PostgreSQL traffic, retries and inventory changes can push
Render's 5 GB shared outbound or Neon's 5 GB egress ceiling. Measure actual
provider counters rather than equating HTTP JSON with PostgreSQL wire bytes.

Even at 0.25 CU, 24x7 operation needs about 180 CU-hours per 30 days, exceeding
100 independently of fleet size. An 8h x 22-day schedule at minimum compute
costs about 44 CU-hours plus wake-up tails and dashboard/admin activity;
autoscaling increases this. Phase 6.1 projections do not include fresh DB
baseline/index size, backups, growth variation and MVCC/maintenance overhead.
At 10 devices, even class-hours growth reaches 1 GB within roughly three months
before baseline size; 2 devices take roughly six months under that projection.
Continuous 10-device reporting may exceed storage in its first month.
The CPU/RSS improvement is encouraging, but a 0.1 CPU hosted instance, database
network latency, Argon2 sign-in bursts and provider restarts were not measured
in that benchmark. No 50–500 device free-tier capacity is claimed. Remain with
a limited 2-device synthetic trial, then at most 10 only after monitoring actual
quotas. Stop/disable before 70–80% of any free allowance; do not delete history,
artificially keep services awake, or create extra projects to evade quotas.
For production continuity use institution-approved capacity/hosting, or a
suitable institution-managed always-on server with verified HTTPS and PostgreSQL.
Keep the Local installation if no approved always-on infrastructure exists.

## 2. Required approvals — do not perform these steps in Phase 7

1. **User / institution:** authorize a synthetic-only pilot, provider terms
   eligibility, region, data policy, budget (free-only), staff access boundary
   and operational owner. Confirm provider accounts may be used without billing.
2. **User:** Apply the supplied patch only to a clean `cloud-mode-development`
   working tree at the accepted Phase 6.2 checkpoint. Inspect the diff, run tests,
   review code and commit locally as approved. Do not use the earlier preview
   branch. Any future push/remote deployment is a separate explicit approval.
3. **User:** Review the ingress blocker below before allowing activation. If it
   cannot be resolved securely, do not set `CLOUD_HOSTED_ENABLED=true`.

### Patch handoff (local MacBook only, no push/deployment)

From the repository root with a verified clean working tree:

```sh
git status --short
git branch --show-current
git rev-parse HEAD
git apply --check /path/to/LabNexus_Cloud_Mode_Phase7.patch
git apply /path/to/LabNexus_Cloud_Mode_Phase7.patch
git diff --check
git status --short
```

The archive has no .git metadata, so the patch is based on its file content, not
a claimed reconstruction of the original Git commit object. Stop if the
MacBook baseline differs or the patch check fails. Do not apply over ongoing
local work. In this environment the existing user repository and the live database
were not accessed or modified.

## 3. Provider setup (future approved manual operations only)

- **Neon:** Create a separate Free project/database designated for synthetic
  LabNexus Cloud Mode, choose authorized region close to backend. Do not
  import SQLite, institutional staff or credentials. Use a dedicated migration
  owner role and preferably a separate non-owner runtime role; require strong
  random password. Obtain the **direct** connection details. Use verified TLS,
  URL-encode the password, and require channel binding when compatible.
- **Render:** Create a distinct Free Docker web service in an eligible workspace
  with auto-deploy off, private repository access as approved, root at repository
  root, branch `cloud-mode-development` only after an approved push. Dockerfile
  path `./Dockerfile.cloud`. No Blueprint is installed or automatically created.
  Build: image runs `npm ci`, `npm run build`, backend `pip install` and
  `pip check`. Startup: image CMD, one unprivileged Uvicorn worker listening on
  provider `PORT`, no implicit proxy headers, no access logs. A per-worker two-job Argon2id concurrency cap bounds password hashing memory on 512 MB instances without changing the password hashing parameters or persistent rate limits. No pre-deploy hook,
  no automatic DDL; free services lack the paid pre-deploy command and shell.
  Set optional health path only after validating the ingress check. Default
  TCP health check is appropriate for the intentionally inactive preparation
  service; it proves only port availability. External HTTPS `/api/health`
  must prove DB readiness after approval.
- **Vercel:** Leave the existing demo project's settings, `vercel.json` and
  branch unchanged. Do not set cloud mode or a PostgreSQL URL on Vercel.
  No cross-origin frontend/private API connection is supported in this phase.
  This preserves the existing fictional demo and protected preview isolation.

### Environment variables (server only unless explicitly public)

Use a separate protected environment/secret file outside the checkout,
or provider runtime secret UI. Never set DB or agent credentials as VITE_*
variables, Docker build ARGs or source text. No secrets in build logs, shell
history, command arguments, screenshots, Slack or repo. Use safe prompts for
credentials and keep a private operator secret manager. Example placeholders
are intentionally nonfunctional; replace manually only following approval.

| Name | Future server value |
|---|---|
| APP_MODE | cloud |
| APP_ENV | production |
| DEMO_MODE | false |
| PUBLIC_DEMO_ENABLED / PREVIEW_AUTH_ENABLED | false / false |
| CLOUD_ISOLATED_TEST | false |
| CLOUD_HOSTED_ENABLED | **false** (do not enable now) |
| CLOUD_AGENT_ENABLED / CLOUD_STUDENT_ENABLED | false / false, separate explicit later gates |
| APP_PUBLIC_BASE_URL | https://your-approved-host.example.invalid (exact canonical HTTPS origin, no path) |
| CORS_ORIGINS | same exact origin, no wildcard |
| CLOUD_TRUSTED_PROXY_CIDRS | empty for preparation. Verified narrow actual ingress IP networks only, comma-separated; no blanket private range or wildcard |
| DATABASE_URL | postgresql+psycopg://&lt;role&gt;:&lt;encoded-password&gt;@&lt;direct-neon-host&gt;/&lt;db&gt;?sslmode=verify-full&sslrootcert=system&channel_binding=require |
| CLOUD_RATE_LIMIT_SECRET | independent cryptographically random secret (32+ characters) |
| CLOUD_SESSION_SECONDS | 28800 max; Institution may set shorter (minimum 300 seconds) |
| AI_PROVIDER / AI_FALLBACK_ENABLED | disabled / true (rule-based assistant only) |
| AI_TROUBLESHOOTING_ENABLED / GROQ_TROUBLESHOOTING_ENABLED / GROQ_DEVELOPER_DEMO_ENABLED / GROQ_LOCAL_DEVELOPMENT_ENABLED | false |
| AI_API_KEY / GEMINI_API_KEY / GROQ_API_KEY | unset |
| MONITORING_LAN_ENABLED / LOCAL_TRUSTED_PROXY / MONITORING_OPERATOR_TOKEN / LAN certificate paths | false / unset |
| FRONTEND_DIST_DIR | /app/frontend-dist (image default) |

The Docker image fixes the **public, non-secret** frontend build setting
`VITE_CLOUD_MODE=true`; keep `VITE_API_BASE_URL`, `VITE_PUBLIC_DEMO` and
`VITE_PROTECTED_PREVIEW` unset. Vite rejects contradictory Cloud builds.
Browser requests use relative `/api` only, same-origin credentials,
no-store, no redirects and bounded cold-start wait; writes are never replayed
automatically. Backend cookies remain Secure, HttpOnly, SameSite=Strict,
host-only; CSRF is obtained from the staff session in memory. Student grants
use the existing anonymous workflow; do not share a student's grant publicly.

### Mandatory ingress blocker

Render documents that its load balancer terminates HTTPS, forwards HTTP to the
service and that the public-facing port is not directly Internet-reachable.
It does **not** establish a documented narrow, stable set of trusted ingress
socket peers or a header overwrite guarantee in the official pages reviewed.
Private service traffic may also reach a web service. Do not infer trust from
`RENDER=true`, a private source range, `X-Forwarded-For`, or the inbound
`Host` alone. Before any activation, obtain provider/administrator confirmation
of the actual exclusive ingress ranges and verify that inbound client-supplied
forwarded scheme/host headers are stripped or overwritten. Verify both external
and private-path direct requests cannot bypass the guard. Do not trust broad
CIDRs or disable `--no-proxy-headers`. The application rejects unknown socket
peers, duplicate/invalid forwarding headers, mismatch hosts, non-HTTPS
forwarded proto, cross-site requests and spoofed forwarding identities. It
never treats forwarded IPs as caller identity. If exclusivity and overwrite
cannot be verified, **Render hosted activation is blocked**. Prefer an
institution-managed explicitly trusted TLS reverse proxy with a restricted
backend port; no alternative paid resource is authorized.

## 4. Database preparation, backup and admin (future approved only)

The existing five Alembic revisions, PostgreSQL integrity constraints and
Phase 6.1/6.2 optimizations are untouched. Use direct PostgreSQL endpoints for
the pilot, migrations and backups. Neon PgBouncer transaction pooling supports
up to 10,000 client connections, but the actual server capacity is smaller:
about 112 direct connections at 0.25 CU (provider example), shared across roles.
This API has bounded SQLAlchemy pool (5 + 5 overflow), a separate same-size
persistent rate-limit pool, connection health checks, 5s connect timeout,
10s pool wait, 300s recycle and UTC; remote DB sessions have 30s statement,
10s lock and 30s idle-in-transaction timeouts. One runtime worker uses at most
approximately 20 pooled client connections plus explicit operator connections.
Direct mode avoids relying on unverified PgBouncer startup options,
session/prepared statement expectations. Pooled endpoint names are rejected
for Phase 7; revisit after real provider transaction-pooling tests, disabling
or verifying driver preparation and session settings. Do not switch URLs by
blindly changing SSL parameters. Require `sslmode=verify-full` and explicit
CA trust. `sslrootcert=system` requires suitable libpq (17+); alternatively
use the verified CA bundle path on that host, such as
`/etc/ssl/certs/ca-certificates.crt` on Debian. Verify actual TLS and hostname.
Never weaken to `require`, `prefer` or `disable`. Certificate and DNS failures
must block connection. Neon may accept `channel_binding=require`; verify using
the approved driver and provider, not by weakening TLS.

Set the server variables from the protected **migration-role** environment,
with `CLOUD_HOSTED_ENABLED=false`, `CLOUD_AGENT_ENABLED=false`. On the authorized
operator's machine, from a separate reviewed source copy **without the live
Local Mode .env or data directory**, in the isolated Python environment (use
the declared backend requirements). Do not overwrite or load the MacBook's
existing local configuration:

```sh
python -m pip check
PYTHONPATH=backend python -m app.cloud_migrate --apply
PYTHONPATH=backend python -m app.provision_cloud_admin
PYTHONPATH=backend python -m app.cloud_migrate --check
```

Do not put the password in CLI arguments; the administrator command prompts
twice with hidden input, enforces existing Argon2id and initial-admin-only
rules. Do not use default staff IDs/passwords. The migration command requires
explicit apply; it acquires the existing database-wide transaction lock,
upgrades only to the known Alembic head, rejects unversioned nonempty databases,
and never invokes demo seeding. A repeat apply at head is safe. The admin
command does not run hosted migrations. The check is read-only; verifies
actual encrypted connection, head revision and active cloud identity/Argon2id
administrator. Hosted startup does not run DDL and fails closed on readiness
failure. No rollback/downgrade runs automatically.

Before any **future** update, disable traffic and verify backup from direct
connections using a compatible PostgreSQL client, a private password file
(0600) or approved credential prompt, and verified TLS. Use a protected
destination outside the repository. For example, after setting approved
PGHOST, PGDATABASE, PGUSER, PGSSLMODE=verify-full, PGSSLROOTCERT and the private
password mechanism, run:

```sh
umask 077
pg_dump --format=custom --no-owner --file=/private/path/labnexus-reviewed.dump
pg_restore --list /private/path/labnexus-reviewed.dump
# Restore only to a separate, explicitly verified disposable database.
# Set PGDATABASE to the empty recovery target first; never use --clean on live DB.
pg_restore --no-owner --exit-on-error --dbname="$PGDATABASE" /private/path/labnexus-reviewed.dump
```

Verify row counts, foreign keys, migration revision, active admin identities,
cloud sessions and agent credential revocation, complaint uniqueness, 19
integrity triggers and monitoring receipts/states/buckets in the restored copy.
Never copy a live local SQLite file or its credentials. Store backup encrypted
with institution-approved access, retention and recovery tests. Neon Free
restore window alone is insufficient for production backup. For role separation
grant runtime only required table read/write and sequence usage in dedicated
schema, including read of Alembic version and PostgreSQL health; do not grant
DDL or owner privileges. Verify privileges and restore procedure in disposable
PG before activation. A schema-changing update requires a dedicated backup /
restore rollback and compatibility review; rolling back just code is allowed
only when schema is demonstrably compatible. Never downgrade live records.

## 5. Controlled activation and synthetic verification (later explicit approval)

1. Verify actual TLS, database head and admin preflight, separate runtime role,
   exact origin and verified ingress ranges. With activation still off no API,
   frontend or agent route returns records; health returns 503/inactive and
   startup performs no DB migration. A missing/unsafe configuration fails
   validation. Keep no AI keys.
2. Only following explicit provider and institutional approval, while no real
   records exist, set `CLOUD_HOSTED_ENABLED=true` and approved
   `CLOUD_TRUSTED_PROXY_CIDRS` in the new separate service. Use the runtime
   role URL. Confirm startup succeeds, then check HTTPS origin
   `/api/health` for healthy/connected and `runtime_mode=cloud`.
   A 403 suggests ingress mismatch; do not bypass. A 503 suggests readiness,
   inactive mode or provider outage; review only sanitized errors.
3. Verify sign-in/logout, expiry, account revocation and role/lab scope using
   synthetic admin/faculty/assistant. Check direct unauthorized requests,
   invalid Host/Origin/forwarded headers, HTTPS cookie flags, read-only
   independent public demo and private response no-store behavior. Review
   dashboard, labs/computers, repairs, faults, knowledge, exam readiness,
   analytics and rule-based assistant. Only actual authorized synthetic records
   should appear. Enable `CLOUD_STUDENT_ENABLED=true` only for approved
   anonymous grant testing; ensure no names/roll numbers or public record
   enumeration. Use temporary grant and verify duplicate prevention.
4. Only after further explicit approval enable `CLOUD_AGENT_ENABLED=true`,
   register synthetic computer in synthetic lab, download single-use setup
   bundle through authorized staff, inspect `runtime_mode=cloud` and exact
   `server_url=https://approved-host`. Bundle contains sensitive short-lived
   enrollment code; retain only briefly and securely. Phase 5/6 agent already
   uses outbound HTTPS, public CA verification, no redirects/proxy-env overrides,
   bound identity, private credential storage, consent gates, backoff/reconnect,
   idempotent reporting and inventory delta. Local CA/Bonjour/LAN settings are
   not used. Use isolated synthetic process, not an actual institutional device.
   Check dashboard status, metrics, inventory changes, offline/stale threshold,
   reconnect and accepted report replay; retire/revoke test credential.
   Wake the backend before issuing short-lived enrollment grants; if enrollment
   response is lost, rotate/reissue rather than retrying a consumed token.
5. Monitor provider compute, storage, bytes, build minutes, request latency,
   memory, actual per-agent response/DB traffic, suspension, and rate limits
   daily for limited pilot. At 70–80% allowance, stop synthetic agents and close
   browser, disable operations or suspend service. Do not use keep-alive pings
   to evade idle suspension. Predictable availability is not promised.
6. **Rollback:** disable cloud agent/student flags, then hosted activation;
   disable service ingress or suspend service if necessary. Revoke synthetic
   device credentials and staff sessions if safe/authorized, preserve records
   and backup, review deployment logs (no raw telemetry). Do not delete data,
   downgrade schema, change Local Mode or repoint the public demo. Resume only
   after review and explicit approval.

## 6. Verification and reproducibility

Run `npm ci` using the declared lockfile, `npm test`, and separately
`VITE_CLOUD_MODE=true npm run build`, public and protected preview builds.
A contradictory Cloud/preview build must fail. If Docker available, review
`docker build -f Dockerfile.cloud -t labnexus:phase7 .` locally with no secrets
in build args. This environment had no Docker daemon/CLI; actual image build,
Render ingress and Neon endpoint remain unverified. Fresh offline npm ci
was attempted but the cache lacked the required Vite tarball; backend wheel
cache was also empty. Existing isolated declared dependencies were used for
the successful builds/tests and pip check; repeat full dependency installation
on the MacBook/approved build environment with registry access before any
deployment.

Use only a separate disposable loopback PostgreSQL cluster and synthetic data.
For real PG parity/readiness set `LABNEXUS_TEST_POSTGRES_URL` to the dedicated
loopback postgres database with verified TLS, then run
`LABNEXUS_TEST_BACKEND=postgresql python -m pytest -q backend/tests/test_database_backends.py`
and `python -m pytest -q backend/tests/test_cloud_deployment.py`.
The latter requires real PG TLS and tests rejected missing migration/admin,
repeated initialization, unknown revision, nonempty unversioned DB and
simulated trusted/untrusted ingress. For existing cloud access/agent tests
use distinct databases prefixed `labnexus_test_`, set APP_MODE=cloud,
APP_ENV=production, DEMO_MODE=false, CLOUD_ISOLATED_TEST=true, and a generated
test rate-limit secret; no hosted flag. Cloud access uses
`APP_PUBLIC_BASE_URL=CORS_ORIGINS=https://labnexus.test` and TestClient.
For the agent suite start Uvicorn with an isolated certificate signed by a
disposable test CA, matching loopback origin, `--no-proxy-headers`,
`--no-access-log`, `CLOUD_AGENT_ENABLED=true` and
`LABNEXUS_PHASE5_TLS_CA` pointing to the CA. Run
`python -m pytest -q backend/tests/test_cloud_agent.py`. Never use provider URLs
or live databases in these tests. Existing tests now require the explicit
isolated flag, not just the broader Cloud runtime.

Phase 7 used real PostgreSQL 16.2 with a disposable loopback TLS terminator
(the provided PostgreSQL binary itself lacks native SSL). Psycopg actually
verified the terminator's certificate and hostname; real SQL transactions,
migrations, constraints and preflight were exercised behind it. FastAPI
also ran on a separate verified HTTPS endpoint; the production React build
was served via SPA deep link and health verified. This is a TLS-terminating
integration simulation, not native PostgreSQL SSL or Neon verification.
A separate disposable PostgreSQL backup/restore drill preserved one synthetic
lab/device/admin, the head revision 0005_intelligent_storage and all 19
non-internal integrity triggers. pg_dump and pg_restore used only the disposable
loopback port because the available CLI lacks native TLS; restored readiness
was confirmed again through the TLS terminator. Production backup transport
and Neon restoration remain unverified. Hosted activation was simulated only at isolated configuration/ASGI boundary,
not enabled on external infrastructure. 69 targeted config/startup/preview/
deployment tests, 39 real PostgreSQL parity, 36 cloud auth/authorization,
23 real HTTPS agent integration, 74 frontend tests and 64 agent standalone
tests passed; 3 platform-specific agent tests skipped. Cloud production,
Local, public-demo and protected-preview Vite builds passed; invalid Cloud/preview
build was rejected. pip check passed (Python 3.12.16, FastAPI 0.141.1, SQLAlchemy 2.1.10, Psycopg 3.3.11, Alembic 1.20.1; Node 24.24.0/npm 11.21.3). Build emitted an existing-size warning
on the ~504 KB minified JS chunk, not a failure. Native macOS Local Mode,
physical device tests, browser visual regression and provider deployment are
deferred/unverified; do not interpret these results as live readiness.

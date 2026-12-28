# LabNexus — Phase 8B consolidated closeout and Phase 8C preparation

**Authoritative source:** GitHub branch `cloud-mode-development`, commit
`561d3440133560dcde4c4438f2ff86dca60d2b3b`. This guide supersedes the previous
8B.1–8B.3 deployment procedures. Only an inactive synthetic pilot is in scope.
Do not run the Phase 8C commands or switch on hosted access without separate
approval. No billing, resources, live database writes, deployment or Git writes
were performed in this task.

> **Subsequent ingress option:** [authenticated signed gateway](CLOUD_MODE_SIGNED_INGRESS.md). The historical direct Render Free blocker below is unchanged. The alternative requires a separately approved, verified parked Worker handshake before Phase 8C.

## 1. Status, decision and acceptance

| Requirement | Evidence and disposition |
|---|---|
| Render → Neon IPv4, verified TLS, SCRAM channel binding, restricted runtime authentication, PostgreSQL 18.7 | Operator-confirmed successful Phase 8B.3 hosted result; accepted, not re-run. |
| Database empty before initial migration | Operator confirmed all 20 sample rows and seven dependencies were inspected; approved cleanup committed; post-cleanup relation inventory zero rows; standard plpgsql preserved. Confirm the complete existing catalog predicate (including routines/types) once below, unless already verified. |
| Runtime principal | Operator-confirmed restricted role. No database/schema ownership/CREATE, membership or elevated flags; no migration credentials on Render. |
| TEMP privilege | Optional hardening; not a functional or initial connectivity prerequisite. Report independently. Recommend removal on the dedicated database during separately approved Phase 8C. |
| Inactive request boundary | Operator-confirmed HTTP 503 cloud_boundary; local regressions and real local startup command verify parked mode. |
| Render Free active ingress | **Blocked**. CPU is not provider plan identity or proof of edge-only network topology. Matching CPU, spoofed headers, dashboard assertion or manually set provider env cannot activate. |
| Phase 8B | Connectivity/security **inactive pilot** acceptance is ready subject to the one final catalog/parked deployment check. Active ingress remains explicitly unaccepted. |
| Phase 8C | Procedure prepared. **Do not start migrations or activate** until the effective plan/topology issue is resolved and the user approves. No production availability claim. |

### TEMP: not a driver dependency

PostgreSQL [18 privileges](https://www.postgresql.org/docs/18/ddl-priv.html)
distinguishes database TEMPORARY from CREATE; PUBLIC normally has CONNECT and
TEMPORARY by default. TEMP grants session-local temporary tables, not permanent
schema creation. [CREATE TABLE](https://www.postgresql.org/docs/18/sql-createtable.html)
documents the lifetime and search-path precedence of temporary tables.
An exploited runtime could consume session resources or shadow unqualified
relation names; therefore TEMP removal is worthwhile least-privilege hardening,
not a substitute for blocking ownership, permanent DDL or elevated roles.
No application trigger uses SECURITY DEFINER; the PostgreSQL trigger functions
in `backend/app/db_migrations/integrity_v1.py` run as invoker. Preserve plpgsql.
No application PostgreSQL query creates TEMP tables or uses pg_temp.
The engine uses normal SQLAlchemy pooling, rollback, pre-ping and
SQLAlchemy's [pool reset](https://docs.sqlalchemy.org/en/20/dialects/postgresql.html#temporary-table-resource-reset-for-connection-pooling)
does not require creating temporary tables. Psycopg's
[prepared statements](https://www.psycopg.org/psycopg3/docs/advanced/prepare.html)
use session protocol state, not temporary relations. All five migrations in
`backend/app/db_migrations/versions/` use regular PostgreSQL schema DDL and
ordinary INSERT/SELECT/ALTER; Alembic's [batch operations](https://alembic.sqlalchemy.org/en/latest/batch.html)
normally use PostgreSQL ALTER rather than the SQLite move/copy workflow.
Migration DDL belongs exclusively to its owner role.

The sanitized connectivity log now calculates `database_prerequisites_passed`
from a complete, successful worker report: configured verify-full and required
channel binding, target/database/role match, successful driver TLS and
SQLAlchemy connect, read-only PostgreSQL 18.x catalog check, restricted
runtime/schema privileges, empty DB, no migration revision, completed worker
and no hard deadline/error. `no_temp` and exact `postgresql_18_7` remain
separate information; no security checks on permanent DDL or role membership
have been removed. A missing or incomplete report cannot pass. This is
**empty-database preparation evidence only**, not activation or runtime
authorization. PostgreSQL minor upgrades are expected; the known 18.7 result
remains accepted.

### Actual ingress security boundary

Authoritative sources:
- [Render Free limitations](https://render.com/docs/free) and
  [private networking](https://render.com/docs/private-network) state Free web
  services cannot receive private network traffic. Paid web services can
  receive it through their application port. [Web services](https://render.com/docs/web-services)
  describes public HTTP→HTTPS redirection and TLS termination to backend HTTP.
- [Default environment variables](https://render.com/docs/environment-variables)
  describe RENDER_CPU_COUNT as allocation, RENDER_SERVICE_ID as service identity,
  RENDER_INSTANCE_ID as instance identity, and RENDER_GIT_COMMIT as commit.
  Neither CPU, RAM, cgroup limits nor WEB_CONCURRENCY is an authoritative
  network policy or effective-plan field. The observed unexpected_numeric
  classification cannot be explained conclusively from the published metadata.
- [Retrieve service](https://api-docs.render.com/reference/retrieve-service)
  and [service fields](https://api-docs.render.com/reference/service-fields)
  expose control-plane configuration including serviceDetails.plan.
  [Compute plans](https://render.com/docs/compute-plans#changing-a-services-compute-plan)
  explicitly state the plan change takes effect on a successful deployment;
  API configuration can precede application. [List instances](https://api-docs.render.com/reference/list-instances)
  and [retrieve deploy](https://api-docs.render.com/reference/retrieve-deploy)
  do not document an effective plan or inbound topology attestation bound to
  the currently serving instance. A one-time Free response alone is insufficient.
- [Render API keys](https://render.com/docs/api-keys) document scoped access.
  No API key or API client is added to LabNexus. No recurring API calls.

The old active rule combined exact CPU with configuration and metadata,
then treated HTTP from any peer on that claimed topology as HTTPS. Its
trust depended on the assumption CPU identifies Free, which is not an
authoritative proof of isolated ingress. The patch rejects all Render
active requests and startup attempts (including nominal CPU=0.1, even with
stale readiness or an incorrectly constructed Settings object). It does
not normalize HTTP to HTTPS for Render or accept arbitrary forwarded
headers. The alternative verified narrow trusted-proxy CIDR path and
isolated test TLS path are unchanged; neither is a workaround for Render.
Do not enter private network ranges or arbitrary trusted CIDRs.

The legacy-named CLOUD_RENDER_UNVERIFIED_PLAN_DIAGNOSTIC flag now explicitly
selects inactive quarantine, independent of CLOUD_CONNECTIVITY_DIAGNOSTIC.
It can start with the observed positive unexpected_numeric or matching nominal
CPU while all other checks pass. Known paid, malformed, missing, or mismatched
provider metadata still reject. `matches=false` and
`active_ingress_verified=false` can never be mistaken for a trusted ingress;
`metadata_matches` reports provider consistency only and
`profile_checks_match` reflects the full inactive profile checks.
`inactive_quarantine_candidate=true` does not enable any route or database
connection; `diagnostic_only_candidate` is true only if the probe is on.

**One remaining external question:** Ask Render support to confirm a supported
runtime effective-plan/topology proof for the exact existing Free Docker web
service and explain why its CPU value is unexpected. Ask whether its effective
plan and no-private-ingress property can be verified for the actual running
RENDER_SERVICE_ID, RENDER_INSTANCE_ID and deploy/commit, including transitions
from paid to Free and Free to paid, and whether a provider-managed immutable
plan field or verified reverse-proxy identity is available. Keep those
identifiers private in the provider support channel. Verify Dashboard Compute
Free, correct service, successful deployed commit, no preview, one instance,
no pending plan change. If Render explicitly confirms a control-plane endpoint
attests the effective serving instance and its topology until instance change,
a separately approved startup verifier can use it, check service/instance/
deploy identity, require Free, and fail closed on unavailable/mismatched/stale
proof. If a read-only API key is required, ask for separate approval; prefer
one private operator verification of service metadata using scoped Services
Read access, never environment/secret retrieval and never a permanent key
in the app without an approved design. No credential is needed to obtain the
support answer. If provider proof is not available, active Render ingress
remains blocked; no assumption or operator Boolean substitutes for proof.

## 2. Single consolidated operator procedure (Phase 8B only)

1. In the MacBook terminal at the LabNexus repository, check branch
   `cloud-mode-development`, clean status and exact HEAD:

   ```sh
   git branch --show-current
   git rev-parse HEAD
   git status --short
   git apply --check /path/to/LabNexus_Cloud_Mode_Phase8B_Final.patch
   git apply /path/to/LabNexus_Cloud_Mode_Phase8B_Final.patch
   git diff --check
   ```

   HEAD must be `561d3440133560dcde4c4438f2ff86dca60d2b3b`; if different
   STOP instead of applying to an unverified base. Use existing backend
   test virtual environment, no live DATABASE_URL or LABNEXUS_TEST_POSTGRES_URL:

   ```sh
   PYTHONPATH=backend python -m pytest -q \
     backend/tests/test_hosted_connectivity.py backend/tests/test_cloud_connectivity.py \
     backend/tests/test_cloud_deployment.py backend/tests/test_runtime_modes.py \
     backend/tests/test_health.py backend/tests/test_render_preview.py \
     backend/tests/test_vercel_preview.py backend/tests/test_public_demo.py
   ```

   Expected 245 passed, 3 skipped when no disposable test DB is configured.

2. If the **full catalog predicate** was not already confirmed after cleanup,
   use your existing verified-TLS MacBook psql runtime session for one
   read-only check. Do not display connection secrets or list record contents.
   This uses the same non-system relation/routine/type criteria as
   `backend/app/services/cloud_connectivity.py`. Run once only:

   ```sql
   BEGIN READ ONLY;
   SET LOCAL statement_timeout = '5s';
   SELECT NOT (
       EXISTS (
           SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
           WHERE left(n.nspname,3) <> 'pg_' AND n.nspname <> 'information_schema'
             AND c.relkind IN ('r','p','v','m','f','S','c')
             AND NOT EXISTS (SELECT 1 FROM pg_depend d
                 WHERE d.classid='pg_catalog.pg_class'::regclass
                   AND d.objid=c.oid AND d.deptype='e')
       ) OR EXISTS (
           SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
           WHERE left(n.nspname,3) <> 'pg_' AND n.nspname <> 'information_schema'
             AND NOT EXISTS (SELECT 1 FROM pg_depend d
                 WHERE d.classid='pg_catalog.pg_proc'::regclass
                   AND d.objid=p.oid AND d.deptype='e')
       ) OR EXISTS (
           SELECT 1 FROM pg_type t JOIN pg_namespace n ON n.oid=t.typnamespace
           WHERE left(n.nspname,3) <> 'pg_' AND n.nspname <> 'information_schema'
             AND t.typtype IN ('d','e','r','m')
             AND NOT EXISTS (SELECT 1 FROM pg_depend d
                 WHERE d.classid='pg_catalog.pg_type'::regclass
                   AND d.objid=t.oid AND d.deptype='e')
       )
   ) AS database_empty,
   to_regclass('public.alembic_version') IS NULL AS no_migration_revision,
   current_database()='labnexus' AS database_matches,
   current_user='labnexus_runtime' AND current_user=session_user AS role_matches,
   NOT has_database_privilege(current_user,current_database(),'TEMP') AS no_temp,
   current_setting('transaction_read_only')='on' AS read_only;
   ROLLBACK;
   ```

   All required booleans must be true; `no_temp=false` is acceptable.
   If any required check fails, report booleans and stop (no deletion).
   The existing hosted IPv4/TLS/authentication/role results plus this
   post-cleanup read-only catalog check are sufficient for inactive-pilot
   database acceptance. No repeat connectivity deployment required.

3. **Approval gate:** review patch/test status and authorize one commit,
   push only cloud-mode-development and manual deployment of the exact
   checkpoint to labnexus-cloud-pilot (Auto-Deploy Off). No paid plan or
   provider-managed metadata changes. In this single approved deployment
   set CLOUD_CONNECTIVITY_DIAGNOSTIC=false and retain the explicit
   quarantine flag. Keep the prior secure database DSN (runtime role,
   verify-full, system roots, channel_binding=require), private independent
   rate-limit secret, same canonical HTTPS origin and CORS. Expected flags:

   | Variable | Value |
   |---|---|
   | APP_MODE | cloud |
   | APP_ENV | production |
   | DEMO_MODE | false |
   | CLOUD_RENDER_FREE_INGRESS | true |
   | CLOUD_RENDER_UNVERIFIED_PLAN_DIAGNOSTIC | true |
   | CLOUD_CONNECTIVITY_DIAGNOSTIC | false |
   | CLOUD_HOSTED_ENABLED | false |
   | CLOUD_AGENT_ENABLED | false |
   | CLOUD_STUDENT_ENABLED | false |
   | CLOUD_ISOLATED_TEST | false |
   | AI_PROVIDER | disabled |
   | CLOUD_TRUSTED_PROXY_CIDRS | empty |

   Keep both preview flags false. Keep APP_PUBLIC_BASE_URL and CORS_ORIGINS
   exactly https://labnexus-cloud-pilot.onrender.com. Do not set any RENDER_*
   or IS_PULL_REQUEST fields. Verify startup log lists
   `inactive_quarantine_candidate=true`, `diagnostic_only_candidate=false`,
   `active_ingress_verified=false`; no new Phase 8B connectivity probe.
   Public HTTPS GET /api/health and /api/dashboard should return HTTP 503
   cloud_boundary, Cache-Control private, no-store. An unauthorized POST also
   must not reach application logic. Submit only safe booleans/statuses.

   This leaves the service parked without more database connects. If
   deployment fails, do **not** enable hosted access or weaken security;
   roll back only to previously verified inactive checkpoint if separately
   approved (old code requires its diagnostic opt-in). If metadata changes
   to another unexpected class, remain fail closed. Run support investigation
   in parallel, not as a sequence of speculative redeployments.

## 3. Phase 8C — procedure only, not authorized or executed

The strongest blocker is authoritative ingress verification. Do not use the
parked patch to enable hosted access; it expressly prevents that. Phase 8C may
proceed only once supported topology is independently verified, its fail-closed
runtime verification implemented/tested and approved, the catalog check passes,
and the user expressly authorizes migrations, role grants, provisioning and
a synthetic-only pilot. Keep agent/student/AI off initially. Do not migrate
SQLite or enroll real devices. Render itself discourages Free production use;
availability and billing are not guaranteed.

### A. Backup, target and migration owner

- Reconfirm connected database is the dedicated `labnexus` through a direct
  verified TLS connection, with required channel binding and correct role.
  Review Neon free-tier restore window and take a private encrypted logical
  backup using an installed compatible pg_dump client; verify archive
  readability/contents with pg_restore --list and rehearse restore to a
  disposable local PostgreSQL target, not live Neon. Keep backup credentials
  outside CLI arguments, shell history and logs. If backup/restore safety or
  dedicated target cannot be demonstrated, stop.
- Use existing authorized migration owner (not runtime credentials) in a
  private, temporary MacBook configuration; maintain APP_MODE=cloud,
  APP_ENV=production, DEMO_MODE=false, CLOUD_HOSTED_ENABLED=false,
  CLOUD_RENDER_FREE_INGRESS=false, CLOUD_RENDER_UNVERIFIED_PLAN_DIAGNOSTIC=false,
  CLOUD_CONNECTIVITY_DIAGNOSTIC=false, CLOUD_ISOLATED_TEST=false and
  CLOUD_AGENT_ENABLED=false, CLOUD_STUDENT_ENABLED=false, AI_PROVIDER=disabled.
  Set the exact same approved HTTPS origin/CORS and independent rate-limit
  secret; do not load/overwrite the local-mode .env. Use pre-existing secrets
  via a private environment/secret store, never a copied DSN in chat.
- Validate approved empty catalog beforehand. Run **only after approval**:

  ```sh
  PYTHONPATH=backend python -m app.cloud_migrate --apply
  PYTHONPATH=backend python -m app.provision_cloud_admin
  ```

  The existing migration command obtains the PostgreSQL transaction lock,
  upgrades to Alembic head `0005_intelligent_storage`, rejects nonempty
  unversioned tables, creates no demo data and verifies TLS/head. No startup
  migration. Use a clearly synthetic, unique username and strong random
  password entered via hidden prompt; no real staff identities. The command
  provisions the initial admin/actor linkage with Argon2id. Never export hash,
  password or token. If migration fails, stop; do not stamp or drop objects,
  let transaction roll back and investigate sanitized checks.

### B. Least-privilege runtime authorization (owner-only, future approval)

Validate all effective grants and ownership against the actual migrated
catalog before using this proposed staff-only grant plan. Account and scope
names are the reviewed dedicated database/role, not placeholders. No ownership,
role membership, superuser/CREATEDB/CREATEROLE, replication/BYPASSRLS,
CREATE on DB or schema, TRUNCATE/REFERENCES/TRIGGER/MAINTAIN, grant options,
or writes to alembic_version. No credentials in the plan.

The app uses ordinary DML on staff, labs, fault/repair/knowledge and session
tables. SELECT FOR UPDATE/SHARE requires UPDATE privilege on the relevant
table. DELETE is required for staff session revocation, staff lab reassignment,
rate bucket aging and student-access revocation even with student creation
disabled. Agent telemetry writes and student submission INSERT are not
needed for the initial staff-only pilot; defer their grants to separately
approved enablement and endpoint parity tests. The application role-level
and lab-scope authorization remains mandatory. Use explicit reviewed grants
rather than GRANT ALL or broad default privileges. Proposed SQL, **do not
execute in Phase 8B** (connected to labnexus as migration owner):

```sql
BEGIN;
GRANT CONNECT ON DATABASE labnexus TO labnexus_runtime;
GRANT USAGE ON SCHEMA public TO labnexus_runtime;

-- Optional TEMP hardening on the dedicated database, only with approval:
-- REVOKE TEMPORARY ON DATABASE labnexus FROM PUBLIC;
-- REVOKE TEMPORARY ON DATABASE labnexus FROM labnexus_runtime;
-- PUBLIC's grants are additive, so direct role revoke alone is insufficient.
-- Check every other consumer before changing PUBLIC grants.

GRANT SELECT ON public.alembic_version, public.users, public.labs,
  public.computers, public.faults, public.repairs, public.knowledge_base,
  public.diagnostics, public.exam_profiles, public.staff_accounts,
  public.staff_labs, public.staff_sessions, public.cloud_staff_identities,
  public.cloud_student_grants, public.cloud_rate_buckets,
  public.student_complaints, public.agent_credentials,
  public.agent_enrollments, public.monitoring_snapshots,
  public.agent_monitoring_capabilities, public.resource_samples,
  public.diagnostic_states, public.resource_sample_buckets,
  public.cloud_agent_reports, public.monitoring_icons, public.computer_icons
TO labnexus_runtime;

GRANT INSERT, UPDATE ON public.users, public.staff_accounts, public.labs,
  public.computers, public.faults, public.repairs, public.knowledge_base,
  public.staff_sessions, public.cloud_rate_buckets TO labnexus_runtime;
GRANT INSERT ON public.staff_labs, public.cloud_staff_identities TO labnexus_runtime;
GRANT UPDATE ON public.student_complaints TO labnexus_runtime;
GRANT DELETE ON public.staff_sessions, public.staff_labs,
  public.cloud_rate_buckets, public.cloud_student_grants TO labnexus_runtime;

-- Grant USAGE ONLY to sequences owned by the approved INSERT tables;
-- derive their names from pg_depend and review this result before execution.
SELECT format('GRANT USAGE ON SEQUENCE %I.%I TO labnexus_runtime;', ns.nspname, seq.relname)
FROM pg_class seq JOIN pg_namespace ns ON ns.oid=seq.relnamespace
JOIN pg_depend dep ON dep.classid='pg_class'::regclass AND dep.objid=seq.oid
  AND dep.refclassid='pg_class'::regclass AND dep.deptype IN ('a','i')
JOIN pg_class tab ON tab.oid=dep.refobjid
JOIN pg_namespace tn ON tn.oid=tab.relnamespace
WHERE seq.relkind='S' AND ns.nspname='public' AND tn.nspname='public'
  AND tab.relname IN ('users','staff_accounts','labs','computers','faults',
      'repairs','knowledge_base','staff_sessions','cloud_rate_buckets',
      'staff_labs','cloud_staff_identities');
-- Apply only reviewed generated grants before committing this transaction.
-- Review existing explicit and PUBLIC privileges / role membership.
-- COMMIT only after review, otherwise ROLLBACK.
```

This is a **proposal**, not live-tested grants. Before activation, validate in
disposable PostgreSQL under the restricted runtime role: exact head, catalog
role/schema ownership exclusion, effective SELECT/INSERT/UPDATE/DELETE and
sequence USAGE, lack of unexpected writable tables or privileged routines,
and staff login, session rotation/logout, account creation/reassignment,
synthetic lab/PC record, fault/repair provenance, complaint solve for synthetic
fixtures and read-only routes. Failed privileges should be diagnosed in the
specific query and role; never grant broad owner access. No automatic
default privileges or actual data migration. Since staff-only initial
activation excludes agent/student operations, separately review narrower grants
and regression tests before enabling each; never grant runtime TRUNCATE.

From a different private local **runtime-role** environment using the same
inactive preparation flags, run:

```sh
PYTHONPATH=backend python -m app.cloud_migrate --check
```

This read-only command verifies actual TLS, head and active linked admin; it
does not prove all DML privileges, hence the sandbox tests and effective
grant review above. Never use the migration owner on Render. Recheck the
restricted principal separately; owner/nonowner distinction must survive.

### C. Future activation and rollback gates

- Only after endorsed active ingress proof is bound to the serving instance
  or a verified actual ingress CIDR alternative exists, implement and test the
  proof. Reconfirm mandatory configuration, successful runtime-role check,
  least-privilege grants, backup, healthy deployment, synthetic administrator.
  Retain agent/student/AI off. Never change Render plan to circumvent CPU,
  pretend provider metadata is authoritative, trust arbitrary headers,
  or enable development settings. Separate user approval for activation.
- After authorized activation, verify HTTPS redirects, secure HttpOnly
  SameSite cookies, CSRF and exact Origin/Host, staff login/logout, no
  unauthorized record access, tab/session expiry, cross-lab access, restricted
  rate limits, role provenance, synthetic dashboard and private/no-store.
  Test demo and preview remain isolated; do not use real records or devices.
- On any failed readiness/auth/security check, immediately re-disable hosted
  activation (and agent/student/AI), deploy the last verified **inactive**
  build/settings only under approved rollback, and verify HTTPS health
  returns 503 cloud_boundary. Keep DB intact. Do not perform destructive
  downgrades; migration code is forward-only. Preserve backup and audit logs;
  restore only in a separately approved controlled recovery from the validated
  snapshot, after stopping writes and validating counts/head/constraints.
  Revoke synthetic sessions/temporary credentials only with approval.
  Do not revert to owner runtime credentials or expose the database
  publicly as a workaround.

## 4. Local implementation and verification results

- Latest GitHub branch was resolved read-only. The previous verified source
  was reconstructed at the latest commit by fetching the seven upstream
  changed files and matching their blob SHA hashes; seven additional critical
  config/deployment/migration/test files were hash-matched. No remote write.
- **245 passed, 3 skipped**, one Starlette deprecation warning, using the
  targeted suite above. The skipped tests need disposable PostgreSQL database
  creation/deletion or privilege changes; those operations were not repeated
  under this task's constraints. PostgreSQL SQL and migration files did not
  change. Prior actual PostgreSQL 18.7 results are operator-confirmed; new
  acceptance classification tests are simulations. Existing real local
  libpq TLS rejection and subprocess boundary tests passed.
- Exact Dockerfile CMD ran locally with synthetic quarantine environment,
  probe disabled, HTTP 503/no-store and no credential canary leaks. Docker
  engine unavailable here; no actual Docker image build or hosted redeploy.
  Frontend, agent and schema unchanged; no comprehensive physical device
  or native MacBook startup regression repeated.
- Patch verified with git diff --check, clean application to reconstructed
  authoritative baseline, byte parity, and added-line secret pattern scan.
  Local Mode, Vercel Demo and protected Render Preview targeted regressions
  passed. No secrets, files containing private runtime records, credentials,
  database changes, billing or deployment introduced.

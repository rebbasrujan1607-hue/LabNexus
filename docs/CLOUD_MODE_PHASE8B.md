# LabNexus Cloud Mode — Phase 8B: security and connectivity

**Target:** `cloud-mode-development`, deployed checkpoint
`231584318df716a056e2423dd51d8061bcceaa24`. Source reconstructed from the
accepted Phase 6.2 archive plus the intervening GitHub commit diff; critical
deployment and security files matched their GitHub blob hashes.
**Status:** Local integration changes prepared and tested; hosted diagnostic
not deployed. Keep hosted mode, agent access, student access and external AI
disabled. No migration, provisioning, billing change or hosted database write
is authorized by this phase.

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

1. Check the target checkout and local changes on the MacBook. Apply the
   Phase 8B integration patch only to the verified checkpoint (or a reviewed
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

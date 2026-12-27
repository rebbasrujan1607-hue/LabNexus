# Phase 6 — isolated telemetry optimization

This phase does not authorize hosted activation, migration of institutional data, or cloud resource provisioning. The Phase 4/5 isolated PostgreSQL and direct verified HTTPS boundaries remain in force. Local Mode and Public Demo keep their existing endpoints and behavior; external AI remains disabled in Cloud Mode.

## Protocol and compatibility

Cloud agents packaged by Phase 6 send one `POST /api/agent/report` per monitoring cycle. The request combines heartbeat, diagnostics and optional current extended telemetry in one authenticated transaction, under the existing per-computer row lock and rate limit. A UUID and canonical body fingerprint make an accepted report idempotent; replaying an acknowledgement does not refresh presence or reinstate old consent. A different body with the same ID is a conflict. The existing Phase 5 heartbeat, diagnostic, enrollment and icon APIs remain accepted, with the prior receipt fingerprint semantics. The new agent requires a Phase 6 backend; an older backend safely rejects combined reporting.

Software entries, including current running-state and artwork references, are hashed canonically. After the server acknowledges the digest, unchanged software is omitted while activity, hardware and actual observation timestamps continue to be sent. The server accepts a delta only against that authenticated device's stored digest. An explicit mismatch response rolls back the request; the agent sends its full inventory under a new report ID. Network errors instead resend the exact pending envelope (in-memory, at most 12 hours). Icon binary uploads use the existing content-addressed cache and per-device consent; only missing/changed bytes are uploaded. The first icon-enabled connection sends one explicit consent heartbeat before uploading icons. No local file paths, raw window titles, screenshots, or keystrokes are sent.

Basic checks, heartbeat, activity and resource readings retain the configured reporting cadence, independent of inventory stability. Cloud inventory scanning starts at 60 seconds after a change and doubles on stable scans to the existing 900-second maximum. Actual inventory timestamps remain visible and are never replaced with the report time. The Local inventory cache remains 900 seconds.

## Database and dashboard

Migration `0004_cloud_telemetry` adds nullable stable-inventory columns to the current snapshot and a partial latest-agent-diagnostic index (computer, check, descending observation time and ID). It does not alter any historical row or remove the existing general diagnostic index. The stable inventory column is updated only when the acknowledged software changes; dynamic metrics and activity are stored separately in the current snapshot. PostgreSQL upserts avoid unnecessary resource and capability savepoints. Cloud directory/status queries retrieve latest-per-check observations and credential state in bulk, only for authorized computer IDs; old diagnostics remain available through existing history APIs. Cloud detail pages query one directory entry rather than refetching the full fleet, refresh detail every 30 seconds and targeted directory metadata every 60 seconds. Hidden tabs pause monitoring polling and refresh on return. Unchanged device rows keep identity and do not trigger needless row renders. No stylesheet/theme changes.

## Retention policy (non-destructive)

No automatic Cloud Mode historical cleanup is introduced. Phase 6 stops the previous opportunistic cloud resource-sample pruning; diagnostic observations, resource history and replay receipts are retained in full. Local Mode's existing bounded resource history policy is unchanged. Current optional snapshots and device icon associations are still cleared or redacted on consent withdrawal as required by Phase 5, not treated as audit history.

- `CLOUD_RESOURCE_HISTORY_HOURS` (default 24, 1–168) and `CLOUD_RESOURCE_HISTORY_POINTS` (default 1440, 120–10080) bound the resource-history read window, not retention. The UI continues to display up to 120 actual observations without interpolation.
- `CLOUD_RETENTION_DIAGNOSTIC_DAYS`, `CLOUD_RETENTION_RESOURCE_DAYS` and `CLOUD_RETENTION_RECEIPT_DAYS` are optional review thresholds. Omit them to retain indefinitely. Diagnostics require an approved archival policy, never implicit deletion. Resource and receipt review thresholds have a minimum of seven days, well beyond accepted report timestamps and the retry horizon. Index and storage growth require review before future hosting.
- Run `PYTHONPATH=backend python scripts/cloud_retention_plan.py` with the isolated Cloud Mode profile and configured thresholds. It executes a PostgreSQL read-only transaction and returns aggregate counts only; all actions are `retain`. No migration of existing records or destructive cleanup is authorized.

## Benchmark methodology

Use `scripts/benchmark_cloud_telemetry.py` on an empty, dedicated loopback PostgreSQL test database named `labnexus_test_bench…`, the existing isolated Cloud Mode settings, and a real Uvicorn HTTPS listener with a freshly generated loopback SAN certificate and disposable CA. Run with `--variant baseline` and the Phase 5 backend on `PYTHONPATH`, then with `--variant optimized` and Phase 6 on a separate, equally fresh database. Supply `--ca`, `--api-pid` and `--output`. Only synthetic records, independently generated temporary device and staff credentials, and scoped staff reads are used. Do not run against a live database.

Workloads: sequential groups of 2, 10, 50, 100 and 500 synthetic registered devices, three reporting rounds per group with eight concurrent network tasks, 19 checks, 120 application entries and six changing activity entries per report. Inventory changes on the final round for approximately 10% of devices; each group also replays one accepted report. Measurements include JSON request + response body bytes (not TLS framing or HTTP headers), ingest request p95, full ingest wall time, three staff directory reads (median), PostgreSQL allocated database growth since each group's seed and logical telemetry row bytes, and API process user+system CPU seconds and sampled RSS. Directory requests and login are separate from the reported ingestion request/byte count; database allocation and API CPU include the associated directory/login work. No binary icon transfer is included in this synthetic load; icon/consent and actual transport behavior are separately integration-tested. These are short-run measurements, not sustained peak capacity, real WAN latency, hosting costs or a retention forecast.

## Measured results (Phase 5 → Phase 6)

Actual disposable PostgreSQL 16.2 / verified loopback HTTPS, Linux test workspace. Every workload preserved the expected 57 append-only diagnostic rows, three unique report receipts and three resource samples per device. All five duplicate replays returned the original receipt timestamp. MB below is decimal; RSS is sampled MiB.

| Agents | Ingest requests | JSON MB | Ingest wall s | Ingest p95 ms | Directory median ms |
|---:|---:|---:|---:|---:|---:|
| 2 | 13 → 7 | 0.105 → 0.060 | 0.66 → 0.63 | 202.9 → 364.1 | 37.9 → 46.1 |
| 10 | 61 → 31 | 0.466 → 0.240 | 2.53 → 1.98 | 561.4 → 641.6 | 123.0 → 63.6 |
| 50 | 301 → 151 | 2.272 → 1.186 | 13.75 → 10.21 | 649.1 → 966.8 | 699.5 → 68.7 |
| 100 | 601 → 301 | 4.530 → 2.368 | 27.41 → 16.82 | 672.1 → 708.2 | 1150.6 → 172.3 |
| 500 | 3,001 → 1,501 | 22.591 → 11.826 | 129.25 → 85.99 | 626.0 → 739.1 | 5952.0 → 535.3 |

| Agents | Physical DB growth MB | Logical telemetry MB | API CPU s | Sampled peak RSS MiB |
|---:|---:|---:|---:|---:|
| 2 | 0.205 → 0.246 | 0.016 → 0.017 | 1.01 → 1.12 | 104.6 → 104.4 |
| 10 | 0.221 → 0.295 | 0.078 → 0.084 | 3.46 → 2.57 | 110.4 → 111.3 |
| 50 | 0.991 → 1.327 | 0.390 → 0.422 | 19.55 → 14.22 | 112.7 → 113.9 |
| 100 | 1.868 → 2.564 | 0.781 → 0.845 | 39.45 → 22.28 | 113.5 → 116.1 |
| 500 | 7.852 → 10.469 | 3.903 → 4.223 | 181.96 → 111.19 | 116.1 → 127.5 |

At 500 devices, request count fell 50.0%, body bytes fell 47.7%, complete ingestion time fell 33.5%, directory median fell 91.0%, and API CPU fell 38.9%. The individual-request p95 grew 18.1% because a combined report performs both operations; sampled peak RSS increased 9.8%. Allocated database growth rose 33.3% and logical telemetry bytes rose 8.2% in this short workload. The partial index and separate snapshot metadata cost additional space; stable-inventory writes and transfer are avoided but net storage savings are not established. Preserving full historical resource/diagnostic/receipt records also means long-term growth must be assessed before hosting.

The measurements reflect synthetic bursts through a single loopback web process with eight pooled network tasks, not a 500-socket simultaneous storm, physical operating-system verification or a sustained production-load SLA. Shared host scheduling, PostgreSQL page allocation, index overhead and warm caches introduce timing/size variability. API process CPU/RSS were measured; PostgreSQL CPU/RSS and TLS wire overhead were not.

## Verification checkpoint

Final isolated cloud HTTPS/real PostgreSQL suite: 20 passed, including Phase 5 client compatibility, inventory resynchronization, actual agent replay after a simulated lost response, cross-laboratory access, certificate validation, consent and read-only retention assessment. Cloud staff authorization: 36 passed. PostgreSQL migration/integrity suite: 38 passed. Targeted SQLite/shared suite: 105 passed, 4 skipped. Agent suite: 64 passed, 3 skipped; frontend tests: 73 passed; standard and Cloud frontend builds passed (existing Vite bundle-size warning). Physical MacBook/Windows/Linux device and comprehensive Local Mode regressions remain deferred. SQLAlchemy 2.1 emits a deprecation warning for its still-supported PostgreSQL DISTINCT ON API; the current implementation remains compatible with the declared 2.x range.

# Phase 6.1 — intelligent telemetry storage

Phase 6.1 adds compact current diagnostic state and resource aggregates for the isolated Cloud Mode path. Existing `diagnostics`, `resource_samples`, student complaints, fault reports, repair records, verified knowledge, staff records, audit data, credentials and device registrations remain in place. The migration backfills current state from the latest non-demo agent diagnostic and keeps every old diagnostic event. It removes only Phase 6's duplicate partial latest-diagnostic index; the historical index stays.

## Storage behavior

- `diagnostic_states` holds one current row per real device/check. Each accepted observation updates its latest value and `last_observed_at`; the observation counter advances even when an event row is not needed. `diagnostics` remains append-only event history. A first observation, meaningful result/severity/threshold change, recovery, fault recurrence, observation gap or configured checkpoint appends an event. Ordinary CPU/RAM/storage fluctuations remain current-state readings. A configurable 24-hour checkpoint preserves long-running unchanged conditions. Unsupported and failed/unavailable check results remain distinguishable in state and history.
- Sustained-fault detection uses current state, observation count and state duration. A gap resets continuity; stale state is not reported as current. Common-fault grouping reads the same per-device state and checks currentness, so compressed events do not remove repeated evidence.
- In Cloud Mode, new resource observations update `resource_sample_buckets` with latest, minimum, maximum, average and sample count for CPU, RAM, storage and battery. The default bucket is five minutes (`CLOUD_RESOURCE_BUCKET_SECONDS`, allowed 60–3600). Collection cadence is unchanged. Historical raw `resource_samples` remain untouched, and Local Mode keeps its prior storage and display behavior. Extended-telemetry consent still gates detailed resource history, including battery values.
- Current snapshot data is refreshed only when its canonical digest changes. Stable installed software is stored once until it changes; current running activity, hardware and observation timestamps continue to update. Existing per-device content-addressed icon ownership and cache behavior remain in force.
- Retention settings are review thresholds only. `scripts/cloud_retention_plan.py` uses a read-only transaction and reports `retain` for every category. There is no deletion or archival job. The resource-history read window is not a retention rule.

## Matched benchmark

Both versions ran on disposable PostgreSQL 16.16 and the native macOS API process over certificate-verified loopback HTTPS, with isolated synthetic databases and credentials. Each size used 20 one-minute-separated report cycles, eight concurrent network tasks, 19 checks, 120 software entries, six changing activity entries, a scripted 10% software change, and an accepted-report replay. The P6 and P6.1 runs used identical payloads and scales. JSON body bytes include request and response bodies, but exclude HTTP headers and TLS framing. Allocation is `pg_database_size` growth for each scale group; logical bytes are measured table row data; API CPU and peak RSS are process measurements. The fleet directory latency is the median of three staff-scoped reads.

| Devices | Allocated DB growth P6 → P6.1 (MB) | Logical telemetry bytes (MB) | Diagnostic events | Resource rows |
|---:|---:|---:|---:|---:|
| 2 | 0.516 → 0.303 | 0.093 → 0.021 | 760 → 38 | 40 → 8 |
| 10 | 1.843 → 0.680 | 0.465 → 0.104 | 3,800 → 190 | 200 → 40 |
| 50 | 8.053 → 2.507 | 2.326 → 0.518 | 19,000 → 950 | 1,000 → 200 |
| 100 | 15.352 → 4.645 | 4.653 → 1.037 | 38,000 → 1,900 | 2,000 → 400 |
| 500 | 62.136 → 12.009 | 23.263 → 5.271 | 190,000 → 9,500 | 10,000 → 2,500 |

At 500 devices this is 95.0% fewer diagnostic events, 75.0% fewer resource rows, 77.3% fewer logical telemetry bytes and 80.7% less allocated database growth. The 500-device database's measured index storage fell from 47.292 MB to 4.080 MB (91.4%). There is still one current state per device/check and one receipt per accepted report; neither is counted as a diagnostic event.

| Devices | Ingest p50 P6 → P6.1 (ms) | Ingest p95 (ms) | API CPU (s) | Peak RSS (MiB) | Directory median (ms) |
|---:|---:|---:|---:|---:|---:|
| 2 | 18.35 → 18.94 | 28.27 → 23.38 | 0.43 → 0.45 | 150.23 → 168.47 | 11.81 → 10.49 |
| 10 | 58.85 → 76.42 | 82.26 → 102.87 | 1.77 → 2.35 | 163.81 → 181.80 | 16.77 → 12.40 |
| 50 | 61.72 → 74.88 | 111.43 → 94.87 | 9.32 → 11.78 | 164.48 → 190.36 | 41.22 → 20.47 |
| 100 | 57.38 → 74.34 | 78.35 → 93.99 | 17.28 → 23.48 | 166.33 → 191.50 | 70.91 → 35.36 |
| 500 | 55.75 → 75.66 | 71.84 → 97.49 | 83.77 → 118.67 | 174.19 → 200.14 | 319.94 → 124.03 |

At 500, directory latency improved 61.2%, while individual request p95 rose 35.7%, API CPU rose 41.7%, and sampled peak RSS rose 14.9%. Request count and JSON body traffic were unchanged at 10,001 measured requests and 43,828,999 bytes for the 20-cycle run. An experimental single-statement diagnostic upsert increased p95 and wall time further, so it was not retained. The storage win is real; the ingest CPU/latency cost remains an optimization blocker for larger fleets. These short loopback tests do not establish production SLA or capacity.

### Dashboard read verification

For a separate read-only comparison, identical synthetic Phase 6 and Phase 6.1 benchmark databases were copied and given matching synthetic staff accounts scoped to one lab. Each endpoint had two warmups followed by 20 serial requests over verified loopback HTTPS. `/api/monitoring/devices` returned all 50 or 500 devices; `/api/monitoring/status?limit=100` returned the first 50 or 100 dashboard rows while reporting the full scoped total.

| Fleet | Endpoint | Items | Response bytes P6 → P6.1 | p50 ms P6 → P6.1 | p95 ms P6 → P6.1 |
|---:|---|---:|---:|---:|---:|
| 50 | Device directory | 50 | 20,117 → 20,117 | 38.30 → 19.02 | 46.63 → 25.26 |
| 50 | Dashboard status | 50 | 303,067 → 302,117 | 36.53 → 22.19 | 39.07 → 30.22 |
| 500 | Device directory | 500 | 201,068 → 201,068 | 296.59 → 111.31 | 320.29 → 121.12 |
| 500 | Dashboard status | 100 (500 total) | 608,068 → 606,168 | 69.13 → 36.59 | 84.04 → 52.97 |

At 500, the directory p95 improved 62.2% and dashboard status p95 improved 37.0%. The read comparison was serial, with the Phase 6 run first; shared PostgreSQL cache warming and loopback-only timing make it a targeted regression check rather than a production SLA. The 500-device latest-state plan on Phase 6 sorted 190,000 historical events, spilled an 8.9 MB external merge sort, and took 163.5 ms. Phase 6.1 used the `(computer_id, check_name)` unique index, read the 9,500 current rows, sorted in memory, and took 9.8 ms. The plan preserves historical rows; it avoids scanning them for current dashboard state.

## Monthly projections

The physical-growth estimate below scales each matched group's measured allocation by `10,560 / 20` reports per device: 60-second reporting, 8 operating hours/day and 22 days/month. It is a short-run linear estimate, not a sustained capacity forecast. Page allocation, vacuum/MVCC, indexes, software change rate and operating patterns can change actual growth. For 500 devices, the P6.1 6.341 GB/month estimate is lower than the earlier 41.58–52.19 GB estimate because this matched 20-cycle workload contains fewer full inventory transmissions per report; the earlier estimate remains a useful higher case. Neither estimate supports a free-tier sustainability claim.

| Devices | Reports/month | P6 allocation GB/month | P6.1 allocation GB/month | Stable-condition diagnostic events/month* | Receipts/month | Resource buckets/month** |
|---:|---:|---:|---:|---:|---:|---:|
| 2 | 21,120 | 0.272 | 0.160 | 836 | 21,120 | 4,224 |
| 10 | 105,600 | 0.973 | 0.359 | 4,180 | 105,600 | 21,120 |
| 50 | 528,000 | 4.252 | 1.324 | 20,900 | 528,000 | 105,600 |
| 100 | 1,056,000 | 8.106 | 2.452 | 41,800 | 1,056,000 | 211,200 |
| 500 | 5,280,000 | 32.808 | 6.341 | 209,000 | 5,280,000 | 1,056,000 |

\* Assumes 19 checks/device, an otherwise stable condition, 22 daily eight-hour sessions, and the configured 180-second continuity-gap threshold. A new history checkpoint is kept per check/day; meaningful changes and fault recurrences add events. Continuous 24-hour reporting would instead produce approximately one checkpoint per check/day. Phase 6 would store all 200,640 observations/device/month in this operating schedule.

\*\* Approximate 5-minute buckets at the existing 60-second collection cadence. Buckets preserve last/min/max/average values, not just a sampled point. Current diagnostic-state rows remain 19 per device; they are not monthly history rows.

Accepted-report receipts are retained, so they alone grow by 5.28 million rows/month at 500 devices. Persistent storage remains material even after diagnostic/resource compaction. Retention and archival need an approved, separately reviewed policy before any deletion is considered.

## Verification

Phase 6.1 migration and compatibility tests cover additive backfill, preserved history, database constraints, concurrent writes, authorization and disposable PostgreSQL. Cloud agent tests exercise verified HTTPS, authenticated enrollment/report ingestion, idempotent replay, reconnect, diagnostic transitions, resource aggregates, consent and read-only retention planning. SQLite/shared-code regressions and frontend behavior are also run for this phase; no live SQLite file, institutional record, real device, hosted service or external AI provider is used.

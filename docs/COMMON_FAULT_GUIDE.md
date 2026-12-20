# Common faults

Open **Maintenance → Common faults** after staff sign-in. Select an assigned
laboratory, record scope, category or search for a symptom, software name or
computer code. Expand a row to inspect its evidence and open the computer
details. A common group requires two distinct computers in the same lab;
individual and unclassified reports remain visible separately. Counts are
distinct computers, not evidence rows. Sample records are identified and can be
filtered out. Groups indicate similar symptoms, not a verified shared cause.

## Evidence and lifecycle

The view combines pending anonymous complaints, unresolved staff fault reports
and eligible authenticated agent observations. Complaint and fault text is
classified locally using the existing symptom taxonomy; ambiguous reports stay
individual. For example, MySQL service, client, connection and authentication
issues have distinct signatures. A complaint and a fault on the same computer
count once within a group. A computer can belong to multiple groups.

Group IDs are deterministic for a lab, record provenance and symptom signature.
The first and latest times refer to currently linked evidence. When an
individual record is resolved, it leaves the active view; related recent
resolved records can be inspected in the expanded history. History is limited
to the 100 most recent resolved records per source in that lab before matching.
No complaint or fault is resolved by telemetry. A lab assistant may confirm an
individual assigned complaint; fault reports use the existing fault and repair
workflow. There is no bulk resolution. Opening the assistant creates an editable
taxonomy-based draft only; it does not submit a request or send records to Groq.

## Monitoring rules

Staff sign-in is required. Real telemetry additionally requires the existing
monitoring operator session; open Monitoring Pilot to establish it. Only active
enrolled devices in the authorized labs are considered. Sample diagnostics,
manual diagnostics, revoked devices and disabled monitoring are not treated as
live evidence. The following are conditions, not hardware diagnoses:

* CPU and RAM: at least three distinct samples at or above the configured
  percentage over the sustain period, with no missing values or gaps beyond
  the configured maximum.
* Storage: root-volume free bytes below the configured GiB threshold, sustained
  over at least three checks and the sustain period.
* MySQL service and connection: the corresponding authenticated check must
  report failure. The current standard agent marks functional connection tests
  unsupported, so these do not imply a connection failure.
* Connectivity: a failed configured TCP probe describes that probe only.
  Heartbeat overdue describes missing authenticated heartbeats, not a device
  fault. It is suppressed during startup grace and when LAN monitoring is
  disabled; devices without a first heartbeat or with inactive credentials
  are excluded. Central connectivity can affect the result.
* Direct service/probe and storage conditions clear after at least three
  consecutive normal checks spanning the recovery period. CPU and RAM use
  the same recovery rule. Stale, unknown, unsupported or discontinuous
  observations cease to support an active condition; this is not a verified
  recovery.

The existing exam profiles specify subject requirements, not a verified
per-lab software assignment, and agent inventories do not prove every
application absent. The view therefore does not infer missing required software
or application failures from an absent executable, closed window or background
process. It does not infer a common root cause.

### Settings

Environment variables (optional, backend only):

| Setting | Default |
| --- | --- |
| COMMON_FAULT_CPU_PERCENT | 90 |
| COMMON_FAULT_RAM_PERCENT | 90 |
| COMMON_FAULT_STORAGE_FREE_GIB | 2 |
| COMMON_FAULT_SUSTAIN_SECONDS | 300 |
| COMMON_FAULT_RECOVERY_SECONDS | 120 |
| COMMON_FAULT_SAMPLE_GAP_SECONDS | 180 |
| COMMON_FAULT_STARTUP_GRACE_SECONDS | 300 |

Existing monitoring heartbeat and diagnostic freshness settings also apply.
Resource history uses the existing bounded 24-hour store; no new telemetry or
database tables are created. Grouping is computed on read from a fresh database
view, scoped per lab, so a group is not a persisted incident or a causal link.
There is no cross-lab dependency inference. Very old evidence outside retained
history cannot establish sustained conditions. Changes appear on the next
30-second refresh or after an individual resolution.

## Manual verification

1. Start LabNexus with `./start-labnexus.sh` and sign in as a provisioned staff
   member. Open Common faults and inspect the record scope and assigned labs.
2. In Monitoring Pilot, sign in as the monitoring operator to include actual
   authorized telemetry. Return to Common faults. Check sources and timestamps.
3. Expand a group, follow a computer link, and inspect one report. A lab
   assistant can confirm resolution of an assigned student complaint. Verify
   other complaints remain pending and the group count updates.
4. Open an editable assistant draft. Confirm no request is sent until you
   explicitly interpret it, and follow the existing consent workflow.
5. Check light and dark themes and a narrow screen. For physical verification,
   use authorized devices and wait for the configured sustained period.

Screenshots in `docs/screenshots/common-faults/` use an isolated synthetic
browser fixture. They are not evidence of physical laptop monitoring.

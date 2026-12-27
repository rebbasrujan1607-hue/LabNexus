# LabNexus Database Schema

## Database and initialization

LabNexus uses SQLAlchemy ORM models with SQLite in the MVP. A shared declarative base applies deterministic constraint/index naming. The existing configured engine is reused, SQLite foreign keys are enabled on every connection, and `SessionLocal` provides managed ORM sessions.

At application lifespan startup, `initialize_database` imports all model classes and runs `Base.metadata.create_all`. It creates missing tables and does not delete records. `create_all` is **not a general schema migration mechanism**: it does not change existing table definitions. Small idempotent SQLite upgrades explicitly add the nullable `computers.display_name`, `computers.description`, `computers.monitoring_enabled` (with existing rows defaulted active), `computers.deleted_at`, and nullable `diagnostics.metric_data` columns when absent. Existing records are preserved; future structural changes still need reviewed migrations.

`DEMO_MODE=true` (the local evaluation default) runs the transactional seed once when the reserved demo lab marker is absent. Set `DEMO_MODE=false` before starting a fresh institutional database to disable automatic sample loading. The setting never deletes sample rows already in an existing database. The explicit `python -m app.seed` command is idempotent and can be used in either mode.

The local database path defaults to `backend/data/labnexus.db`; Docker uses `/app/data/labnexus.db` on the named `labnexus_data` volume.

## Tables

All internal IDs are integer primary keys. Timestamps use a timezone-aware UTC SQLAlchemy type; UTC is stored consistently and SQLite-returned naive values are restored as UTC-aware values. Boolean `is_demo` defaults to false unless otherwise noted. Historical maintenance rows use restrictive foreign keys and are not cascade-deleted.

### `users`

| Field | Type | Constraints / meaning |
|---|---|---|
| `id` | integer | Primary key |
| `name` | varchar(160) | Required |
| `email` | varchar(320) | Required, unique, indexed |
| `role` | varchar(32) | Required; `admin`, `faculty`, `lab_assistant` |
| `is_active` | boolean | Required, defaults true |
| `is_demo` | boolean | Required, defaults false |
| `created_at`, `updated_at` | UTC datetime | Required; update timestamp refreshed on ORM updates |

Relationships: one user can report faults and perform or verify repairs. Authentication and password storage are out of scope.

### `labs`

| Field | Type | Constraints / meaning |
|---|---|---|
| `id` | integer | Primary key |
| `lab_code` | varchar(64) | Required, unique |
| `name` | varchar(160) | Required |
| `location` | varchar(240) | Required |
| `description` | text | Optional |
| `is_demo` | boolean | Required, defaults false |
| `created_at`, `updated_at` | UTC datetime | Required |

Relationships: one lab contains multiple computers. A lab's demo label must match its computers' labels.

### `computers`

| Field | Type | Constraints / meaning |
|---|---|---|
| `id` | integer | Primary key |
| `lab_id` | integer | Required FK to `labs.id`, delete restricted, indexed |
| `pc_code` | varchar(32) | Required; unique together with `lab_id` |
| `hostname`, `operating_system` | varchar | Optional |
| `display_name` | varchar(120) | Optional operator-facing label |
| `description` | text | Optional, sanitized context; no secrets or personal data |
| `monitoring_enabled` | boolean | Required, defaults true; set false to deactivate reporting without deleting history |
| `deleted_at` | UTC datetime | Nullable operator retirement marker; retired devices leave the active monitoring registry while the computer row and all maintenance history remain |
| `status` | varchar(24) | Required; `healthy`, `attention`, `critical`, `offline`, `unchecked`; defaults `unchecked` |
| `last_seen_at` | UTC datetime | Nullable |
| `is_demo` | boolean | Required, defaults false |
| `created_at`, `updated_at` | UTC datetime | Required |

Relationships: belongs to one lab; has many faults and diagnostics, and optionally one `agent_credentials` row plus multiple `agent_enrollments`. The composite unique key allows `PC-01` in different labs, so callers must supply laboratory context when a code is ambiguous. Deactivation revokes the credential and blocks ingestion while retaining computer, diagnostic, fault, repair, and knowledge provenance. Deletion from the active monitoring registry is a soft retirement: it sets `deleted_at`, disables monitoring, revokes the device credential and pending enrollment codes, and leaves every historical row intact. An authorized operator can intentionally reprovision the existing computer through the confirmed setup flow, which clears the marker and issues a new one-use enrollment code.

### `faults`

| Field | Type | Constraints / meaning |
|---|---|---|
| `id` | integer | Primary key |
| `computer_id` | integer | Required FK to `computers.id`, delete restricted, indexed |
| `reported_by_id` | integer | Required FK to `users.id`, delete restricted, indexed |
| `application` | varchar(120) | Optional |
| `title` | varchar(240) | Required |
| `description`, `reported_symptoms` | text | Required; reported symptoms are not verified diagnostics |
| `severity` | varchar(24) | `unknown`, `low`, `medium`, `high`, `critical`; defaults `unknown` |
| `status` | varchar(24) | `open`, `in_progress`, `resolved`, `escalated`; defaults `open` |
| `input_method` | varchar(32) | `wispr_flow_dictation`, `manual`, `monitoring_agent`, `other_voice`; defaults `manual` |
| `transcription` | text | Optional; declared/observed input workflow only; text insertion alone does not prove Wispr Flow was used |
| `is_demo` | boolean | Required, defaults false |
| `reported_at`, `updated_at` | UTC datetime | Required |
| `resolved_at` | UTC datetime | Nullable |

Relationships: belongs to one computer and reporting user; has multiple repair attempts.

### `repairs`

| Field | Type | Constraints / meaning |
|---|---|---|
| `id` | integer | Primary key |
| `fault_id` | integer | Required FK to `faults.id`, delete restricted, indexed |
| `performed_by_id` | integer | Required FK to `users.id`, delete restricted, indexed |
| `repair_description` | text | Required; do not include passwords or credentials |
| `verification_details` | text | Nullable |
| `verification_status` | varchar(24) | `unverified`, `verified`, `failed`; defaults `unverified` |
| `verified_by_id` | integer | Nullable FK to `users.id`, delete restricted |
| `verified_at` | UTC datetime | Nullable |
| `input_method`, `transcription` | varchar/text | Workflow label and optional transcription |
| `is_demo` | boolean | Required, defaults false |
| `created_at`, `updated_at` | UTC datetime | Required |

Relationships: each repair belongs to a fault, has a performer and optional verifier, and may have one knowledge entry. A database check requires non-empty verification details, timestamp and verifier whenever status is `verified`. Failed and unverified attempts remain in history but cannot be promoted into knowledge.

### `knowledge_base`

| Field | Type | Constraints / meaning |
|---|---|---|
| `id` | integer | Primary key |
| `repair_id` | integer | Required unique FK to `repairs.id`, delete restricted |
| `application` | varchar(120) | Optional |
| `problem_title` | varchar(240) | Required, non-empty |
| `symptoms`, `solution` | text | Required, non-empty |
| `keywords` | text | Optional |
| `is_active` | boolean | Required, defaults true |
| `is_demo` | boolean | Required, defaults false; must match the source repair |
| `created_at`, `updated_at` | UTC datetime | Required |

Relationships: one-to-one with an existing repair; source computer is derived through `repair → fault → computer`. `create_knowledge_entry` rejects unverified or missing-evidence repairs. SQLite triggers also block direct SQL inserts/updates that point to an unverified or differently labelled repair, and prevent downgrading a repair that backs an entry. The `trusted_knowledge_query` filters out demo data and requires an active entry with verified, non-demo provenance.

### `diagnostics`

| Field | Type | Constraints / meaning |
|---|---|---|
| `id` | integer | Primary key |
| `computer_id` | integer | Required FK to `computers.id`, delete restricted, indexed |
| `check_name` | varchar(80) | Required; validated against supported check identifiers |
| `check_category` | varchar(80) | Required, non-empty |
| `result` | varchar(24) | `passed`, `failed`, `warning`, `unknown`, `unsupported` |
| `measured_value` | float | Optional |
| `details` | text | Optional |
| `data_source` | varchar(24) | `agent`, `manual`, `sample` |
| `is_demo` | boolean | Required; `sample` source and demo label must agree |
| `checked_at`, `received_at` | UTC datetime | Required |

Relationships: belongs to one computer. Composite index `(computer_id, check_name, checked_at)` supports latest-check lookups. Diagnostics are historical: SQLite triggers reject updates and deletes. Missing, stale, unknown and unsupported checks are never positive evidence of health/readiness.

Supported check identifiers include `mysql_installed`, `mysql_service_running`, `mysql_connection`, `mysql_query_execution`, `python_installed`, `java_installed`, `java_compiler_available`, `java_program_execution`, `python_program_execution`, `jupyter_installed`, `numpy_installed`, `pandas_installed`, `sklearn_installed`, `nodejs_installed`, `browser_available`, `network_connected`, `disk_space`, `cpu_usage` and `ram_usage`.

### `exam_profiles`

| Field | Type | Constraints / meaning |
|---|---|---|
| `id` | integer | Primary key |
| `name` | varchar(120) | Required, unique |
| `subject` | varchar(120) | Required |
| `description` | text | Optional |
| `required_checks` | JSON | Required non-empty array of `{check_name, expected_result}` objects, Pydantic validated |
| `is_active`, `is_demo` | boolean | Required; active defaults true, demo defaults false |
| `created_at`, `updated_at` | UTC datetime | Required |

Expected results use diagnostic result values; demonstration exam profiles expect `passed`. Required identifiers must match the supported diagnostic check names. This table stores requirements only; it does not calculate readiness.

## Relationship diagram

```mermaid
erDiagram
    USERS ||--o{ FAULTS : reports
    USERS ||--o{ REPAIRS : performs
    USERS o|--o{ REPAIRS : verifies
    LABS ||--o{ COMPUTERS : contains
    COMPUTERS ||--o{ FAULTS : experiences
    COMPUTERS ||--o{ DIAGNOSTICS : has
    COMPUTERS ||--o| AGENT_CREDENTIALS : authenticates
    COMPUTERS ||--o{ AGENT_ENROLLMENTS : enrolls
    FAULTS ||--o{ REPAIRS : records
    REPAIRS ||--o| KNOWLEDGE_BASE : supports
    EXAM_PROFILES {
        int id PK
        string name UK
        string subject
        json required_checks
        boolean is_demo
    }
    AGENT_CREDENTIALS {
        int id PK
        int computer_id FK UK
        string token_hash UK
        boolean is_active
    }
    AGENT_ENROLLMENTS {
        int id PK
        int computer_id FK
        string token_hash UK
        datetime expires_at
        datetime consumed_at
        datetime revoked_at
    }
```

## Demonstration sample data policy

All seeded records are fictional and use reserved `demo.labnexus.invalid` email addresses. No sample is represented as data collected from KMIT or another real institution. Each sample row has `is_demo=true`; sample diagnostics also have `data_source='sample'`. Seeded lab codes start with `DEMO-` and profile names include `(Demo)`.

The data includes four demo users (one admin, one lab assistant, two faculty), three labs, 60 computers, 18 faults, 12 repair attempts (8 verified, 2 unverified, 2 failed), 8 sample knowledge entries, 281 diagnostics and 5 exam profiles. PC-23 has an open MySQL symptom report and an `unknown` MySQL service check; another computer has a similar resolved, verified repair and a demo knowledge entry. The current PC-23 fault is not automatically resolved.

Computer statuses and corresponding illustrative records are generated together: healthy examples have passed checks; attention examples have warnings; critical examples have a failed check; offline examples have stale unknown observations; unchecked examples have only old unknown/unsupported sample observations and no heartbeat. None of these records are physical monitoring results.
# Agent credentials (Phase 2.7)

`agent_credentials` stores at most one credential per registered real computer. Fields: integer primary key, unique `computer_id` foreign key to `computers` (`RESTRICT`), unique SHA-256 `token_hash`, `is_active`, `created_at`, and nullable `last_used_at`. The agent credential is returned once by a verified single-use enrollment exchange and saved only on the target computer; it is never returned in directory or ordinary management responses. SQLite insert/update triggers reject binding credentials to demo computers.

`agent_enrollments` stores hashed, short-lived setup grants: integer primary key; `computer_id` foreign key (`RESTRICT`); unique indexed SHA-256 `token_hash`; `check_interval_seconds`; UTC `created_at`/`expires_at`; nullable `consumed_at`/`revoked_at`. Grants expire after 30 minutes, are consumed atomically once, and can be revoked/replaced. Only the no-store setup ZIP contains the raw grant; it contains no central operator/database/AI credential or private server key. The table is created without altering existing diagnostic records.

# Monitoring operator sessions

`monitoring_operator_sessions` stores persistent local browser authorization independently of agent credentials. Fields: integer primary key; unique indexed `session_id_hash` (SHA-256 of a random 256-bit session identifier); `credential_version` (fingerprint of the configured operator token); UTC `created_at`, `expires_at`, and `last_activity_at`; nullable `revoked_at`. The raw session identifier exists only in a host-only HttpOnly cookie, and the operator token is never stored. Sessions are bounded by `MONITORING_SESSION_TTL_SECONDS` (default 604800 seconds, maximum 30 days), rejected after expiration/revocation, and invalidated when the configured operator token changes or is removed. Explicit logout sets `revoked_at`. The table has no relationship to `computers`; sessions grant installation-level access, while selected computer filtering remains enforced by the monitoring route. Startup `create_all` adds this new table to existing SQLite databases without rebuilding or deleting existing rows. It is not a general schema migration framework.

## Local staff and student complaints

Additive tables: `staff_accounts` (password hashes and staff role),
`staff_labs` (lab assignments), `staff_sessions` (hashed session identifiers and
expiry), and `student_complaints` (lab/computer references, category, description,
normalized text, status and timestamps). A partial unique index protects pending
normalized duplicates. Students have no account or identity column in complaints.
Existing maintenance users and records remain in place.

## Advanced monitoring storage

The additive `monitoring_snapshots` table stores the latest opt-in inventory and activity payload per real enrolled computer. `resource_samples` stores bounded, timestamped CPU and RAM observations with a unique computer/timestamp pair. Both reference `computers`; neither replaces the append-only `diagnostics` history. Resource samples older than 24 hours or beyond the latest 1,440 per device are pruned on ingestion. The monitoring API returns at most 120 recorded samples for a selected device.

Cloud Mode adds `diagnostic_states` and `resource_sample_buckets` in migration `0005_intelligent_storage`. `diagnostic_states` keeps one latest row per real device/check, with first/current-state/last-observed timestamps and observation count. Existing `diagnostics` events remain append-only and are backfilled into current state without changing or deleting any event. New Cloud events are recorded for meaningful changes, fault recurrence/recovery, observation gaps and checkpoints. Current-state reads serve the Cloud dashboard and sustained-fault grouping.

Cloud resource observations are aggregated into five-minute buckets by default. Each bucket keeps latest, minimum, maximum, average and count for CPU, RAM, storage and battery. `CLOUD_RESOURCE_BUCKET_SECONDS` changes the bucket width without changing collection frequency. The old raw `resource_samples` table and historical rows are preserved; Local Mode retains its existing raw-sample behavior. Cloud history reads still enforce extended-monitoring consent.

`CLOUD_DIAGNOSTIC_CHECKPOINT_HOURS` sets the unchanged-state history checkpoint interval. Optional `CLOUD_RETENTION_DIAGNOSTIC_DAYS`, `CLOUD_RETENTION_RESOURCE_DAYS` and `CLOUD_RETENTION_RECEIPT_DAYS` only set ages for a read-only assessment. They do not delete or archive records. Student complaints, faults, repairs, verified knowledge, staff records, credentials and audit history are outside this telemetry optimization.

`monitoring_icons` stores validated, metadata-free 64×64 PNGs keyed by
SHA-256. `computer_icons` grants access through a composite computer/hash
primary key and foreign keys to the computer and icon. The tables are added
at startup without altering existing records. Snapshots reference only hashes
owned by the reporting device.

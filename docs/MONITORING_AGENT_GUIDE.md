# LabNexus Monitoring Agent Guide

## Architecture and separation

The agent runs separately on an authorized computer; it is not a Compose service and does not inspect the backend container host. An operator locally provisions a real lab/computer and a high-entropy, per-computer bearer token with `PYTHONPATH=backend python -m app.register_agent`. The token is printed once. SQL stores only its SHA-256 hash in the new `agent_credentials` table. The SQLite bootstrap creates this additive table and installs guards that prohibit credential binding to demo computers. There is no public registration route.

The agent identity comes exclusively from its credential. Requests cannot select a computer ID, data source or demo flag. The server writes diagnostics with `data_source=agent`, `is_demo=false`; diagnostic rows remain append-only. Existing sample diagnostics and demo endpoints are unchanged. A separate operator token (`MONITORING_OPERATOR_TOKEN`) protects `GET /api/monitoring/status`; the frontend holds it in page memory only. Configure it only for a local pilot, do not expose the app publicly, and use HTTPS for any network beyond trusted localhost. This pilot token is a temporary access boundary, not production authentication.

## Provisioning and running

Start the backend with `DEMO_MODE=false` recommended for a fresh institution database, or use the current local demo DB while ensuring a separate real pilot lab. Then provision explicitly:

```bash
cd backend
MONITORING_OPERATOR_TOKEN='local-operator-secret' PYTHONPATH=. python -m app.register_agent --computer-code DEV-MAC-01 --lab-code LOCAL-PILOT --lab-name 'Local Monitoring Pilot'
```

The command creates a non-demo lab if absent, registers the real computer as unchecked, and prints its one-time credential. It refuses a second credential for that computer. Store the token in the agent process environment; revoke access by setting the credential `is_active=false` through a controlled database operation. Do not include the token in support logs.

Set `MONITORING_OPERATOR_TOKEN` in the backend environment, start the frontend, open `/monitoring`, and enter the same operator token. The UI fetches real agent data, shows its actual receipt time, and refreshes every 30 seconds only while connected. Demo dashboard and computer APIs remain demo-scoped and do not expose pilot records.

See [lab-agent/README.md](../lab-agent/README.md) for venv setup and dry-run / one-shot / continuous commands. Configuration paths and heartbeat limits are described in `.env.example`.

## Diagnostics

| Check | Method | OS scope | Notes |
|---|---|---|---|
| `cpu_usage` | `psutil.cpu_percent` | Windows/macOS/Linux | Current brief sample; warning is not a hardware diagnosis. |
| `ram_usage` | `psutil.virtual_memory` | Windows/macOS/Linux | Percent plus total/available bytes. |
| `disk_space` | `psutil.disk_usage('/')` | Windows/macOS/Linux | Root volume only. |
| `network_connected` | One configurable TCP connect with timeout | Windows/macOS/Linux | Tests configured target only; not LAN discovery or proof of backend reachability. |
| `python_installed` | Fixed Python version invocation | Windows/macOS/Linux | Uses configured academic interpreter when supplied; else agent interpreter. |
| `jupyter_installed`, `numpy_installed`, `pandas_installed`, `sklearn_installed` | `importlib.util.find_spec` in selected interpreter | Windows/macOS/Linux | A package check is interpreter-specific. |
| `java_installed`, `java_compiler_available` | `java -version`, `javac -version` | Windows/macOS/Linux | Fixed args, short timeout. |
| `nodejs_installed` | `node --version` | Windows/macOS/Linux | Fixed args. |
| `mysql_installed` | `mysql --version` | Windows/macOS/Linux | Missing PATH executable is unknown, not proof of absence. |
| `mysql_service_running` | PowerShell read-only query / Linux `systemctl is-active` | Windows / Linux with systemd | macOS and unavailable managers report unsupported. |
| `browser_available` | PATH names; Safari app path on macOS | Windows/macOS/Linux | Availability only; never reads profiles/history. |
| DB connection/query, Java/Python program execution | No execution | Not run | Explicitly unsupported until safe fixtures are designed. |

### Resource utilization display

The Monitoring Pilot presents the latest authorized CPU, RAM and root-volume observations as two radial gauges and one full-width storage bar per registered agent computer. Readings come from `cpu_usage`, `ram_usage`, and `disk_space`. Computer identity, laboratory, OS, heartbeat connection state, overall recorded health, and other checks remain separate fields: a connected heartbeat does not imply healthy diagnostics.

New agent observations include optional structured `metric_data`: `utilization_percent`, the configured `warning_threshold`, and raw byte counts (`total_bytes`, `used_bytes`, `available_bytes` or `free_bytes`). Disk readings explicitly use `scope=root_volume` because the agent measures `disk_usage('/')`, not every physical drive. Byte values come directly from psutil; the UI displays binary units (KiB/GiB) and never derives used capacity from a rounded utilization percentage. The visualization uses Normal below 70%, Elevated from 70% up to the warning threshold, and High at or above the warning threshold. CPU/RAM defaults are 85%; root-volume storage defaults to 90%. If the agent reports a custom warning threshold, that value controls the Elevated/High boundary. The backend's authoritative health status is not changed by the visualization bands.

Older agents may omit `metric_data`; the API still accepts those payloads. The pilot response parses exact byte counts from recognized legacy RAM and disk detail strings where possible. Legacy RAM `total` and `available` remain distinct; used RAM is not inferred because operating systems account for memory differently. Disk used space can be derived from exact total/free bytes. Missing, invalid, unsupported, stale, or offline measurements render neutral and unavailable; an offline computer's last value is explicitly historical. No measurement is changed to zero or refreshed artificially. The screen refresh remains 30 seconds; the agent reporting interval remains configured independently (60 seconds by default).

Adding structured observations required one nullable JSON column, `diagnostics.metric_data`. Startup performs an idempotent additive SQLite `ALTER TABLE` only when that column is absent; existing rows and diagnostic history are preserved. This targeted bootstrap migration does not replace a general migration framework for future schema changes.

If the agent source is updated on an already registered machine, restart its existing process with the same local configuration and credential; do not re-register the computer or regenerate its token. For the documented virtual environment, stop the running process in its existing terminal, then from `lab-agent/` run `./.venv/bin/python agent.py --config config.json --dry-run` to validate locally and `./.venv/bin/python agent.py --config config.json` to resume periodic reporting. Keep the existing `config.json` private and do not paste or print its token. When managed by a service, restart that existing service instead.

**Runtime verification:** the development host reported macOS (`Darwin`, arm64) and Python 3.13.9. A local dry run and one-shot authenticated agent ingestion were exercised against a temporary SQLite database on 2026-11-30; 19 latest checks were returned through the operator API as `agent` / non-demo records, and the temporary database was removed afterward. CPU, memory, and disk values in that run were actual host measurements, not sample data. Windows and Linux behavior is not verified on physical systems. The code uses OS-specific branches but those require platform testing. Sample platform-check unit tests are not physical OS verification.

## Status rules

- `offline`: last server heartbeat is older than `MONITORING_HEARTBEAT_TIMEOUT_SECONDS` (default 180 seconds).
- `unchecked`: never heard from, at least one of `cpu_usage`, `ram_usage`, `disk_space`, `network_connected` is missing/stale, or a required result is unknown/unsupported.
- `critical`: the current configured `network_connected` check failed.
- `attention`: a fresh check returned warning/failed, other than the critical network rule.
- `healthy`: all four required checks are fresh and passed, with no other fresh failed/warning checks.

Only the latest per-check agent result within `MONITORING_DIAGNOSTIC_STALE_SECONDS` (default 900) is considered. Unsupported checks do not become failures. No background scheduler is needed; status is recalculated on retrieval. Last heartbeat is server-generated. Diagnostic times must be timezone-aware, no more than five minutes in the future, and within the preceding 24 hours.

## API

- `POST /api/agent/heartbeat`: bearer-authenticated; updates server time and optional OS/hostname metadata.
- `POST /api/agent/diagnostics`: bearer-authenticated batch (1–100); server assigns computer, `agent` source, real provenance and receipt time.
- `GET /api/monitoring/status`: requires separately configured operator bearer token and a local browser host; returns up to 100 active registered pilot devices and latest fresh per-check measurements. Host validation is an additional local restriction, never the authentication mechanism.

The normal `/api/computers`, `/api/diagnostics`, demo dashboard, voice assistant and institutional retrieval remain demo-scoped. The local monitoring operator credential must not be used as a public production login. Diagnostic details are limited and must not include credentials. Avoid including personal file paths; package environment details identify only the configured/agent interpreter scope.

## Tests and limitations

Run backend tests from the repository root with `PYTHONPATH=backend .venv/bin/python -m pytest backend/tests -q`. Create the independent agent environment with `python3 -m venv lab-agent/.venv`, install `lab-agent/.venv/bin/python -m pip install -r lab-agent/requirements.txt`, then run `lab-agent/.venv/bin/python -m pytest lab-agent/tests -q`. The agent requires `psutil` and `httpx`; the backend does not require those dependencies. The agent does not perform DB login checks, query tests, or program execution, auto-repair, install software, discover devices, or collect user activity. Actual agent-to-backend ingestion must be distinguished from mocked tests; Docker and untested operating systems remain explicit limitations.

## Examination readiness boundary

The resource visualization is rendered independently for each authorized real agent identity returned by the operator-protected endpoint. Fictional demo computers are not included in this live pilot view. SVG gradient IDs are unique per computer and metric. Responsive layouts keep CPU and RAM side by side on desktop and stack them on narrow screens.

Phase 2.8's `/api/exam-readiness/check` assesses the fictional sample dataset only. It does not expose real `agent` diagnostics, and it does not execute academic programs or database queries. Real monitoring pilot data remains available only through its separately operator-protected status endpoint. Missing academic execution checks remain unknown/unsupported and cannot count as passing evidence. No real-device readiness claim is implied.

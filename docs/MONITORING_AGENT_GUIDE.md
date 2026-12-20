# LabNexus Monitoring Agent Guide

## Windows launcher fallback

If the optional Windows login-start shortcut does not launch the agent, start it using the installed `Start-LabNexus.ps1` script. This is a documented fallback, not a claim of physical Windows verification in the December 11, 2026 release check. After changing the central server network, verify the configured server identity and certificate using the supported migration helper before reconnecting; do not disable TLS checks or re-enroll the computer. Remote reconnection of the already enrolled Windows laptops remains pending physical verification.

## Architecture and separation

The agent runs separately on an authorized computer; it is not a Compose service and does not inspect the backend container host. An authenticated local operator registers or provisions a real computer through **Monitoring → Add device**. The backend issues a random, 30-minute, single-use enrollment grant, stores only its SHA-256 hash, and returns a no-store device setup ZIP. The target agent exchanges the grant over verified HTTPS for a high-entropy per-computer bearer credential; SQL stores only its hash in `agent_credentials`. The old local `app.register_agent` command remains available for existing/manual bootstrap use. There is no public registration route, and hosted production/preview settings disable registration and ingestion.

The agent identity comes exclusively from its credential. Requests cannot select a computer ID, data source or demo flag. The server writes diagnostics with `data_source=agent`, `is_demo=false`; diagnostic rows remain append-only. Existing sample diagnostics and demo endpoints are unchanged. The local Monitoring Pilot directory (`GET /api/monitoring/devices`) is fetched from persistent computer/credential rows and does not require the operator token. Its explicit response allowlist contains computer ID/code, display name, lab, optional OS, heartbeat-derived Online/Offline state, awaiting-first-heartbeat state, summarized diagnostic status/freshness, last heartbeat, credential lifecycle state and monitoring-enabled state. It excludes hostnames, measurements, diagnostic details and credential material. The directory is disabled outside local development/test mode, requires a local host boundary, and relies on the Compose frontend's loopback-only host binding; never expose it through an internet-facing proxy. First detail access verifies the installation-level `MONITORING_OPERATOR_TOKEN` through `POST /api/monitoring/session`, then reuses a server-backed HttpOnly cookie session for `GET /api/monitoring/status?computer_id=<internal-id>`. The operator token is not stored in the browser; sessions have a configured finite lifetime and can be locked from the UI. Agent tokens are never entered in the browser. Configure the operator token only for a local pilot, use HTTPS for agent communication beyond trusted localhost, and do not expose the app publicly. The operator token is not production authentication or per-device authorization.

## Provisioning and running

### One-command macOS launcher

From the repository root, run `./start-labnexus.sh` to start the existing backend, fixed-port frontend and already registered `DEV-MAC-01` agent in dependency order. The backend uses the project `.venv/bin/python`, starts from the repository root with `--app-dir backend`, and local health probes bypass configured HTTP proxies. Health polling retries temporary connection refusals, detects a backend process that exits before readiness, and reports the final curl/HTTP/TLS result if the deadline expires. The frontend and agent start only after `/api/health` responds successfully. The launcher checks ports and duplicate processes first and opens the application once Vite responds. Use `./status-labnexus.sh` to check service health and the device heartbeat, and `./stop-labnexus.sh` to gracefully stop only processes tracked by the launcher. It never calls `app.register_agent`, changes `config.json`, or creates a new token.

Missing credentials are requested with hidden terminal input. Prompted values are stored in the Git-ignored root `.labnexus.secret` file with mode `600`. Existing `MONITORING_OPERATOR_TOKEN` and `LABNEXUS_AGENT_TOKEN` environment values take precedence; the operator token may also be read from a root `.env` only when that file is owner-only (`600`/`400`), and an `agent_token` in the ignored `lab-agent/config.json` is reused only when that file is owner-only. Do not place these values in logs or documentation. The agent token is not recoverable from its server-side hash; if it is not available locally, retrieve it from the authorized agent host's private setup rather than registering the device again.

Service logs are stored separately under `~/Library/Logs/LabNexus/`; on macOS, the launcher normally opens one Terminal log window/tab for each service. `./start-labnexus.sh --headless` skips those windows and browser opening while retaining the logs. Port 5173 is strict and will not silently move to 5174. Conflicts are reported and never resolved by terminating a process. If Terminal automation is unavailable, inspect the printed log directory.

Dashboard registration is the standard path for additional computers: use **Monitoring → Add device** after the central LAN listener is enabled. The command below remains an administrator-only legacy/bootstrap option for controlled setup and existing installations; it is not required for dashboard-managed devices:

```bash
cd backend
MONITORING_OPERATOR_TOKEN='local-operator-secret' PYTHONPATH=. python -m app.register_agent --computer-code DEV-MAC-01 --lab-code LOCAL-PILOT --lab-name 'Local Monitoring Pilot'
```

The command creates a non-demo lab if absent, registers the real computer as unchecked, and prints its one-time credential. It refuses a second credential for that computer. Store the token in the agent process environment; revoke access by setting the credential `is_active=false` through a controlled database operation. Do not include the token in support logs.

Set `MONITORING_OPERATOR_TOKEN` in the backend environment and start the frontend. Open `/monitoring` to see all explicitly registered real monitoring devices, including offline devices and devices awaiting their first heartbeat. This directory is populated from the persistent backend database and refreshes every 30 seconds. Select a device and, if there is no valid operator session, enter the installation-level operator token and choose **Configure**. The status endpoint filters by stable internal computer ID, so duplicate human-readable codes in different labs remain unambiguous. Detailed information refreshes every 30 seconds only while the selected access view is mounted and the server session remains valid. Back navigation, sidebar navigation, browser refresh/history navigation and changing the selected device do not revoke a valid session; **Lock monitoring** explicitly revokes it. The original operator token is not persisted in browser storage; JavaScript cannot read the HttpOnly session cookie. Demo dashboard and computer APIs remain demo-scoped and do not expose pilot records.

See [lab-agent/README.md](../lab-agent/README.md) for venv setup and dry-run / one-shot / continuous commands. Configuration paths and heartbeat limits are described in `.env.example`.

## Dashboard registration, enrollment, and multi-device use

### A. Central LabNexus computer (macOS)

1. Use only a private network approved by the LabNexus operator. Do not use guest/public Wi-Fi for agent traffic.
2. Stop the central services, then run `./configure-labnexus-lan.sh` while connected to the network being approved. It detects the Wi-Fi hardware interface, default route, current private IPv4, gateway and gateway MAC. It tries `networksetup -getairportnetwork` first, then `ipconfig getsummary`; the former can report “not associated with an AirPort network” on a connected modern macOS system. If macOS exposes an SSID, enter an operator-chosen label such as `Hostel Wi-Fi` or `Personal Hotspot` to save a persistent profile. Repeat on the second network to add another profile. The labels and real SSIDs are not guessed or hardcoded.
3. If SSID/BSSID are missing or redacted, the wizard displays the interface/IP/gateway/MAC and offers explicit **temporary approval** only. A confirmation creates an owner-only session lease tied to that exact interface, private IP, gateway and gateway MAC. This tuple is only a short-lived selector after the operator's explicit approval; it is not authentication or a permanent trusted-network identity. The lease expires after 12 hours, on normal `./stop-labnexus.sh`, or immediately when the runtime guard detects a connection change. Persistent profiles require an actual visible SSID plus gateway MAC. No Location Services setting, Wi-Fi password, router, firewall or root permission is changed.
4. Persistent profiles rediscover interface and DHCP IPv4 each start. A temporary lease is stricter: an address, interface, gateway or gateway-MAC change invalidates it and stops the verified LAN backend. If detection is incomplete, the connection is unknown, or TLS validation fails, startup stays local-only and retains profiles, records and credentials. Re-run the wizard after the connection is stable.
5. The agent identity is the Mac's existing `LocalHostName.local` Bonjour name, rather than a chosen private IP or an OS hostname changed by LabNexus. The wizard selects it only if macOS resolves it back to the current Mac address. On Wi-Fi without working mDNS, it offers the explicitly confirmed current-IP endpoint; DHCP changes then require endpoint migration on enrolled devices. Windows networks may block mDNS even when the Mac supports it; use the documented manual-IP path where necessary.
6. Startup keeps the dashboard at `http://127.0.0.1:5173` and binds the TLS backend only to the active private interface on port 8000. The leaf certificate includes the Bonjour DNS identity and current IPv4 SAN, and is refreshed after a DHCP address change using the same private CA. The CA is never automatically replaced. Agents validate the chain and hostname/IP and authenticate with their existing per-device token. Only the existing HTTPS agent enrollment/heartbeat/diagnostic routes are reachable remotely; dashboard and other APIs remain blocked from other peers.
7. Allow inbound TCP 8000 only on approved private networks when macOS asks. Never expose it to guest/public networks or configure router port forwarding. After changing Wi-Fi while services are running, use the safe central restart procedure below so the listener binds to the newly detected interface.

To approve both networks, run these steps while physically connected to each network (enter the matching label at the wizard prompt):

```text
# While connected to hostel Wi-Fi:
./stop-labnexus.sh
./configure-labnexus-lan.sh      # enter: Hostel Wi-Fi
./start-labnexus.sh

# Later, while connected to the personal hotspot:
./stop-labnexus.sh
./configure-labnexus-lan.sh      # enter: Personal Hotspot
./start-labnexus.sh
```

These are instructions only; the wizard must be run by the operator on the actual network. The network SSIDs and gateway identities are not assumed or stored in the repository.
5. Open the local `/monitoring` page, authenticate with the installation-level monitoring operator session, then choose **Add device**. Registration is explicit; signing in does not create computers. Select a real lab, choose an unused code within that lab, select Windows/macOS/Linux, set an interval (10–3600 seconds; default 60), and download the package.

### B. New Windows computer

1. Have an authorized lab assistant transfer the ZIP directly to the intended computer. Do not email, publish, or share it. Review `README-INSTALL.txt`; it lists the check scope and destination server.
2. Install Python 3.10+ from an approved source first and ensure `py -3` is available. The package does not contain Python. Internet access to the configured Python package index is needed to install `httpx` and `psutil` into a per-user virtual environment.
3. Extract the ZIP, then run `Install-LabNexus.ps1` with the normal Windows PowerShell workflow. The installer requires an explicit authorization confirmation, stores files under the current user's `%LOCALAPPDATA%`, and offers separate prompts for start now and current-user login startup. Do not change execution policy or antivirus settings to force it to run. If Windows blocks an unsigned script, stop and ask the administrator for an approved installation method.
4. Use `Start-LabNexus.ps1`, `Status-LabNexus.ps1`, `Stop-LabNexus.ps1`, or `Uninstall-LabNexus.ps1` from the installed per-user folder as needed. Local agent output and error logs are under `%LOCALAPPDATA%\LabNexus\logs\<computer-code>`.

### C. New macOS computer

1. Transfer the ZIP to the intended authorized Mac and review `README-INSTALL.txt`. Do not send it using a public file-sharing link.
2. Install Python 3.10+ from an approved source and confirm `python3` is available; package installation also needs access to the approved package index.
3. Extract the ZIP and open `install-macos.command`. Confirm authorization when the script displays collection scope. It creates a per-user environment under `~/Library/Application Support/LabNexus/agents/<computer-code>/`, requests explicit consent to start, and separately offers current-user login startup. No administrator permission is intentionally requested.
4. Installed `start-agent.sh`, `stop-agent.sh`, `status-agent.sh`, and `uninstall-agent.sh` manage this local agent. Logs are under `~/Library/Logs/LabNexus/agents/<computer-code>/`. If Gatekeeper blocks an unnotarized package, do not override the warning; use an approved signed installer distribution route.

### D. Linux computer

The ZIP includes `install-linux.sh` and per-user Start/Stop/Status/Uninstall scripts. Python 3.10+ and package-index access are needed. The installer offers systemd user auto-start only when a user systemd manager is available. Linux packaging is best-effort and has not been physically verified in this release.

### Connection, revocation, and recovery

- A freshly provisioned device stays **Awaiting first heartbeat** until the backend accepts its one-use grant and receives its authenticated heartbeat. It is **Online** only while the last authenticated heartbeat is inside `MONITORING_HEARTBEAT_TIMEOUT_SECONDS` (default 180); otherwise it is **Offline**. Device connection is distinct from recorded diagnostic health and freshness.
- The monitoring page refreshes the registry every 30 seconds. Search and filters are local display features; the database remains authoritative. Details, registration, metadata edits, package re-issuance, and credential revocation require the local operator session and same-origin request checks.
- The package's code expires after 30 minutes and can be exchanged once. If it expires, the operator requests a new package. Deactivation revokes the agent credential and stops new reports while retaining the computer, diagnostic, fault, repair, and knowledge history. A later activation/provisioning requires explicit confirmation and a new one-use package; the previous credential is not restored.
- Agents retry server/network failures with bounded exponential backoff. Each request uses the configured hostname and a fresh HTTP client, allowing DNS/mDNS to resolve the Mac again after its network returns. TLS verification failures and invalid credentials are separately reported; the agent never falls back to HTTP and does not re-enroll an already enrolled device.
- Future setup packages contain the currently selected Bonjour URL (or an explicit IP fallback) and the existing public CA. They do not contain the central operator token, device token, database password, AI key, CA private key, or TLS private key.
- Existing enrolled Windows devices do not need re-registration, a new enrollment code, or dependency installation. Copy the non-secret `lab-agent/Update-LabNexus-Server.ps1` utility to the device using an approved transfer method. On the central Mac, obtain the endpoint from `./status-labnexus.sh`. On Windows, stop that device's agent and run the utility with its existing config path and new HTTPS URL. It updates only `server_url`; it keeps the existing agent token and CA file. Then start the agent again. If mDNS is unavailable, use the current IP and repeat this update only when DHCP changes that address. Do not change execution policy to run the script; ask the administrator if Windows policy blocks it.

Example migration for an already enrolled Windows device (substitute the actual selected host printed by the central Mac's status command):

```powershell
$Code = 'EXAMPLE-LAP-01' # replace with the enrolled computer code
$AgentDir = Join-Path $env:LOCALAPPDATA "LabNexus\agents\$Code"
Copy-Item .\Update-LabNexus-Server.ps1 $AgentDir
& (Join-Path $AgentDir 'Stop-LabNexus.ps1')
& (Join-Path $AgentDir 'Update-LabNexus-Server.ps1') `
  -ConfigPath (Join-Path $AgentDir 'config.json') `
  -ServerUrl 'https://<Mac-LocalHostName>.local:8000'
& (Join-Path $AgentDir 'Start-LabNexus.ps1')
```

Use `https://<current-private-IP>:8000` instead only when the central status reports manual IP mode. The migration script makes no backup copy of the credential-bearing config and changes no field other than `server_url`. Confirm the device returns Online in LabNexus. If Windows cannot resolve the Bonjour name, check `Resolve-DnsName <Mac-LocalHostName>.local -Type A`; if that fails, use the explicit-IP procedure. Existing CA trust must remain unchanged.
- The package never contains the monitoring operator token, database password, AI API key, server private key, or CA private key. It contains a short-lived enrollment grant and the public CA certificate only. Treat the ZIP as sensitive and delete it after successful enrollment.
- Uninstallation removes the per-user agent application and optional login-start entry only after a confirmation prompt. It leaves central database records and logs intact; the operator should separately revoke/deactivate the device in LabNexus.

### Network and firewall requirements

LAN profiles are opt-in and local-development only. `./start-labnexus.sh` remains the daily start command and local-only mode remains the default. Persistent profile selection uses the approved SSID and gateway MAC together; active interface/address are rediscovered so DHCP changes within a profile are accepted at the next startup. During a run, a managed guard polls the approved connection and closes the TLS backend if the interface/address/gateway/profile changes. For a temporary approval, the exact lease is also removed. A profile mismatch, failed network identification, invalid trust chain, hostname mismatch, or startup connectivity error retains persistent state and safely falls back to loopback. No TLS verification is bypassed. In LAN mode the backend binds to the current private IP on TCP 8000; a verified leaf certificate is refreshed under the unchanged local CA when its IP SAN needs updating. Agents connect to the stable system Bonjour name when available. Network fingerprints select listener state but are not authentication: verified TLS plus device credentials remain mandatory. Only the exact HTTPS `POST /api/agent/enroll`, `/api/agent/heartbeat`, and `/api/agent/diagnostics` routes are allowed from other peers. The dashboard remains on loopback; other routes remain blocked. No CORS broadening, router change, or automatic firewall modification is performed.

Network profile and TLS status are shown by `./status-labnexus.sh`; `./configure-labnexus-lan.sh --list` lists persistent profile labels. Run `./configure-labnexus-lan.sh --diagnose` at any time for a read-only report of each detection stage, ARP command result/MAC parsing, SSID/BSSID availability, Bonjour resolution and approval eligibility; it does not expose credentials or raw SSID/BSSID values and does not update profiles or certificates. macOS ARP may print short hexadecimal octets (such as `bc:7:1d:99:1f:fe`); LabNexus normalizes valid six-octet entries and rejects incomplete, conflicting, wrong-interface or invalid entries. To add each network, connect the central Mac to that Wi-Fi, run `./stop-labnexus.sh`, run `./configure-labnexus-lan.sh`, review the displayed interface/private IP/gateway/MAC, explicitly approve the network, then run `./start-labnexus.sh`. Repeat on the other Wi-Fi. A temporary approval is shown by status but does not appear as a persistent profile. To disable remote listening while retaining permanent profiles and TLS trust, run `./stop-labnexus.sh` and `./configure-labnexus-lan.sh --disable`; then start normally for loopback-only mode. To switch networks while the application is running, run `./stop-labnexus.sh` followed by `./start-labnexus.sh`; this reselects the persistent profile or requires a new temporary approval and binds only to the detected interface. Do not kill the process manually or edit the private profile/lease files.

The normal Bonjour name is the Mac's current `LocalHostName.local`, not a hardcoded `labnexus.local`: changing the computer's system hostname may require administrative privileges and can conflict with another device, so LabNexus does not change it. `dscacheutil` must resolve that name to the current Mac IPv4 before it is selected. Windows mDNS availability varies by OS/network. If unavailable, approve the explicit current-IP endpoint; this is verified against the current-IP certificate SAN, but needs manual agent URL updates after a later address change. Discovery traffic carries no credentials and is not trusted until TLS identity verification succeeds. No subnet scanning is performed.

To persistently disable remote-agent listening, run `./stop-labnexus.sh`, then `./configure-labnexus-lan.sh --disable` and confirm. This turns off the profile selector but retains the approved profile list, TLS files, database records, device registrations and credentials. Start normally with `./start-labnexus.sh` to run on loopback. To enable LAN monitoring again later, connect to an approved Wi-Fi profile (or add one with the wizard), stop LabNexus, run the wizard and restart.

This is a small-campus pilot transport, not a production network service: it uses a private CA generated by the local wizard, macOS Bonjour when available, and operator-approved network fingerprints. It does not provide enterprise DNS/PKI, Windows mDNS guarantees, signed installers, automatic listener rebinding while already running, or remote dashboard access. A central stop/start is required after changing the Mac's active Wi-Fi.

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
- `GET /api/monitoring/devices`: local-only, minimal identity directory. It is disabled in production, uses a host and peer-address check, and depends on the local Compose frontend's `127.0.0.1` binding; it is not authentication and must never be routed through a public proxy.
- `POST/GET/DELETE /api/monitoring/session`: create, validate and revoke a persistent local browser operator session. The backend stores only a hash of a random session identifier; the browser receives it through a host-only HttpOnly SameSite=Strict cookie. The operator token is not persisted in the browser. Default lifetime is seven days (`MONITORING_SESSION_TTL_SECONDS`), and token rotation invalidates existing sessions. Cookie mutations require same-origin requests and are rate-limited on invalid login attempts.
- `GET /api/monitoring/status`: requires a valid server-side operator session cookie; the legacy operator bearer credential remains supported for local backward compatibility. It returns up to 100 active registered pilot devices and latest agent observations. Optional `computer_id` filters to one device and returns 404 when it is not an active registered monitoring device. Host validation is an additional local restriction, never the authentication mechanism. Diagnostic responses are `no-store`. Production mode disables operator detail access and agent ingestion.
- `GET /api/monitoring/labs` and `GET /api/monitoring/eligible-computers`: operator-session protected, non-demo registration choices.
- `POST /api/monitoring/devices`: same-origin and operator-session protected; creates a real computer in an existing non-demo lab or provisions an eligible existing computer, then returns a private ZIP. It is disabled until LAN TLS is configured.
- `POST /api/monitoring/devices/{id}/setup`: explicit-confirmation, no-store re-issue of a 30-minute single-use package for an inactive/revoked device.
- `POST /api/monitoring/devices/{id}/revoke`: explicit-confirmation deactivation, revokes the agent credential/grants without deleting historical records.
- `PATCH /api/monitoring/devices/{id}`: same-origin, operator-session protected edits to display name, OS text, and optional description. Credential and identity fields are not editable.
- `POST /api/agent/enroll`: HTTPS, single-use grant exchange. Returns one device-scoped agent token once; stores only its digest. Production mode disables enrollment.

The normal `/api/computers`, `/api/diagnostics`, demo dashboard, voice assistant and institutional retrieval remain demo-scoped. The local monitoring operator credential must not be used as a public production login. Diagnostic details are limited and must not include credentials. Avoid including personal file paths; package environment details identify only the configured/agent interpreter scope.

## Tests and limitations

Run backend tests from the repository root with `PYTHONPATH=backend .venv/bin/python -m pytest backend/tests -q`. Create the independent agent environment with `python3 -m venv lab-agent/.venv`, install `lab-agent/.venv/bin/python -m pip install -r lab-agent/requirements.txt`, then run `lab-agent/.venv/bin/python -m pytest lab-agent/tests -q`. The agent requires `psutil` and `httpx`; the backend does not require those dependencies. The agent does not perform DB login checks, query tests, program execution, auto-repair, install academic software, discover devices, or collect user activity. Installer templates and secure setup-package contents are unit-tested, but Windows/macOS/Linux installer execution and a second physical networked computer require platform testing; do not treat mock checks as physical verification.

## Examination readiness boundary

The resource visualization is rendered independently for each authorized real agent identity returned by the operator-protected endpoint. Fictional demo computers are not included in this live pilot view. SVG gradient IDs are unique per computer and metric. Responsive layouts keep CPU and RAM side by side on desktop and stack them on narrow screens.

Phase 2.8's `/api/exam-readiness/check` assesses the fictional sample dataset only. It does not expose real `agent` diagnostics, and it does not execute academic programs or database queries. Real monitoring pilot data remains available only through its separately operator-protected status endpoint. Missing academic execution checks remain unknown/unsupported and cannot count as passing evidence. No real-device readiness claim is implied.
## Advanced monitoring (Phase 2.1–2.3)

Extended inventory and activity are optional per device. New installers ask for separate permission; existing agents retain basic reporting until their owner updates the agent code and explicitly enables `extended_monitoring_enabled` in the existing private configuration. See [agent setup](../lab-agent/README.md) for platform coverage and safe update instructions. Do not replace credentials or re-enroll an existing device.

The project-local agent supports an interactive opt-in:

~~~bash
./lab-agent/.venv/bin/python lab-agent/agent.py --config lab-agent/config.json --configure-extended-monitoring
~~~

With the device owner's permission, type `ENABLE`; type `DISABLE` to turn it off.
Restart the local application with `./stop-labnexus.sh` and
`./start-labnexus.sh`. These commands also restart the local backend and
frontend. The opt-in command preserves the existing credential and does not
send telemetry. The dashboard distinguishes disabled and unreported capability
settings from unavailable window information. macOS permission checks are
read-only; the agent never requests or changes system permissions.

Monitoring Pilot shows recorded resource history, compact metrics, categorized software and application activity. Offline and stale data is labelled. Windows and macOS window detection depends on the interactive user session; Linux requires X11 with EWMH, and Wayland is reported unsupported. No window titles or contents are stored. Resource history is capped at 24 hours and 1,440 points per device; the chart displays at most 120 recorded points. Extended snapshots and resource samples are additive tables; diagnostic audit history is preserved.

## Native application icons

Icons are optional and disabled by default. With the device owner's permission
and permission to use the installed artwork, enable extended monitoring first,
then run on that device:

```bash
./lab-agent/.venv/bin/python -m pip install 'Pillow>=10.4,<14'
./lab-agent/.venv/bin/python lab-agent/agent.py --config lab-agent/config.json --configure-application-icons
```

Type `ENABLE` to opt in or `DISABLE` to withdraw. Restart the existing agent
to apply the setting. For the project-local agent, use
`./stop-labnexus.sh` then `./start-labnexus.sh` when it is safe to restart
the application. For an installed agent, use its existing stop/start scripts.
Keep its existing private configuration and credential; enrollment is not
required again.

The agent resolves local bundle metadata, Windows installed-program icon
resources, or Linux desktop entry and icon themes. It sends only normalized
64×64 PNG artwork over the authenticated agent connection, not local paths.
The backend validates size, format and hash, deduplicates content and grants
access per device. Monitoring operators can read icons through the local
protected interface. Subsequent reports contain hashes only; unchanged images
are not uploaded again. Missing artwork falls back to a bundled icon or category
symbol. This does not grant rights to redistribute proprietary artwork.

For an existing remote installation, stop only its agent with its installed
stop script. Transfer the updated `agent.py`, `advanced.py`,
`application_icons.py`, `client.py`, `config.py`, `checks.py` and
`requirements.txt` from a trusted checkout to its existing agent directory.
Do not copy `config.json`, certificates or credentials from another device.
Install the new Pillow dependency in that agent's existing virtual environment,
run the interactive opt-in with its existing configuration, then use its
existing start script. On Windows the installed directory is
`%LOCALAPPDATA%\\LabNexus\\agents\\<device-code>`; use its
`\\.venv\\Scripts\\python.exe` and `Start-LabNexus.ps1` /
`Stop-LabNexus.ps1`. On macOS it is
`~/Library/Application Support/LabNexus/agents/<device-code>`; on Linux it is
`${XDG_DATA_HOME:-$HOME/.local/share}/labnexus/agents/<device-code>`.
Use the installed `.venv/bin/python` and `start-agent.sh` /
`stop-agent.sh` there. Do not run the enrollment installer again.

Windows Store applications without usable installed-program icon metadata,
macOS bundles with inaccessible artwork, and Linux SVGs without a suitable
system GdkPixbuf loader may fall back. Ambiguous process associations do not
inherit an application's icon. The device cache is bounded to 600 icon hashes;
artwork from prior installations remains associated until an administrator
maintains the database. No external logo service is contacted.

## Windows application activity and existing installations

Windows matches installed products to local Start menu executable targets only
when the registry's `DisplayIcon` or `InstallLocation` corroborates the target.
It compares process executable paths locally; paths are not transmitted. Missing
or ambiguous identities and inaccessible matching processes remain undetermined.
The process list may be partial even when individual inactive applications can
be confirmed. Expand **Installed but not running** to inspect undetermined apps
and the reason for a partial report. A closed window alone does not mean an
application is inactive.

For an authorized existing Windows device, build the code-only update archive:

```bash
python3 scripts/build_windows_agent_update.py dist/labnexus-windows-agent-update.zip
```

Transfer the ZIP securely and compare its SHA-256 with the sender's copy. It
contains no device configuration, credentials or certificates. Extract it into
a new folder. In PowerShell,
set `$Source` to that transferred directory and `$App` to this device's existing
installation. Stop the existing agent with its installed stop script, confirming
only the matching LabNexus process. Then copy the code and scripts:

```powershell
$Source = 'C:\LabNexus-Update\lab-agent' # extracted update folder
$App = Join-Path $env:LOCALAPPDATA 'LabNexus\agents\EXAMPLE-LAP-01'
& (Join-Path $App 'Stop-LabNexus.ps1')
& (Join-Path $App 'Status-LabNexus.ps1')
# Continue only after the existing agent has stopped.
Copy-Item (Join-Path $Source 'agent.py'),(Join-Path $Source 'advanced.py'),(Join-Path $Source 'windows_activity.py'),(Join-Path $Source 'application_icons.py'),(Join-Path $Source 'client.py'),(Join-Path $Source 'checks.py'),(Join-Path $Source 'config.py') -Destination $App -Force
Copy-Item (Join-Path $Source 'windows\*.ps1') -Destination $App -Force
$Python = Join-Path $App '.venv\Scripts\python.exe'
& $Python -c 'import PIL'  # Check that the existing environment has Pillow.
if ($LASTEXITCODE -ne 0) { throw 'Install the reviewed Pillow requirement in this environment before continuing.' }
# With separate device-owner permission, opt in interactively (type ENABLE).
& $Python (Join-Path $App 'agent.py') --config (Join-Path $App 'config.json') --configure-application-icons
& (Join-Path $App 'Start-LabNexus.ps1')
& (Join-Path $App 'Status-LabNexus.ps1')
```

Use the actual installation folder if its spelling differs. Keep the existing
virtual environment and configuration. No enrollment or package reinstall is
needed. After the next heartbeat, check the device's activity and compare a
known open and closed application on Windows. The central backend must run the
updated telemetry schema to display the new explanations.

If the Pillow check fails, install the agent's reviewed requirements in its existing virtual
environment before enabling icons. The separate icon prompt does not enable
extended monitoring; that setting must also be authorized. New Windows
installations offer separate icon consent after extended monitoring is enabled.
The Monitoring Pilot reports Windows icon collection status and counts when the
updated agent sends a snapshot. Older snapshots cannot establish whether icons
were disabled or extraction/upload failed.

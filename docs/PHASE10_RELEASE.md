# LabNexus release runbook

Local development checkpoint for `cloud-mode-development`, based on `e465d1bcd78883c2002766bf8c62c78475109d52`. The worktree changes remain uncommitted. This document records the verified development scope and does not authorize Cloud Mode, public deployment, production use, commit, push, or deployment.

## One application, separate trust boundaries

React and Vite use the same components and API client across profiles. FastAPI checks the deployment profile, session, role, lab scope and request origin before dispatching privileged operations. SQLAlchemy sessions and Alembic manage relational state. A device sends outbound requests to the selected server. It accepts no remote commands. A receipt identifies a cloud report for idempotent retries. Diagnostics keep history and current state, resource samples roll into time buckets, and artwork is linked to devices by digest.

| Profile | Server and data | Boundary |
|---|---|---|
| Local | Loopback FastAPI on 8000 and Vite on 5173, SQLite by default | Local staff session. Only an explicitly approved LAN configuration exposes agent HTTPS with a private CA. |
| Cloud | Same React build with VITE_CLOUD_MODE=true, same API, dedicated PostgreSQL | HTTPS same origin, host-only staff cookies, exact origin and CSRF, separate one-use device grants. Cloud cannot reuse LAN credentials. |
| Demo | Separately guarded fictional preview | Public view stays read-only. No agent enrollment or local records. Never build a cloud bundle with demo flags. |

Admin manages staff, lab assignments and privileged operations. Lab Faculty can review scoped readiness and report faults. Lab Assistants manage devices and repair work within their assigned labs. Verification remains a separate human decision. Students have only the complaint workflow. In Cloud Mode that requires a separately enabled student feature and a valid lab grant. Staff role and lab filters apply on the server. Local demo actor controls are unsuitable for institutional authentication.

## Local installation and recovery

Start a clean developer copy with Python 3.12+, Node 22+ and npm. Never source another checkout's credentials. Run the backend and frontend below in separate terminals from the same clean root. The example uses disposable fictional data.

```bash
umask 077
python3 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt
scratch="$(mktemp -d)"
APP_MODE=local DEMO_MODE=true AI_PROVIDER=disabled DATABASE_URL="sqlite:///$scratch/check.db" \
  .venv/bin/python -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

```bash
cd frontend
npm ci
npm run dev
```

Visit http://127.0.0.1:5173 and verify /api/health via the proxy. Stop each foreground process with Ctrl+C. Do not kill another service to free a port. For an existing authorized Mac setup, the root scripts start, report and stop managed services, including the registered local agent. See README.md for prerequisites and credentials. A clean checkout alone cannot supply that registration. Never run the normal launcher as a passive health probe. Use configure-labnexus-lan.sh only on an approved network after checking the selected interface and host. A changed network or certificate requires revalidation. Keep unrelated clients disconnected.

Before local maintenance use SQLite's online backup API or .backup with a private destination outside the checkout. Verify integrity and foreign keys on both copies and compare counts. If an upgrade fails, stop writers, preserve the failed copy and WAL, restore into a new isolated path, check permissions and smoke-test there before an approved cutover. Never replace an open database. Migration 0005 now only creates current state for computers that exist. Orphaned history is preserved. Existing databases already at head are unchanged. Review any orphan as a data-quality incident. Never fabricate an association.

## Devices

1. Confirm operator scope and owner permission. Choose Add device, the correct lab, device code, OS and interval. For an existing device confirm the original credential has been revoked before rotating. Use the authorized session over the correct origin. Avoid sync folders, email, tickets and shared drives.
2. Download the private ZIP. When the browser displays a digest, compare it over a separate trusted channel with `shasum -a 256 file.zip` or `Get-FileHash .\file.zip -Algorithm SHA256`. The digest checks transfer integrity. It is not a publisher signature. The ZIP contains a bearer token until use or expiry, in plaintext. Cloud grants expire after 15 minutes and LAN grants after 30. If lost, revoke and reissue.
3. Extract privately on the intended device. Run install-macos.command or Install-LabNexus.ps1 as the owner. Respect OS policy. If a script is blocked, stop for organizational review. Never change execution policy or remove quarantine. For approved Cloud source and a permitted Python interpreter, equivalent commands in the extracted folder are `python3 -I cloud_setup.py install` and `py -3 -I cloud_setup.py install`. Requires Python with venv, pip and available binary wheels. Verify the device code and public HTTPS origin. Decline if wrong.
4. Choose collection on the device. Basic checks include OS, CPU, RAM, storage, network and supported software probes. Extended monitoring includes battery, software, Python inventory and activity metadata. Artwork requires separate approval. Never collect screenshots, document contents, passwords, keystrokes, browser history, window titles or process arguments. Cloud hostname reporting defaults off. An inventory labeled agent_python is evidence about the agent environment only. Select a trusted absolute academic_python_executable locally for curriculum checks. A selected environment missing a library is a real failed check. Unconfigured or inconclusive checks remain unknown. Exam profiles require their own current evidence.
5. Confirm a fresh authenticated report and the correct online dashboard record. Keep the Cloud terminal open. Delete both extracted package and ZIP after success. If the token expired during installation, stop, revoke the grant, remove only the identified incomplete installation and request a new package. Never reuse another device's configuration.

### Lifecycle and troubleshooting

Cloud uses a per-origin and device ID beneath the owner's home or Windows LOCALAPPDATA, named LabNexus-cloud-<origin hash>-<device ID>. The POSIX directory is 0700, config 0600. Windows creates a protected owner-only DACL and verifies it before use. The persistent Windows credential uses current-user DPAPI. Never copy credentials between users. The controller and child hold separate OS locks. Status reports lock state, not connectivity. Use Ctrl+C in the original terminal to stop. From the printed installation directory run the following, substituting `py -3` for `python3` on Windows.

```bash
python3 -I cloud_setup.py status
python3 -I cloud_setup.py start
# After stopping and revoking in the dashboard
python3 -I cloud_setup.py uninstall
```

To update, stop the agent and use `python3 -I cloud_setup.py update cloud-<hash>-<id>` from a trusted new lab-agent source directory, replacing the final argument with the exact installation ID without the LabNexus- prefix. It stages a fresh environment, validates dependencies and config, and switches the current pointer. Inspect status and restart. If validation fails the old release remains selected. To roll back, stage the previous reviewed, compatible source using the same update command. Do not launch a release directly. A failed first install may leave private files. Verify lock state and revoke before removing only that directory. Uninstall removes the installed credential after confirmation. Remove the remaining release folders manually after checking the path. Keep downloaded credentials out of backups.

LAN packages retain their platform-specific start, status, stop and uninstall scripts. New downloads use a local lock and cooperative stop. Wait for completion before removing anything. Old installed scripts do not change automatically. For a LAN agent update, arrange a maintenance window, revoke, stop and remove the identified old agent using its approved procedure, then issue a new setup for that device. Never overwrite an existing installation. Endpoint-only LAN changes use the existing trusted-CA procedure. The Mac host service manager is separate from the downloaded agents and still inspects process identity locally.

| Symptom | Action |
|---|---|
| 503 cloud_boundary | Expected when inactive. Check revision, window and approved flags before investigating infrastructure. Do not open access to troubleshoot. |
| Other 5xx or cold wake | Check sanitized provider events, readiness, TLS, migrations and table grants separately. Avoid blind retries of ambiguous mutations. |
| Offline | Check last authenticated timestamp, device clock, DNS, network and CA. Allow automatic retry. Do not restart a second copy. |
| Incomplete Windows icons | Check consent, then unresolved sources, ambiguous registry records, executable conflicts, extraction and server acknowledgment separately. Missing metadata cannot prove no artwork exists. Never invent a match. |
| Attention | Inspect fresh failed or warning checks. Verify the selected academic interpreter and exam requirements. Do not install course packages into the agent to clear a warning. |
| Private-directory or lock failure | Stop, inspect owner and location, retain existing files. No elevation, ACL relaxation, process scanning or PID kill is needed for the new Cloud package. |

## Cloud provisioning, release and rollback

Use docs/RENDER_DIRECT_PILOT.md for the existing restricted Render topology. That runbook grants no new pilot authority. See docs/CLOUD_MODE_PHASE7.md for PostgreSQL backup and recovery details. Keep disposable integration settings separate from hosted settings.

1. Before any approved database work, stop writes. Use an owner connection with verified TLS and a protected service/password file. Make an encrypted, access-controlled custom-format pg_dump outside the repo. Inspect with pg_restore --list. Restore to a separate empty database and verify schema head, constraints, representative counts and role scope. Never use --clean on the live database. Define recovery targets and rehearse restore.
2. Only on a separately approved target, provision the migration owner and a dedicated non-owner runtime login without role memberships or elevated attributes. Use the existing owner procedure `PYTHONPATH=backend python -m app.cloud_migrate --apply` in the maintenance profile. Never use the direct pilot runtime for DDL. Initial admin creation is private, one-time and only for an empty approved deployment. Use the existing identity for this pilot.
3. As owner run `psql -X -v ON_ERROR_STOP=1 -d labnexus -f scripts/cloud_runtime.sql` with the reviewed connection selected privately. Confirm database, server, owner and backup before execution. It grants explicit table and sequence access and checks effective permissions in a transaction. It does not revoke excess grants or change PUBLIC. Investigate any rejection. Review functions, other schemas, default privileges, TEMP and version-specific privileges separately. Recheck the manifest after every schema change. Keep owner credentials out of Render.
4. Check `PYTHONPATH=backend python -m app.cloud_migrate --check` under the appropriate runtime profile. Require the direct Neon endpoint, verify-full, trusted root and required channel binding. Preserve rate-limit secret, origin and expected host. Never use a pooler or alternate ingress without review. Keep student and external AI access off.
5. Review the diff and native gates. Build Dockerfile.cloud from a clean tracked tree. Request approval before commit, push, merge or manual deployment of a named revision. Verify HTTPS and the live revision after an approved deployment. Auto-deploy stays off. The current Free-only ingress assumptions require new validation before any paid compute or networking change.
6. Default and rollback values are CLOUD_HOSTED_ENABLED=false, CLOUD_AGENT_ENABLED=false, CLOUD_STUDENT_ENABLED=false and CLOUD_PILOT_UNTIL=0. Expiry refuses new requests. Explicitly restore inactive settings even after expiry. Revoke temporary credentials, grants and sessions, disable temporary users and confirm health, staff and agent boundaries reject access. On failure restore the last approved inactive revision and inactive flags together. A failed deployment can leave the prior revision serving. Avoid schema downgrade. Recover into an isolated database before any authorized cutover.

Activity, software snapshots and icon relationships require ongoing consent. Revocation stops new reports. Existing diagnostic history, receipts, resource buckets, backups and unlinked artwork may remain. Review scripts/cloud_retention_plan.py with the authorized operator. Its thresholds do not delete records. Establish removal schedules and a process for access, corrections and consent withdrawal before institutional use.

## Phase 10 development checkpoint

**Development implementation: COMPLETE.**
**Production release: BLOCKED.**
**Native LAN acceptance: PASSED for one bounded DEV-MAC-01 session.**
**Cloud Mode: Inactive per owner-reported predeployment checks; no activation performed.**

The owner permits the remaining 54 HIGH package/CVE findings across 17 CVEs and the Pillow MEDIUM finding for inactive local development, and has explicitly accepted those residual risks **only for a restricted, access-controlled synthetic Cloud Mode pilot lasting no more than one hour**. This acceptance excludes public production, commercial deployment, and real institutional data. The owner selected Option A to prepare that pilot without waiting for Pillow 13.1.0. This bounded pilot acceptance does not clear the findings or authorize broader use. Recorded on 2026-12-31.

### Verified evidence

- The complete 25-file source-content review is recorded in the private local evidence. The final inventory contains 18 modified tracked files and 7 untracked files, with no staged or unexpected files. `git diff --check` passed.
- The Windows installer lifecycle result supplied by the owner passed. The Phase 10 Mac verification utility reported six of six academic imports for the developer Mac's `/opt/anaconda3/bin/python3` (Python 3.13.9): Jupyter 1.1.1, NumPy 2.3.5, pandas 2.3.3, scikit-learn 1.7.2, matplotlib 3.10.6, and seaborn 0.13.2. LabNexus diagnostics run with a temporary interpreter override reported Python, Jupyter, NumPy, pandas, and scikit-learn available. This verifies one developer Mac environment only; it does not establish the environment available to college students or across the college. The registered device course did not match, so no course-readiness claim is made.
- Dockerfile.cloud was built and scanned for ARM64 and AMD64. Both images resolve to Debian 13.8 Trixie. Trixie is retained; the previously scanned Bookworm alternative reported 2 CRITICAL and 88 HIGH findings. Both final Trixie scans report 0 CRITICAL, 54 HIGH, 113 MEDIUM, 72 LOW, and 23 UNKNOWN findings. The supplied earlier scan reported 0 CRITICAL, 54 HIGH, 101 MEDIUM, 72 LOW, and 33 UNKNOWN. The HIGH count remains 54; the MEDIUM and UNKNOWN classification totals changed in the current scan and are not a reduction in HIGH findings.
- The runtime image passes `pip check`, runs as UID 10001, has no setuid files or file capabilities, and the runtime probe observed zero effective capabilities. The CA bundle and certificate/hostname verification remain configured. No live Neon connection was made during this Phase 10 image test. The image health check is present. In network-isolated containers with synthetic configuration, the inactive health endpoint returned `503 cloud_boundary` for both architectures; no database was contacted.
- The Dockerfile removes the unused `/usr/bin/infocmp`, `/usr/bin/mount`, and `/usr/bin/nsenter` entry points. Debian package findings remain visible and unsuppressed. The ncurses package remains because `ncurses-bin` is essential on Debian. No application invocation of these commands was found. SQLite libraries remain in the image with FTS5 and session support compiled in; Cloud Mode requires PostgreSQL, and no hosted FTS5 query or untrusted SQLite import path was found.
- Focused pilot-expiry/boundary regression: `.venv/bin/python -m pytest -q backend/tests/test_render_direct.py::test_boundary` — **1 passed**. Previously accepted comprehensive suites were not repeated.
- Final one-hour expiry regression: `.venv/bin/python -m pytest -q backend/tests/test_render_direct.py::test_pilot_window_is_limited_to_one_hour` — **1 passed**; the affected `test_boundary` was rerun — **1 passed**. A direct pilot deadline above 3600 seconds is now rejected by application configuration as well as by the operator procedure.
- Native LAN verification completed in one authorized session limited to DEV-MAC-01: temporary network approval and HTTPS hostname trust passed; an authenticated baseline heartbeat and basic diagnostics passed with extended monitoring and icon collection disabled. The communication path was interrupted while the backend and agent stayed alive with unchanged PIDs. The backend detected the device offline after the configured 180-second timeout (the test held the interruption for 185 seconds); restoring the path led to automatic heartbeat and diagnostic recovery without restarting the agent or issuing credentials. The academic interpreter was `/opt/anaconda3/bin/python3`. SQLite integrity and foreign-key checks passed and no lock error occurred during this run. The two earlier `database is locked` log entries predated this backend session; investigation found no confirmed application defect. The exact prior device configuration and persistent profile were restored, the temporary approval was removed, and all test processes were stopped.
- On 2026-12-31, the owner reported that all requested predeployment read-only hosted checks passed: inactive Render access gates; Neon plan/usage, database identity, runtime privileges, verified TLS and required channel binding; authorized synthetic account/device roster with no unexpected credentials or sessions; inactive Worker and no alternate ingress; and inactive HTTP 503 boundary. The owner also confirmed Auto-Deploy off and no paid resources. No secrets or numerical usage values were included. The Render CLI independently confirms the service plan, branch, Auto-Deploy setting and predeployment SHA below; post-deploy checks are recorded separately.

The final ARM64 and AMD64 package-level Trivy reports are private local evidence. No scanner findings were suppressed. Among the HIGH findings, Trivy listed no fixed version for any of the 54 package/CVE pairs. The 17 CVEs reviewed are: `CVE-2025-69720`; `CVE-2026-119373`, `CVE-2026-119374`, `CVE-2026-119379`, `CVE-2026-119586`, `CVE-2026-146838`, `CVE-2026-154739`, `CVE-2026-154740`, `CVE-2026-159452`, `CVE-2026-16742`, `CVE-2026-54369`, `CVE-2026-76642`, `CVE-2026-78408`, `CVE-2026-78409`, `CVE-2026-78410`, `CVE-2026-91094`, and `CVE-2026-9538`. The findings remain part of the development risk record. Debian currently marks the Trixie ncurses and relevant util-linux/SQLite package issues vulnerable; some are classified as minor or have no Debian security update for Trixie ([ncurses](https://security-tracker.debian.org/tracker/CVE-2025-69720), [util-linux](https://security-tracker.debian.org/tracker/source-package/util-linux), [SQLite](https://security-tracker.debian.org/tracker/CVE-2026-159452)).

### Pillow reassessment trigger

The final image contains Pillow 13.0.0, flagged MEDIUM for `CVE-2026-137940`. The upstream advisory describes an integer divide/modulo fault in `ImageMath` for a mode-I image containing `INT32_MIN` and a `-1` operand. The source review found no `ImageMath` call, but Pillow remains installed and the scan finding is not cleared. As of 2026-12-31, upstream marks 13.1.0 as patched and had scheduled that release for January 2, 2027 ([Pillow advisory](https://github.com/python-pillow/Pillow/security/advisories/GHSA-rr9w-vmjp-9cg9), [upstream release issue](https://github.com/python-pillow/Pillow/issues/10276)).

Reassess when the official 13.1.0 release is published: verify the official package metadata and fix, check dependency compatibility, update the supported dependency constraint, run the focused image/icon regressions, rebuild and rescan both architectures without ignore rules, and review any new HIGH or CRITICAL findings. Do not use a development wheel as a release fix, suppress the advisory, or treat the current local-development permission as pilot risk acceptance. Until reassessment passes, public deployment and production use remain blocked. Any restricted active pilot before then still requires the owner's explicit residual-risk acceptance and every other pilot gate below.

### Verification 2: Pillow release and reachability (2026-12-31)

The official PyPI project page and Pillow GitHub releases still show 13.0.0 as the latest published release. The GitHub advisory identifies 13.1.0 as the patched version, but that version is not yet published; the upstream release issue remains open with January 2, 2027 as its scheduled date ([PyPI](https://pypi.org/project/pillow/), [Pillow releases](https://github.com/python-pillow/Pillow/releases), [advisory](https://github.com/python-pillow/Pillow/security/advisories/GHSA-rr9w-vmjp-9cg9), [release issue](https://github.com/python-pillow/Pillow/issues/10276)). No compatible fixed release is currently available. Keep Pillow 13.0.0 and do not install a development build.

The existing project virtual environment and the previously scanned Docker image report Pillow 13.0.0. The agent requirement remains `Pillow>=10.4,<14`; the backend obtains Pillow through `qrcode[pil]>=7.4,<9`. No requirement or lock file was changed. A source-wide search found no LabNexus import or call to `PIL.ImageMath`, `ImageMath.eval`, `ImageMath.lambda_eval`, or `ImageMath.unsafe_eval`. The reviewed application paths use Pillow image opening, validation, conversion, and PNG encoding; the server icon upload path accepts only metadata-free 64×64 RGB/RGBA PNGs. The vulnerable integer divide/modulo operation requires an explicit ImageMath call, so that operation is not reachable through the LabNexus code paths reviewed. This does not clear the installed-package advisory or establish safety for other Pillow vulnerabilities.

No image/artwork or dependency tests were rerun for Verification 2 because no package or source change was made. When a fixed release is published, use the reassessment steps above and include backend monitoring-icon and agent-artwork tests plus dependency validation. Local Mode and Cloud Mode behavior remain unchanged.

### Verification 3: Native LAN session (2026-12-31)

The bounded DEV-MAC-01 test passed the existing private-network identity check and trusted HTTPS certificate/hostname validation. It recorded a successful baseline heartbeat and 19 accepted basic diagnostic checks. The test then blocked only the agent's communication relay, not the agent or backend process. After 185 seconds, the application reported the device offline. Reopening the relay produced a heartbeat, online status, and fresh diagnostics with the original process IDs and credentials. No icon upload occurred. Database integrity, foreign-key validation, configuration restoration, removal of the session-bound approval, and process cleanup all passed. That LAN session required no source correction; unrelated test suites were not repeated.

### Option A: restricted Cloud Mode pilot preparation

The owner chose Option A and explicitly accepted the 54 HIGH findings and Pillow MEDIUM advisory solely for the restricted one-hour synthetic pilot. The acceptance does not extend to public production, commercial deployment, or real institutional data. Trixie and its hardening remain unchanged; package findings were not suppressed. Continue Debian security-tracker review and adopt supported Trixie fixes when published. A fixed Pillow release remains a required upgrade and reassessment trigger for public or production use.

#### Configuration reviewed in source and deployment documentation

The reviewed pilot topology is the existing direct HTTPS Render service and existing Neon PostgreSQL project. The Worker is not on this pilot request path and must remain inactive. The checked-in configuration defaults remain fail-closed: Cloud, agent, student, direct-pilot, signed-gateway and preview flags default off; the Docker image also defaults hosted access, agents and signed ingress off, uses `AI_PROVIDER=disabled`, runs as UID 10001, retains the system CA bundle, and disables Uvicorn proxy-header processing. Cloud configuration requires the single canonical HTTPS origin, exact matching CORS origin, remote direct Neon endpoint with `sslmode=verify-full`, system trust roots and `channel_binding=require`; the direct Render profile rejects conflicting gateway/proxy modes and provider metadata mismatch. The existing rate-limit secret must remain in Render's secret store and must be at least 32 characters; never print, copy into Git, or rotate it as part of this preparation.

The reviewed inactive Render environment is:

| Setting | Inactive preparation value |
|---|---|
| `APP_MODE` / `APP_ENV` / `DEMO_MODE` | `cloud` / `production` / `false` |
| `CLOUD_RENDER_DIRECT_PILOT` | `true` (selects the reviewed ingress profile; does not open access) |
| `CLOUD_HOSTED_ENABLED` / `CLOUD_AGENT_ENABLED` / `CLOUD_STUDENT_ENABLED` | `false` / `false` / `false` |
| `CLOUD_PILOT_UNTIL` | `0` |
| `AI_PROVIDER` | `disabled`; keep provider troubleshooting flags off and provider credentials unset |
| `CLOUD_SIGNED_GATEWAY_ENABLED` / `CLOUD_RENDER_FREE_INGRESS` | `false` / `false` |
| `CLOUD_CONNECTIVITY_DIAGNOSTIC` / `CLOUD_RENDER_UNVERIFIED_PLAN_DIAGNOSTIC` | `false` / `false` |
| Preview, demo, LAN, trusted-proxy and isolated-test flags | `false` or unset |
| `APP_PUBLIC_BASE_URL` / `CORS_ORIGINS` | exactly `https://labnexus-cloud-pilot.onrender.com` |
| `DATABASE_URL` | preserve existing protected value; it must satisfy the direct Neon TLS, root and channel-binding checks above |
| `CLOUD_RATE_LIMIT_SECRET` | preserve existing protected value; no value is recorded here |

These values were verified against repository defaults and `docs/RENDER_DIRECT_PILOT.md`. The authenticated Render CLI 2.46.1 confirmed the existing `labnexus-cloud-pilot` web service is on `cloud-mode-development`, Free in Singapore, not suspended, uses the expected canonical URL, and has Auto-Deploy set to `no`. Its predeployment live SHA was `e465d1bcd78883c2002766bf8c62c78475109d52`, not local HEAD `88f40d2f8e4a2fe611ea0b1475bb9b419c3f4067`. The CLI listing does not expose environment values; the owner reports those values and the no-alternate-ingress checks were independently confirmed before this deployment. The previous HTTP probe from this execution environment could not obtain a response; post-deploy boundary verification is still required. Keep Auto-Deploy off, the service on Free, and the Worker inactive.

#### Pilot bounds and rollback

The runbook and application now limit the pilot deadline to an absolute Unix timestamp in the future, at most 3600 seconds away. Use one window only and stop earlier when checks finish. The runbook permits only the existing synthetic administrator and explicitly named synthetic staff, two separate synthetic labs, and at most two synthetic devices. It requires an operator-approved account/device list before issuance; there is no public self-registration. Current live account and enrollment rosters were not inspected in this session. Keep student access off except for an individually approved, brief synthetic complaint check. Keep external AI off.

The code uses persistent PostgreSQL rate-limit buckets with fixed windows. Reviewed caps include staff login 60 global and 8 per username per minute; enrollment 60 per minute; invalid/device agent requests 120 per minute; student complaint submission 60 global and 20 per lab per minute; student access 180 per minute and student grants 90 per lab per minute. These are application limits, not provider quotas. Device grants are one-use and expiring; revoke test credentials, outstanding grants and staff sessions after the pilot. Rollback is to `CLOUD_HOSTED_ENABLED=false`, `CLOUD_AGENT_ENABLED=false`, `CLOUD_STUDENT_ENABLED=false`, and `CLOUD_PILOT_UNTIL=0`; verify the inactive boundary. Restore the previously reviewed inactive deployment revision with its matching inactive configuration if a code rollback is required.

#### Provider plan and usage evidence

Official provider documentation checked for this readiness review describes Render Free web services as 512 MB instances with 750 workspace-shared instance hours per month, idle spin-down after 15 minutes, about a one-minute wake-up, an ephemeral filesystem, and no private inbound networking. Render says Free is for preview/testing rather than production; running out of included hours suspends Free web services. See [Render Free services](https://render.com/docs/free). The direct Render pilot therefore depends on publicly reachable HTTPS and the documented Render-managed TLS termination; do not enable a paid plan or private-network feature.

Neon's current official Free plan documents $0/month, 100 CU-hours per project per month, up to 2 CU, 1 GB PostgreSQL storage per project (20 GB total across projects), and 5 GB public network transfer per project. At quota, compute can be suspended and storage-growing writes can fail; Free compute scales to zero after inactivity. See [Neon plans](https://neon.com/docs/introduction/plans) and [Neon usage calculations](https://neon.com/docs/introduction/usage-calculations). The owner now reports current Neon plan/usage, database identity, runtime privilege and verified TLS/channel-binding checks passed; exact usage numbers were not supplied in this message. The current session did not obtain a Neon DSN or control-plane API. The Render CLI independently confirmed service Free plan and Auto-Deploy disabled; the owner reports no paid resources and inactive Worker/no alternate ingress.

#### Release and deployment preparation

The parent checkpoint is `88f40d2f8e4a2fe611ea0b1475bb9b419c3f4067` on `cloud-mode-development`. This gate review changes the pilot expiry guard, its focused test, the direct-pilot runbook, and this release record. No provider configuration, credentials, database records, or service state were changed. Once all mandatory gates below pass and release actions receive separate authorization, the proposed four-file checkpoint sequence is:

```sh
git status --short --branch
git diff --check
git add backend/app/config.py backend/tests/test_render_direct.py docs/RENDER_DIRECT_PILOT.md docs/PHASE10_RELEASE.md
git diff --cached --check
git diff --cached --name-only
git diff --cached -- backend/app/config.py backend/tests/test_render_direct.py docs/RENDER_DIRECT_PILOT.md docs/PHASE10_RELEASE.md
git commit -m "Enforce one-hour Phase 10 pilot expiry"
git push origin cloud-mode-development
```

Then, with a separately approved exact commit SHA, manually deploy that SHA to the existing Render service with Auto-Deploy off and only the inactive environment table above. Verify the live commit, canonical HTTPS/TLS, provider Free plan and billing, database identity/TLS, no alternate ingress, and inactive 503 boundaries before requesting any temporary pilot activation. Do not run a migration, enable the Worker, use a `wrangler deploy`, alter Neon data/roles, or change paid resources in this release sequence.

### Outstanding release gates

- [x] Owner explicitly accepted the 54 HIGH package/CVE findings and Pillow MEDIUM advisory solely for a restricted access-controlled synthetic pilot of at most one hour, excluding public production, commercial deployment, and real institutional data.
- [x] Owner reports predeployment verification of Render inactive gate values, Neon identity/permissions/TLS/channel binding and current plan/usage, authorized synthetic roster with no unexpected credentials/sessions, inactive Worker/no alternate ingress, HTTP 503 inactive boundary, Auto-Deploy off, and no paid resources. This is owner-reported evidence; do not expose the values.
- [ ] Verify the exact post-deployment commit and successful startup/database readiness, then recheck health, protected application and agent endpoints return `503 cloud_boundary` with no-store headers while all gates remain inactive.
- [ ] Verify macOS native installation/update/failed-update/consent/removal and any still-unverified local SQLite backup/restore or candidate-specific browser workflows. Do not infer these from academic imports or Docker checks.
- [ ] Complete production security reassessment after an official Pillow fix and resolve or separately re-evaluate remaining HIGH findings for active/public/production use. Owner permission for inactive local development does not satisfy this gate.
- [ ] Complete the remaining institutional release controls: retention and privacy review, access/incident procedures, operational training, recovery targets, capacity assessment, and required distribution/signing decisions.
- [ ] Obtain separate authorization for the documentation checkpoint commit/push and exact inactive Render deployment. Any temporary activation requires its own action-time approval after all gates pass.

Private local evidence is retained outside the repository under `~/LabNexus-review-5q__vum0/`, including the 25-file inventory/source review, Anaconda diagnostics, LAN preflight, both architecture scans, runtime reports, inactive health results, and the final package-level assessment. The evidence contains no credential values and is not included in the proposed Git checkpoint.

The parent checkpoint is already present and the branch is one commit ahead of `origin/cloud-mode-development`. The four files listed in the command block are the exact uncommitted release-gate changes. The commands above are preparation only and do not authorize a commit, push, deployment, or activation.

## Extended seven-day development pilot — 2026-12-31

The owner explicitly accepts the existing residual security
risks for a restricted synthetic development pilot lasting
up to 604800 seconds (seven days).

Existing authentication, HTTPS, rate limits, privacy safeguards
and automatic expiry remain mandatory. External AI and student
access remain disabled. No real institutional data, commercial
deployment or paid hosting upgrades are authorized.

The duration guard and corresponding boundary test were updated.
Targeted verification: 44 passed, 1 skipped, 1 deprecation warning.

This supersedes the previous one-hour duration authorization
only within the stated restricted development scope.
All historical security findings remain recorded.

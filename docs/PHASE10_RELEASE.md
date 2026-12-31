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
**Native LAN acceptance: DEFERRED.**
**Cloud Mode: INACTIVE.**

The owner permits the remaining 54 HIGH package/CVE findings across 17 CVEs and the Pillow MEDIUM finding **only for inactive local development**. This is not acceptance for active Cloud Mode, a public deployment, or production use. Native LAN acceptance is deferred until authorized network identity, course configuration, and HTTPS trust prerequisites pass verification. The saved device configuration was not changed.

### Verified evidence

- The complete 25-file source-content review is recorded in the private local evidence. The final inventory contains 18 modified tracked files and 7 untracked files, with no staged or unexpected files. `git diff --check` passed.
- The Windows installer lifecycle result supplied by the owner passed. The Phase 10 Mac verification utility reported six of six academic imports for the developer Mac's `/opt/anaconda3/bin/python3` (Python 3.13.9): Jupyter 1.1.1, NumPy 2.3.5, pandas 2.3.3, scikit-learn 1.7.2, matplotlib 3.10.6, and seaborn 0.13.2. LabNexus diagnostics run with a temporary interpreter override reported Python, Jupyter, NumPy, pandas, and scikit-learn available. This verifies one developer Mac environment only; it does not establish the environment available to college students or across the college. The registered device course did not match, so no course-readiness claim is made.
- Dockerfile.cloud was built and scanned for ARM64 and AMD64. Both images resolve to Debian 13.8 Trixie. Trixie is retained; the previously scanned Bookworm alternative reported 2 CRITICAL and 88 HIGH findings. Both final Trixie scans report 0 CRITICAL, 54 HIGH, 113 MEDIUM, 72 LOW, and 23 UNKNOWN findings. The supplied earlier scan reported 0 CRITICAL, 54 HIGH, 101 MEDIUM, 72 LOW, and 33 UNKNOWN. The HIGH count remains 54; the MEDIUM and UNKNOWN classification totals changed in the current scan and are not a reduction in HIGH findings.
- The runtime image passes `pip check`, runs as UID 10001, has no setuid files or file capabilities, and the runtime probe observed zero effective capabilities. The CA bundle and certificate/hostname verification remain configured. No live Neon connection was made during this Phase 10 image test. The image health check is present. In network-isolated containers with synthetic configuration, the inactive health endpoint returned `503 cloud_boundary` for both architectures; no database was contacted.
- The Dockerfile removes the unused `/usr/bin/infocmp`, `/usr/bin/mount`, and `/usr/bin/nsenter` entry points. Debian package findings remain visible and unsuppressed. The ncurses package remains because `ncurses-bin` is essential on Debian. No application invocation of these commands was found. SQLite libraries remain in the image with FTS5 and session support compiled in; Cloud Mode requires PostgreSQL, and no hosted FTS5 query or untrusted SQLite import path was found.
- Focused pilot-expiry/boundary regression: `.venv/bin/python -m pytest -q backend/tests/test_render_direct.py::test_boundary` — **1 passed**. Previously accepted comprehensive suites were not repeated.

The final ARM64 and AMD64 package-level Trivy reports are private local evidence. No scanner findings were suppressed. Among the HIGH findings, Trivy listed no fixed version for any of the 54 package/CVE pairs. The 17 CVEs reviewed are: `CVE-2025-69720`; `CVE-2026-119373`, `CVE-2026-119374`, `CVE-2026-119379`, `CVE-2026-119586`, `CVE-2026-146838`, `CVE-2026-154739`, `CVE-2026-154740`, `CVE-2026-159452`, `CVE-2026-16742`, `CVE-2026-54369`, `CVE-2026-76642`, `CVE-2026-78408`, `CVE-2026-78409`, `CVE-2026-78410`, `CVE-2026-91094`, and `CVE-2026-9538`. The findings remain part of the development risk record. Debian currently marks the Trixie ncurses and relevant util-linux/SQLite package issues vulnerable; some are classified as minor or have no Debian security update for Trixie ([ncurses](https://security-tracker.debian.org/tracker/CVE-2025-69720), [util-linux](https://security-tracker.debian.org/tracker/source-package/util-linux), [SQLite](https://security-tracker.debian.org/tracker/CVE-2026-159452)).

### Pillow reassessment trigger

The final image contains Pillow 13.0.0, flagged MEDIUM for `CVE-2026-137940`. The upstream advisory describes an integer divide/modulo fault in `ImageMath` for a mode-I image containing `INT32_MIN` and a `-1` operand. The source review found no `ImageMath` call, but Pillow remains installed and the scan finding is not cleared. As of 2026-12-31, upstream marks 13.1.0 as patched and had scheduled that release for January 2, 2027 ([Pillow advisory](https://github.com/python-pillow/Pillow/security/advisories/GHSA-rr9w-vmjp-9cg9), [upstream release issue](https://github.com/python-pillow/Pillow/issues/10276)).

Reassess when the official 13.1.0 release is published: verify the official package metadata and fix, check dependency compatibility, update the supported dependency constraint, run the focused image/icon regressions, rebuild and rescan both architectures without ignore rules, and review any new HIGH or CRITICAL findings. Do not use a development wheel as a release fix, suppress the advisory, or treat the current local-development permission as production risk acceptance. Until reassessment passes, active Cloud Mode, public deployment, and production use remain blocked.

### Outstanding release gates

- [ ] Native LAN acceptance. Current diagnostic found unavailable SSID/BSSID, failed ARP command and gateway-MAC parsing, a course mismatch, and no matching temporary approval. Certificate files being present does not prove chain trust. The authorized network identity, matching course, current HTTPS host identity, and trusted certificate chain must be verified first. Then rerun `./configure-labnexus-lan.sh --diagnose` and require eligible output and the matching approval before any owner-authorized bounded test. Keep extended telemetry and icons off unless separately authorized. No listener or agent was started in this checkpoint.
- [ ] Verify macOS native installation/update/failed-update/consent/removal and any still-unverified local SQLite backup/restore or candidate-specific browser workflows. Do not infer these from academic imports or Docker checks.
- [ ] Complete production security reassessment after an official Pillow fix and resolve or separately re-evaluate remaining HIGH findings for active/public/production use. Owner permission for inactive local development does not satisfy this gate.
- [ ] Complete the remaining institutional release controls: retention and privacy review, access/incident procedures, operational training, recovery targets, capacity assessment, and required distribution/signing decisions.
- [ ] Obtain separate explicit authorization before committing, pushing, deploying, or enabling hosted access. The current checkpoint has not performed any of those actions.

Private local evidence is retained outside the repository under `~/LabNexus-review-5q__vum0/`, including the 25-file inventory/source review, Anaconda diagnostics, LAN preflight, both architecture scans, runtime reports, inactive health results, and the final package-level assessment. The evidence contains no credential values and is not included in the proposed Git checkpoint.

The proposed local checkpoint contains the existing 25 reviewed files, including this document. Proposed commit message: `Finalize LabNexus Phase 10 development checkpoint`. This proposal is not authorization to stage or commit.

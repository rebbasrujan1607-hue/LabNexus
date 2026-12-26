# Phase 4 — isolated Cloud Mode access

**Do not enable this profile on a hosted service or connect it to institutional
records.** Hosting, reverse-proxy trust, TLS deployment and agent enrollment
remain intentionally blocked. No migration of local records is supported here.

- Use a disposable loopback PostgreSQL database named `labnexus_test_*`,
  with `APP_MODE=cloud`, `APP_ENV=production`, `DEMO_MODE=false`,
  `CLOUD_ISOLATED_TEST=true` and an independently generated
  `CLOUD_RATE_LIMIT_SECRET` (32+ characters). See the commented example.
- Use the same HTTPS origin for application and API, with matching
  `APP_PUBLIC_BASE_URL` and `CORS_ORIGINS`. No forwarded headers are accepted.
  Use `VITE_CLOUD_MODE=true` for cloud-only frontend test builds, without preview
  flags or a cross-origin API URL.
- Run `python -m app.provision_cloud_admin` from the backend directory against
  the disposable profile only. The password is prompted privately; no default
  accounts or public self-registration exist. Other staff are provisioned by
  an administrator with explicit assigned labs. Account changes revoke sessions.
- Students are anonymous. With `CLOUD_STUDENT_ENABLED=true`, an administrator
  issues a short-lived laboratory access code. The code is shown once; share it
  out of band only with authorized students. Rotate/revoke it if disclosed.
  A receipt never reveals another complaint's existence or ID.
- The staff session cookie is HTTPS-only and host-bound. Unsafe authenticated
  requests require the exact origin and in-memory CSRF value; GET session
  retrieves the current value. POST session/rotate rotates it; DELETE
  session/all revokes all sessions. Limits are persistent 60-second windows.
- Run `PYTHONPATH=backend python -m pytest backend/tests/test_cloud_access.py` with the explicitly isolated
  profile and an **empty disposable database**. It exercises actual PostgreSQL
  accounts, sessions, grants, scope, repair provenance and concurrent limits.
  The database must be discarded afterwards. This is not a hosted TLS test.

Before hosted activation, validate an explicitly approved real TLS/proxy
topology, secret provisioning and rotation, institutional privacy/retention
policy, access-code distribution, and operational abuse controls. Keep
external AI and all agent ingestion/enrollment disabled until separately
approved.

# Direct Render pilot

Use only the existing synthetic Free Docker web service. The React build, staff API
and agent API share https://labnexus-cloud-pilot.onrender.com. No Worker is needed.
The previous signed profile remains separate and the old Free metadata profile
still cannot activate.

## Trust boundary

[Render terminates TLS](https://render.com/docs/web-services#https), redirects
HTTP and sends HTTP to Uvicorn. [Free web services](https://render.com/docs/free)
cannot receive private network traffic. Confirm the service, Free compute, no
alternate inbound path and no plan change throughout the pilot. The operator
accepts the managed network hop. Metadata checks detect deployment mistakes.
They cannot prove the plan. Stop before changing compute, networking or domain.
Keep Uvicorn proxy processing disabled. No forwarded address provides identity
or a rate-limit key. Clients must start on HTTPS because a redirect cannot
protect a credential already sent over HTTP.

## Release gates

1. Confirm GitHub write access, branch cloud-mode-development and reviewed diff.
   Run targeted tests with disposable PostgreSQL. Build the image from the root
   with `docker build -f Dockerfile.cloud -t labnexus-pilot:8c .`. Confirm Render
   and Neon Free allowances and billing safeguards before any push or deployment.
   Confirm auto-deploy off. Use a manual deployment of the exact reviewed commit.
2. Keep a secure rollback copy of the prior inactive configuration. Use
   APP_MODE=cloud, APP_ENV=production, DEMO_MODE=false, AI_PROVIDER=disabled,
   CLOUD_RENDER_DIRECT_PILOT=true. Set APP_PUBLIC_BASE_URL and CORS_ORIGINS to
   the exact origin above. Leave preview, demo, isolated test, external AI,
   signed gateway, old Free ingress and both diagnostic flags off. Unset proxy
   CIDRs, signed upstream and signed secret in this profile. Preserve the
   separate Worker and its credentials. Never override Render metadata.
3. Keep CLOUD_HOSTED_ENABLED, CLOUD_AGENT_ENABLED and CLOUD_STUDENT_ENABLED
   false and CLOUD_PILOT_UNTIL=0. Preserve the verified direct Neon runtime
   connection, system roots, verify-full, required channel binding and existing
   rate-limit secret. Startup reads role restrictions, schema head and active
   administrator in a read-only transaction. No migration or seed. Verify live
   SHA, certificate and HTTP 503 cloud_boundary. Keep HTTP health checks that
   require 200 off while inactive.
4. Only after all gates pass, set an absolute UTC Unix timestamp in seconds
   in CLOUD_PILOT_UNTIL (e.g. current epoch plus 604800). At startup it must
   be in the future and at most 604800 seconds away. Enable hosted access and
   only the student and agent flags needed. The boundary refuses new requests
   after expiry. Expired active settings fail startup. Restore inactive settings
   explicitly even if the time limit has elapsed.
5. Use the existing synthetic administrator, two separate synthetic labs,
   scoped staff, a bounded student grant and at most two synthetic devices.
   Verify anonymous denial, forged identity denial, CSRF, cross-lab denial,
   complaint privacy, single-use enrollment, heartbeat, diagnostics, online
   status, idempotent retry, conflicting replay, reconnect and revocation.
   Leave no traffic for over 15 minutes. Measure one HTTPS wake-up and one
   warm read, checking the expected JSON, not a loading page. Record timings,
   usage and sanitized outcomes only. Never replay a write on ambiguous failure.
6. Revoke test credentials and grants, log out, discard private packages and
   keep historical records under retention rules. Restore step 3 and verify
   503 on health, protected and agent paths. If deployment fails, confirm the
   last active revision is closed, restoring the prior inactive configuration
   and revision together if necessary. Never assume a failed deploy replaced
   an active instance. No database rollback or privilege change is needed.

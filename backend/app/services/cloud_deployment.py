"""Cloud deployment readiness and ingress boundary (no startup migrations)."""
from ipaddress import ip_address
from pathlib import Path
from urllib.parse import urlsplit

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import select, text

from app.config import PILOT_HOST
from app.models import CloudStaffIdentity, StaffAccount, User
from app.services.cloud_connectivity import runtime_role_checks
from app.services.signed_gateway import GATEWAY_PATH, verified_gateway_scope


def schema_at_head(connection):
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "db_migrations").replace("%", "%%"))
    expected = set(ScriptDirectory.from_config(config).get_heads())
    return set(MigrationContext.configure(connection).get_current_heads()) == expected


def verify_cloud_database(engine, *, require_admin=True, direct_pilot=False):
    """Read-only preflight: verified TLS, exact revision, active real admin."""
    if engine.dialect.name != "postgresql" or engine.url.query.get("sslmode") != "verify-full":
        raise RuntimeError("Verified PostgreSQL transport is required.")
    with engine.connect() as connection:
        # The driver verifies the server name/CA; ssl_in_use verifies actual wire TLS.
        # This remains valid when the provider terminates TLS at its pooler.
        if not connection.connection.driver_connection.pgconn.ssl_in_use:
            raise RuntimeError("Encrypted PostgreSQL transport is required.")
        if direct_pilot:
            connection.execute(text("SET TRANSACTION READ ONLY"))
            checks = runtime_role_checks(connection, expected_database="labnexus",
                                         expected_role="labnexus_runtime")
            if not all(checks[k] is True for k in (
                "database_matches", "role_matches", "runtime_restricted", "schema_ready"
            )):
                raise RuntimeError("Pilot database identity or privileges are unsafe.")
        if not schema_at_head(connection):
            raise RuntimeError("Cloud database migrations are not current.")
        if require_admin:
            admin = connection.scalar(select(StaffAccount.id)
                .join(CloudStaffIdentity, CloudStaffIdentity.staff_id == StaffAccount.id)
                .join(User, User.id == CloudStaffIdentity.user_id)
                .where(StaffAccount.active.is_(True), StaffAccount.role == "admin",
                       StaffAccount.password_hash.startswith("$argon2id$"),
                       User.is_demo.is_(False), User.role == "admin").limit(1))
            if admin is None:
                raise RuntimeError("An active provisioned cloud administrator is required.")


def _forwarding_header(name: str) -> bool:
    return (name == "forwarded" or name.startswith("x-forwarded-")
            or name in {"x-real-ip", "x-original-url", "x-rewrite-url"})


def trusted_cloud_transport(request, settings):
    """Validate the selected ingress boundary; never accept forwarded identity."""
    if settings.cloud_render_direct_pilot:
        # Render terminates TLS and redirects HTTP at the managed edge. Never
        # recover identity, scheme or routing from a client-supplied assertion.
        if (not settings.direct_pilot_matches() or not settings.pilot_window_open()
                or request.headers.getlist("host") != [PILOT_HOST]
                or request.scope["path"].rstrip("/") == GATEWAY_PATH
                or any(k.startswith("x-labnexus-ingress-") for k in request.headers)):
            return False
        for key in ("origin", "cookie", "authorization", "x-csrf-token", "sec-fetch-site",
                    "x-labnexus-student-access", "content-type", "content-length"):
            if len(request.headers.getlist(key)) > 1:
                return False
        # Starlette binds Request.headers to this list. Strip before dispatch.
        headers = request.scope["headers"]
        headers[:] = [(k, v) for k, v in headers
                      if not _forwarding_header(k.decode("latin-1").lower())
                      and not k.lower().startswith((b"cf-", b"true-client-", b"x-auth-request-",
                                                   b"x-demo-", b"x-user-", b"x-remote-"))]
        request.scope["scheme"] = "https"
        return True
    if settings.cloud_signed_gateway_enabled:
        # Only the authenticated ASGI gateway middleware can mint this marker.
        # Browser headers, scheme assertions and actual peer IP are irrelevant.
        return (settings.is_hosted_cloud and settings.cloud_hosted_enabled
                and not settings.cloud_render_free_ingress and not settings.cloud_trusted_proxy_cidrs
                and not settings.cloud_render_unverified_plan_diagnostic and not settings.cloud_connectivity_diagnostic
                and verified_gateway_scope(request.scope) and request.scope["scheme"] == "https"
                and request.headers.getlist("host") == [urlsplit(settings.app_public_base_url).netloc])
    try:
        peer = ip_address(request.client.host if request.client else "")
    except ValueError:
        return False
    headers = request.headers
    if [v.lower() for v in headers.getlist("host")] != [urlsplit(settings.app_public_base_url).netloc.lower()]:
        return False
    forwarded = {key.lower() for key in headers if _forwarding_header(key.lower())}
    if settings.cloud_isolated_test:
        return peer.is_loopback and not forwarded and request.scope["scheme"] == "https"
    if not settings.cloud_hosted_enabled:
        return False
    if settings.cloud_render_free_ingress:
        # A canonical hostname, provider metadata, operator opt-in and CPU
        # count cannot establish exclusive edge ingress. Until a documented
        # effective-plan/topology proof exists, do not synthesize HTTPS or
        # trust any forwarding header even if a Settings object is corrupted.
        return False
    # Direct TLS is not a substitute for a configured hosted ingress.
    if not any(peer in network for network in settings.trusted_cloud_proxies):
        return False
    if forwarded - {"x-forwarded-proto", "x-forwarded-for", "x-forwarded-port", "x-forwarded-host"}:
        return False
    if headers.getlist("x-forwarded-proto") != ["https"]:
        return False
    if headers.getlist("x-forwarded-port") not in ([], ["443"]):
        return False
    if headers.getlist("x-forwarded-host") not in ([], [urlsplit(settings.app_public_base_url).netloc]):
        return False
    # Validate framing but deliberately ignore caller-supplied IP chains.
    chain = headers.getlist("x-forwarded-for")
    if len(chain) > 1 or (chain and len(chain[0]) > 512):
        return False
    try:
        if chain:
            for address in chain[0].split(","):
                ip_address(address.strip())
    except ValueError:
        return False
    request.scope["scheme"] = "https"
    return True

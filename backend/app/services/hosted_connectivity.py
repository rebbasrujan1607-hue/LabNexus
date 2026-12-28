"""Bounded, private, inactive-host connectivity diagnostics.

The worker receives the DSN over a private stdin pipe, never argv. It returns
only fixed labels, booleans and validated library versions. The same engine
factory, driver and catalog checks are used, but the diagnostic pins a resolved
public address while retaining the hostname for TLS/SNI. No application
request is authorized by this probe.
"""
import errno
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import ssl
import subprocess
import sys

from sqlalchemy import event
from sqlalchemy.engine import make_url

from app.db_engine import build_engine
from app.services.cloud_connectivity import CONNECTIVITY_FLAGS, probe_cloud_connectivity

WORKER_TIMEOUT = 45
TCP_TIMEOUT = 2
MAX_ADDRESSES_PER_FAMILY = 2
INITIAL_CONNECT_TIMEOUT = 5
RETRY_CONNECT_TIMEOUT = 12

_FLAGS = CONNECTIVITY_FLAGS + (
    "configured_channel_binding_required", "sslrootcert_system", "system_ca_bundle_readable",
    "openssl_default_ca_file_readable", "configured_ca_file_readable", "ssl_cert_file_set",
    "libpq_env_conflict", "dns_resolved", "dns_ipv4", "dns_ipv6", "dns_nonpublic",
    "ipv4_sample_limited", "ipv6_sample_limited", "driver_connected", "driver_tls",
    "retry_attempted", "retry_succeeded", "deadline_exceeded", "worker_finished",
)
_FAILURES = frozenset({
    "none", "invalid_tls_config", "target_mismatch", "channel_binding_not_required",
    "driver_incompatible", "ca_bundle_unavailable", "libpq_env_conflict", "dns_failure",
    "dns_no_addresses", "dns_nonpublic", "network_timeout", "network_unreachable", "network_mixed_failure",
    "connection_timeout", "server_not_ready", "authentication_failure",
    "tls_verification_failure", "tls_failure", "channel_binding_failure", "database_rejected",
    "sqlalchemy_initialization_failure", "read_only_check_failure", "unexpected_connection_error",
    "unexpected_diagnostic_error", "diagnostic_deadline", "worker_failure",
})
_TCP_STATES = frozenset({
    "not_attempted", "no_dns_address", "reachable", "timeout", "unreachable",
    "refused", "unsupported", "other", "mixed_failure",
})
_ENUMS = {
    "stage": frozenset({"preflight", "driver_metadata", "dns", "tcp_ipv4", "tcp_ipv6",
                        "driver_connect", "sqlalchemy_initialize", "read_only_checks", "complete"}),
    "failure": _FAILURES,
    "first_failure": _FAILURES,
    "ipv4_tcp": _TCP_STATES,
    "ipv6_tcp": _TCP_STATES,
    "selected_family": frozenset({"none", "ipv4", "ipv6"}),
    "psycopg_implementation": frozenset({"unknown", "binary", "c", "python"}),
}
_VERSION_STRINGS = ("psycopg_version", "sqlalchemy_version")
_VERSION_INTS = ("libpq_runtime_version", "libpq_build_version")


def _empty_report():
    return dict.fromkeys(_FLAGS, False) | {
        "stage": "preflight", "failure": "none", "first_failure": "none",
        "ipv4_tcp": "not_attempted", "ipv6_tcp": "not_attempted", "selected_family": "none",
        "psycopg_implementation": "unknown", "psycopg_version": "unknown",
        "sqlalchemy_version": "unknown", "libpq_runtime_version": 0, "libpq_build_version": 0,
    }


def _safe_report(data):
    """Validate output at both the worker and logging boundaries."""
    if not isinstance(data, dict):
        return {}
    result = {key: data[key] for key in _FLAGS if type(data.get(key)) is bool}
    for key, allowed in _ENUMS.items():
        value = data.get(key)
        if isinstance(value, str) and value in allowed:
            result[key] = value
    for key in _VERSION_STRINGS:
        value = data.get(key)
        if isinstance(value, str) and re.fullmatch(r"(?:unknown|[0-9]{1,2}\.[0-9]{1,2}\.[0-9]{1,3})", value):
            result[key] = value
    for key in _VERSION_INTS:
        value = data.get(key)
        if type(value) is int and (value == 0 or 90000 <= value <= 999999):
            result[key] = value
    return result


# TEMP is optional hardening, not required by LabNexus, its migrations, or
# Psycopg. Exact patch version is informational; require PostgreSQL 18.x.
_DATABASE_PREREQUISITES = (
    "configured_verify_full", "configured_channel_binding_required", "target_matches",
    "driver_connected", "driver_tls", "connected", "verified_tls", "read_only",
    "postgresql_18", "database_matches", "role_matches", "runtime_restricted",
    "schema_ready", "database_empty", "no_migration_revision", "checks_completed",
    "worker_finished",
)


def database_prerequisites_passed(report):
    """Only full successful evidence qualifies; TEMP remains separately reported."""
    return (all(report.get(key) is True for key in _DATABASE_PREREQUISITES)
            and report.get("deadline_exceeded") is False
            and report.get("failure") == "none" and report.get("stage") == "complete")


def format_connectivity_report(report):
    """Never interpolate arbitrary data, even if a worker or callback misbehaves."""
    safe = _safe_report(report)
    safe["database_prerequisites_passed"] = database_prerequisites_passed(safe)
    return " ".join(f"{key}={str(value).lower()}" for key, value in safe.items())


def _preflight(report, url, expected_database, expected_role):
    if (url.get_backend_name() != "postgresql" or url.query.get("sslmode") != "verify-full"
            or not url.query.get("sslrootcert")):
        report["failure"] = "invalid_tls_config"
        return False
    report["configured_verify_full"] = True
    if url.database != expected_database or url.username != expected_role:
        report["failure"] = "target_mismatch"
        return False
    report["target_matches"] = True
    report["configured_channel_binding_required"] = url.query.get("channel_binding") == "require"
    report["sslrootcert_system"] = url.query.get("sslrootcert") == "system"
    if not report["configured_channel_binding_required"]:
        report["failure"] = "channel_binding_not_required"
        return False
    return True


def _readable_file(path):
    try:
        return bool(path and Path(path).is_file() and os.access(path, os.R_OK))
    except (OSError, ValueError, TypeError):
        return False


def _driver_metadata(report, url):
    import psycopg
    import sqlalchemy

    report["psycopg_version"] = psycopg.__version__
    report["sqlalchemy_version"] = sqlalchemy.__version__
    report["psycopg_implementation"] = psycopg.pq.__impl__
    report["libpq_runtime_version"] = psycopg.pq.version()
    report["libpq_build_version"] = getattr(psycopg.pq, "__build_version__", 0)
    report["system_ca_bundle_readable"] = _readable_file("/etc/ssl/certs/ca-certificates.crt")
    report["openssl_default_ca_file_readable"] = _readable_file(ssl.get_default_verify_paths().cafile)
    report["ssl_cert_file_set"] = bool(os.environ.get("SSL_CERT_FILE"))
    # These can change implicit libpq endpoint selection independently of the URL.
    # Do not alter or log their values; refuse the diagnostic if configured.
    report["libpq_env_conflict"] = any(os.environ.get(name) for name in (
        "PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE", "PGPORT",
    ))
    if report["libpq_env_conflict"]:
        return "libpq_env_conflict"
    if (report["libpq_runtime_version"] < 130000 or
            (report["sslrootcert_system"] and report["libpq_runtime_version"] < 160000)):
        return "driver_incompatible"
    if not report["sslrootcert_system"]:
        report["configured_ca_file_readable"] = _readable_file(url.query.get("sslrootcert"))
        if not report["configured_ca_file_readable"]:
            return "ca_bundle_unavailable"
    # Python's default CA path is not proof of the bundled libpq OpenSSL trust
    # store. Report evidence; let verify-full establish the real trust result.
    return "none"


def _public_ip(address):
    try:
        ip = ipaddress.ip_address(address)
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        return ip.is_global and not (ip.is_multicast or ip.is_reserved or ip.is_unspecified)
    except ValueError:
        return False


def _resolve(host, port, report):
    records = socket.getaddrinfo(host, port, socket.AF_UNSPEC, socket.SOCK_STREAM, socket.IPPROTO_TCP)
    candidates = {socket.AF_INET: [], socket.AF_INET6: []}
    for family, _type, _proto, _name, addr in records:
        if family not in candidates:
            continue
        if not _public_ip(addr[0]):
            report["dns_nonpublic"] = True
        if addr not in candidates[family]:
            candidates[family].append(addr)
    report["dns_ipv4"] = bool(candidates[socket.AF_INET])
    report["dns_ipv6"] = bool(candidates[socket.AF_INET6])
    report["dns_resolved"] = report["dns_ipv4"] or report["dns_ipv6"]
    return candidates


def _tcp_error(error):
    if isinstance(error, (TimeoutError, socket.timeout)):
        return "timeout"
    code = getattr(error, "errno", None)
    if code in {errno.ETIMEDOUT}:
        return "timeout"
    if code in {errno.ECONNREFUSED}:
        return "refused"
    if code in {errno.ENETUNREACH, errno.EHOSTUNREACH, errno.EADDRNOTAVAIL, errno.ENETDOWN}:
        return "unreachable"
    if code in {errno.EAFNOSUPPORT, errno.EPROTONOSUPPORT}:
        return "unsupported"
    return "other"


def _test_family(family, addresses):
    if not addresses:
        return "no_dns_address", None
    failures = set()
    for addr in addresses[:MAX_ADDRESSES_PER_FAMILY]:
        try:
            with socket.socket(family, socket.SOCK_STREAM, socket.IPPROTO_TCP) as sock:
                sock.settimeout(TCP_TIMEOUT)
                sock.connect(addr)
            return "reachable", addr
        except OSError as error:
            failures.add(_tcp_error(error))
    return (next(iter(failures)) if len(failures) == 1 else "mixed_failure"), None


def classify_connection_error(error):
    """Inspect error data in memory only; return a fixed, non-sensitive label."""
    original = getattr(error, "orig", error)
    state = getattr(original, "sqlstate", None)
    if not state:
        state = getattr(getattr(original, "diag", None), "sqlstate", None)
    message = str(original).lower()
    if ("invalid connection option" in message or "unsupported libpq" in message
            or ("sslrootcert" in message and "system" in message and "not supported" in message)):
        return "driver_incompatible"
    if ("channel binding" in message or "channel_binding" in message or "scram-sha-256-plus" in message):
        return "channel_binding_failure"
    if ("certificate verify failed" in message or "certificate verification failed" in message
            or "certificate does not match" in message or "does not match host name" in message
            or "root certificate" in message or "certificate verify" in message
            or "unable to get local issuer certificate" in message):
        return "tls_verification_failure"
    if ("ssl error" in message or "tls error" in message or "ssl handshake" in message
            or "tls handshake" in message or "server does not support ssl" in message):
        return "tls_failure"
    if state in {"28P01", "28000"} or ("password authentication failed" in message
            or "no password supplied" in message or "authentication failed" in message):
        return "authentication_failure"
    if state == "3D000" or ("database " in message and "does not exist" in message):
        return "database_rejected"
    if state == "57P03" or "database system is starting up" in message or "database is starting up" in message:
        return "server_not_ready"
    if ("could not translate host name" in message or "name or service not known" in message
            or "temporary failure in name resolution" in message or isinstance(original, socket.gaierror)):
        return "dns_failure"
    if (isinstance(original, TimeoutError) or "connection timeout" in message or "timeout expired" in message
            or "connection timed out" in message or "timed out" in message):
        return "connection_timeout"
    if ("network is unreachable" in message or "no route to host" in message
            or "connection refused" in message or isinstance(original, ConnectionError)):
        return "network_unreachable"
    return "unexpected_connection_error"


def _attempt(engine, report, address, port, timeout, expected_database, expected_role, publish):
    """Same SQLAlchemy/psycopg driver path, with only diagnostic address/time override."""
    report["stage"] = "driver_connect"
    report["failure"] = "none"
    publish(report)

    def connect(dialect, _record, cargs, cparams):
        # libpq uses hostaddr for transport but host for hostname verification/SNI.
        # Verify the effective arguments without logging them.
        if (cargs or cparams.get("host") != engine.url.host or cparams.get("sslmode") != "verify-full"
                or cparams.get("channel_binding") != "require"
                or cparams.get("sslrootcert") != engine.url.query["sslrootcert"]):
            raise RuntimeError("Unexpected diagnostic connection arguments.")
        params = dict(cparams, hostaddr=address, port=port, connect_timeout=timeout)
        connection = dialect.connect(*cargs, **params)
        report["driver_connected"] = True
        try:
            report["driver_tls"] = bool(connection.pgconn.ssl_in_use)
            report["stage"] = "sqlalchemy_initialize"
            publish(report)
            return connection
        except Exception:
            connection.close()
            raise

    def progress(flags):
        report.update(flags)
        if flags["connected"]:
            report["stage"] = "read_only_checks"
        publish(report)

    def failure(error):
        category = classify_connection_error(error)
        if category == "unexpected_connection_error":
            if report["connected"]:
                category = "read_only_check_failure"
            elif report["driver_connected"]:
                category = "sqlalchemy_initialization_failure"
        report["failure"] = category

    event.listen(engine, "do_connect", connect)
    try:
        report.update(probe_cloud_connectivity(
            engine, expected_database=expected_database, expected_role=expected_role,
            on_progress=progress, on_failure=failure,
        ))
    finally:
        event.remove(engine, "do_connect", connect)
    if not report["checks_completed"] and report["failure"] == "none":
        report["failure"] = "tls_failure" if report["connected"] and not report["verified_tls"] else "read_only_check_failure"


def _run_worker(database_url, expected_database, expected_role, report, publish):
    """Worker only: caller enforces an absolute wall-clock deadline."""
    url = make_url(database_url)
    if not _preflight(report, url, expected_database, expected_role):
        return
    report["stage"] = "driver_metadata"
    publish(report)
    try:
        report["failure"] = _driver_metadata(report, url)
    except (ImportError, AttributeError, OSError):
        report["failure"] = "driver_incompatible"
    if report["failure"] != "none":
        return

    port = url.port or 5432
    report["stage"] = "dns"
    publish(report)
    try:
        candidates = _resolve(url.host, port, report)
    except OSError:
        report["failure"] = "dns_failure"
        return
    if not report["dns_resolved"]:
        report["failure"] = "dns_no_addresses"
        return
    if report["dns_nonpublic"]:
        report["failure"] = "dns_nonpublic"
        return
    reachable = {}
    for family, label in ((socket.AF_INET, "ipv4"), (socket.AF_INET6, "ipv6")):
        report[f"{label}_sample_limited"] = len(candidates[family]) > MAX_ADDRESSES_PER_FAMILY
        report["stage"] = f"tcp_{label}"
        publish(report)
        report[f"{label}_tcp"], addr = _test_family(family, candidates[family])
        if addr:
            reachable[label] = addr[0]
        publish(report)
    if not reachable:
        states = {report["ipv4_tcp"], report["ipv6_tcp"]}
        if "timeout" in states:
            report["failure"] = "network_timeout"
        elif "mixed_failure" in states:
            report["failure"] = "network_mixed_failure"
        else:
            report["failure"] = "network_unreachable"
        return

    # Render documents IPv4 egress, but report both families observed. Selection
    # is only for this probe, never production URL/DNS configuration.
    family = "ipv4" if "ipv4" in reachable else "ipv6"
    report["selected_family"] = family
    engine = build_engine(database_url)
    try:
        _attempt(engine, report, reachable[family], port, INITIAL_CONNECT_TIMEOUT,
                 expected_database, expected_role, publish)
        report["first_failure"] = report["failure"]
        if (report["failure"] in {"connection_timeout", "server_not_ready"} and
                not report["driver_connected"]):
            report["retry_attempted"] = True
            publish(report)
            _attempt(engine, report, reachable[family], port, RETRY_CONNECT_TIMEOUT,
                     expected_database, expected_role, publish)
            report["retry_succeeded"] = report["checks_completed"]
    finally:
        engine.dispose()


def _publish(report):
    print(json.dumps(_safe_report(report), separators=(",", ":")), flush=True)


def _last_snapshot(output):
    if isinstance(output, bytes):
        output = output.decode("utf-8", errors="replace")
    last = {}
    for line in (output or "").splitlines():
        if len(line) > 8192:
            continue
        try:
            frame = _safe_report(json.loads(line))
        except (ValueError, TypeError):
            continue
        if "stage" in frame and "failure" in frame:
            last = frame
    return last


def probe_hosted_connectivity(engine, *, expected_database, expected_role):
    """One bounded subprocess, even if OS DNS or libpq blocks. No raw output."""
    report = _empty_report()
    try:
        if not _preflight(report, engine.url, expected_database, expected_role):
            return report
        payload = json.dumps({
            "database_url": engine.url.render_as_string(hide_password=False),
            "expected_database": expected_database, "expected_role": expected_role,
        }).encode("utf-8")
        try:
            result = subprocess.run(
                [sys.executable, "-m", "app.services.hosted_connectivity"],
                input=payload, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                timeout=WORKER_TIMEOUT, check=False,
            )
        except subprocess.TimeoutExpired as error:
            # run() kills/reaps the worker; its last completed safe frame explains
            # where the deadline elapsed, even for a stuck resolver.
            report.update(_last_snapshot(error.stdout))
            report.update(deadline_exceeded=True, failure="diagnostic_deadline", checks_completed=False,
                          worker_finished=False)
            return report
        report.update(_last_snapshot(result.stdout))
        if result.returncode != 0 or not report["worker_finished"]:
            report.update(failure="worker_failure", checks_completed=False, worker_finished=False)
    except Exception:
        report.update(failure="unexpected_diagnostic_error", checks_completed=False)
    return report


def _worker_main():
    report = _empty_report()
    try:
        payload = json.loads(sys.stdin.buffer.read(65537))
        _run_worker(payload["database_url"], payload["expected_database"], payload["expected_role"],
                    report, _publish)
    except Exception:
        report.update(failure="unexpected_diagnostic_error", checks_completed=False)
    finally:
        report["worker_finished"] = True
        if report["checks_completed"]:
            report["stage"] = "complete"
        _publish(report)


if __name__ == "__main__":
    _worker_main()

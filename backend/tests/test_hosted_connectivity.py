"""Synthetic, bounded diagnostics. No actual provider, database or credentials."""
import errno
import json
import socket
import subprocess
import threading
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from sqlalchemy.engine import make_url

from app.db_engine import build_engine
from app.services import hosted_connectivity as hc

URL = "postgresql://synthetic:unused@synthetic.invalid/labnexus?sslmode=verify-full&sslrootcert=system&channel_binding=require"
DB = "labnexus"
ROLE = "synthetic"


@pytest.mark.parametrize("message,sqlstate,expected", [
    ("could not translate host name \"example.invalid\" to address", None, "dns_failure"),
    ("Network is unreachable", None, "network_unreachable"),
    ("Connection refused", None, "network_unreachable"),
    ("connection timeout expired", None, "connection_timeout"),
    ("database system is starting up", "57P03", "server_not_ready"),
    ("opaque failure", "28P01", "authentication_failure"),
    ("password authentication failed for user synthetic", None, "authentication_failure"),
    ("root certificate file does not exist", None, "tls_verification_failure"),
    ("SSL error: certificate verify failed", None, "tls_verification_failure"),
    ("server certificate does not match host name", None, "tls_verification_failure"),
    ("server does not support SSL, but SSL was required", None, "tls_failure"),
    ("channel binding required, but server did not offer an authentication method that supports channel binding", None, "channel_binding_failure"),
    ("invalid connection option \"channel_binding\"", None, "driver_incompatible"),
    ("opaque error", "3D000", "database_rejected"),
    ("unknown protocol error", None, "unexpected_connection_error"),
])
def test_error_classification_does_not_return_raw_exception(message, sqlstate, expected):
    class SyntheticError(Exception):
        pass
    error = SyntheticError(message + " " + uuid4().hex)
    error.sqlstate = sqlstate
    assert hc.classify_connection_error(SimpleNamespace(orig=error)) == expected


@pytest.mark.parametrize("query,expected", [
    ("sslmode=verify-full&sslrootcert=system", "channel_binding_not_required"),
    ("sslmode=require&sslrootcert=system&channel_binding=require", "invalid_tls_config"),
])
def test_preflight_refuses_insecure_or_incomplete_options(monkeypatch, query, expected):
    engine = SimpleNamespace(url=make_url(URL.split("?")[0] + "?" + query))
    monkeypatch.setattr(hc.subprocess, "run", lambda *_a, **_kw: pytest.fail("unexpected worker"))
    result = hc.probe_hosted_connectivity(engine, expected_database=DB, expected_role=ROLE)
    assert result["failure"] == expected and not result["connected"]


def test_preflight_mismatched_target_never_starts_worker(monkeypatch):
    monkeypatch.setattr(hc.subprocess, "run", lambda *_a, **_kw: pytest.fail("unexpected worker"))
    result = hc.probe_hosted_connectivity(SimpleNamespace(url=make_url(URL)),
                                          expected_database="wrong", expected_role=ROLE)
    assert result["configured_verify_full"] and not result["target_matches"]
    assert result["failure"] == "target_mismatch"


def test_worker_transport_and_log_schema_redact_all_arbitrary_data(monkeypatch):
    canary = uuid4().hex + "@:/%?"
    url = make_url(URL).set(password=canary)
    def worker(command, **kwargs):
        assert all(canary not in arg and "postgresql://" not in arg for arg in command)
        payload = json.loads(kwargs["input"])
        assert make_url(payload["database_url"]).password == canary
        assert payload["expected_role"] == ROLE
        assert kwargs["stderr"] == subprocess.DEVNULL
        assert kwargs["timeout"] == hc.WORKER_TIMEOUT
        frame = dict(stage="driver_connect", failure="authentication_failure",
                     worker_finished=True, connected=False, mystery=canary,
                     psycopg_version=canary, selected_family=canary,
                     ipv4_tcp="reachable", libpq_runtime_version=180007)
        return SimpleNamespace(returncode=0, stdout=(canary + "\n" + json.dumps(frame)).encode())
    monkeypatch.setattr(hc.subprocess, "run", worker)
    report = hc.probe_hosted_connectivity(SimpleNamespace(url=url), expected_database=DB, expected_role=ROLE)
    log = hc.format_connectivity_report(report | {"arbitrary": canary, "failure": canary,
                                                 "psycopg_version": canary, "connected": canary})
    assert report["failure"] == "authentication_failure"
    assert report["libpq_runtime_version"] == 180007
    assert canary not in repr(report) and canary not in log
    assert "mystery" not in report and "arbitrary" not in log


def test_wall_clock_timeout_keeps_last_safe_stage(monkeypatch):
    def hang(*args, **kwargs):
        partial = json.dumps({"stage": "dns", "failure": "none", "worker_finished": False,
                              "configured_verify_full": True, "target_matches": True,
                              "unexpected": uuid4().hex}).encode()
        raise subprocess.TimeoutExpired(args[0], hc.WORKER_TIMEOUT, output=partial)
    monkeypatch.setattr(hc.subprocess, "run", hang)
    report = hc.probe_hosted_connectivity(SimpleNamespace(url=make_url(URL)), expected_database=DB, expected_role=ROLE)
    assert report["stage"] == "dns" and report["deadline_exceeded"]
    assert report["failure"] == "diagnostic_deadline" and not report["checks_completed"]
    assert "unexpected" not in report


@pytest.mark.parametrize("returncode,output", [(1, b"untrusted raw output"), (0, b"")])
def test_worker_failure_report_is_fixed_label(monkeypatch, returncode, output):
    monkeypatch.setattr(hc.subprocess, "run", lambda *_a, **_kw: SimpleNamespace(returncode=returncode, stdout=output))
    report = hc.probe_hosted_connectivity(SimpleNamespace(url=make_url(URL)), expected_database=DB, expected_role=ROLE)
    assert report["failure"] == "worker_failure" and not report["checks_completed"]
    assert "untrusted raw output" not in repr(report)


@pytest.fixture
def worker_report(monkeypatch):
    # Driver metadata is separate from simulated DNS/TCP outcomes.
    monkeypatch.setattr(hc, "_driver_metadata", lambda *_a: "none")
    report = hc._empty_report()
    return report


def record(family, address):
    sockaddr = (address, 5432) if family == socket.AF_INET else (address, 5432, 0, 0)
    return family, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", sockaddr


def run_worker(report):
    frames = []
    hc._run_worker(URL, DB, ROLE, report, lambda state: frames.append(hc._safe_report(state)))
    return frames


def test_dns_failure_is_distinct_from_egress_failure(worker_report, monkeypatch):
    def unresolved(*_args):
        raise socket.gaierror(socket.EAI_AGAIN, "secret-host-canary")
    monkeypatch.setattr(hc.socket, "getaddrinfo", unresolved)
    monkeypatch.setattr(hc, "_test_family", lambda *_a: pytest.fail("unexpected TCP"))
    frames = run_worker(worker_report)
    assert worker_report["failure"] == "dns_failure" and not worker_report["dns_resolved"]
    assert frames[-1]["stage"] == "dns"
    assert "secret-host-canary" not in repr(frames)


def test_ipv6_only_unreachable_reports_family_without_auth_attempt(worker_report, monkeypatch):
    monkeypatch.setattr(hc.socket, "getaddrinfo", lambda *_a: [record(socket.AF_INET6, "2606:4700:4700::1111")])
    monkeypatch.setattr(hc, "_test_family", lambda family, addresses: ("unreachable", None) if addresses else ("no_dns_address", None))
    monkeypatch.setattr(hc, "build_engine", lambda *_a: pytest.fail("unexpected database attempt"))
    run_worker(worker_report)
    assert worker_report["dns_ipv6"] and not worker_report["dns_ipv4"]
    assert worker_report["ipv6_tcp"] == "unreachable"
    assert worker_report["ipv4_tcp"] == "no_dns_address"
    assert worker_report["failure"] == "network_unreachable"


def test_nonpublic_dns_answer_is_refused_before_network(worker_report, monkeypatch):
    monkeypatch.setattr(hc.socket, "getaddrinfo", lambda *_a: [
        record(socket.AF_INET, "1.1.1.1"), record(socket.AF_INET, "10.0.0.1")])
    monkeypatch.setattr(hc, "_test_family", lambda *_a: pytest.fail("unexpected network"))
    run_worker(worker_report)
    assert worker_report["dns_nonpublic"] and worker_report["failure"] == "dns_nonpublic"


@pytest.mark.parametrize("first_failure,expect_retry", [
    ("connection_timeout", True), ("server_not_ready", True),
    ("authentication_failure", False), ("tls_verification_failure", False),
    ("channel_binding_failure", False),
])
def test_dual_stack_ipv4_probe_retry_is_bounded_and_never_retries_auth(worker_report, monkeypatch, first_failure, expect_retry):
    v4, v6 = "1.1.1.1", "2606:4700:4700::1111"
    monkeypatch.setattr(hc.socket, "getaddrinfo", lambda *_a: [record(socket.AF_INET6, v6), record(socket.AF_INET, v4)])
    monkeypatch.setattr(hc, "_test_family", lambda family, addrs: (
        ("reachable", addrs[0]) if family == socket.AF_INET else ("unreachable", None)))
    engine = Mock()
    monkeypatch.setattr(hc, "build_engine", lambda *_a: engine)
    attempts = []
    def attempt(_engine, report, address, port, timeout, *_args):
        attempts.append((address, port, timeout))
        if len(attempts) == 1:
            report["failure"] = first_failure
        else:
            report.update(failure="none", checks_completed=True, connected=True)
    monkeypatch.setattr(hc, "_attempt", attempt)
    frames = run_worker(worker_report)
    assert worker_report["dns_ipv4"] and worker_report["dns_ipv6"]
    assert worker_report["ipv4_tcp"] == "reachable" and worker_report["ipv6_tcp"] == "unreachable"
    assert worker_report["selected_family"] == "ipv4"
    assert worker_report["first_failure"] == first_failure
    assert worker_report["retry_attempted"] == expect_retry
    assert attempts == [(v4, 5432, 5)] + ([(v4, 5432, 12)] if expect_retry else [])
    assert worker_report["retry_succeeded"] == expect_retry
    assert v4 not in repr(frames) and v6 not in repr(frames)


@pytest.mark.parametrize("error,state", [
    (TimeoutError(), "timeout"), (OSError(errno.ENETUNREACH, "private"), "unreachable"),
    (OSError(errno.ECONNREFUSED, "private"), "refused"), (OSError(errno.EAFNOSUPPORT, "private"), "unsupported"),
])
def test_tcp_error_classification(error, state):
    assert hc._tcp_error(error) == state


def test_real_libpq_refuses_tls_downgrade_on_disposable_socket():
    # No PostgreSQL server or data: reply "N" to the SSL negotiation request.
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(2)
    listener.settimeout(5)
    port = listener.getsockname()[1]
    def refuse_ssl():
        try:
            with listener:
                conn, _ = listener.accept()
                with conn:
                    conn.settimeout(4)
                    conn.recv(8)
                    conn.sendall(b"N")
        except OSError:
            pass
    thread = threading.Thread(target=refuse_ssl, daemon=True)
    thread.start()
    url = make_url(URL).set(host="localhost", port=port)
    engine = build_engine(url.render_as_string(hide_password=False))
    report = hc._empty_report()
    try:
        hc._attempt(engine, report, "127.0.0.1", port, 5, DB, ROLE, lambda *_a: None)
    finally:
        engine.dispose()
        thread.join(timeout=6)
    assert not report["driver_connected"] and not report["connected"]
    assert report["failure"] == "tls_failure"


def test_driver_metadata_real_versions_and_environment_conflict(monkeypatch):
    for name in ("PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE", "PGPORT"):
        monkeypatch.delenv(name, raising=False)
    report = hc._empty_report()
    assert hc._preflight(report, make_url(URL), DB, ROLE)
    assert hc._driver_metadata(report, make_url(URL)) == "none"
    assert report["libpq_runtime_version"] >= 130000
    assert report["psycopg_implementation"] in {"binary", "python", "c"}
    monkeypatch.setenv("PGHOSTADDR", "secret-address-canary")
    assert hc._driver_metadata(report, make_url(URL)) == "libpq_env_conflict"
    assert "secret-address-canary" not in repr(report)

def test_real_worker_rejects_nonpublic_dns_before_tcp(monkeypatch):
    for name in ("PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE", "PGPORT"):
        monkeypatch.delenv(name, raising=False)
    report = hc.probe_hosted_connectivity(
        SimpleNamespace(url=make_url(URL).set(host="127.0.0.1")),
        expected_database=DB, expected_role=ROLE,
    )
    assert report["worker_finished"] and report["dns_nonpublic"]
    assert report["failure"] == "dns_nonpublic"
    assert not report["connected"] and not report["checks_completed"]
    assert report["ipv4_tcp"] == "not_attempted"
    assert report["libpq_runtime_version"] >= 160000


def test_driver_metadata_rejects_old_libpq_for_system_root(monkeypatch):
    import psycopg
    for name in ("PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE", "PGPORT"):
        monkeypatch.delenv(name, raising=False)
    report = hc._empty_report()
    url = make_url(URL)
    assert hc._preflight(report, url, DB, ROLE)
    monkeypatch.setattr(psycopg.pq, "version", lambda: 150000)
    assert hc._driver_metadata(report, url) == "driver_incompatible"


def test_explicit_missing_ca_is_rejected_without_revealing_path(monkeypatch):
    for name in ("PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE", "PGPORT"):
        monkeypatch.delenv(name, raising=False)
    url = make_url(URL).update_query_dict({"sslrootcert": "/nonexistent/secret-path-canary"})
    report = hc._empty_report()
    assert hc._preflight(report, url, DB, ROLE)
    assert hc._driver_metadata(report, url) == "ca_bundle_unavailable"
    assert "secret-path-canary" not in hc.format_connectivity_report(report)


def successful_report():
    report = hc._empty_report()
    report.update(dict.fromkeys(hc._DATABASE_PREREQUISITES, True))
    report.update(stage="complete", failure="none")
    return report


@pytest.mark.parametrize("no_temp", [True, False])
def test_database_acceptance_treats_temp_as_optional_hardening(no_temp):
    report = successful_report()
    report["no_temp"] = no_temp
    assert hc.database_prerequisites_passed(report)
    log = hc.format_connectivity_report(report)
    assert f"no_temp={str(no_temp).lower()}" in log
    assert "database_prerequisites_passed=true" in log


@pytest.mark.parametrize("key", hc._DATABASE_PREREQUISITES)
def test_database_acceptance_requires_all_mandatory_evidence(key):
    report = successful_report()
    report[key] = False
    assert not hc.database_prerequisites_passed(report)
    report["database_prerequisites_passed"] = True
    assert "database_prerequisites_passed=false" in hc.format_connectivity_report(report)


@pytest.mark.parametrize("overrides", [
    {"stage": "read_only_checks"}, {"failure": "worker_failure"},
    {"deadline_exceeded": True}, {"checks_completed": "true"},
])
def test_database_acceptance_rejects_partial_or_invalid_worker_report(overrides):
    assert not hc.database_prerequisites_passed(successful_report() | overrides)

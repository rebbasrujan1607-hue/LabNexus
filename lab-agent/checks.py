"""Cross-platform, bounded and read-only diagnostic checks."""

from datetime import datetime, timezone
import platform
from pathlib import Path
import shutil
import socket
import subprocess

import psutil

from config import AgentConfig


def _item(name, category, result, value=None, details=None, metric_data=None):
    item = {"check_name": name, "check_category": category, "result": result, "measured_value": value,
            "details": details, "checked_at": datetime.now(timezone.utc).isoformat()}
    if metric_data is not None:
        item["metric_data"] = metric_data
    return item


def _run(args, timeout=4):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False, shell=False)
    except (OSError, subprocess.TimeoutExpired):
        return None


def _check_executable(name, executable, category, version_args=("--version",)):
    label = "Configured Python" if name == "python_installed" else executable
    path = shutil.which(executable)
    if not path:
        return _item(name, category, "unknown", details=f"{label} was not found on PATH; absence from PATH does not prove it is uninstalled.")
    result = _run([path, *version_args])
    if result is None:
        return _item(name, category, "warning", details=f"{label} is present but its version check timed out or could not run.")
    output = (result.stdout or result.stderr).strip().splitlines()
    return _item(name, category, "passed" if result.returncode == 0 else "warning", details=(output[0][:250] if output else f"{label} returned exit code {result.returncode}."))


def _package_check(name, package, executable):
    if not executable:
        return _item(name, "software", "unknown",
                     details="Academic Python is not configured. Agent dependencies do not establish exam readiness.")
    # Ignore the working directory and ambient Python path. Do not import the package.
    result = _run([executable, "-I", "-c",
                   "import importlib.util,sys; sys.exit(0 if importlib.util.find_spec(sys.argv[1]) else 42)", package])
    if result is None or result.returncode not in (0, 42):
        return _item(name, "software", "unknown", details="Academic Python check could not run.")
    return _item(name, "software", "passed" if result.returncode == 0 else "failed",
                 details="Checked the configured academic Python environment.")


def _mysql_service_check():
    system = platform.system().lower()
    if system == "windows":
        result = _run(["powershell", "-NoProfile", "-NonInteractive", "-Command", "Get-Service -Name 'MySQL*' -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty Status"], timeout=5)
        if result is None or result.returncode != 0:
            return _item("mysql_service_running", "software", "unknown", details="Read-only Windows service query was unavailable.")
        status = result.stdout.strip().lower()
        return _item("mysql_service_running", "software", "unknown" if not status else ("passed" if status == "running" else "failed"), details="MySQL Windows service status query.")
    if system == "linux" and shutil.which("systemctl"):
        result = _run([shutil.which("systemctl"), "is-active", "mysql"], timeout=4)
        if result is None:
            return _item("mysql_service_running", "software", "unknown", details="systemctl query timed out.")
        if result.returncode == 4:
            return _item("mysql_service_running", "software", "unknown", details="No mysql systemd unit was found; distributions may use another service name or manager.")
        return _item("mysql_service_running", "software", "passed" if result.returncode == 0 else "failed", details="Read-only systemd status query for mysql.")
    return _item("mysql_service_running", "software", "unsupported", details=f"No configured read-only MySQL service query for {platform.system()}.")


def collect_diagnostics(config: AgentConfig) -> tuple[dict, list[dict]]:
    """Return OS metadata and supported observations; no values are persisted locally."""
    os_info = {"name": platform.system(), "version": platform.release(), "architecture": platform.machine()}
    memory = psutil.virtual_memory()
    disk = psutil.disk_usage("/")
    cpu = psutil.cpu_percent(interval=0.15)
    result = [
        _item("cpu_usage", "system", "warning" if cpu >= config.cpu_warning_percent else "passed", cpu,
              f"Current CPU utilization; a momentary reading is not a hardware diagnosis. Warning threshold: {config.cpu_warning_percent}%.",
              {"utilization_percent": cpu, "warning_threshold": config.cpu_warning_percent}),
        _item("ram_usage", "system", "warning" if memory.percent >= config.memory_warning_percent else "passed", memory.percent,
              f"Total {memory.total} bytes; used {memory.used} bytes; available {memory.available} bytes. Warning threshold: {config.memory_warning_percent}%.",
              {"utilization_percent": memory.percent, "warning_threshold": config.memory_warning_percent,
               "total_bytes": memory.total, "used_bytes": memory.used, "available_bytes": memory.available}),
        _item("disk_space", "system", "warning" if disk.percent >= config.disk_warning_percent else "passed", disk.percent,
              f"Root volume: total {disk.total} bytes; used {disk.used} bytes; free {disk.free} bytes. Warning threshold: {config.disk_warning_percent}%.",
              {"utilization_percent": disk.percent, "warning_threshold": config.disk_warning_percent,
               "total_bytes": disk.total, "used_bytes": disk.used, "free_bytes": disk.free, "scope": "root_volume"}),
    ]
    try:
        with socket.create_connection((config.network_test_host, config.network_test_port), timeout=config.request_timeout_seconds):
            network = _item("network_connected", "network", "passed", details=f"TCP connection to configured test target {config.network_test_host}:{config.network_test_port} succeeded.")
    except OSError:
        network = _item("network_connected", "network", "failed", details=f"TCP connection to configured test target {config.network_test_host}:{config.network_test_port} failed or timed out.")
    result.append(network)
    py = config.academic_python_executable
    py_check = (_check_executable("python_installed", py, "software", ("--version",)) if py else
                _item("python_installed", "software", "unknown", details="No academic Python selected."))
    result.append(py_check)
    result.extend([_package_check("jupyter_installed", "jupyter", py), _package_check("numpy_installed", "numpy", py),
                   _package_check("pandas_installed", "pandas", py), _package_check("sklearn_installed", "sklearn", py)])
    result.append(_check_executable("java_installed", "java", "software", ("-version",)))
    result.append(_check_executable("java_compiler_available", "javac", "software", ("-version",)))
    result.append(_check_executable("nodejs_installed", "node", "software", ("--version",)))
    result.append(_check_executable("mysql_installed", "mysql", "software", ("--version",)))
    result.append(_mysql_service_check())
    browsers = [name for name in ("google-chrome", "chromium", "firefox", "msedge", "safari") if shutil.which(name)]
    if platform.system() == "Darwin" and not browsers and Path("/Applications/Safari.app").exists():
        browsers.append("Safari")
    result.append(_item("browser_available", "software", "passed" if browsers else "unknown", details=f"Available executable(s): {', '.join(browsers)}." if browsers else "No supported browser executable was detected; browser discovery is platform-dependent."))
    for unsupported in ("mysql_connection", "mysql_query_execution", "java_program_execution", "python_program_execution"):
        result.append(_item(unsupported, "functional_test", "unsupported", details="This check requires a controlled test fixture or credentials and is not run by the read-only agent."))
    return os_info, result
